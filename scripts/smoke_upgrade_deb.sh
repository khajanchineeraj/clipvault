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

if [[ -z "$PREV_TAG" ]]; then
  # Latest release tag that is not the current version.
  CUR="v$(python3 -c 'import tomllib;print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')"
  PREV_TAG="$(git tag --list 'v*' --sort=-v:refname | grep -vx "$CUR" | head -1)"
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

./scripts/build_deb.sh
NEW_DEB="$(ls -1t "$ROOT"/dist/clipvault_*_all.deb | head -1)"
test -f "$NEW_DEB"
if [[ "$(basename "$OLD_DEB")" == "$(basename "$NEW_DEB")" ]]; then
  echo "ERROR: $PREV_TAG built the same package version as HEAD ($(basename "$NEW_DEB"))"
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
