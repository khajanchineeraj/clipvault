# Changelog

All notable changes to ClipVault are documented in this file.

## [Unreleased]

- Release workflow: `workflow_dispatch` **dry-run** builds and Sigstore-signs `.deb` / `.flatpak` / `.snap` without creating a GitHub Release (iterate on `main` before tagging)
- `scripts/build_deb.sh` reads version from `pyproject.toml` (v0.2.4’s published `.deb` was wrongly named `clipvault_0.2.1_all.deb` due to a stale hardcoded version)

## [0.2.4] — 2026-11-30

### Packaging fixes

- Move `flatpak-builder-lint` to a separate runner-host job using `ghcr.io/flathub/flatpak-builder-lint` (Flatpak build container has no Docker CLI and insufficient disk for `org.flatpak.Builder`)
- Release re-cut as **v0.2.4** (earlier v0.2.x tags kept; do not rewrite history)

## [0.2.3] — 2026-11-30

### Packaging fixes

- CI/Release: after the Flatpak network probe, free GNOME Sdk disk (or use `ghcr.io/flathub/flatpak-builder-lint`) so lint no longer fails with “Delta requires 1.7 GB free space”
- Release re-cut as **v0.2.3** (earlier v0.2.x tags kept; do not rewrite history)

## [0.2.2] — 2026-11-30

### Packaging fixes

- Flatpak: GNOME **51** runtime (48 is EOL for Flathub lint); drop automatic `--own-name` / portal `--talk-name` finish-args that fail `flatpak-builder-lint`
- CI: local lint exception for `appid-url-not-reachable` while the GitHub repo is private; network probe runs before lint
- Snap release: skip `cp` when the packed filename already matches `clipvault_${VERSION}_amd64.snap`
- Release re-cut as **v0.2.2** (v0.2.0 / v0.2.1 tags kept; do not rewrite history)

## [0.2.1] — 2026-11-30

### Packaging fixes

- Constrain setuptools package discovery to `clipvault*` (Flatpak `pip install .` no longer picks up `snap/`/`data/`/`flathub/`)
- Snap build: replace `python` plugin with `dump` + Ubuntu stage-packages to avoid gnome-extension pip/venv conflict
- Release workflow re-cut as **v0.2.1** (v0.2.0 tag kept; do not rewrite history)

## [0.2.0] — 2026-11-30

### Packaging / sandbox (Phase 3)

- **Flatpak** (`packaging/flatpak/…`): GNOME 48 runtime, **no** `--share=network`; portals for secrets, tray StatusNotifier, Background autostart; offline Python wheels (sha256); AppStream metainfo with screenshots/OARS/branding/developer id; CI build + `flatpak-builder-lint` + in-sandbox TCP connect proof
- **Snap** (`snap/snapcraft.yaml`): strict confinement, **no** `network` / `network-bind` plugs; CI build + plugs check
- **Flathub / Snap Store docs**: `flathub/`, `docs/FLATHUB_SUBMISSION.md`, `docs/SNAP_STORE.md`
- **App adaptations**: detect Flatpak/Snap; skip gsettings shortcut writes; Background portal request on Flatpak; wl-paste probe with GTK fallback; tray/keyring degrade with clear logs
- Release assets now include signed/checksummed `.flatpak` and `.snap` alongside the `.deb`

### Honesty

- CI verifies packaging constraints and Flatpak network block; **does not** exercise tray, `wl-paste --watch`, portal UIs, or keyring prompts on a real GNOME Wayland desktop
- systemd `IPAddressDeny=any` applies to `.deb`/source installs only; sandboxes enforce offline themselves

## [0.1.1] — 2026-11-30

### Security / trust (Phase 2 — trusted releases)

- Reproducible `.deb` builds (`SOURCE_DATE_EPOCH`, normalized metadata, deterministic gzip)
- CI job builds the package twice under different TZ/umask/locale and compares SHA-256
- Release assets: `SHA256SUMS`, keyless Sigstore cosign bundles (`.sigstore`), GitHub build provenance attestations (best-effort on private repos)
- README **Verify your download** with `sha256sum`, `cosign verify-blob`, `gh attestation verify`, and local rebuild instructions

### Security / trust (Phase 1)

- CodeQL, OpenSSF Scorecard, and Dependabot workflows
- Hardened Actions (pinned SHAs, least-privilege permissions)
- Expanded SECURITY.md reporting, supported versions, timelines
- docs/RELEASING.md and OpenSSF Best Practices answer sheet

## [0.1.0] — 2026-11-27

Initial public release ([GitHub](https://github.com/khajanchineeraj/clipvault)).

App ID: `io.github.khajanchineeraj.ClipVault` (D-Bus, desktop file, libsecret schema).

### Features

- Encrypted clipboard history (AES-256-GCM, key in GNOME Keyring)
- Text and image capture on X11 (GTK) and Wayland (`wl-paste --watch`)
- Secret detection (deterministic regex + entropy; no AI) with UI masking
- Memory-only sensitive items (never written to disk by default)
- Auto-clear of sensitive live clipboard after timeout (same-item hash check)
- Optional app lock (PIN / PAM), idle + screen-lock + suspend
- Panic wipe (tray, Preferences, `clipvault panic`)
- GNOME custom shortcut installer (`Ctrl+Alt+V` by default; avoids `Super+V` tray conflict)
- Systemd user service with `IPAddressDeny=any` network isolation
- Preferences: Privacy, General, Security, Shortcuts, About
- Tray menu: Encrypted · Offline · No AI

### Privacy / install polish

- **Secret masking** uses a fixed-length mask (`••••••••  Hidden secret`) — no leading characters and no length leak
- **Offline install**: `install.sh` and the `.deb` Depend on Ubuntu’s `python3-argon2` apt package; no `pip install` at install time (scrypt fallback remains if argon2 is absent)
- **Tray**: GTK3 AppIndicator runs in a separate `clipvault.tray_helper` process (GTK4 cannot host AppIndicator in-process); degrades gracefully when libraries/display are missing
- **Security prefs**: Panic Wipe is a prominent destructive row at the top of the Security page (still confirmation-gated)
- **Icons**: Adwaita symbolic names only, with bundled SVG fallbacks + `librsvg2-common` so UI never shows blank placeholders (theme SVG paint can fail under headless Xvfb without the loader)

### Principles

- No AI / ML
- No network access
- Open source (GPL-3.0-or-later)
