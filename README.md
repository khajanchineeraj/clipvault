# ClipVault

A modern, security-focused clipboard history manager for Ubuntu/GNOME desktop.

> **Repository**: This project is hosted on [Cursor Origin](https://origin.cursor.com). CI configuration is prepared for a potential GitHub mirror.
>
> **App ID**: Currently set to `com.example.ClipVault` as a placeholder. When publishing, update to follow reverse-DNS naming (e.g., `io.github.username.ClipVault`).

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

### Main popup
![ClipVault popup](docs/screenshots/popup.png)

Filter chips, masked secrets, memory-only items, Incognito toggle, and footer keyboard hints.

### Unlock screen
![ClipVault unlock](docs/screenshots/unlock.png)

Optional app lock — history stays hidden until PIN/password unlock.

### Preferences — Privacy
![Privacy preferences](docs/screenshots/prefs-privacy.png)

### Preferences — Security
![Security preferences](docs/screenshots/prefs-security.png)

## Installation

### Quick Install

```bash
./install.sh
```

This will:
1. Install required system dependencies (GTK4, libadwaita, PyGObject)
2. Install Python dependencies
3. Copy application files to `~/.local/share/clipvault`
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
   - **Name**: ClipVault
   - **Command**: `~/.local/bin/clipvault show`
   - **Shortcut**: Press your desired key combination (e.g., `Super+V`)

The application will generate an encryption key on first run and store it securely in GNOME Keyring.

## Usage

### Starting the Daemon

The daemon starts automatically on login. To start it manually:

```bash
clipvault start
```

### Showing Clipboard History

Use your configured keyboard shortcut (e.g., `Super+V`), click the tray icon, or run:

```bash
clipvault show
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
- Open ClipVault window
- Pause recording (Incognito mode)
- Clear history
- Preferences
- About
- Quit

### Command Line Interface

```bash
clipvault show          # Show clipboard history window
clipvault start         # Start the daemon
clipvault stop          # Stop the daemon
clipvault status        # Check if daemon is running
clipvault stats         # Show statistics (total entries, pinned, etc.)
clipvault clear         # Clear history (keeps pinned items)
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

- Database: `~/.local/share/clipvault/history.db` (encrypted)
- Config: `~/.config/clipvault/config.json`
- Logs: `~/.local/share/clipvault/daemon.log`
- PID file: `~/.local/share/clipvault/daemon.pid`
- Encryption key: GNOME Keyring (libsecret)

## Security & Privacy

### Encryption

- **Algorithm**: AES-256-GCM (Authenticated Encryption)
- **Key Management**: 32-byte random key stored in GNOME Keyring (libsecret)
- **What's Encrypted**: All text and image clipboard content
- **What's Not**: Timestamps, metadata, content type flags
- See [SECURITY.md](SECURITY.md) for complete threat model

### Secret Detection

ClipVault automatically detects and masks:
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

ClipVault is **completely offline** with enforced isolation:
- **Systemd Network Restrictions**: Default installation uses systemd user service with `IPAddressDeny=any` and `RestrictAddressFamilies=AF_UNIX`
- No network code in the application
- No telemetry or analytics
- No update checks
- No remote resources (fonts, icons, APIs)
- Automated tests verify no network imports
- OS-level enforcement prevents any network access

**Verification**:
```bash
# Check systemd service status and restrictions
systemctl --user status clipvault
systemctl --user show clipvault | grep -E "IPAddressDeny|RestrictAddressFamilies"
```

### Privacy Features

- **Password Manager Integration**: Detects and skips password manager MIME hints
- **App Ignore List**: Configurable applications to exclude
- **Incognito Mode**: Temporarily pause all monitoring
- **Auto-Expiry**: Optional automatic deletion of old items
- **No Logs of Content**: Logs never contain clipboard content
- **Secure Clear**: Overwrites data before deletion

## Wayland Compatibility

ClipVault fully supports Wayland with these considerations:

### Background Clipboard Monitoring ✅ (with wl-clipboard)

**Wayland Limitation**: GTK4 applications cannot read the clipboard while unfocused (Wayland security model).

**Solution**: ClipVault uses `wl-paste --watch` from the `wl-clipboard` package for background monitoring on Wayland. This runs as a separate process that can monitor clipboard changes even when ClipVault's window is closed.

**On X11**: Uses GTK4 clipboard API (works in background natively).

**Installation**: The `wl-clipboard` package is automatically installed by the install script. If you're on Wayland and background capture isn't working, verify:
```bash
which wl-paste  # Should show /usr/bin/wl-paste
systemctl --user status clipvault  # Check if daemon is running
```

**Limitation**: On some Wayland compositors (non-GNOME), clipboard monitoring may have restrictions. GNOME Shell/Mutter on Ubuntu 24.04+ is fully supported.

### Global Hotkeys ⚠️

**Wayland Security Feature**: Applications cannot register global hotkeys directly. Use GNOME's keyboard shortcut settings instead (see Installation section).

This is intentional in Wayland to prevent keylogging. Affects all clipboard managers on Wayland.

### System Tray ✅

AppIndicator tray icon works on GNOME with the AppIndicator extension (pre-installed on Ubuntu).

## Uninstallation

To uninstall ClipVault:

```bash
./uninstall.sh
```

This removes the application but preserves your clipboard history database. To completely remove all data including history:

```bash
./uninstall.sh
rm -rf ~/.local/share/clipvault
```

## Architecture

### Tech Stack

- **Language**: Python 3
- **GUI Framework**: GTK4 with libadwaita
- **Storage**: SQLite
- **Platform**: Linux (Ubuntu 24.04+)

### Components

- **`clipvault/storage.py`**: SQLite-based persistent storage with deduplication and search
- **`clipvault/monitor.py`**: GTK4-based clipboard monitoring for text and images
- **`clipvault/gui.py`**: libadwaita UI for history browsing and management
- **`clipvault/daemon.py`**: Background service that runs continuously
- **`clipvault/cli.py`**: Command-line interface for controlling the daemon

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
tail -f ~/.local/share/clipvault/daemon.log
```

### Not capturing clipboard

Ensure the daemon is running:
```bash
clipvault status
```

Restart if needed:
```bash
clipvault stop
clipvault start
```

### Keyboard shortcut not working

1. Verify the shortcut is set correctly in GNOME Settings
2. Ensure the command path is correct: `~/.local/bin/clipvault show`
3. Test the command manually in terminal first
4. Check for conflicts with other shortcuts

### High memory usage

If the database becomes large:
```bash
clipvault stats        # Check entry count
clipvault clear        # Clear old entries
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
clipvault/
├── __init__.py          # Package initialization
├── storage.py           # SQLite storage backend
├── monitor.py           # Clipboard monitoring
├── gui.py              # GTK4/Adwaita UI
├── daemon.py           # Background service
└── cli.py              # Command-line interface

tests/
└── test_storage.py     # Storage unit tests

clipvault-daemon       # Daemon entry point
clipvault-cli          # CLI entry point
install.sh             # Installation script
uninstall.sh           # Uninstallation script
requirements.txt       # Python dependencies
```

## Project Name

**ClipVault** was chosen for its clear emphasis on secure, encrypted storage of clipboard history. The name communicates both the clipboard functionality and the security-focused nature of the application.

## Contributing

Contributions are welcome! Please feel free to submit issues or pull requests.

## License

MIT License - See LICENSE file for details

## Acknowledgments

- Built with [GTK4](https://www.gtk.org/) and [libadwaita](https://gnome.pages.gitlab.gnome.org/libadwaita/)
- Designed for the GNOME desktop environment
- Inspired by clipboard managers across various platforms
