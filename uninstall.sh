#!/bin/bash
set -e

echo "Uninstalling ClipboardX..."

# Stop daemon if running
if command -v clipboardx &> /dev/null; then
    echo "Stopping daemon..."
    clipboardx stop 2>/dev/null || true
fi

# Remove files
echo "Removing files..."
rm -rf "$HOME/.local/share/clipboardx"
rm -f "$HOME/.local/bin/clipboardx-daemon"
rm -f "$HOME/.local/bin/clipboardx"
rm -f "$HOME/.config/autostart/clipboardx.desktop"
rm -f "$HOME/.local/share/applications/clipboardx.desktop"

echo ""
echo "ClipboardX uninstalled successfully!"
echo ""
echo "Note: Your clipboard history database is still available at:"
echo "      $HOME/.local/share/clipboardx/history.db"
echo ""
echo "To remove all data including history, run:"
echo "  rm -rf $HOME/.local/share/clipboardx"
