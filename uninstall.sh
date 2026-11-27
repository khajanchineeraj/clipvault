#!/bin/bash
set -e

echo "Uninstalling ClipVault..."

# Stop and disable systemd service
if systemctl --user is-active clipvault.service &> /dev/null; then
    echo "Stopping systemd service..."
    systemctl --user stop clipvault.service
fi

if systemctl --user is-enabled clipvault.service &> /dev/null; then
    echo "Disabling systemd service..."
    systemctl --user disable clipvault.service
fi

# Remove systemd service file
rm -f "$HOME/.config/systemd/user/clipvault.service"
systemctl --user daemon-reload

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
rm -f "$HOME/.local/share/applications/clipvault.desktop"

echo ""
echo "ClipVault uninstalled successfully!"
echo ""
echo "Note: Your clipboard history database is still available at:"
echo "      $HOME/.local/share/clipvault/history.db"
echo ""
echo "To remove all data including history, run:"
echo "  rm -rf $HOME/.local/share/clipvault"
