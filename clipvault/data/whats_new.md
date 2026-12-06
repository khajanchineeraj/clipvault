# What's new in ClipVault 0.3.9

0.3.8 was prepared but never published; its changes ship in 0.3.9, listed here together.

### Security

- Tray / D-Bus recent export never honors Always-show: secret text and image thumbs stay masked for session readers (also with auto-mask off); history-window reveal is UI-only. Exception: with **Show everything** on, nothing is masked, so the export carries readable text previews and image thumbs
- Always-show is a display override only: it no longer clears an item's sensitive classification, so switching back to Auto keeps a secret masked
- Remask, delete, and pin refresh the tray snapshot immediately so stale unmasked previews cannot linger
- Mutation testing (mutmut) is release / full `ci_local` / weekly only — not on PR or quick CI — with fail-closed survivor collection and source-identity allowlisting

### Fixed

- Damaged preferences are restored automatically from the last good copy (or defaults when there is none), and the window explains it in plain words with the date and time of the restored settings; the damaged file is kept as `config.json.corrupt-<time>`, once per distinct file
- What's new: an install whose first runs were headless (daemon or CLI only) and whose window first opens after an upgrade now shows the notice; the install marker records the installed version
- `release_local --skip-ci` keeps the validated `ci-artifacts.manifest` with the detail files, and never deletes a published report asset without proof from this run's manifest
- Local CI records the tree hashed before the run and fails `tree-stable` if files or HEAD change during unit tests, mutation testing or before the report
- Docker CI: the repo-access token reaches its check container on stdin (no host temp file), HEAD is read before the check, and `ci_local` records PASS only from the proof file that container writes
- Docker CI image works when the host GID belongs to an existing group (numeric ids in `chown`, `COPY --chown` and `setpriv`)
- JUnit converter reports `setUpClass` / `tearDownClass` / `setUpModule` / `tearDownModule` errors and skips, and checks only test methods against unittest's count
- UI action inventory: the fallback parser strips one pair of matching quotes, rejects an unclosed quote as PyYAML does, and skips comments; local callbacks passed to `connect()` (pause-recording durations, Cancel, confirm dialogs) must be inventoried; click tests need a tagged call to a GTK activation (text that only looks like one, e.g. in a string, does not count), not a handler call
- Settings: a huge number such as `1e309`, or JSON nested too deep to read, in `config.json` no longer stops ClipVault from starting (the number's key falls back to its default; too-deep JSON is treated as a damaged file); pressing OK on the restore banner hides only the restore you saw, so a later restore by another ClipVault process is still shown, even when saving that OK failed the first time; the banner appears as soon as a history or tray refresh restores settings, not only when the window is opened; settings that were themselves a reset to defaults are reported as defaults, not as settings saved on a date (also when another ClipVault process changed a setting meanwhile); each restore is its own notice, so two restores in a row are both shown; a restore without a backup copy resets every setting to its default; a normal start refreshes the backup copy under the settings lock, so it can never replace a newer save
- Local CI: only one `ci_local.sh` run at a time per checkout, so a second run cannot remove the first run's report files; a Flatpak build keeps its build state outside the checkout, so it no longer fails `tree-stable`; `tree-stable` fails when the tree cannot be hashed (for example an unreadable file) instead of comparing two empty hashes; the CI artifact manifest is written atomically and ends with `complete=1`, and `release_local` deletes a published report asset only on a complete manifest, read once from the copy staged with the CI report
- Memory-only eye/mask button persists `mask_override` on the live store (not a throwaway `to_dict()` copy); Auto-hidden icon/tooltip tracks temporary reveal
- Release asset refresh uploads files before notes that embed checksums; CI reports record the tested tree; optional junit/coverage/mutmut artifacts are staged across `dist/` wipe
- `release_local` forces full CI (clears quick mode) and rejects reused reports unless mutmut is PASS
- Fix-regression gate: full history fetch, empty-range OK, import/harness failures are not regression proof, opt-out requires a reason; each test module judged on its own and parent `scripts/` exported
- Installed-`.deb` matrix runs destructive tray/Preferences actions (panic, quit) last so later checks keep a live daemon
- Debian changelog weekday, line length and maintainer (lintian on sid)
- What's new: dismiss does not open the page; upgrade-only notice; Return-to-paste no longer steals Return from the What's new button, its Dismiss button or the extension banner
- Config saves are atomic (per-save temp file + replace) so interrupted writes cannot reset privacy defaults; concurrent daemon and CLI saves keep each other's settings
- A fresh install whose first launch was headless (e.g. a CLI command) no longer shows the upgrade notice later
- Setuptools / Flatpak package-data includes bundled `whats_new.md`
- CI gates no longer pass without evidence: mutmut runs in an isolated copy with a fresh cache, rejects timeouts/suspicious mutants and allowlists exact mutants only; fix-regression exports the full parent tree and counts only a failing test body as proof; the UI-action inventory covers every GUI handler bound as a method (`self._on_…`) by exact name, a smoke marker must tag an activation statement, and a unittest id must name an existing test; coverage floors enforce the 85% tier for every module; the JUnit report keeps every result and fails on a count mismatch; a release report's recorded Git tree must equal HEAD's tree (ignored files are not covered) and detail artifacts are bound by manifest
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
- Version 0.3.9 (includes the unpublished 0.3.8)
