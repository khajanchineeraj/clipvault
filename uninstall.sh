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
# install.sh writes the autostart entry under ~/.config; the app itself uses
# $XDG_CONFIG_HOME. Clean both.
AUTOSTART_DIRS=("$HOME/.config/autostart")
if [ "${XDG_CONFIG_HOME:-$HOME/.config}" != "$HOME/.config" ]; then
    AUTOSTART_DIRS+=("$XDG_CONFIG_HOME/autostart")
fi
# Same libsecret item the app uses (clipvault/crypto.py). Clears it, then
# searches again including locked items: exit 0 only when none is left.
KEYRING_CLEAR="import sys
import gi
gi.require_version('Secret', '1')
from gi.repository import Secret
attr = Secret.SchemaAttributeType.STRING
schema = Secret.Schema.new('io.github.khajanchineeraj.ClipVault.EncryptionKey',
                           Secret.SchemaFlags.NONE, {'application': attr, 'key_id': attr})
attrs = {'application': 'clipvault', 'key_id': 'main_encryption_key'}
Secret.password_clear_sync(schema, attrs, None)
sys.exit(1 if Secret.password_search_sync(schema, attrs, Secret.SearchFlags.ALL, None) else 0)"

DEB_INSTALLED=0
# Check the installed state only: a held package reads "hold ok installed".
if command -v dpkg-query >/dev/null 2>&1 \
   && dpkg-query -W -f='${Status}' clipvault 2>/dev/null | grep -qE '[[:space:]]installed$'; then
    DEB_INSTALLED=1
fi

# A Flatpak or Snap ClipVault keeps its own files but uses the same keyring key.
SANDBOXED_INSTALL=""
if command -v flatpak >/dev/null 2>&1 && flatpak info "$APP_ID" >/dev/null 2>&1; then
    SANDBOXED_INSTALL="Flatpak"
elif command -v snap >/dev/null 2>&1 && snap list clipvault >/dev/null 2>&1; then
    SANDBOXED_INSTALL="Snap"
fi

if [ "$DEB_INSTALLED" = 1 ] && [ "$PURGE" = 1 ]; then
    echo "The clipvault .deb is installed and uses the same history, settings and" >&2
    echo "keyring key. --purge would delete them under it, so nothing was changed." >&2
    echo "Run ./uninstall.sh without --purge to remove only the source install, or" >&2
    echo "remove the .deb first as README.md describes." >&2
    exit 1
fi

echo "Uninstalling ClipVault..."

if [ "$DEB_INSTALLED" = 1 ]; then
    # The .deb shares the service, shortcut, extension and PID files: leave them.
    echo "Note: the clipvault .deb is also installed, so only the source install's"
    echo "      files are removed; the .deb's service, shortcut and extension stay."
else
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

    # Stop any leftover daemon by PID (runtime or legacy path). The PID lock file
    # stays: another process may still hold it open (see clipvault/paths.py).
    for pidfile in "$RUNTIME_DIR/clipvault.pid" "$HOME/.local/share/clipvault/daemon.pid"; do
        if [[ -f "$pidfile" ]]; then
            pid=$(cat "$pidfile" 2>/dev/null || true)
            if [[ "${pid:-}" =~ ^[0-9]+$ ]]; then
                kill "$pid" 2>/dev/null || true
            fi
            rm -f "$pidfile"
        fi
    done

    # GNOME Shell capture extension: turn it off
    echo "Turning off GNOME Shell extension..."
    if command -v gnome-extensions >/dev/null 2>&1; then
        gnome-extensions disable "$EXT_UUID" >/dev/null 2>&1 || true
    fi
fi

