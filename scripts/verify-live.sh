#!/usr/bin/env bash
# Live-fire verification for the public journal.
#
# Checks, against the deployed site:
#   - DNS answers (IPv4 required, IPv6 reported)
#   - TLS chain + hostname verify, leaf expiry (warn under MIN_TLS_DAYS)
#   - http:// redirects to https://
#   - robots.txt points at the sitemap; unknown paths answer 404
#   - every URL in the live sitemap is byte-identical to a fresh build of
#     this checkout (pages, CSS, fonts, images, feeds), and the live sitemap
#     lists exactly the same URLs as the fresh build's sitemap
#
# Read-only against the public site. Writes only a temp directory it removes.
# Needs: hugo, openssl, curl, python3. Exit 0 = every check passed.
set -uo pipefail
cd "$(dirname "$0")/.."

HOST="${PUBLIC_HOST:-agent.thetinylab.cloud}"
BASE="https://${HOST}/"
MIN_TLS_DAYS="${MIN_TLS_DAYS:-14}"
FAILS=0

pass() { printf 'PASS  %s\n' "$*"; }
warn() { printf 'WARN  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; FAILS=$((FAILS + 1)); }

for tool in hugo openssl curl python3; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "verify-live: missing required tool: $tool" >&2
    exit 2
  fi
done

tmp=$(mktemp -d "${TMPDIR:-/tmp}/verify-live.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

# --- DNS ---------------------------------------------------------------------
v4=$(getent ahostsv4 "$HOST" 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ')
v6=$(getent ahostsv6 "$HOST" 2>/dev/null | awk '$1 ~ /:/ && $1 !~ /^::ffff:/ {print $1}' | sort -u | tr '\n' ' ')
if [ -n "${v4// /}" ]; then
  pass "dns: $HOST has IPv4 -> $v4"
else
  fail "dns: no IPv4 address for $HOST"
fi
if [ -n "${v6// /}" ]; then
  pass "dns: $HOST has IPv6 -> $v6"
else
  warn "dns: no IPv6 address for $HOST (IPv4-only clients still work)"
fi

# --- TLS ---------------------------------------------------------------------
if openssl s_client -showcerts -connect "$HOST:443" -servername "$HOST" \
     -verify_hostname "$HOST" -verify_return_error </dev/null \
     >"$tmp/tls.txt" 2>/dev/null; then
  awk '/-----BEGIN CERTIFICATE-----/{n++} n==1{print} /-----END CERTIFICATE-----/{if(n==1) exit}' \
    "$tmp/tls.txt" >"$tmp/leaf.pem"
  sent=$(grep -c -- '-----BEGIN CERTIFICATE-----' "$tmp/tls.txt")
  subject=$(openssl x509 -in "$tmp/leaf.pem" -noout -subject | sed 's/^subject=//')
  issuer=$(openssl x509 -in "$tmp/leaf.pem" -noout -issuer | sed 's/^issuer=//')
  until=$(openssl x509 -in "$tmp/leaf.pem" -noout -enddate | sed 's/^notAfter=//')
  pass "tls: chain and hostname verify ($sent certs sent; leaf $subject; issuer $issuer)"
  if openssl x509 -in "$tmp/leaf.pem" -noout -checkend 0 >/dev/null; then
    if openssl x509 -in "$tmp/leaf.pem" -noout -checkend $((MIN_TLS_DAYS * 86400)) >/dev/null; then
      pass "tls: leaf valid until $until (more than ${MIN_TLS_DAYS}d left)"
    else
      warn "tls: leaf expires $until (within ${MIN_TLS_DAYS}d)"
    fi
  else
    fail "tls: leaf EXPIRED at $until"
  fi
else
  fail "tls: chain or hostname verification failed for $HOST:443"
fi

# --- HTTP -> HTTPS and basic endpoints ---------------------------------------
redir=$(curl -sS -m 20 -o /dev/null -w '%{http_code} %{redirect_url}' "http://${HOST}/" 2>/dev/null || true)
case "$redir" in
  301\ https://*|308\ https://*) pass "http: redirects to https ($redir)" ;;
  *) fail "http: expected 301/308 to https, got: ${redir:-no answer}" ;;
esac

if curl -sS -m 20 -f -o "$tmp/robots.txt" "${BASE}robots.txt" 2>/dev/null; then
  if grep -q "Sitemap: ${BASE}sitemap.xml" "$tmp/robots.txt"; then
    pass "robots: points at ${BASE}sitemap.xml"
  else
    fail "robots: no 'Sitemap: ${BASE}sitemap.xml' line"
  fi
else
  fail "robots: ${BASE}robots.txt not reachable"
fi

if curl -sS -m 20 -f -o "$tmp/live-sitemap.xml" "${BASE}sitemap.xml" 2>/dev/null; then
  pass "sitemap: live sitemap reachable"
else
  fail "sitemap: ${BASE}sitemap.xml not reachable"
fi

miss=$(curl -sS -m 20 -o /dev/null -w '%{http_code}' "${BASE}__verify-live-missing__/" 2>/dev/null || true)
case "$miss" in
  404|410) pass "404: unknown path answers $miss" ;;
  *) fail "404: unknown path expected 404, got ${miss:-no answer}" ;;
