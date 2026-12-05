# What's new in ClipVault 0.3.8

### Security

- Tray / D-Bus recent export never honors Always-show: secret text and image thumbs stay masked for session readers; history-window reveal is UI-only
- Remask, delete, and pin refresh the tray snapshot immediately so stale unmasked previews cannot linger
- Mutation testing (mutmut) is release / full `ci_local` / weekly only — not on PR or quick CI — with fail-closed survivor collection and source-identity allowlisting

### Fixed

- Memory-only eye/mask button persists `mask_override` on the live store (not a throwaway `to_dict()` copy); Auto-hidden icon/tooltip tracks temporary reveal
- Release asset refresh uploads files before notes that embed checksums; CI reports record the tested tree; optional junit/coverage/mutmut artifacts are staged across `dist/` wipe
- `release_local` forces full CI (clears quick mode) and rejects reused reports unless mutmut is PASS
- Fix-regression gate: full history fetch, empty-range OK, import/harness failures are not regression proof, opt-out requires a reason; each test module judged on its own and parent `scripts/` exported
- Installed-`.deb` matrix runs destructive tray/Preferences actions (panic, quit) last so later checks keep a live daemon
- Debian changelog weekday, line length and maintainer (lintian on sid)
- What's new: dismiss does not open the page; upgrade-only notice; Return-to-paste no longer steals Return from the What's new button, its Dismiss button or the extension banner
- Config saves are atomic (temp + replace) so interrupted writes cannot reset privacy defaults
- Setuptools / Flatpak package-data includes bundled `whats_new.md`
- CI gates no longer pass without evidence: mutmut refuses uncommitted edits in mutated files, removes stray files mutants write, and requires a completed run with matching survivor IDs; fix-regression counts only a failing test method as proof (setup errors and crashes are harness errors); the UI-action inventory requires a code line tagged `# marker` that performs the click
- Click smokes assert outcomes: Preferences Panic Wipe requests the panic action, Show everything needs its confirm dialog, incognito pauses and resumes recording, unlock succeeds, menu Preferences/About open their windows

### Added

- Full GPLv3 `LICENSE` text; GUI click smoke (eye/search/pin/delete); generated `docs/TESTS.md` catalog with staleness check; per-test JUnit + coverage XML release artifacts
- Clarified Show everything vs Auto-mask / Always-mask in Preferences
- In-app **What's new** page (menu) plus one-time dismissible notice after a version change; notes bundled offline from CHANGELOG
- Behavioural mutmut kills for KDF/keyring/mask paths and MemoryEntry ISO timestamps; equivalent vs accepted_untested survivor lists
- Upgrade smoke on Ubuntu 24.04 / 25.10 / 26.04: previous release → this one with the real GNOME Keyring (history, masking, What's new checked after upgrade)
- Docker CI runner (`scripts/ci_docker.sh`): full local CI with only Docker on the host

### Changed

- Overall coverage floor target documented at **90%** (per-file floors still ratchet from measured coverage)
- Version 0.3.8 (unreleased packaging bump from 0.3.7)
