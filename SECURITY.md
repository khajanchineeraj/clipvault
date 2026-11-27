## Security Policy

### Core Security Principles

ClipboardX is built with security and privacy as foundational principles:

1. **🔒 Encrypted at Rest**: All clipboard history is encrypted using AES-256-GCM
2. **🌐 Completely Offline**: Zero network access - no telemetry, no updates, no remote resources
3. **🚫 No AI/ML**: All features use deterministic algorithms - no AI models or cloud services
4. **🔓 Open Source**: GPL-3.0 licensed - full transparency and auditability

### Threat Model

ClipboardX protects against:

- **Disk access attacks**: Encrypted storage prevents plaintext clipboard history exposure
- **Memory dump attacks**: Keys stored in GNOME Keyring (libsecret), secure clearing on exit
- **Malicious applications**: Password manager hint detection, app ignore list
- **Network exfiltration**: Enforced offline operation (no network code paths)
- **Data retention**: Optional auto-expiry, secure deletion, pinned item protection

ClipboardX does NOT protect against:

- **Active keyloggers**: Cannot prevent real-time clipboard monitoring by root/privileged processes
- **Compromised desktop session**: If your user session is compromised, clipboard content is accessible
- **Physical access attacks**: Full-disk encryption (LUKS) is recommended for device theft scenarios
- **Wayland protocol limitations**: Clipboard monitoring uses standard GTK APIs with Wayland restrictions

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

### Network Isolation

#### Enforcement Mechanisms

1. **Code Design**: No network libraries imported or used
   - No `requests`, `urllib3`, `httpx`, `aiohttp`
   - No `socket` module usage
   - GTK and system libraries only

2. **Systemd Service** (optional deployment):
   ```ini
   [Service]
   IPAddressDeny=any
   RestrictAddressFamilies=AF_UNIX
   ```

3. **Verification**:
   - Automated tests check for network import usage
   - CI pipeline verifies no network capabilities
   - Static analysis in test suite

#### No Remote Resources

- No web fonts, no CDN assets
- No update checks or version pings
- No crash reporting or telemetry
- No external icon/image loading
- All resources bundled or system-provided

### Wayland Compatibility

ClipboardX fully supports Wayland with these security considerations:

- **Clipboard Access**: Uses GTK4 clipboard API (Wayland-safe)
- **Global Hotkeys**: Cannot be registered directly (Wayland security feature)
  - Use GNOME keyboard shortcuts instead
  - Prevents keylogger attacks
- **Screen Capture**: Not used (no screenshot features)
- **Window Management**: Standard GTK window operations only

### File Permissions

All ClipboardX files use restrictive permissions:

- Database: `0600` (read/write owner only)
- Keyring fallback file: `0600`
- Config files: `0600`
- Log files: `0600`
- PID file: `0644` (world-readable, harmless)

### Secure Development Practices

- No external API calls
- No dynamic code execution
- Input validation on all clipboard content
- Bounded memory usage (history limits)
- Graceful handling of malformed data
- Comprehensive error logging
- Unit tests for critical paths
- Static type hints (Python type checking)

### Reporting Security Issues

**Please do NOT open public GitHub issues for security vulnerabilities.**

Instead:

1. Email security concerns to: [contact email TBD]
2. Include:
   - Vulnerability description
   - Steps to reproduce
   - Impact assessment
   - Suggested fix (if any)
3. We will respond within 48 hours
4. We will work with you on responsible disclosure timeline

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

ClipboardX minimizes dependencies to reduce attack surface:

- **PyGObject**: GTK/GNOME bindings (system-provided, well-audited)
- **cryptography**: Industry-standard Python crypto library (maintained by PyCA)
- **SecretStorage**: GNOME Keyring interface (D-Bus based)

No other runtime dependencies. No transitive dependencies on network libraries.

### Compliance Notes

- **GDPR**: Local-only storage, user controls deletion, no data processing
- **CCPA**: No data sale or sharing (offline application)
- **SOC 2**: Encryption at rest, access controls, audit logging available

### Version History

- **v0.1.0** (2024-11-27): Initial release with encryption, offline-only, secret detection

### License

ClipboardX is licensed under GPL-3.0-or-later. See LICENSE file for full terms.

The GPL ensures the software remains free and open source, allowing security audits and community contributions while preventing proprietary forks.
