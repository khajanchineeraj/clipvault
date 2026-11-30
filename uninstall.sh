#!/bin/bash
set -e

echo "Uninstalling ClipVault..."

# Stop and disable systemd service (best-effort without a user session)
if systemctl --user is-active clipvault.service &>/dev/null; then
    echo "Stopping systemd service..."
    systemctl --user stop clipvault.service || true
fi
if systemctl --user is-enabled clipvault.service &>/dev/null; then
    echo "Disabling systemd service..."
    systemctl --user disable clipvault.service || true
fi
rm -f "$HOME/.config/systemd/user/clipvault.service"
systemctl --user daemon-reload 2>/dev/null || true

# Stop any leftover daemon by PID (runtime or legacy path)
for pidfile in "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/clipvault.pid" \
               "$HOME/.local/share/clipvault/daemon.pid"; do
    if [[ -f "$pidfile" ]]; then
        pid=$(cat "$pidfile" 2>/dev/null || true)
        if [[ -n "${pid:-}" ]]; then
            kill "$pid" 2>/dev/null || true
        fi
        rm -f "$pidfile"
    fi
done

# Remove GNOME custom keyboard shortcut
echo "Removing keyboard shortcut..."
if command -v clipvault &> /dev/null; then
    clipvault shortcut remove 2>/dev/null || true
elif [ -x "$HOME/.local/bin/clipvault" ]; then
    "$HOME/.local/bin/clipvault" shortcut remove 2>/dev/null || true
fi

# Remove files
echo "Removing files..."
rm -rf "$HOME/.local/share/clipvault"
rm -f "$HOME/.local/bin/clipvault-daemon"
rm -f "$HOME/.local/bin/clipvault"
rm -f "$HOME/.config/autostart/clipvault.desktop"
rm -f "$HOME/.config/autostart/io.github.khajanchineeraj.ClipVault.desktop"
rm -f "$HOME/.config/autostart/io.github.khajanchineeraj.ClipVault-autostart.desktop"
rm -f "$HOME/.local/share/applications/clipvault.desktop"
rm -f "$HOME/.local/share/applications/io.github.khajanchineeraj.ClipVault.desktop"

echo ""
echo "ClipVault uninstalled successfully!"
echo ""
echo "Note: Your clipboard history database is still available at:"
echo "      $HOME/.local/share/clipvault/history.db"
echo ""
echo "To remove all data including history, run:"
echo "  rm -rf $HOME/.local/share/clipvault"
