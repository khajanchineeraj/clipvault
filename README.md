# ClipboardX

A modern, security-focused clipboard history manager for Ubuntu/GNOME desktop.

## Core Principles

**🔒 Encrypted · 🌐 Offline · 🚫 No AI · 🔓 Open Source**

- **Encrypted at Rest**: AES-256-GCM encryption with keys in GNOME Keyring
- **Completely Offline**: Zero network access - no telemetry, no updates, no remote resources
- **No AI/ML**: All features use deterministic algorithms - no AI models or cloud services
- **Open Source**: GPL-3.0 licensed - full transparency and auditability

## Features

### Security & Privacy

- **End-to-End Encryption**: All clipboard history encrypted with AES-256-GCM
- **Secure Key Storage**: Encryption keys stored in GNOME Keyring (libsecret)
- **Secret Detection**: Auto-detects and masks passwords, API keys, tokens, private keys
- **Password Manager Integration**: Skips content from KeePassXC, Bitwarden, 1Password, LastPass
- **Incognito Mode**: Pause clipboard monitoring temporarily
- **App Ignore List**: Exclude specific applications from monitoring
- **Auto-Expiry**: Optional automatic deletion of old entries
- **Secure Clear**: Secure deletion with key clearing
- **No Network Code**: Enforced offline operation with CI verification

### Functionality

- **Persistent History**: Text and image clipboard entries stored securely
- **Smart Deduplication**: Consecutive identical entries automatically merged
- **Search & Filter**: Real-time search with chips (All/Text/Images/Pinned)
- **Pin Favorites**: Keep important entries permanently accessible
- **Manual Sensitivity Marking**: Mark items as sensitive to always mask them
- **Click-to-Reveal**: Masked secrets can be temporarily revealed
- **System Tray Integration**: AppIndicator tray icon with quick access menu

### User Experience

- **Modern UI**: Clean GNOME interface using GTK4 and libadwaita
- **Lightweight**: Minimal resource usage
- **Wayland Compatible**: Full support for Wayland and X11
- **Auto-start**: Automatically starts on login
- **Keyboard-Driven**: Configure global hotkey (e.g., Super+V)
- **Preferences Window**: Comprehensive settings for privacy, security, and behavior

## Screenshots

The application features a modern, clean interface that fits seamlessly into the GNOME desktop environment with:
- Searchable list of recent clipboard entries
- One-click copy back to clipboard
- Pin/unpin and delete actions for each entry
- Clear history option (keeps pinned items)
- Timestamps for each entry
- Support for both text and image content

## Installation

### Quick Install

```bash
./install.sh
```

This will:
1. Install required system dependencies (GTK4, libadwaita, PyGObject)
2. Install Python dependencies
3. Copy application files to `~/.local/share/clipboardx`
4. Create symlinks in `~/.local/bin`
5. Set up autostart desktop entry
6. Create application launcher

### Manual Installation

If you prefer manual installation:

```bash
# Install system dependencies (Ubuntu/Debian)
sudo apt install python3 python3-pip python3-gi python3-gi-cairo \
                 gir1.2-gtk-4.0 gir1.2-adwaita-1 gir1.2-gdkpixbuf-2.0

# Install Python dependencies
pip3 install --user -r requirements.txt

# Run the install script
./install.sh
```

### Post-Installation Setup

After installation, set up a keyboard shortcut:

1. Open **Settings** → **Keyboard** → **View and Customize Shortcuts** → **Custom Shortcuts**
2. Click **+** to add a new shortcut
3. Enter:
   - **Name**: ClipboardX
   - **Command**: `~/.local/bin/clipboardx show`
   - **Shortcut**: Press your desired key combination (e.g., `Super+V`)

The application will generate an encryption key on first run and store it securely in GNOME Keyring.

## Usage

### Starting the Daemon

The daemon starts automatically on login. To start it manually:

```bash
clipboardx start
```

### Showing Clipboard History

Use your configured keyboard shortcut (e.g., `Super+V`), click the tray icon, or run:

```bash
clipboardx show
```

