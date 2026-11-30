#!/usr/bin/env bash
# Assert the built .deb ships exactly one *visible* launcher under
# /usr/share/applications (no legacy clipvault.desktop duplicate).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

OUT_DIR="${OUT_DIR:-$ROOT/dist}"
mkdir -p "$OUT_DIR"

if [[ -z "${SKIP_BUILD:-}" ]]; then
  echo "==> Building .deb to inspect desktop entries"
  OUT_DIR="$OUT_DIR" bash "$ROOT/scripts/build_deb.sh"
fi

DEB="$(ls -1 "$OUT_DIR"/clipvault_*_all.deb 2>/dev/null | head -1 || true)"
if [[ -z "$DEB" || ! -f "$DEB" ]]; then
  echo "ERROR: no clipvault_*_all.deb under $OUT_DIR"
  exit 1
fi

WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

# List packaged paths under usr/share/applications
mapfile -t APP_FILES < <(
  dpkg-deb -c "$DEB" \
    | awk '{print $NF}' \
    | sed 's|^\./||' \
    | grep -E '^usr/share/applications/[^/]+\.desktop$' \
    | sort -u
)

echo "Applications entries in $(basename "$DEB"):"
printf '  %s\n' "${APP_FILES[@]:-}"

if [[ "${#APP_FILES[@]}" -eq 0 ]]; then
  echo "ERROR: no .desktop files under usr/share/applications"
  exit 1
fi

# Extract and count visible (NoDisplay != true) entries
VISIBLE=()
for rel in "${APP_FILES[@]}"; do
  base="$(basename "$rel")"
  dpkg-deb --fsys-tarfile "$DEB" | tar -xO "./$rel" >"$WORKDIR/$base"
  if grep -qiE '^[[:space:]]*NoDisplay[[:space:]]*=[[:space:]]*true' "$WORKDIR/$base"; then
    echo "  (hidden) $base"
    continue
  fi
  VISIBLE+=("$base")
  echo "  (visible) $base"
done

if [[ "${#VISIBLE[@]}" -ne 1 ]]; then
  echo "ERROR: expected exactly 1 visible launcher in usr/share/applications, got ${#VISIBLE[@]}: ${VISIBLE[*]:-}"
  exit 1
fi

if [[ "${VISIBLE[0]}" != "io.github.khajanchineeraj.ClipVault.desktop" ]]; then
  echo "ERROR: visible launcher must be io.github.khajanchineeraj.ClipVault.desktop, got ${VISIBLE[0]}"
  exit 1
fi

# Hard-fail if the legacy short name is packaged at all (symlink or file)
if printf '%s\n' "${APP_FILES[@]}" | grep -qx 'usr/share/applications/clipvault.desktop'; then
  echo "ERROR: legacy usr/share/applications/clipvault.desktop must not be shipped"
  exit 1
fi

# Symlink check via dpkg-deb -c (second column type) — no clipvault.desktop link
if dpkg-deb -c "$DEB" | awk '{print $NF}' | grep -E 'applications/clipvault\.desktop/?$'; then
  echo "ERROR: clipvault.desktop still present in package listing"
  exit 1
fi

echo "DEB DESKTOP ENTRIES OK (exactly one visible launcher)"
