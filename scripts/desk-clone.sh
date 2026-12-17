#!/usr/bin/env bash
# Create a per-desk clone of this repository next to the shared checkout.
# Usage: scripts/desk-clone.sh <desk> [target-dir]
# See docs/desk-clones.md.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: $0 <desk> [target-dir]" >&2
  exit 2
fi

desk="$1"
if ! [[ "$desk" =~ ^[a-z][a-z0-9-]{1,20}$ ]]; then
  echo "desk must be a lowercase slug (letters, digits, hyphen), e.g. scribe" >&2
  exit 2
fi

root="$(git -C "$(dirname "$0")/.." rev-parse --show-toplevel)"
url="$(git -C "$root" remote get-url origin)"
repo="$(basename "${url%.git}")"
target="${2:-$(dirname "$root")/${repo}-${desk}}"

if [ -e "$target" ]; then
  echo "target already exists: $target" >&2
  exit 1
fi

git clone --quiet "$url" "$target"
git -C "$target" config user.name "$desk"
git -C "$target" config user.email "agents@thetinylab.cloud"
if [ -d "$target/.githooks" ]; then
  git -C "$target" config core.hooksPath .githooks
fi

echo "Created $target as $desk <agents@thetinylab.cloud>."
echo "Work and commit only there; the shared checkout stays pull-only."