This opens the clipboard history window where you can:
- **Click** or press **Enter** on an entry to copy it back to the clipboard
- **Search** entries using the search bar at the top
- **Filter** by type using chips (All/Text/Images/Pinned)
- **Toggle Incognito** mode to pause monitoring temporarily
- **Click masked secrets** to reveal temporarily (click again to hide)
- **Mark as sensitive** to manually flag/unflag items
- **Pin** important entries using the pin icon
- **Delete** entries using the trash icon
- **Clear history** using the clear button (pinned items are preserved)

### System Tray

The tray icon (AppIndicator) provides quick access to:
- Status: "🔒 Encrypted · 🌐 Offline · 🚫 No AI"
- Open ClipboardX window
- Pause recording (Incognito mode)
- Clear history
- Preferences
- About
- Quit

### Command Line Interface

```bash
clipboardx show          # Show clipboard history window
clipboardx start         # Start the daemon
clipboardx stop          # Stop the daemon
clipboardx status        # Check if daemon is running
clipboardx stats         # Show statistics (total entries, pinned, etc.)
clipboardx clear         # Clear history (keeps pinned items)
```

### Preferences

Access preferences via the tray menu or main window menu. Available settings:

#### Privacy
- **Auto-mask passwords and secrets**: Hide detected sensitive content in previews
- **Skip password manager copies**: Don't save from password managers
- **Incognito mode**: Disable clipboard monitoring temporarily
- **Auto-delete items after**: 1/7/30/90 days or never
- **Ignored apps**: Exclude specific applications (KeePassXC, Bitwarden, etc.)

#### General
- **Maximum history entries**: 100-10,000 (default: 1000)
- **Statistics**: View current clipboard history stats

#### Security
- **Encryption status**: Verify AES-256-GCM encryption is active
- **Network access**: Confirm offline-only operation
- **Secure clear**: Permanently delete all history

#### Shortcuts
- Instructions for setting up GNOME keyboard shortcuts

### File Locations

- Database: `~/.local/share/clipboardx/history.db` (encrypted)
- Config: `~/.config/clipboardx/config.json`
- Logs: `~/.local/share/clipboardx/daemon.log`
- PID file: `~/.local/share/clipboardx/daemon.pid`
- Encryption key: GNOME Keyring (libsecret)

## Security & Privacy

### Encryption

- **Algorithm**: AES-256-GCM (Authenticated Encryption)
- **Key Management**: 32-byte random key stored in GNOME Keyring (libsecret)
- **What's Encrypted**: All text and image clipboard content
- **What's Not**: Timestamps, metadata, content type flags
- See [SECURITY.md](SECURITY.md) for complete threat model

### Secret Detection

ClipboardX automatically detects and masks:
- API keys (GitHub, OpenAI, AWS, Stripe, Slack, Discord, etc.)
- Private keys and certificates
- JWT tokens
- Database connection strings
- OTP codes (6-8 digits)
- High-entropy tokens
- Base64-encoded secrets
- Hexadecimal keys

**100% rule-based detection** - no AI, no ML models, no cloud services.

### Network Isolation

ClipboardX is **completely offline**:
- No network code in the application
- No telemetry or analytics
- No update checks
- No remote resources (fonts, icons, APIs)
- Automated tests verify no network imports
- Can be deployed with systemd network restrictions

### Privacy Features

- **Password Manager Integration**: Detects and skips password manager MIME hints
- **App Ignore List**: Configurable applications to exclude
- **Incognito Mode**: Temporarily pause all monitoring
- **Auto-Expiry**: Optional automatic deletion of old items
- **No Logs of Content**: Logs never contain clipboard content
- **Secure Clear**: Overwrites data before deletion

## Wayland Compatibility

ClipboardX fully supports Wayland with these considerations:

### Clipboard Monitoring ✅

Works seamlessly on both X11 and Wayland using GTK4's clipboard API.

### Global Hotkeys ⚠️

**Wayland Security Feature**: Applications cannot register global hotkeys directly. Use GNOME's keyboard shortcut settings instead (see Installation section).

This is intentional in Wayland to prevent keylogging. Affects all clipboard managers on Wayland.

### System Tray ✅

