#!/bin/bash
set -e

echo "Installing ClipboardX..."

# Check if running on Linux
if [[ "$OSTYPE" != "linux-gnu"* ]]; then
    echo "Error: ClipboardX is only supported on Linux"
    exit 1
fi

# Install system dependencies
echo "Installing system dependencies..."
if command -v apt &> /dev/null; then
    sudo apt update
    sudo apt install -y python3 python3-pip python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adwaita-1 gir1.2-gdkpixbuf-2.0
elif command -v dnf &> /dev/null; then
    sudo dnf install -y python3 python3-pip python3-gobject gtk4 libadwaita python3-cairo
else
    echo "Error: Unsupported package manager. Please install dependencies manually:"
    echo "  - Python 3"
    echo "  - PyGObject (python3-gi)"
    echo "  - GTK 4"
    echo "  - Libadwaita"
    echo "  - GdkPixbuf"
    exit 1
fi

# Install Python dependencies
echo "Installing Python dependencies..."
pip3 install --user -r requirements.txt

# Install application
echo "Installing ClipboardX..."
INSTALL_DIR="$HOME/.local/share/clipboardx"
BIN_DIR="$HOME/.local/bin"

mkdir -p "$INSTALL_DIR"
mkdir -p "$BIN_DIR"

# Copy application files
cp -r clipboardx "$INSTALL_DIR/"
cp clipboardx-daemon "$INSTALL_DIR/"
cp clipboardx-cli "$INSTALL_DIR/"

# Create symlinks
ln -sf "$INSTALL_DIR/clipboardx-daemon" "$BIN_DIR/clipboardx-daemon"
ln -sf "$INSTALL_DIR/clipboardx-cli" "$BIN_DIR/clipboardx"

# Ensure bin directory is in PATH
if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo ""
    echo "Warning: $HOME/.local/bin is not in your PATH."
    echo "Add this line to your ~/.bashrc or ~/.zshrc:"
    echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

# Create autostart desktop entry
echo "Creating autostart entry..."
AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"

cat > "$AUTOSTART_DIR/clipboardx.desktop" << EOF
[Desktop Entry]
Type=Application
Name=ClipboardX
Comment=Clipboard history manager
Exec=$BIN_DIR/clipboardx-daemon
Terminal=false
Hidden=false
X-GNOME-Autostart-enabled=true
StartupNotify=false
EOF

# Create desktop entry for manual launch
APPS_DIR="$HOME/.local/share/applications"
mkdir -p "$APPS_DIR"

cat > "$APPS_DIR/clipboardx.desktop" << EOF
[Desktop Entry]
Type=Application
Name=ClipboardX
Comment=Clipboard history manager
Exec=$BIN_DIR/clipboardx show
Icon=edit-paste-symbolic
Terminal=false
Categories=Utility;
Keywords=clipboard;history;paste;
EOF

echo ""
echo "ClipboardX installed successfully!"
echo ""
echo "Setup Instructions:"
echo "===================="
echo ""
echo "1. Start the daemon now (or it will start automatically on next login):"
echo "   clipboardx start"
echo ""
echo "2. Set up a keyboard shortcut to show the clipboard history:"
echo "   - Open Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts"
echo "   - Click '+' to add a new shortcut"
echo "   - Name: ClipboardX"
echo "   - Command: $BIN_DIR/clipboardx show"
echo "   - Set shortcut: Super+V (or your preferred combination)"
echo ""
echo "3. Verify installation:"
echo "   clipboardx status"
echo ""
echo "Note: On Wayland, global hotkeys require GNOME keyboard shortcuts."
echo "      See README.md for more details."
