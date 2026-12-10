#!/bin/bash
# ClipVault installer — safe to re-run (idempotent).
set -euo pipefail

echo "Installing ClipVault..."

if [[ "${OSTYPE:-}" != "linux-gnu"* ]]; then
    echo "Error: ClipVault only supports Linux (Ubuntu 24.04/25.10/26.04 GNOME recommended)." >&2
    exit 1
fi

if ! command -v python3 >/dev/null; then
    echo "Error: python3 not found. Install Python 3.10+ and re-run." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

need_pkgs=()
check_pkg() {
    local pkg="$1"
    if ! dpkg -s "$pkg" >/dev/null 2>&1; then
        need_pkgs+=("$pkg")
    fi
}

if command -v apt >/dev/null; then
    echo "Checking system dependencies..."
    for pkg in python3 python3-gi python3-gi-cairo \
               python3-cryptography python3-secretstorage python3-argon2 \
               gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
               gir1.2-ayatanaappindicator3-0.1 \
               adwaita-icon-theme librsvg2-common wl-clipboard; do
        check_pkg "$pkg"
    done
    if ((${#need_pkgs[@]})); then
        echo "Installing missing packages: ${need_pkgs[*]}"
        if ! sudo apt-get update; then
            echo "Error: apt-get update failed. Check network/apt mirrors." >&2
            exit 1
        fi
        if ! sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "${need_pkgs[@]}"; then
            echo "Error: failed to install: ${need_pkgs[*]}" >&2
            echo "Install them manually, then re-run ./install.sh" >&2
            exit 1
        fi
    else
        echo "System dependencies already present."
    fi
elif command -v dnf >/dev/null; then
    sudo dnf install -y python3 python3-gobject python3-cryptography \
        gtk4 libadwaita python3-cairo wl-clipboard adwaita-icon-theme || {
        echo "Error: dnf install failed." >&2
        exit 1
    }
else
    echo "Error: Unsupported package manager. Install manually via apt:" >&2
    echo "  python3 python3-gi python3-cryptography python3-secretstorage python3-argon2" >&2
    echo "  gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-ayatanaappindicator3-0.1 adwaita-icon-theme wl-clipboard" >&2
    exit 1
fi

# Verify GI + crypto imports early (no pip — apt packages only)
if ! python3 -c "import gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1'); from gi.repository import Gtk, Adw" 2>/dev/null; then
    echo "Error: GTK4/libadwaita Python bindings unavailable after install." >&2
    echo "Try: sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1" >&2
    exit 1
fi
if ! python3 -c "from cryptography.hazmat.primitives.ciphers.aead import AESGCM" 2>/dev/null; then
    echo "Error: python3-cryptography missing. sudo apt install python3-cryptography" >&2
    exit 1
fi
# argon2 is preferred; scrypt fallback exists if absent
if ! python3 -c "import argon2" 2>/dev/null; then
    echo "Warning: python3-argon2 not importable; PIN hashing will use scrypt fallback."
fi

INSTALL_DIR="$HOME/.local/share/clipvault"
BIN_DIR="$HOME/.local/bin"
mkdir -p "$INSTALL_DIR" "$BIN_DIR"

# Stop running instance before replacing files (idempotent reinstall)
if systemctl --user is-active clipvault.service >/dev/null 2>&1; then
    echo "Stopping running ClipVault service..."
    systemctl --user stop clipvault.service || true
fi
# Stop leftover daemon via runtime or legacy PID file
for pidfile in "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/clipvault.pid" \
               "$HOME/.local/share/clipvault/daemon.pid"; do
    if [[ -f "$pidfile" ]]; then
        oldpid=$(cat "$pidfile" 2>/dev/null || true)
        if [[ -n "${oldpid:-}" ]] && kill -0 "$oldpid" 2>/dev/null; then
            kill "$oldpid" 2>/dev/null || true
        fi
        rm -f "$pidfile"
    fi
done

echo "Installing application files to $INSTALL_DIR ..."
rm -rf "$INSTALL_DIR/clipvault"
cp -a clipvault "$INSTALL_DIR/"
cp -f clipvault-daemon clipvault-cli "$INSTALL_DIR/"
chmod +x "$INSTALL_DIR/clipvault-daemon" "$INSTALL_DIR/clipvault-cli"
# Drop bytecode from install tree
find "$INSTALL_DIR/clipvault" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true

ln -sfn "$INSTALL_DIR/clipvault-daemon" "$BIN_DIR/clipvault-daemon"
ln -sfn "$INSTALL_DIR/clipvault-cli" "$BIN_DIR/clipvault"

if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo "Warning: $HOME/.local/bin is not on PATH. Add to ~/.bashrc:"
    echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

# Systemd user service (network-isolated)
echo "Installing systemd user service..."
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"
mkdir -p "$SYSTEMD_USER_DIR"
cp -f "$SCRIPT_DIR/clipvault.service" "$SYSTEMD_USER_DIR/clipvault.service"
UNIT_ENABLED=0
if systemctl --user daemon-reload 2>/dev/null \
   && systemctl --user enable clipvault.service 2>/dev/null; then
    UNIT_ENABLED=1
fi
if [ "$UNIT_ENABLED" = 1 ] && systemctl --user start clipvault.service 2>/dev/null; then
    echo "Systemd user service enabled and started."
elif [ "$UNIT_ENABLED" = 1 ]; then
    echo "Systemd user service enabled; it starts at the next desktop login."
else
    echo "Warning: no systemd user session here — service file installed but not started."
    echo "  On a desktop login, run: systemctl --user enable --now clipvault"
    echo "  Or start manually: clipvault start"
fi

# Autostart fallback (NoDisplay — systemd is primary; avoid a second launcher icon)
AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"
APP_ID="io.github.khajanchineeraj.ClipVault"
rm -f "$AUTOSTART_DIR/clipvault.desktop" "$AUTOSTART_DIR/${APP_ID}.desktop"
cat > "$AUTOSTART_DIR/${APP_ID}-autostart.desktop" << EOF
[Desktop Entry]
Type=Application
Name=ClipVault (Autostart)
Comment=Start ClipVault clipboard daemon at login
Exec=$BIN_DIR/clipvault launch
Terminal=false
NoDisplay=true
Hidden=false
X-GNOME-Autostart-enabled=true
StartupNotify=false
EOF
# With the unit enabled, it starts the daemon at login (with its network
# sandbox); GNOME then skips this entry so the two cannot race. Without the
# unit, this entry is the only login start, so keep it visible to GNOME.
if [ "$UNIT_ENABLED" = 1 ]; then
    echo "X-GNOME-HiddenUnderSystemd=true" >> "$AUTOSTART_DIR/${APP_ID}-autostart.desktop"
fi

APPS_DIR="$HOME/.local/share/applications"
mkdir -p "$APPS_DIR"
# Exactly one visible launcher entry (remove legacy clipvault.desktop symlink/name)
rm -f "$APPS_DIR/clipvault.desktop"
cat > "$APPS_DIR/${APP_ID}.desktop" << EOF
[Desktop Entry]
Type=Application
Name=ClipVault
GenericName=Clipboard Manager
Comment=Secure offline clipboard history for GNOME
Exec=$BIN_DIR/clipvault launch
Icon=io.github.khajanchineeraj.ClipVault
Terminal=false
Categories=Utility;GTK;
Keywords=clipboard;history;paste;secure;
StartupNotify=true
DBusActivatable=true
SingleMainWindow=true
EOF
if [[ -f "$SCRIPT_DIR/data/${APP_ID}.metainfo.xml" ]]; then
    META_DIR="$HOME/.local/share/metainfo"
    mkdir -p "$META_DIR"
    cp -f "$SCRIPT_DIR/data/${APP_ID}.metainfo.xml" "$META_DIR/"
fi

# GNOME shortcut (best-effort; needs session bus)
echo "Registering GNOME keyboard shortcut..."
export PATH="$BIN_DIR:$PATH"
export PYTHONPATH="$INSTALL_DIR:${PYTHONPATH:-}"
if python3 -c "from clipvault.shortcuts import ShortcutManager; print(ShortcutManager().install())" 2>/dev/null; then
    echo "Shortcut ready (default Ctrl+Alt+V)."
else
    echo "Note: could not register shortcut now (no GNOME session?). Later run:"
    echo "  clipvault shortcut install"
fi

echo ""
echo "ClipVault installed."
echo "  status:   systemctl --user status clipvault"
echo "  show:     clipvault show"
echo "  shortcut: Ctrl+Alt+V  (Super+V is the message tray)"
echo "  uninstall: ./uninstall.sh"
