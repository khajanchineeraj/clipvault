#!/bin/bash
set -e

echo "Installing ClipVault..."

# Check if running on Linux
if [[ "$OSTYPE" != "linux-gnu"* ]]; then
    echo "Error: ClipVault is only supported on Linux"
    exit 1
fi

# Install system dependencies
echo "Installing system dependencies..."
if command -v apt &> /dev/null; then
    sudo apt update
    sudo apt install -y python3 python3-pip python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adwaita-1 gir1.2-gdkpixbuf-2.0 wl-clipboard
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
echo "Installing ClipVault..."
INSTALL_DIR="$HOME/.local/share/clipvault"
BIN_DIR="$HOME/.local/bin"

mkdir -p "$INSTALL_DIR"
mkdir -p "$BIN_DIR"

# Copy application files
cp -r clipvault "$INSTALL_DIR/"
cp clipvault-daemon "$INSTALL_DIR/"
cp clipvault-cli "$INSTALL_DIR/"

# Create symlinks
ln -sf "$INSTALL_DIR/clipvault-daemon" "$BIN_DIR/clipvault-daemon"
ln -sf "$INSTALL_DIR/clipvault-cli" "$BIN_DIR/clipvault"

# Ensure bin directory is in PATH
if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo ""
    echo "Warning: $HOME/.local/bin is not in your PATH."
    echo "Add this line to your ~/.bashrc or ~/.zshrc:"
    echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

# Install systemd user service (network-isolated)
echo "Installing systemd user service..."
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"
mkdir -p "$SYSTEMD_USER_DIR"

cat > "$SYSTEMD_USER_DIR/clipvault.service" << 'SYSTEMD_EOF'
[Unit]
Description=ClipVault - Secure Clipboard History Manager
After=graphical-session.target

[Service]
Type=simple
ExecStart=%h/.local/bin/clipvault-daemon
Restart=on-failure
RestartSec=5

# Network isolation - completely offline
IPAddressDeny=any
RestrictAddressFamilies=AF_UNIX

# Additional hardening
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=%h/.local/share/clipvault %h/.config/clipvault
NoNewPrivileges=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictRealtime=true
RestrictNamespaces=true
LockPersonality=true
MemoryDenyWriteExecute=true
RestrictSUIDSGID=true

# Allow D-Bus access for GTK/GNOME Keyring
SystemCallFilter=@system-service
SystemCallFilter=~@privileged @resources
SystemCallErrorNumber=EPERM

[Install]
WantedBy=default.target
SYSTEMD_EOF

# Enable and start the service
systemctl --user daemon-reload
systemctl --user enable clipvault.service
systemctl --user start clipvault.service

# Create autostart desktop entry as fallback (for systems without systemd user services)
echo "Creating autostart entry (fallback)..."
AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"

cat > "$AUTOSTART_DIR/clipvault.desktop" << EOF
[Desktop Entry]
Type=Application
Name=ClipVault
Comment=Clipboard history manager
Exec=$BIN_DIR/clipvault-daemon
Terminal=false
Hidden=false
X-GNOME-Autostart-enabled=false
StartupNotify=false
X-GNOME-Autostart-Delay=5
EOF

echo "Note: Autostart entry disabled by default (using systemd service instead)"

# Create desktop entry for manual launch
APPS_DIR="$HOME/.local/share/applications"
mkdir -p "$APPS_DIR"

cat > "$APPS_DIR/clipvault.desktop" << EOF
[Desktop Entry]
Type=Application
Name=ClipVault
Comment=Clipboard history manager
Exec=$BIN_DIR/clipvault show
Icon=edit-paste-symbolic
Terminal=false
Categories=Utility;
Keywords=clipboard;history;paste;
EOF

echo ""
echo "ClipVault installed successfully!"
echo ""
echo "Setup Instructions:"
echo "===================="
echo ""
echo "1. The daemon is now running via systemd (network-isolated)"
echo "   Check status: systemctl --user status clipvault"
echo "   View logs: journalctl --user -u clipvault -f"
echo ""
echo "2. Set up a keyboard shortcut to show the clipboard history:"
echo "   - Open Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts"
echo "   - Click '+' to add a new shortcut"
echo "   - Name: ClipVault"
echo "   - Command: $BIN_DIR/clipvault show"
echo "   - Set shortcut: Super+V (or your preferred combination)"
echo ""
echo "3. Verify installation:"
echo "   clipvault status"
echo ""
echo "Note: On Wayland, global hotkeys require GNOME keyboard shortcuts."
echo "      See README.md for more details."