echo "Removing application files..."
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$EXT_UUID"
rm -rf "$INSTALL_DIR/clipvault"
rm -f "$INSTALL_DIR/clipvault-daemon" "$INSTALL_DIR/clipvault-cli"
rm -f "$BIN_DIR/clipvault-daemon" "$BIN_DIR/clipvault"
rm -f "$HOME/.config/systemd/user/clipvault.service"
systemctl --user daemon-reload >/dev/null 2>&1 || true
for dir in "${AUTOSTART_DIRS[@]}"; do
    rm -f "$dir/clipvault.desktop" "$dir/$APP_ID.desktop"
    entry="$dir/$APP_ID-autostart.desktop"
    # With the .deb installed, a file of this name can be the user's own
    # override of the package's /etc/xdg/autostart entry: remove only ours,
    # and keep it if the user turned it off or limited it to some desktops,
    # since that hides the package's. Desktop files allow spaces around "=".
    if [ "$DEB_INSTALLED" = 0 ] \
       || { grep -qxF "Exec=$BIN_DIR/clipvault launch --autostart" "$entry" 2>/dev/null \
            && ! grep -qE "^[[:space:]]*(Hidden[[:space:]]*=[[:space:]]*true|X-GNOME-Autostart-enabled[[:space:]]*=[[:space:]]*false)[[:space:]]*$|^[[:space:]]*(OnlyShowIn|NotShowIn)[[:space:]]*=" "$entry"; }; then
        rm -f "$entry"
    fi
done
rm -f "$HOME/.local/share/applications/clipvault.desktop" \
      "$HOME/.local/share/applications/$APP_ID.desktop"
rm -f "$HOME/.local/share/metainfo/$APP_ID.metainfo.xml"

if [ "$PURGE" = 1 ]; then
    # Files first, key last: if a deletion fails, set -e stops here and the key
    # that can still read any history left behind is kept.
    echo "Deleting clipboard history, settings and cache..."
    rm -rf "$DATA_DIR" "$CONFIG_DIR" "$CACHE_DIR"
    rm -rf "$HOME/.local/share/clipvault" "$HOME/.config/clipvault" "$HOME/.cache/clipvault"

    if [ -n "$SANDBOXED_INSTALL" ]; then
        echo ""
        echo "ClipVault and its files were removed. The encryption key in your keyring"
        echo "was kept because the $SANDBOXED_INSTALL ClipVault still uses it; remove the"
        echo "$SANDBOXED_INSTALL as README.md describes, then delete the key."
        exit 0
    fi

    echo "Deleting the encryption key from your keyring..."
    KEY_GONE=0
    if python3 -c "$KEYRING_CLEAR" >/dev/null 2>&1; then
        KEY_GONE=1
    elif command -v secret-tool >/dev/null 2>&1; then
        # clear can fail when there is nothing to clear; the search decides.
        # --unlock so a locked keyring is opened for the check.
        secret-tool clear application clipvault key_id main_encryption_key >/dev/null 2>&1 || true
        if KEY_LEFT="$(secret-tool search --all --unlock application clipvault key_id main_encryption_key 2>/dev/null)" \
           && [ -z "$KEY_LEFT" ]; then
            KEY_GONE=1
        fi
    fi

    echo ""
    if [ "$KEY_GONE" = 1 ]; then
        echo "ClipVault and all its data were removed."
    else
        echo "ClipVault and its files were removed, but the keyring entry"
        echo "\"ClipVault Encryption Key\" could not be confirmed deleted (the keyring may be"
        echo "locked or unreachable). Unlock it and run ./uninstall.sh --purge again, or"
        echo "delete the entry in Passwords and Keys."
        exit 1
    fi
else
    # The source install shares this folder with the history; drop it only if empty.
    rmdir "$INSTALL_DIR" 2>/dev/null || true
    echo ""
    echo "ClipVault was removed. Your clipboard history and settings were kept in:"
    echo "  $DATA_DIR"
    echo "  $CONFIG_DIR"
    echo "To delete them and the encryption key too, run: ./uninstall.sh --purge"
fi
if [ "$DEB_INSTALLED" = 0 ]; then
    echo "Log out and back in to finish removing the GNOME Shell extension."
fi
