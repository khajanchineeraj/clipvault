# ClipVault

[![CI](https://github.com/khajanchineeraj/clipvault/actions/workflows/ci.yml/badge.svg)](https://github.com/khajanchineeraj/clipvault/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/khajanchineeraj/clipvault/badge)](https://scorecard.dev/viewer/?uri=github.com/khajanchineeraj/clipvault)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/18162/badge)](https://www.bestpractices.dev/projects/18162)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/License-GPL--3.0--or--later-blue.svg)](LICENSE)

Secure, offline clipboard history for Ubuntu/GNOME — encrypted at rest, no network, no AI.

![Popup light](docs/screenshots/popup.png)

<details>
<summary>More screenshots</summary>

### Popup (dark)
![Popup dark](docs/screenshots/popup-dark.png)

### Preferences — Privacy
![Privacy](docs/screenshots/prefs-privacy.png)

### Preferences — Security
![Security](docs/screenshots/prefs-security.png)

</details>

## Features

- Encrypted clipboard history (text and images) with dedupe, pin, search, and filters
- Image rows show in-memory thumbnails (and a larger hover/select preview); originals stay encrypted on disk
- Wayland capture (GNOME Shell extension on Mutter; `wl-paste --watch` on data-control compositors) and X11 capture
- Deterministic secret detection and UI masking (`••••••••  Hidden secret`), with per-item Auto / Always mask / Always show
- Memory-only sensitive items (default on); eye/mask controls persist for memory-only rows
- Auto-clear of the live clipboard after a configurable delay
- Panic wipe
- Incognito pause; Preferences UI; tray menu with last 5 clips (GTK3 helper)
- Optional **Show everything (no masking)** for personal/home use (off by default; overrides Always mask)
- **What's new** in the app menu (bundled release notes, never downloaded) and a one-time notice after upgrades
- Offline by install method: systemd `IPAddressDeny` (`.deb`), Flatpak sandbox, or Snap plugs

## Privacy

| Guarantee | What it means | Limits |
|-----------|---------------|--------|
| **Encrypted storage** | History is AES-256-GCM; key in GNOME Keyring when available | Keyring fallback is a `0600` file; memory is not encrypted |
| **No network access** | No telemetry/updates; enforcement depends on install method (table below) | `.deb` CLI outside systemd is not isolated; never add network code |
| **No AI** | Secret detection is regex + entropy heuristics only | Heuristics can false-positive or miss novel secrets |
| **Open source** | GPL-3.0-or-later | Audit the code; don’t trust marketing claims alone |

### How “no network” is enforced

| Install method | Enforcement | Notes |
|----------------|-------------|-------|
| **`.deb` / source** | systemd user unit `IPAddressDeny=any` | Does **not** apply inside Flatpak/Snap |
| **Flatpak** | No `--share=network` in finish-args | Background portal for autostart; see [docs/FLATHUB_SUBMISSION.md](docs/FLATHUB_SUBMISSION.md) |
| **Snap** | Strict confinement; no `network` plugs | See [docs/SNAP_STORE.md](docs/SNAP_STORE.md) |

## Requirements

- **Supported / tested:** **Ubuntu 24.04 LTS**, **Ubuntu 25.10**, and **Ubuntu 26.04 LTS**, **GNOME**, on **Wayland** and **X11**
- **Installed `.deb`:** CI builds the package and smoke-tests it as a **non-root** user under Xvfb + `dbus-run-session` in clean `ubuntu:24.04`, `ubuntu:25.10`, and `ubuntu:26.04` containers (all three required; none are skipped)
- Other Ubuntu/GNOME releases may work; they are not covered by that installed-package gate
- APT packages pulled in by the `.deb` / `install.sh` (GTK4, libadwaita, `python3-cryptography`, AppIndicator, `adwaita-icon-theme`, `librsvg2-common`, `wl-clipboard`, …)

## Install from the PPA (recommended)

For Ubuntu 24.04, 26.04 and 26.10. You get updates with your normal `apt upgrade`:

```bash
sudo add-apt-repository ppa:khajanchineeraj/clipvault
sudo apt install clipvault
```

Already installed the `.deb` from GitHub Releases? The PPA version replaces it on the next `sudo apt upgrade`, with your history kept.
Then follow the post-install steps under [Install from .deb](#install-from-deb) (step 3).

PPA page: [launchpad.net/~khajanchineeraj/+archive/ubuntu/clipvault](https://launchpad.net/~khajanchineeraj/+archive/ubuntu/clipvault)

## Install from .deb

1. Download the latest `.deb` (and verification files) from  
   **[GitHub Releases](https://github.com/khajanchineeraj/clipvault/releases/latest)**  
   (assets like `clipvault_0.4.2_all.deb`, `SHA256SUMS` and the CI reports).

2. Install:

```bash
sudo apt install ./clipvault_<version>_all.deb
```

### Verify your download

From the release asset directory (example for `v0.4.2`):

```bash
VERSION=0.4.2
DEB=clipvault_${VERSION}_all.deb

# 0) Download every asset of the release
gh release download "v${VERSION}" -R khajanchineeraj/clipvault --skip-existing

# 1) Build provenance (GitHub CLI ≥ 2.51): both files were built and signed
#    (Sigstore keyless, via GitHub attestations) by this repo's release
#    workflow running on main, the only branch that can publish
SIGNER=https://github.com/khajanchineeraj/clipvault/.github/workflows/release.yml@refs/heads/main
gh attestation verify "$DEB" -R khajanchineeraj/clipvault --cert-identity "$SIGNER"
gh attestation verify SHA256SUMS -R khajanchineeraj/clipvault --cert-identity "$SIGNER"

# 2) Checksums: SHA256SUMS lists every release asset except the provenance files
#    (*.intoto.jsonl, *.sigstore.json: the same attestations as step 1, as files)
sha256sum -c SHA256SUMS

# 3) Optional: reproduce the .deb and compare the hash to SHA256SUMS
#    (older tags whose build kept the clone's file modes, see CV-24 in CHANGELOG.md: run `umask 022` first)
git clone https://github.com/khajanchineeraj/clipvault.git
cd clipvault && git checkout "v${VERSION}"
./scripts/check_reproducible_deb.sh
sha256sum "dist/${DEB}"
# Compare that digest to the line for $DEB in the downloaded SHA256SUMS
```

Older releases, published by a local script before the release workflow, have no attestations;
check those with `sha256sum -c SHA256SUMS` and the reproducible build.

3. Post-install:

```bash
# Start the network-isolated user service
systemctl --user start clipvault  # already enabled at login by the package

# Register the default shortcut (Ctrl+Alt+V — Super+V is GNOME’s message tray)
clipvault shortcut install

# On GNOME: enable the AppIndicator / Ayatana extension if the tray icon is missing
# (Ubuntu GNOME: “AppIndicator and KStatusNotifierItem Support” / ubuntu-appindicators)
```

```bash
clipvault status
clipvault show
```

## Install Flatpak / Snap (sandboxed)

Release bundles (also on GitHub Releases):

```bash
# Flatpak bundle from a release asset
flatpak install --user ./clipvault_<version>_x86_64.flatpak
flatpak run io.github.khajanchineeraj.ClipVault

# Snap from a release asset (devmode/dangerous until Store review)
sudo snap install --dangerous ./clipvault_<version>_amd64.snap
```

Flathub and Snap Store publication steps: [docs/FLATHUB_SUBMISSION.md](docs/FLATHUB_SUBMISSION.md), [docs/SNAP_STORE.md](docs/SNAP_STORE.md).

Sandbox limits: `wl-paste --watch`, tray, and portal prompts are **not** exercised in CI on a real GNOME session; bind shortcuts manually under Flatpak/Snap (`gsettings` custom keybindings are skipped).

## Install from source

```bash
sudo apt update
sudo apt install -y \
  python3 python3-gi python3-gi-cairo \
  python3-cryptography python3-secretstorage \
  gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
  gir1.2-ayatanaappindicator3-0.1 \
  adwaita-icon-theme librsvg2-common wl-clipboard

git clone https://github.com/khajanchineeraj/clipvault.git
cd clipvault
./install.sh
```

`install.sh` installs **apt** dependencies only (no `pip` at install time), copies the app to `~/.local/share/clipvault`, links `clipvault` into `~/.local/bin`, enables the systemd user service when a session bus is available, and best-effort installs the shortcut.

## Build the .deb yourself

```bash
./scripts/build_deb.sh
# → dist/clipvault_<version>_all.deb
sudo apt install ./dist/clipvault_<version>_all.deb
```

## Usage

| Action | How |
|--------|-----|
| Toggle popup | **Ctrl+Alt+V** or `clipvault show` |
| Paste selected | Enter |
| Pin / unpin | Ctrl+P |
| Delete | Del |
| Preferences | Popup menu → Preferences |
| Panic wipe | Preferences → Security, tray, or `clipvault panic` |

### CLI

```bash
clipvault                     # same as clipvault show
clipvault launch              # start the daemon if needed, then show the popup
clipvault launch --autostart  # login start: no popup, does nothing if the Start at login preference is off
clipvault start | stop | status | show
clipvault stats
clipvault clear               # clear saved history, pinned items are kept (memory-only items stay until the daemon stops)
clipvault autostart on | off | status
clipvault extension install | status   # GNOME Shell capture extension
clipvault shortcut install | remove | show [--binding '<Control><Alt>v'] [--move-super-v]
clipvault panic [--yes]       # destructive — confirmation via running daemon or local wipe
```

Every command has built-in help: `clipvault --help` and `clipvault <command> --help`.
The man page (`man clipvault`, `.deb` install) lists the same commands.

## Configuration and data paths

| Path | Purpose |
|------|---------|
| `~/.config/clipvault/config.json` | Preferences |
| `~/.config/clipvault/config.json.last-good` | Copy of the last preferences that saved or loaded cleanly; restores a damaged `config.json` (the window says when) |
| `~/.config/clipvault/config.json.corrupt-<time>` | Copy of a damaged `config.json`, kept for inspection |
| `~/.local/share/clipvault/` | Encrypted DB, logs, local install tree |
| `$XDG_RUNTIME_DIR/clipvault.pid` | Daemon PID file (`0600`, atomic write) |
| `~/.config/systemd/user/clipvault.service` | User unit (source install) |
| `/usr/lib/systemd/user/clipvault.service` | User unit (`.deb` install) |

Keyring schema / D-Bus application id: `io.github.khajanchineeraj.ClipVault`.

## Uninstall

History, settings and the keyring key are kept per account, and these steps clean up only the account that runs them. On a shared computer with the `.deb`, run steps 1 and 2 in every account that used ClipVault before anyone runs step 3, then steps 4 and 5 in each of those accounts. If any account keeps a source install, nobody should run step 6, since `autoremove` can take away packages that install needs. The Snap is the exception: removing it deletes ClipVault's history and settings in every account at once, with no backup, so first back up anything other accounts want to keep.

**`.deb` install.** Run steps 1 and 2 while ClipVault is still installed: they use the `clipvault` command.

1. Remove the keyboard shortcut and turn off the GNOME Shell extension:

   ```bash
   clipvault shortcut remove
   gnome-extensions disable clipvault@khajanchineeraj.github.io
   ```

   If ClipVault moved Super+V off the message tray, give it back with
   `gsettings reset org.gnome.shell.keybindings toggle-message-tray`.

2. Stop the daemon and turn off start at login. The package turns it on for every account, so the last command is needed too:

   ```bash
   clipvault stop
   systemctl --user disable --now clipvault.service
   sudo systemctl --global disable clipvault.service
   ```

3. Remove the package. Leave `autoremove` for step 6, so the Python bindings step 5 needs are still there:

   ```bash
   sudo apt purge clipvault
   ```

4. Delete your clipboard history, settings, cache and leftover files. **This deletes your history for good.** If you also have a source install (`./install.sh`), skip steps 4 and 5: it shares this history and key. To keep using it, also skip step 6, since `autoremove` can take away packages it needs. Then run these from its folder: the copy puts back the GNOME Shell extension that the package supplied, which clipboard capture needs on GNOME, and `./install.sh` turns its shortcut and service back on after steps 1 and 2. Then log out and back in once, and turn the extension on with `gnome-extensions enable clipvault@khajanchineeraj.github.io`. If you had start at login turned off, run `clipvault autostart off` too. To remove it as well, run `./uninstall.sh --purge` from that folder.

   ```bash
   mkdir -p ~/.local/share/gnome-shell/extensions "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions"
   cp -r gnome-shell-extension/clipvault@khajanchineeraj.github.io "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/"
   ./install.sh
   ```

   Otherwise:

   ```bash
   rm -rf ~/.local/share/clipvault ~/.config/clipvault ~/.cache/clipvault
   rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/clipvault" "${XDG_CONFIG_HOME:-$HOME/.config}/clipvault" "${XDG_CACHE_HOME:-$HOME/.cache}/clipvault"
   rm -rf ~/.local/share/gnome-shell/extensions/clipvault@khajanchineeraj.github.io "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/clipvault@khajanchineeraj.github.io"
   rm -f ~/.config/autostart/io.github.khajanchineeraj.ClipVault-autostart.desktop "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/io.github.khajanchineeraj.ClipVault-autostart.desktop"
   rm -f "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/clipvault.pid"
   ```

5. Delete the encryption key from your keyring. Skip this if the ClipVault Flatpak or Snap is still installed: it uses the same key. The command checks again afterwards, locked items included, and says whether a key is left. If it fails with `Namespace Secret not available`, run `sudo apt install gir1.2-secret-1` and try again, or delete "ClipVault Encryption Key" in Passwords and Keys:

   ```bash
   python3 -c "import gi; gi.require_version('Secret', '1'); from gi.repository import Secret as S; t = S.SchemaAttributeType.STRING; s = S.Schema.new('io.github.khajanchineeraj.ClipVault.EncryptionKey', S.SchemaFlags.NONE, {'application': t, 'key_id': t}); a = {'application': 'clipvault', 'key_id': 'main_encryption_key'}; S.password_clear_sync(s, a, None); print('Key still there: unlock your keyring and run this again' if S.password_search_sync(s, a, S.SearchFlags.ALL, None) else 'No ClipVault key left in your keyring')"
   ```

6. Remove the packages ClipVault brought in. Check the list before you confirm:

   ```bash
   sudo apt autoremove
   ```

7. Check that nothing is left (both commands should print nothing), then log out and back in:

   ```bash
   pgrep -af clipvault; dpkg -l | grep clipvault
   ```

Already removed the package without steps 1 and 2? Delete the "ClipVault" entry under Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts, and check that `ls /etc/systemd/user/*/clipvault.service` finds nothing (`sudo rm` any path it prints). If `autoremove` already ran, bring the Python bindings back first with `sudo apt install python3-gi gir1.2-secret-1`. Then drop the extension from GNOME's list, and run steps 4 and 5 (or delete "ClipVault Encryption Key" in Passwords and Keys):

```bash
python3 -c "from gi.repository import Gio; s = Gio.Settings.new('org.gnome.shell'); u = 'clipvault@khajanchineeraj.github.io'; s.set_strv('enabled-extensions', [e for e in s.get_strv('enabled-extensions') if e != u]); Gio.Settings.sync()"
```

**Source install** (`./install.sh`):

```bash
./uninstall.sh          # removes the app, keeps history and settings
./uninstall.sh --purge  # also deletes history, settings, cache and the keyring key
```

With the `.deb` also installed, `./uninstall.sh` removes only the source install's files and leaves the shared service, shortcut and extension; `--purge` refuses to run. With the Flatpak or Snap also installed, `--purge` keeps the keyring key they use.

**Flatpak:** `flatpak uninstall --user --delete-data io.github.khajanchineeraj.ClipVault`

**Snap:** `sudo snap remove --purge clipvault`. This deletes ClipVault's history and settings in every account on the computer, and `--purge` skips the backup snapshot snapd would otherwise keep.

Neither command deletes the encryption key, which ClipVault keeps in each account's desktop keyring. In each account that used ClipVault, unless that account still has another ClipVault install, run the step 5 command above, or delete "ClipVault Encryption Key" in Passwords and Keys.

## Troubleshooting

**No tray icon**  
Install `gir1.2-ayatanaappindicator3-0.1` and enable the GNOME AppIndicator/Ayatana extension. ClipVault runs the indicator in a **separate GTK3 process** (`python3 -m clipvault.tray_helper`); without a panel host it degrades gracefully. Helper stderr is appended to `~/.local/share/clipvault/tray-helper.log`.

**Wayland: history not updating**  
**Empty clipboard history on Ubuntu GNOME (Wayland)**  
Mutter has no wlr/ext-data-control. The .deb ships a Shell extension and ClipVault enables it automatically on first launch. If history is empty, **log out and back in once** (the in-app banner says the same). Fallback only: `clipvault extension install`.

**ClipVault extension switch does nothing**  
GNOME's global "Use Extensions" switch overrides every per-extension switch, including ClipVault's. Open the Extensions app and switch on "Use Extensions" at the top (or run `gsettings set org.gnome.shell disable-user-extensions false`). ClipVault notices the change and starts capturing; if it does not, log out and back in once.

On non-GNOME Wayland compositors with data-control, install `wl-clipboard` (`wl-paste --watch`).

**Keyring warnings**  
Without GNOME Keyring/libsecret, ClipVault falls back to a `0600` key file under `~/.local/share/clipvault`. Prefer a logged-in GNOME session with the keyring unlocked.

**Shortcut does nothing**  
Run `clipvault shortcut install`. Ubuntu binds **Super+V** to the message tray; ClipVault defaults to **Ctrl+Alt+V**.

## Development

**Unit test coverage (clipvault/, unit + Xvfb GUI):** 97% <!-- COVERAGE_PCT:97 -->
Gates: `.coveragerc` `fail_under` overall, per-module tiers in `tests/coverage_floors.toml` (see [docs/TESTING.md](docs/TESTING.md)).

```bash
# CI runs on GitHub for every pull request (docs/TESTING.md lists each gate)
./scripts/run_unit_tests.sh   # unit tests + coverage floor

# Prefer apt runtime deps (see Install from source). Dev extras:
sudo apt install python3-venv
python3 -m venv --system-site-packages .venv && . .venv/bin/activate
python3 -m pip install --require-hashes -r requirements/ci.txt  # hash-pinned ruff, bandit, coverage, …

python3 -m unittest discover tests -v
ruff check clipvault tests scripts
ruff format clipvault tests scripts
bandit -r clipvault -ll
```

Screenshots (needs `xvfb`, `imagemagick`, `adwaita-icon-theme`, `librsvg2-common`; uses made-up sample data, never your clipboard):

```bash
dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' python3 scripts/capture_screenshots.py
ADW_COLOR_SCHEME=prefer-dark dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' python3 scripts/capture_screenshots.py
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to obtain the source, report bugs,
propose changes (pull requests), coding standards, and the **test policy**.
Testing overview: [docs/TESTING.md](docs/TESTING.md).
Use the GitHub [issue](https://github.com/khajanchineeraj/clipvault/issues/new/choose)
and [PR](https://github.com/khajanchineeraj/clipvault/compare) templates.
Keep the project offline-only and free of AI/ML dependencies.

Releases: [docs/RELEASING.md](docs/RELEASING.md) (`.github/workflows/release.yml`, run by hand from main).

Official Debian source packaging lives under `debian/` (separate from
`scripts/build_deb.sh`). Owner upload steps: [docs/DEBIAN.md](docs/DEBIAN.md).

## Security reporting

Do **not** open a public issue for vulnerabilities. Use GitHub **private
vulnerability reporting**:
[Report a vulnerability](https://github.com/khajanchineeraj/clipvault/security/advisories/new).  
Supported versions and response timelines: [SECURITY.md](SECURITY.md).

## Licence

[GPL-3.0-or-later](LICENSE)
