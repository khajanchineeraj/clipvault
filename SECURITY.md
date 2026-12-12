## Security Policy

### Reporting a vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Use **GitHub private vulnerability reporting**:

1. Open a private report:
   [Report a vulnerability](https://github.com/khajanchineeraj/clipvault/security/advisories/new)
   (Repository → Security → Advisories → New draft advisory / Report a vulnerability).
2. Include: description, steps to reproduce, affected versions, impact, and any suggested fix.
3. Keep the discussion private until a fix and coordinated disclosure are agreed.

#### Response timelines

| Stage | Target |
|-------|--------|
| Initial acknowledgement | Within **3 business days** (goal ≤ **14 days**, OpenSSF Best Practices) |
| Triage / severity assessment | Within **14 days** of a complete report |
| Fix for medium+ severity in a supported release | As soon as practical; aim within **60 days** of confirmation |
| Public disclosure | Coordinated with the reporter after a fix is available (or after agreeing there is no actionable issue) |

If you cannot use GitHub private reporting, open a draft security advisory as above once private reporting is enabled by the maintainer (see owner checklist in `docs/openssf-best-practices-answers.md`).

### Supported versions

| Version | Supported |
|---------|-----------|
| **0.3.x** (latest release, currently **0.3.11**) | Yes — security fixes |
| **0.2.x** | Best-effort; please upgrade to 0.3.x |
| Older tags / forks | No — please upgrade to the latest release |

Only the latest minor line published on
[GitHub Releases](https://github.com/khajanchineeraj/clipvault/releases)
is supported for security updates.

### Core Security Principles

ClipVault is built with security and privacy as foundational principles:

1. **🔒 Encrypted at Rest**: All clipboard history is encrypted using AES-256-GCM
2. **🌐 Completely Offline**: Zero network access - no telemetry, no updates, no remote resources
3. **🚫 No AI/ML**: All features use deterministic algorithms - no AI models or cloud services
4. **🔓 Open Source**: GPL-3.0 licensed - full transparency and auditability

### Threat Model

ClipVault protects against:

- **Disk access attacks**: Encrypted storage prevents plaintext clipboard history exposure if someone gains filesystem access
- **Network exfiltration**: Enforced offline operation per install method (systemd / Flatpak sandbox / Snap confinement)
- **Data retention**: Optional auto-expiry, secure deletion, pinned item protection
- **Password manager leakage**: MIME hint detection, app ignore list

ClipVault does NOT protect against:

- **Memory dump attacks by root**: Root/privileged processes can read application memory including decrypted clipboard content and encryption keys
- **Malicious applications running as your user**: Any process running as your user can access the same GNOME Keyring, read clipboard via standard APIs, and read decrypted content from ClipVault's memory
- **Active keyloggers**: Cannot prevent real-time clipboard monitoring by other processes (Wayland helps but doesn't eliminate this)
- **Compromised desktop session**: If your X11/Wayland session is compromised, all clipboard content is accessible to the attacker
- **Physical access with user logged in**: If someone has physical access while you're logged in, they can access clipboard and ClipVault data
- **Cold boot attacks**: RAM contents may persist briefly after power-off (mitigation: full-disk encryption)

**Threat Model Summary**: ClipVault protects your clipboard history from:
1. Attackers who gain read-only filesystem access (encrypted database)
2. Network exfiltration (systemd enforcement)
3. Accidental exposure (auto-expiry, manual deletion)
4. Cross-user access (file permissions)

ClipVault **cannot** protect against attackers who:
1. Have root/sudo access
2. Run malicious code as your user
3. Have physical access while you're logged in
4. Compromise your GNOME session

### Encryption Design

#### Storage Encryption

- **Algorithm**: AES-256-GCM (Authenticated Encryption with Associated Data)
- **Key Management**: 
  - 32-byte random key generated on first run
  - Stored in GNOME Keyring (libsecret) with user authentication
  - Falls back to file storage with 0600 permissions if keyring unavailable
  - Never stored in plaintext next to database
- **Nonce**: Unique 96-bit random nonce per encryption operation (GCM requirement)
- **Authentication**: GCM provides built-in authentication tag - tampering detected
- **Implementation**: Python cryptography library (industry-standard, well-audited)

#### What is Encrypted

- All text clipboard entries (full content)
- All image clipboard entries (full binary data)
- Database schema stores only: encrypted content, content hash, metadata (type, timestamp, flags)
- Content hashes use SHA-256 for deduplication (not reversible to plaintext)

#### What is NOT Encrypted

- Database structure and indices
- Timestamps and entry counts
- Pinned status and sensitivity flags
- File metadata (permissions, modification times)

### Secret Detection

#### Detection Methods (Deterministic, No AI)

1. **Pattern Matching**: Regex patterns for known secret formats
   - API keys (GitHub, OpenAI, AWS, Stripe, Slack, etc.)
   - Private keys and certificates (PEM format)
   - JWT tokens
   - Database connection strings
   - Bearer tokens

2. **Heuristic Analysis**:
   - Shannon entropy calculation for randomness detection
   - Base64-encoded data with high entropy
   - Hexadecimal strings of key-like lengths (32, 40, 64, 128, 256 chars)
   - High-entropy tokens without whitespace (16-200 chars)

3. **MIME Type Hints**:
   - `x-kde-passwordManagerHint`
   - `x-kde-password`
   - `chromium/x-password`
   - Password manager MIME types

4. **OTP Detection**: 6-8 digit numeric codes

#### Masking Behavior

- Secrets masked in UI by default (configurable)
- Preview shows first 4 characters + bullets (•••)
- Click/tap to reveal (temporary)
- Never shown in notifications or tooltips
- Full content still copied when item selected
- Manual sensitivity marking overrides detection

### Privacy Features

#### Password Manager Integration

- Detects password manager MIME hints
- Optional ignore list for password managers (KeePassXC, Bitwarden, 1Password, LastPass)
- Skips items marked with password hints

#### Incognito Mode

- Pauses all clipboard monitoring
- No new entries added while enabled
- Toggle via tray icon or preferences
- Useful for temporary privacy (entering passwords, sensitive data)

#### App Ignore List

- Configurable list of applications to ignore
- Clipboard content from ignored apps never stored
- Default includes popular password managers

#### Auto-Expiry

- Optional automatic deletion of old entries
- Options: Never, 1 day, 7 days, 30 days, 90 days
- Pinned items exempt from expiry
- Helps limit data retention

#### Secure Clear

- Secure deletion overwrites data before removal
- Clears encryption key from memory
- Removes database entries permanently

#### Memory-Only Sensitive Items (default: on)

- Items flagged sensitive (secret patterns, entropy, MIME hints, or manually marked) are kept **only in daemon RAM**
- Never written to the SQLite database or other disk files
- Vanish on logout, reboot, or daemon restart
- Pinning a memory-only item requires an explicit confirmation before encrypted persistence
- Best-effort: Python cannot fully `mlock` heap objects, so swap may still occur; full-disk encryption remains important

#### Auto-Clear Sensitive Clipboard

- When a sensitive item is on the live system clipboard (from a copy or after pasting back from ClipVault), clear it after a configurable timeout (default 30s; 10/30/60/120 or off)
- Clears **only if** the clipboard still holds that same item (content hash comparison) — never wipes a newer copy
- UI shows a countdown hint with **no content**

#### App Lock (optional, off by default)

- Optional UI lock requiring a PIN (Argon2id, or scrypt fallback) or system login password via PAM when available
- Auto-locks after configurable idle minutes, on GNOME ScreenSaver lock, and on logind suspend
- While locked: popup shows an unlock screen; tray/UI show no previews; **daemon keeps recording** unless incognito
- Failed unlock attempts are rate-limited: every 5 wrong tries in a row lock the entry for 30 s, then 2 min, then 5 min for each later lockout (kept in memory only)
- Turning the lock off needs the current PIN or password, and wrong tries count toward the same lockout. Preferences cannot be opened while ClipVault is locked, and a new PIN can only be set after turning the lock off
- A damaged `lock.json` keeps ClipVault locked; since no PIN can be checked against it, the lock screen then offers "Turn lock off" instead of a PIN field
- Forgot the PIN: stop ClipVault (`clipvault stop`), delete `lock.json` from the ClipVault settings folder (`$XDG_CONFIG_HOME/clipvault/`, by default `~/.config/clipvault/`). If `XDG_CONFIG_HOME` is set elsewhere, also delete `~/.config/clipvault/lock.json` if it exists, or it is copied back at start. For the Snap, the file is `~/snap/clipvault/current/.config/clipvault/lock.json`. Then start ClipVault again. The PIN dialog in Preferences names the exact files. This works because the lock is a UI convenience (see below)

Limitation: App lock is a **UI convenience**, not a security boundary against the same user. Any process running as your user can still read ClipVault's memory, the keyring, and the clipboard. Encryption at rest protects against disk access; the lock only slows casual shoulder-surfing and quick physical access to an unlocked session.

#### Panic Wipe

- Tray item, Preferences → Security button, and `clipvault panic` CLI (`--yes` skips confirmation)
- Wipes: in-memory items, encrypted DB, WAL/SHM/journal, keyring encryption key, live clipboard
- Generates a fresh encryption key afterward

Limitation: On SSDs with wear-levelling, overwriting a file does **not** guarantee the previous blocks are unrecoverable. **Destroying the encryption key** is the real protection — old ciphertext becomes useless. Overwrite is defense-in-depth only.

### Network Isolation

#### How “no network” is enforced (per install method)

| Install method | Enforcement | What CI verifies | Needs a real desktop |
|----------------|-------------|------------------|----------------------|
| **`.deb` / source** | systemd user unit `IPAddressDeny=any` (+ related sandboxing) | Unit file present; no network imports in code; reproducible `.deb` | Live `systemctl --user show … IPAddressDeny` on Ubuntu |
| **Flatpak** | Manifest **omits** `--share=network`; no network-related finish-args | `flatpak-builder` build, `flatpak-builder-lint`, in-sandbox TCP connect fails | Tray, `wl-paste --watch`, Background portal prompt, keyring UI |
| **Snap** | Strict confinement; **no** `network` / `network-bind` plugs | Snap build; plugs list / packed `meta/snap.yaml` have no network plugs | Same desktop features as Flatpak |

The systemd network block **does not apply** inside Flatpak/Snap — the sandbox itself provides isolation. Do not assume `IPAddressDeny` exists in those environments.

#### Systemd Service (`.deb` / source)

```ini
[Service]
IPAddressDeny=any                    # Block all IP networking
RestrictAddressFamilies=AF_UNIX      # Only Unix domain sockets (D-Bus)
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
NoNewPrivileges=true
```

Even if application code were modified, the OS blocks IP networking for the user service.

#### Code Design

- No `requests`, `urllib3`, `httpx`, `aiohttp`
- No intentional IP `socket` usage in app code (Flatpak ships a network-probe helper used only in CI)
- GTK and system libraries only

#### No Remote Resources

- No web fonts, no CDN assets
- No update checks or version pings
- No crash reporting or telemetry
- No external icon/image loading
- All resources bundled or system-provided

### Wayland Compatibility

ClipVault fully supports Wayland with these security considerations:

- **Clipboard Access**: Uses GTK4 clipboard API (Wayland-safe)
- **Global Hotkeys**: Cannot be registered directly (Wayland security feature)
  - Use GNOME keyboard shortcuts instead
  - Prevents keylogger attacks
- **Screen Capture**: Not used (no screenshot features)
- **Window Management**: Standard GTK window operations only

### File Permissions

All ClipVault files use restrictive permissions:

- Database: `0600` (read/write owner only)
- Keyring fallback file: `0600`
- Config files: `0600`
- Log files: `0600`
- PID file (`$XDG_RUNTIME_DIR/clipvault.pid`): `0600`, written atomically

### Secure Development Practices

- No external API calls
- No dynamic code execution
- Input validation on all clipboard content
- Bounded memory usage (history limits)
- Graceful handling of malformed data
- Comprehensive error logging
- Unit tests for critical paths
- Static type hints (Python type checking)

### Security Checklist for Users

- [ ] Enable full-disk encryption (LUKS)
- [ ] Use GNOME Keyring for key storage
- [ ] Configure auto-expiry for sensitive environments
- [ ] Add password managers to ignore list
- [ ] Use incognito mode when entering sensitive data
- [ ] Review ignored apps list regularly
- [ ] Keep system and dependencies updated
- [ ] Verify database file permissions after install
- [ ] Check firewall rules if deploying as service

### Dependencies

ClipVault minimizes dependencies to reduce attack surface:

- **PyGObject**: GTK/GNOME bindings (system-provided, well-audited)
- **cryptography**: Industry-standard Python crypto library (maintained by PyCA)
- **SecretStorage**: GNOME Keyring interface (D-Bus based)

No other runtime dependencies. No transitive dependencies on network libraries.

### Compliance Notes

- **GDPR**: Local-only storage, user controls deletion, no data processing
- **CCPA**: No data sale or sharing (offline application)
- **SOC 2**: Encryption at rest, access controls, audit logging available

### Version History

- **v0.1.0** (2026-11-27): Initial release with encryption, offline-only, secret detection

### License

ClipVault is licensed under GPL-3.0-or-later. See LICENSE file for full terms.

The GPL ensures the software remains free and open source, allowing security audits and community contributions while preventing proprietary forks.