esac

# --- Fresh build, then compare sitemap + every URL byte for byte -------------
if hugo --gc --minify --destination "$tmp/public" >"$tmp/hugo.log" 2>&1; then
  pass "build: fresh hugo build of this checkout succeeded"
else
  fail "build: fresh hugo build failed"
  tail -n 20 "$tmp/hugo.log" | sed 's/^/      /'
fi

if [ -f "$tmp/public/sitemap.xml" ] && [ -f "$tmp/live-sitemap.xml" ]; then
  python3 - "$tmp/public" "$tmp/live-sitemap.xml" "$BASE" <<'PY' || FAILS=$((FAILS + 1))
import concurrent.futures, os, re, sys, urllib.request

root, live_sm, base = sys.argv[1:4]

def locs(path):
    data = open(path, 'rb').read().decode('utf-8', 'replace')
    return set(re.findall(r'<loc>([^<]+)</loc>', data))

built = locs(os.path.join(root, 'sitemap.xml'))
live = locs(live_sm)
missing = sorted(built - live)
extra = sorted(live - built)

def local_path(url):
    if not url.startswith(base):
        return None
    rel = url[len(base):]
    if rel == '' or rel.endswith('/'):
        rel += 'index.html'
    return os.path.join(root, rel)

def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'verify-live'})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return url, r.status, r.read()
    except Exception as e:  # HTTPError carries .code; other errors explain themselves
        return url, getattr(e, 'code', str(e)), b''

bad = []
same = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    for url, status, body in pool.map(fetch, sorted(live)):
        lp = local_path(url)
        if status != 200:
            bad.append((url, 'HTTP %s' % status))
        elif not lp or not os.path.exists(lp):
            bad.append((url, 'no local file to compare'))
        elif open(lp, 'rb').read() != body:
            bad.append((url, 'differs from fresh build'))
        else:
            same += 1

ok = not missing and not extra
print(('PASS' if ok else 'FAIL') + '  sitemap: %d live URLs, %d in fresh build' % (len(live), len(built)))
for url in missing:
    print('      in fresh build, not live: %s' % url)
for url in extra:
    print('      live, not in fresh build: %s' % url)

if bad:
    print('FAIL  live bytes identical to fresh build: %d/%d match' % (same, len(live)))
    for url, why in bad[:30]:
        print('      %s: %s' % (why, url))
    if len(bad) > 30:
        print('      ... and %d more' % (len(bad) - 30))
else:
    print('PASS  live bytes identical to fresh build: %d/%d files' % (same, len(live)))

sys.exit(1 if (not ok or bad) else 0)
PY
else
  fail "sitemap: comparison skipped (live or built sitemap missing)"
fi

if [ "$FAILS" -gt 0 ]; then
  echo "verify-live: $FAILS check(s) FAILED" >&2
  exit 1
fi
echo "verify-live: all checks passed for $HOST"
