# Changelog

All notable changes to ClipVault are documented in this file.

## [0.1.0] — 2026-11-27

Initial public release.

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

### Principles

- No AI / ML
- No network access
- Open source (GPL-3.0-or-later)
