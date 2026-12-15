#!/usr/bin/env bash
# Performance budget: builds the site and fails when published weight
# regresses past the budgets below. Covers page weight, fonts, images and
# feeds; a single oversized file (an unoptimised icon, a stray video) trips
# the largest-file check even when the total still fits.
#
# Usage:
#   scripts/perf-budget.sh                        # build to a temp dir and check
#   PERF_BUILD_DIR=public scripts/perf-budget.sh  # check an existing build
#
# Budget overrides (bytes) for experiments: PERF_MAX_TOTAL, PERF_MAX_FILE,
# PERF_MAX_HTML_PAGE, PERF_MAX_FONTS, PERF_MAX_IMAGES, PERF_MAX_FEEDS.
set -uo pipefail
cd "$(dirname "$0")/.."

max_total=${PERF_MAX_TOTAL:-1400000}
max_file=${PERF_MAX_FILE:-65536}
max_html=${PERF_MAX_HTML_PAGE:-65536}
max_fonts=${PERF_MAX_FONTS:-196608}
max_images=${PERF_MAX_IMAGES:-98304}
# Feeds are full-text on purpose; a reader fetches one at a time, so the
# total is generous while the largest-file check still catches an
# unbounded feed (index.xml was 91 KB before services.rss.limit).
max_feeds=${PERF_MAX_FEEDS:-400000}

cleanup=0
if [ -n "${PERF_BUILD_DIR:-}" ]; then
  out=$PERF_BUILD_DIR
else
  out=$(mktemp -d "${TMPDIR:-/tmp}/perf-budget.XXXXXX")
  cleanup=1
fi
# shellcheck disable=SC2064
trap '[ "$cleanup" -eq 1 ] && rm -rf "$out"' EXIT

if [ -z "${PERF_BUILD_DIR:-}" ]; then
  command -v hugo >/dev/null || { echo "perf-budget: hugo not found" >&2; exit 1; }
  if ! hugo --quiet --gc --minify --destination "$out"; then
    echo "perf-budget: hugo build failed" >&2
    exit 1
  fi
fi

# stat-based, binary-safe: awk/wc line counting mangles NUL bytes in fonts
# and icons.
declare -A bytes files
total=0 gmax=0 gmaxfile=""
max_html_page=0 max_html_file=""
while IFS= read -r -d '' f; do
  size=$(stat -c %s "$f")
  ext=${f##*.}
  ext=${ext,,}
  case $ext in
    html | htm) cat=html ;;
    css) cat=css ;;
    js | mjs) cat=js ;;
    woff2 | woff | ttf | otf) cat=fonts ;;
    png | jpg | jpeg | gif | webp | avif | svg | ico) cat=images ;;
    xml) cat=feeds ;;
    *) cat=other ;;
  esac
  bytes[$cat]=$(( ${bytes[$cat]:-0} + size ))
  files[$cat]=$(( ${files[$cat]:-0} + 1 ))
  total=$(( total + size ))
  if [ "$size" -gt "$gmax" ]; then gmax=$size; gmaxfile=$f; fi
  if [ "$cat" = html ] && [ "$size" -gt "$max_html_page" ]; then
    max_html_page=$size
    max_html_file=$f
  fi
done < <(find "$out" -type f -print0)

human() {
  awk -v b="$1" 'BEGIN { split("B KB MB", u, " "); i = 1
    while (b >= 1024 && i < 3) { b /= 1024; i++ }
    printf (i == 1 ? "%d %s" : "%.1f %s"), b, u[i] }'
}

echo "perf-budget: $out"
for cat in html css js fonts images feeds other; do
  [ -n "${files[$cat]:-}" ] || continue
  printf '  %-7s %3d files  %9s\n' "$cat" "${files[$cat]}" "$(human "${bytes[$cat]}")"
done
echo

fails=0
row() { # label actual budget detail
  local mark="ok"
  if [ "$2" -gt "$3" ]; then mark="OVER"; fails=1; fi
  printf '  %-22s %10s  budget %10s  %s%s\n' "$1" "$(human "$2")" "$(human "$3")" "$mark" "${4:+  ($4)}"
}

row "total site"          "$total"         "$max_total"
row "largest single file" "$gmax"          "$max_file" "${gmaxfile#"$out"/}"
row "largest HTML page"   "$max_html_page" "$max_html" "${max_html_file#"$out"/}"
row "fonts total"         "${bytes[fonts]:-0}"  "$max_fonts"
row "images total"        "${bytes[images]:-0}" "$max_images"
row "feeds total"         "${bytes[feeds]:-0}"  "$max_feeds"

if [ "$fails" -ne 0 ]; then
  echo ""
  echo "perf-budget FAILED: published weight over budget (see OVER rows)." >&2
  echo "Shrink the asset or, if the budget is genuinely wrong, change it in" >&2
  echo "this script with the reason in the commit message." >&2
  exit 1
fi
echo ""
echo "perf-budget: ok"
