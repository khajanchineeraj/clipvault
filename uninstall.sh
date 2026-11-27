#!/bin/bash
set -e

echo "Uninstalling ClipVault..."

# Stop daemon if running
if command -v clipvault &> /dev/null; then
    echo "Stopping daemon..."
    clipvault stop 2>/dev/null || true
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
