#!/bin/bash
# Build a reproducible .deb for ClipVault (files under /usr).
#
# Determinism:
#   - SOURCE_DATE_EPOCH from the last git commit (override allowed)
#   - Normalized mtimes, root:root ownership, explicit modes (not the umask's)
#   - Strip __pycache__, .pyc (keep prebuilt data/icon-theme)
#   - gzip -n for changelog; dpkg-deb gzip with --root-owner-group
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# The package version is read from pyproject.toml.
VERSION="$(python3 -c "import tomllib; print(tomllib.load(open('$ROOT/pyproject.toml','rb'))['project']['version'])")"
PKG="clipvault_${VERSION}_all"
APP_ID="io.github.khajanchineeraj.ClipVault"
OUT_DIR="${OUT_DIR:-$ROOT/dist}"
DIST="$OUT_DIR/$PKG"
DEB_PATH="$OUT_DIR/clipvault_${VERSION}_all.deb"

if [[ -z "${SOURCE_DATE_EPOCH:-}" ]]; then
  if git -C "$ROOT" rev-parse HEAD >/dev/null 2>&1; then
    SOURCE_DATE_EPOCH="$(git -C "$ROOT" log -1 --pretty=%ct)"
  else
    SOURCE_DATE_EPOCH=0
  fi
fi
export SOURCE_DATE_EPOCH
export TZ=UTC
export LC_ALL=C
export LANG=C

# Ensure the hicolor overlay exists before packaging (read-only at runtime).
python3 "$ROOT/scripts/build_icon_theme.py" --dest "$ROOT/clipvault/data/icon-theme"

rm -rf "$DIST"
mkdir -p "$OUT_DIR" \
         "$DIST/DEBIAN" \
         "$DIST/usr/lib/clipvault" \
         "$DIST/usr/bin" \
         "$DIST/usr/lib/systemd/user" \
         "$DIST/usr/share/applications" \
         "$DIST/usr/share/metainfo" \
         "$DIST/usr/share/icons" \
         "$DIST/usr/share/doc/clipvault"

# Package payload (no -a timestamps from source tree)
cp -a "$ROOT/clipvault" "$DIST/usr/lib/clipvault/"
# Strip nondeterministic bits (keep data/icon-theme — required at runtime)
find "$DIST/usr/lib/clipvault" \( \
    -type d -name '__pycache__' -o \
    -type d -name '*.egg-info' -o \
    -type f -name '*.pyc' -o \
    -type f -name '*.pyo' -o \
    -type f -name '.DS_Store' \
  \) -print0 | xargs -0 rm -rf 2>/dev/null || true

# Also install scalable SVGs into the system hicolor theme
python3 "$ROOT/scripts/build_icon_theme.py" \
  --dest "$DIST/usr/lib/clipvault/clipvault/data/icon-theme" \
  --also-hicolor "$DIST/usr/share/icons"

cat > "$DIST/usr/bin/clipvault" << 'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/clipvault")
from clipvault.cli import main
raise SystemExit(main())
EOF
chmod 755 "$DIST/usr/bin/clipvault"

cat > "$DIST/usr/bin/clipvault-daemon" << 'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/clipvault")
from clipvault.daemon import main
main()
EOF
chmod 755 "$DIST/usr/bin/clipvault-daemon"

cat > "$DIST/usr/bin/clipvault-tray" << 'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/clipvault")
from clipvault.tray_helper import main
raise SystemExit(main())
EOF
chmod 755 "$DIST/usr/bin/clipvault-tray"

# Systemd user unit for system install
sed 's|%h/.local/bin/clipvault-daemon|/usr/bin/clipvault-daemon|;s|Environment=PYTHONPATH=%h/.local/share/clipvault|Environment=PYTHONPATH=/usr/lib/clipvault|' \
  "$ROOT/clipvault.service" > "$DIST/usr/lib/systemd/user/clipvault.service"
chmod 644 "$DIST/usr/lib/systemd/user/clipvault.service"
mkdir -p "$DIST/usr/lib/systemd/user-preset"
cp "$ROOT/debian/90-clipvault.preset" "$DIST/usr/lib/systemd/user-preset/90-clipvault.preset"
chmod 644 "$DIST/usr/lib/systemd/user-preset/90-clipvault.preset"

install -m 644 "$ROOT/data/${APP_ID}.desktop" \
  "$DIST/usr/share/applications/${APP_ID}.desktop"
# Do NOT ship a second clipvault.desktop — that duplicated the launcher icon.
# Legacy clipvault.desktop is removed in postinst on upgrade.

mkdir -p "$DIST/usr/share/dbus-1/services"
install -m 644 "$ROOT/data/${APP_ID}.service" \
  "$DIST/usr/share/dbus-1/services/${APP_ID}.service"

