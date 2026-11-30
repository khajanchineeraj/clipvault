#!/usr/bin/env bash
# Build the .deb and smoke-test the *installed* package as a non-root user
# inside a clean Ubuntu container (Xvfb + dbus-run-session).
#
# Usage:
#   ./scripts/smoke_installed_deb.sh [ubuntu:24.04]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="${1:-${CLIPVAULT_SMOKE_IMAGE:-ubuntu:24.04}}"
cd "$ROOT"
chmod +x "$ROOT/scripts/smoke_installed_deb.sh" "$ROOT/scripts/_smoke_installed_inner.sh"

echo "=== Building .deb ==="
rm -rf dist
./scripts/build_deb.sh
DEB="$(ls -1 dist/clipvault_*_all.deb | head -1)"
test -f "$DEB"
echo "Built $DEB for image $IMAGE"

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker is required for installed-.deb smoke"
  exit 1
fi

echo "=== Container smoke on $IMAGE ==="
docker run --rm \
  -v "$ROOT/dist:/deb:ro" \
  -v "$ROOT/scripts:/scripts:ro" \
  "$IMAGE" \
  bash /scripts/_smoke_installed_inner.sh

echo "INSTALLED-DEB SMOKE OK ($IMAGE)"