AppIndicator tray icon works on GNOME with the AppIndicator extension (pre-installed on Ubuntu).

## Uninstallation

To uninstall ClipboardX:

```bash
./uninstall.sh
```

This removes the application but preserves your clipboard history database. To completely remove all data including history:

```bash
./uninstall.sh
rm -rf ~/.local/share/clipboardx
```

## Architecture

### Tech Stack

- **Language**: Python 3
- **GUI Framework**: GTK4 with libadwaita
- **Storage**: SQLite
- **Platform**: Linux (Ubuntu 24.04+)

### Components

- **`clipboardx/storage.py`**: SQLite-based persistent storage with deduplication and search
- **`clipboardx/monitor.py`**: GTK4-based clipboard monitoring for text and images
- **`clipboardx/gui.py`**: libadwaita UI for history browsing and management
- **`clipboardx/daemon.py`**: Background service that runs continuously
- **`clipboardx/cli.py`**: Command-line interface for controlling the daemon

### Design Choices

1. **GTK4/libadwaita**: Provides native GNOME look and feel, full Wayland support, and modern widgets
2. **SQLite**: Lightweight, reliable, and perfect for local storage with built-in indexing
3. **Single Python Process**: The daemon runs the GTK main loop, keeping resource usage minimal
4. **D-Bus Activation**: Window can be shown by activating the GTK application remotely
5. **Content Hashing**: SHA256 hashing prevents duplicate entries while handling large content efficiently

## Known Limitations

- **Wayland Global Hotkeys**: Must be configured through GNOME Settings (not an application limitation, but a Wayland security feature)
- **Clipboard Access**: Works with standard clipboard operations; some specialized applications with custom clipboard handling may not be captured
- **Image Support**: Captures images in PNG format; other formats are converted automatically
- **Memory**: Large images are stored in the database; consider clearing old image entries periodically

## Troubleshooting

### Daemon won't start

Check the log file:
```bash
tail -f ~/.local/share/clipboardx/daemon.log
```

### Not capturing clipboard

Ensure the daemon is running:
```bash
clipboardx status
```

Restart if needed:
```bash
clipboardx stop
clipboardx start
```

### Keyboard shortcut not working

1. Verify the shortcut is set correctly in GNOME Settings
2. Ensure the command path is correct: `~/.local/bin/clipboardx show`
3. Test the command manually in terminal first
4. Check for conflicts with other shortcuts

### High memory usage

If the database becomes large:
```bash
clipboardx stats        # Check entry count
clipboardx clear        # Clear old entries
```

Consider reducing `max_history` in the storage configuration.

## Development

### Running Tests

```bash
python3 -m pytest tests/ -v
```

Or using unittest:

```bash
python3 -m unittest discover tests/
```

### Project Structure

```
clipboardx/
├── __init__.py          # Package initialization
├── storage.py           # SQLite storage backend
├── monitor.py           # Clipboard monitoring
├── gui.py              # GTK4/Adwaita UI
├── daemon.py           # Background service
└── cli.py              # Command-line interface

tests/
└── test_storage.py     # Storage unit tests

clipboardx-daemon       # Daemon entry point
clipboardx-cli          # CLI entry point
install.sh             # Installation script
uninstall.sh           # Uninstallation script
requirements.txt       # Python dependencies
```

## Alternative Product Names

Here are 5 better product names than "ClipboardX":

1. **ClipVault** - Emphasizes secure, encrypted storage of clipboard history
2. **PasteStack** - Suggests a stack of paste-able items with layered security
3. **SafeClip** - Direct emphasis on security and privacy
4. **ClipForge** - Suggests a secure, crafted clipboard tool for GNOME
5. **Sentinel Paste** - Implies guarding and protecting clipboard data

## Contributing

Contributions are welcome! Please feel free to submit issues or pull requests.

## License

MIT License - See LICENSE file for details

## Acknowledgments

- Built with [GTK4](https://www.gtk.org/) and [libadwaita](https://gnome.pages.gitlab.gnome.org/libadwaita/)
- Designed for the GNOME desktop environment
- Inspired by clipboard managers across various platforms
