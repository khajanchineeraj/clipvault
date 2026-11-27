#!/bin/bash
# Build a simple user-oriented .deb for ClipVault (files under /usr).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="0.1.0"
PKG="clipvault_${VERSION}_all"
DIST="$ROOT/dist/$PKG"

rm -rf "$DIST"
mkdir -p "$DIST/DEBIAN" \
         "$DIST/usr/lib/clipvault" \
         "$DIST/usr/bin" \
         "$DIST/usr/lib/systemd/user" \
         "$DIST/usr/share/applications" \
         "$DIST/usr/share/doc/clipvault"

# Package payload
cp -a "$ROOT/clipvault" "$DIST/usr/lib/clipvault/"
find "$DIST/usr/lib/clipvault" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true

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

# Systemd user unit for system install
sed 's|%h/.local/bin/clipvault-daemon|/usr/bin/clipvault-daemon|;s|Environment=PYTHONPATH=%h/.local/share/clipvault|Environment=PYTHONPATH=/usr/lib/clipvault|;s|ReadWritePaths=%h/.local/share/clipvault %h/.config/clipvault|ReadWritePaths=%h/.local/share/clipvault %h/.config/clipvault|' \
  "$ROOT/clipvault.service" > "$DIST/usr/lib/systemd/user/clipvault.service"

cat > "$DIST/usr/share/applications/clipvault.desktop" << 'EOF'
[Desktop Entry]
Type=Application
Name=ClipVault
Comment=Secure offline clipboard history
Exec=clipvault show
Icon=edit-paste-symbolic
Terminal=false
Categories=Utility;
Keywords=clipboard;history;paste;
EOF

cp "$ROOT/README.md" "$ROOT/LICENSE" "$ROOT/CHANGELOG.md" "$DIST/usr/share/doc/clipvault/"
gzip -9 -c "$ROOT/CHANGELOG.md" > "$DIST/usr/share/doc/clipvault/changelog.gz"

cat > "$DIST/DEBIAN/control" << EOF
Package: clipvault
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, python3-cryptography, python3-secretstorage, python3-argon2, gir1.2-gtk-4.0, gir1.2-adw-1, gir1.2-gdkpixbuf-2.0, gir1.2-ayatanaappindicator3-0.1, adwaita-icon-theme, librsvg2-common, wl-clipboard
Maintainer: ClipVault Contributors <clipvault@localhost>
Description: Secure offline clipboard history for GNOME
 ClipVault stores encrypted clipboard history locally with no network
 access and no AI. Supports Wayland and X11 on Ubuntu 24.04+.
EOF

cat > "$DIST/DEBIAN/postinst" << 'EOF'
#!/bin/bash
set -e
if [ "$1" = "configure" ]; then
  echo "ClipVault installed (offline apt packages only — no pip)."
  echo "Enable with: systemctl --user enable --now clipvault"
  echo "Then: clipvault shortcut install"
fi
EOF
chmod 755 "$DIST/DEBIAN/postinst"

dpkg-deb --build "$DIST" "$ROOT/dist/clipvault_${VERSION}_all.deb"
echo "Built: $ROOT/dist/clipvault_${VERSION}_all.deb"
ls -lh "$ROOT/dist/clipvault_${VERSION}_all.deb"