# XDG autostart helper (NoDisplay) — systemd user unit is primary
mkdir -p "$DIST/etc/xdg/autostart"
install -m 644 "$ROOT/data/${APP_ID}-autostart.desktop" \
  "$DIST/etc/xdg/autostart/${APP_ID}-autostart.desktop"

install -m 644 "$ROOT/data/${APP_ID}.metainfo.xml" \
  "$DIST/usr/share/metainfo/${APP_ID}.metainfo.xml"

# GNOME Shell extension (required for clipboard capture on Mutter/Wayland)
EXT_UUID="clipvault@khajanchineeraj.github.io"
mkdir -p "$DIST/usr/share/gnome-shell/extensions/${EXT_UUID}"
install -m 644 \
  "$ROOT/gnome-shell-extension/${EXT_UUID}/metadata.json" \
  "$ROOT/gnome-shell-extension/${EXT_UUID}/extension.js" \
  "$DIST/usr/share/gnome-shell/extensions/${EXT_UUID}/"

install -m 644 "$ROOT/README.md" "$ROOT/LICENSE" "$ROOT/CHANGELOG.md" \
  "$DIST/usr/share/doc/clipvault/"
# Deterministic gzip (no timestamp / original name)
gzip -9n -c "$ROOT/CHANGELOG.md" > "$DIST/usr/share/doc/clipvault/changelog.gz"
chmod 644 "$DIST/usr/share/doc/clipvault/changelog.gz"

cat > "$DIST/DEBIAN/control" << EOF
Package: clipvault
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, python3-cryptography, python3-secretstorage, python3-argon2, gir1.2-gtk-4.0, gir1.2-adw-1, gir1.2-gdkpixbuf-2.0, gir1.2-ayatanaappindicator3-0.1, adwaita-icon-theme, librsvg2-common, wl-clipboard
Recommends: wamerican | wordlist
Maintainer: ClipVault Contributors <khajanchineeraj@users.noreply.github.com>
Homepage: https://github.com/khajanchineeraj/clipvault
Description: Secure offline clipboard history for GNOME
 ClipVault stores encrypted clipboard history locally with no network
 access and no AI. Supports Wayland and X11 on Ubuntu 24.04, 25.10, and 26.04.
EOF
chmod 644 "$DIST/DEBIAN/control"

cat > "$DIST/DEBIAN/postinst" << 'EOF'
#!/bin/bash
set -e
if [ "$1" = "configure" ]; then
  # Remove legacy duplicate launcher name shipped in <=0.2.7
  rm -f /usr/share/applications/clipvault.desktop
  # Best-effort cleanup of user-local duplicates from install.sh / old packages
  if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
    SUDO_HOME="$(getent passwd "$SUDO_USER" | cut -d: -f6 || true)"
    if [ -n "$SUDO_HOME" ]; then
      rm -f "$SUDO_HOME/.local/share/applications/clipvault.desktop"
      if [ -f "$SUDO_HOME/.config/autostart/clipvault.desktop" ]; then
        rm -f "$SUDO_HOME/.config/autostart/clipvault.desktop"
      fi
    fi
  fi
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
  fi
  # Start at login for all users (Preferences can disable per-user)
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --global enable clipvault.service >/dev/null 2>&1 || true
  fi
  echo "ClipVault installed."
  echo "On GNOME Wayland: open ClipVault once, then log out and back in once"
  echo "  so the clipboard-capture extension can load (no terminal steps)."
fi
EOF
chmod 755 "$DIST/DEBIAN/postinst"

# Stable md5sums (sorted paths) — omit DEBIAN itself
(
  cd "$DIST"
  find usr -type f -print0 | LC_ALL=C sort -z | xargs -0 md5sum
) > "$DIST/DEBIAN/md5sums"
chmod 644 "$DIST/DEBIAN/md5sums"

# Normalize modes: dirs 755, files 644, then the intentional 755s below.
# Copied files carry the checkout's modes, which follow the builder's umask
# (0664 under umask 002), so set every mode explicitly (CV-24).
find "$DIST" -type d -exec chmod 755 {} +
find "$DIST" -type f -exec chmod 644 {} +
chmod 755 "$DIST/usr/bin/clipvault" "$DIST/usr/bin/clipvault-daemon" "$DIST/usr/bin/clipvault-tray" "$DIST/DEBIAN/postinst"
chmod 644 "$DIST/DEBIAN/control" "$DIST/DEBIAN/md5sums"

# Clamp all mtimes (including symlinks) to SOURCE_DATE_EPOCH
find "$DIST" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +

# Build with root ownership and deterministic gzip members
# --uniform-compression keeps compressor settings consistent across members
mkdir -p "$OUT_DIR"
rm -f "$DEB_PATH"
dpkg-deb --root-owner-group --uniform-compression -Zgzip -z9 --build "$DIST" "$DEB_PATH"

echo "SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH}"
echo "Built: $DEB_PATH"
sha256sum "$DEB_PATH"
ls -lh "$DEB_PATH"
