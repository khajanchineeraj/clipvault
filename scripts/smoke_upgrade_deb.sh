#!/usr/bin/env bash
# Upgrade smoke: install the previous release .deb (built from its git tag),
# use it with the real GNOME Keyring (no file-key fallback), then upgrade to
# the current .deb and check history, the keyring key, secret masking and the
# one-time What's new notice survive — as a non-root user in a clean container.
#
# Usage:
#   ./scripts/smoke_upgrade_deb.sh [ubuntu:24.04] [v0.3.7]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="${1:-${CLIPVAULT_SMOKE_IMAGE:-ubuntu:24.04}}"
PREV_TAG="${2:-${CLIPVAULT_UPGRADE_FROM:-}}"
cd "$ROOT"

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  if sudo -n docker info >/dev/null 2>&1; then
    DOCKER=(sudo -n docker)
  else
    echo "ERROR: docker is required for the upgrade smoke (daemon not reachable)"
    exit 1
  fi
fi

CUR="$(sed -n 's/^version = "\([^"]*\)"/\1/p' pyproject.toml | head -1)"
if [[ -z "$PREV_TAG" ]]; then
  # Highest release tag strictly older than the current version (a newer tag,
  # e.g. on a maintenance branch, is not an upgrade source).
  PREV_TAG="$(git tag --list 'v*' | CUR="$CUR" python3 -c '
import os, re, sys
def key(v):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", v.strip())
    return tuple(map(int, m.groups())) if m else None
cur = key(os.environ["CUR"])
older = [(key(t), t.strip()) for t in sys.stdin if key(t) and key(t) < cur]
print(max(older)[1] if older else "")
')"
fi
if [[ -z "$PREV_TAG" ]] || ! git rev-parse -q --verify "refs/tags/$PREV_TAG" >/dev/null; then
  echo "ERROR: previous release tag not found (${PREV_TAG:-none}); fetch tags first"
  exit 1
fi

# Build the previous release from its own tree with its own build script.
OLD_DIR="$ROOT/dist/upgrade-from"
rm -rf "$OLD_DIR"
mkdir -p "$OLD_DIR/src"
git archive "$PREV_TAG" | tar -x -C "$OLD_DIR/src"
(cd "$OLD_DIR/src" && OUT_DIR="$OLD_DIR/deb" ./scripts/build_deb.sh)
OLD_DEB="$(ls -1 "$OLD_DIR"/deb/clipvault_*_all.deb | head -1)"
test -f "$OLD_DEB"

# Build HEAD into its own fresh directory and mount exactly that package.
NEW_DIR="$ROOT/dist/upgrade-to"
rm -rf "$NEW_DIR"
OUT_DIR="$NEW_DIR" ./scripts/build_deb.sh
NEW_DEB="$(ls -1 "$NEW_DIR"/clipvault_*_all.deb | head -1)"
test -f "$NEW_DEB"
OLD_VER="$(dpkg-deb -f "$OLD_DEB" Version)"
NEW_VER="$(dpkg-deb -f "$NEW_DEB" Version)"
if ! dpkg --compare-versions "$OLD_VER" lt "$NEW_VER"; then
  echo "ERROR: $PREV_TAG ($OLD_VER) -> HEAD ($NEW_VER) is not an upgrade"
  exit 1
fi

echo "=== Upgrade smoke on $IMAGE: $(basename "$OLD_DEB") -> $(basename "$NEW_DEB") ==="
"${DOCKER[@]}" run --rm \
  -v "$OLD_DEB:/old/$(basename "$OLD_DEB"):ro" \
  -v "$NEW_DEB:/new/$(basename "$NEW_DEB"):ro" \
  -v "$ROOT/scripts:/scripts:ro" \
  "$IMAGE" \
  bash /scripts/_smoke_upgrade_inner.sh

echo "UPGRADE SMOKE OK ($IMAGE, $PREV_TAG -> HEAD)"
