# ClipVault

**Secure, offline clipboard history for Ubuntu/GNOME.**

ClipVault keeps recent clipboard items (text and images) encrypted on disk, masks secrets in the UI, and never phones home.

## Principles

**Encrypted · Offline · No AI · Open Source**

- **No AI** — secret detection uses deterministic rules (regex, entropy, MIME hints), never ML models.
- **No network** — no telemetry, update checks, or remote resources. The systemd user service sets `IPAddressDeny=any`.
- **Encrypted at rest** — AES-256-GCM; key in GNOME Keyring (libsecret).
- **GPL-3.0-or-later**

> **App ID placeholder:** `com.example.ClipVault` — change before publishing (e.g. `io.github.<user>.ClipVault`).  
> **Hosted on** [Cursor Origin](https://origin.cursor.com). CI under `.github/` is for a future GitHub mirror.

## Features

- Background history with dedupe and configurable size / auto-expiry
- Search, filter chips (All / Text / Images / Pinned), pin, delete, clear
- Secret auto-mask + click-to-reveal; password-manager MIME skip; ignore list
- Memory-only sensitive items (default on); auto-clear sensitive clipboard (default 30s)
- Optional app lock; panic wipe; Incognito pause
- Wayland + X11; tray indicator; Preferences window

## Screenshots

### Popup (light)
![Popup light](docs/screenshots/popup.png)

### Popup (dark)
![Popup dark](docs/screenshots/popup-dark.png)

### Unlock screen
![Unlock](docs/screenshots/unlock.png)

### Preferences — Privacy
![Privacy](docs/screenshots/prefs-privacy.png)

### Preferences — Security
![Security](docs/screenshots/prefs-security.png)

## Install (Ubuntu 24.04+)

```bash
./install.sh
```

Installs **apt** dependencies only (GTK4, libadwaita, `python3-argon2`, wl-clipboard, AppIndicator, …) — nothing is `pip`-installed at install time. Copies ClipVault to `~/.local/share/clipvault`, links `clipvault` into `~/.local/bin`, enables a **network-isolated systemd user service**, and registers a GNOME shortcut (default **Ctrl+Alt+V**).

Or install the package:

```bash
sudo apt install ./dist/clipvault_0.1.0_all.deb
```

```bash
clipvault status
clipvault show          # toggle popup via D-Bus
```

Uninstall:

```bash
./uninstall.sh
```

### Keyboard shortcut

Ubuntu binds **Super+V** to the message tray. ClipVault defaults to **Ctrl+Alt+V**.

```bash
clipvault shortcut install
clipvault shortcut install --binding '<Super>v' --move-super-v
clipvault shortcut remove
```

Change anytime in **Preferences → Shortcuts**.

## Privacy & security (summary)

| Feature | Default | Notes |
|--------|---------|--------|
| Encryption at rest | On | Keyring-backed AES-256-GCM |
| Memory-only secrets | On | Never hit the DB unless you confirm pin |
| Auto-clear sensitive clipboard | 30s | Only if clipboard still holds that item |
| App lock | Off | UI lock only — not protection against same-user processes |
| Panic wipe | Manual | Destroys history + key; SSD overwrite not guaranteed |

See [SECURITY.md](SECURITY.md) for the full threat model.

## FAQ

**Does it work on Wayland?** Yes. Background capture uses `wl-paste --watch` (GTK alone cannot read the clipboard while unfocused).

**Why not Super+V?** GNOME uses it for the notification tray. Use Ctrl+Alt+V or move the tray binding.

**Is there telemetry?** No. Network is blocked at the systemd level.

**Can the app lock stop malware running as me?** No. It only hides the UI. Encryption protects disk access.

## Limitations

- Wayland global hotkeys must go through GNOME Settings / gsettings (by design).
- Python heap cannot be fully `mlock`’d; use full-disk encryption.
- Large images grow the DB — use auto-expiry.
- AppIndicator tray needs Ubuntu’s AppIndicator / Ayatana extension; the helper is a separate GTK3 process.

## Development

Prefer apt packages on Ubuntu (`python3-gi`, `python3-cryptography`, `python3-argon2`, …). For a venv CI-style tree:

```bash
pip3 install --user -r requirements.txt
python3 -m unittest discover tests -v
ruff check clipvault tests scripts
bandit -r clipvault -ll
```

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[GPL-3.0-or-later](LICENSE)
