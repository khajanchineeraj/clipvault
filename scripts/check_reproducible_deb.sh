#!/bin/bash
# Build the .deb twice in clean directories (different TZ/umask/locale) and
# compare SHA-256 digests. On mismatch, run diffoscope when available.
#
# Each build runs from its own copy of the checkout: A with 0644/0755 modes,
# B group-writable (0664/0775, as a umask-002 clone has), so file modes from
# the builder's checkout cannot leak into the package unnoticed (CV-24).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -z "${SOURCE_DATE_EPOCH:-}" ]]; then
  SOURCE_DATE_EPOCH="$(git log -1 --pretty=%ct)"
fi
export SOURCE_DATE_EPOCH

WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

A="$WORKDIR/a"
B="$WORKDIR/b"
mkdir -p "$A" "$B"

# Copy the working tree into $1: tracked files (with uncommitted edits) and
# untracked files that are not ignored, as a direct build would see them.
# Tracked files deleted in the working tree are left out; symlinks are kept
# even when dangling.
copy_checkout() {
  mkdir -p "$1"
  git ls-files -z --cached --others --exclude-standard \
    | while IFS= read -r -d '' f; do if [[ -e "$f" || -L "$f" ]]; then printf '%s\0' "$f"; fi; done \
    | tar --null -T - -cf - | tar -xf - -C "$1"
}
copy_checkout "$WORKDIR/src-a"
copy_checkout "$WORKDIR/src-b"
chmod -R u+rwX,go=rX "$WORKDIR/src-a"
chmod -R u+rwX,g+w,o=rX "$WORKDIR/src-b"

echo "==> Build A (TZ=UTC umask=0022 LC_ALL=C, checkout 0644)"
(
  export OUT_DIR="$A" SOURCE_DATE_EPOCH
  export TZ=UTC LC_ALL=C LANG=C
  umask 0022
  bash "$WORKDIR/src-a/scripts/build_deb.sh"
)

echo "==> Build B (TZ=America/Los_Angeles umask=0002 LC_ALL=en_US.UTF-8, checkout 0664)"
(
  export OUT_DIR="$B" SOURCE_DATE_EPOCH
  export TZ=America/Los_Angeles LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
  umask 0002
  bash "$WORKDIR/src-b/scripts/build_deb.sh"
)

DEB_A="$(echo "$A"/clipvault_*_all.deb)"
DEB_B="$(echo "$B"/clipvault_*_all.deb)"
HASH_A="$(sha256sum "$DEB_A" | awk '{print $1}')"
HASH_B="$(sha256sum "$DEB_B" | awk '{print $1}')"

echo "A: $HASH_A  $(basename "$DEB_A")"
echo "B: $HASH_B  $(basename "$DEB_B")"

if [[ "$HASH_A" != "$HASH_B" ]]; then
  echo "::error::Reproducible .deb check failed: SHA-256 mismatch"
  if command -v diffoscope >/dev/null 2>&1; then
    echo "==> diffoscope"
    diffoscope "$DEB_A" "$DEB_B" || true
  else
    echo "diffoscope not installed; skipping detailed diff"
  fi
  exit 1
fi

echo "Reproducible .deb check passed (sha256=$HASH_A)"
# Publish a copy into dist/ for local convenience
mkdir -p "$ROOT/dist"
cp -f "$DEB_A" "$ROOT/dist/"
echo "$HASH_A  $(basename "$DEB_A")" > "$ROOT/dist/SHA256SUMS.repro"
