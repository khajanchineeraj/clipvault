#!/bin/bash
# Uninstall a source install of ClipVault (one made with ./install.sh).
# For the .deb, Flatpak or Snap, follow "Uninstall" in README.md.
#
#   ./uninstall.sh          remove the app; keep clipboard history and settings
#   ./uninstall.sh --purge  also delete history, settings, cache and the
#                           encryption key in your keyring (cannot be undone)
set -euo pipefail

PURGE=0
case "${1:-}" in
    "") ;;
    --purge) PURGE=1 ;;
    -h|--help)
        sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'
        exit 0
        ;;
    *)
        echo "Unknown option: $1 (use --purge or --help)" >&2
        exit 2
        ;;
esac

APP_ID="io.github.khajanchineeraj.ClipVault"
EXT_UUID="clipvault@khajanchineeraj.github.io"
INSTALL_DIR="$HOME/.local/share/clipvault"
BIN_DIR="$HOME/.local/bin"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/clipvault"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/clipvault"
CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/clipvault"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
KEYRING_CLEAR="import gi
gi.require_version('Secret', '1')
from gi.repository import Secret
attr = Secret.SchemaAttributeType.STRING
schema = Secret.Schema.new('io.github.khajanchineeraj.ClipVault.EncryptionKey',
                           Secret.SchemaFlags.NONE, {'application': attr, 'key_id': attr})
Secret.password_clear_sync(schema, {'application': 'clipvault', 'key_id': 'main_encryption_key'}, None)"

echo "Uninstalling ClipVault..."

if command -v dpkg-query >/dev/null 2>&1 \
   && dpkg-query -W -f='${Status}' clipvault 2>/dev/null | grep -q "install ok installed"; then
    echo "Note: the clipvault .deb is also installed. Remove it as README.md"
    echo "      describes (sudo apt purge clipvault); this script only removes"
    echo "      the source install."
fi

# The shortcut is removed through the app itself, so do it before its files go.
echo "Removing keyboard shortcut..."
if [ -x "$BIN_DIR/clipvault" ]; then
    "$BIN_DIR/clipvault" shortcut remove >/dev/null 2>&1 || true
elif command -v clipvault >/dev/null 2>&1; then
    clipvault shortcut remove >/dev/null 2>&1 || true
fi

# Stop and disable the systemd user service (best-effort without a user session)
if systemctl --user is-active clipvault.service >/dev/null 2>&1; then
    echo "Stopping systemd service..."
    systemctl --user stop clipvault.service || true
fi
if systemctl --user is-enabled clipvault.service >/dev/null 2>&1; then
    echo "Disabling systemd service..."
    systemctl --user disable clipvault.service || true
fi

# Stop any leftover daemon by PID (runtime or legacy path)
for pidfile in "$RUNTIME_DIR/clipvault.pid" "$HOME/.local/share/clipvault/daemon.pid"; do
    if [[ -f "$pidfile" ]]; then
        pid=$(cat "$pidfile" 2>/dev/null || true)
        if [[ "${pid:-}" =~ ^[0-9]+$ ]]; then
            kill "$pid" 2>/dev/null || true
        fi
        rm -f "$pidfile"
    fi
done
rm -f "$RUNTIME_DIR/clipvault.pid.lock" "$RUNTIME_DIR/clipvault.pid.tmp"

# GNOME Shell capture extension: turn it off and remove the per-user copy
echo "Removing GNOME Shell extension..."
if command -v gnome-extensions >/dev/null 2>&1; then
    gnome-extensions disable "$EXT_UUID" >/dev/null 2>&1 || true
fi
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$EXT_UUID"

echo "Removing application files..."
rm -rf "$INSTALL_DIR/clipvault"
rm -f "$INSTALL_DIR/clipvault-daemon" "$INSTALL_DIR/clipvault-cli"
rm -f "$BIN_DIR/clipvault-daemon" "$BIN_DIR/clipvault"
rm -f "$HOME/.config/systemd/user/clipvault.service"
systemctl --user daemon-reload >/dev/null 2>&1 || true
rm -f "$AUTOSTART_DIR/clipvault.desktop" \
      "$AUTOSTART_DIR/$APP_ID.desktop" \
      "$AUTOSTART_DIR/$APP_ID-autostart.desktop"
rm -f "$HOME/.local/share/applications/clipvault.desktop" \
      "$HOME/.local/share/applications/$APP_ID.desktop"
rm -f "$HOME/.local/share/metainfo/$APP_ID.metainfo.xml"

if [ "$PURGE" = 1 ]; then
    echo "Deleting clipboard history, settings, cache and the encryption key..."
    # Same libsecret lookup the app uses (clipvault/crypto.py). secret-tool is
    # not installed on Ubuntu by default, so try python3-gi first.
    if python3 -c "$KEYRING_CLEAR" >/dev/null 2>&1; then
        :
    elif command -v secret-tool >/dev/null 2>&1; then
        secret-tool clear application clipvault key_id main_encryption_key 2>/dev/null || true
    else
        echo "Note: could not reach the keyring, so the entry \"ClipVault Encryption Key\""
        echo "      may be left. Delete it in Passwords and Keys if it is there."
    fi
    rm -rf "$DATA_DIR" "$CONFIG_DIR" "$CACHE_DIR"
    rm -rf "$HOME/.local/share/clipvault" "$HOME/.config/clipvault" "$HOME/.cache/clipvault"
    echo ""
    echo "ClipVault and all its data were removed."
else
    # The source install shares this folder with the history; drop it only if empty.
    rmdir "$INSTALL_DIR" 2>/dev/null || true
    echo ""
    echo "ClipVault was removed. Your clipboard history and settings were kept in:"
    echo "  $DATA_DIR"
    echo "  $CONFIG_DIR"
    echo "To delete them and the encryption key too, run: ./uninstall.sh --purge"
fi
echo "Log out and back in to finish removing the GNOME Shell extension."
