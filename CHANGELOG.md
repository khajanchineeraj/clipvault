# Changelog

All notable changes to ClipVault are documented in this file.

## [Unreleased]

### Fixed

- ClipVault captured nothing after you removed it with the README's uninstall steps and installed it again. Two things stopped it. The step that deletes ClipVault's folders left `clipvault.service` unable to start: systemd refuses a unit whose `ReadWritePaths=` folder is missing, so the daemon failed at every login. The service now creates its folders before it starts and skips any that are missing. And `gnome-extensions disable` put the Shell extension on GNOME's disabled list, which GNOME obeys even when the extension is also listed as enabled, so on GNOME Wayland capture stayed off and the app kept asking for a log out that did not help. The daemon now takes the extension off that list when it turns it on. A first install before the app ever ran could hit the first problem too

## [0.4.2] — 2026-12-14

### Fixed

- `uninstall.sh` no longer deletes your clipboard history while saying it was kept. It removed the whole `~/.local/share/clipvault` folder, which holds both the source install and the history. It now removes only the app's files and keeps history and settings; `./uninstall.sh --purge` also deletes history, settings, cache and the encryption key in your keyring. `--purge` deletes the files before the key, checks that no key is left (locked items included) and exits with an error saying so when it cannot confirm it. It keeps the key when the ClipVault Flatpak or Snap is installed, since they use it too, and refuses to run while the `.deb` is installed, since that shares the history, settings and key; without `--purge` it then removes only the source install's files and leaves the shared service, shortcut and extension alone. It also removes the per-user GNOME Shell extension copy (and turns the extension off), the AppStream metainfo file and the installer's autostart entry when `XDG_CONFIG_HOME` points elsewhere
- README's uninstall steps for the `.deb` now remove everything ClipVault leaves: the keyring key, settings and cache, the Shell extension, the shortcut, and the start-at-login link the package makes for every account. The history is deleted before the keyring key, and `autoremove` runs last so the key step still has its Python bindings. They also cover Flatpak and Snap, whose removal leaves the key in the desktop keyring. These steps clean up only the account that runs them, so on a shared computer the README has each account run them, with steps 1 and 2 done everywhere before the package is removed. The Snap step is the exception: it deletes ClipVault's history and settings in every account at once, with no backup, and the README warns about this

## [0.4.1] — 2026-12-14

### Fixed

- Auto-clear of items ClipVault pasted no longer risks wiping different content you copied just before the timeout. It now removes only its own paste (on Wayland by stopping the `wl-copy` process that serves it), and copying different content cancels the pending clear. Before, it read the clipboard and cleared it in two steps, so a copy made in between could be wiped. Sensitive text that another app copied, and a fresh copy of the same text, can still be cleared after a read of the clipboard, so that narrow window can remain for them (CV-28)
- Auto-clear now works on X11. Before, ClipVault could not read the clipboard back there, so it never cleared it (CV-28)
- Panic Wipe now stops ClipVault's own pending pastes before clearing the clipboard, so a paste still starting up cannot put an item back afterwards (CV-28)
- `clipvault stop` and `status` no longer lose the PID file of a daemon that starts while they run. The PID file was read and then written or deleted with no lock, so a daemon started in that moment (for example by D-Bus activation right after `stop`) had its PID file deleted, and `clipvault status` then said "not running" while it ran. The daemon's claim, its own cleanup and the CLI cleanup now share a file lock (`clipvault.pid.lock` next to the PID file), and a daemon's cleanup only deletes a PID file that names itself or a process that is gone. If the PID file is missing anyway, `clipvault stop` finds the running daemon through its D-Bus name and stops it instead of reporting success, and `clipvault status` reports it as running, with the same warning as before when it runs outside `clipvault.service`. Before acting on that process, ClipVault checks that it is a ClipVault daemon run by you and that it still owns the name, and signals it through a pidfd so a reused PID is never hit; `status` also says when it cannot tell whether the daemon runs inside `clipvault.service`; a daemon that exits on its own during `stop` counts as stopped. The fallback runtime directory in `/tmp` (used without `XDG_RUNTIME_DIR`) is refused if another user or a symlink holds its name, and a lock file that cannot be opened or locked no longer stops the daemon or `clipvault stop` (CV-18)

## [0.4.0] — 2026-12-12

### Removed

- The app lock (PIN / PAM) is gone: no lock screen, no lock, PIN or auto-lock settings in Preferences, and the tray always lists the recent clips. A `lock.json` left from earlier use kept ClipVault locked after an upgrade with no way in except deleting the file by hand. The daemon now tries to delete a leftover `lock.json` when it starts, so going back to an older version afterwards starts with its lock off. If the file cannot be deleted, the daemon logs a warning and leaves it; an older version would then start locked again until the file is removed by hand. Anyone at your unlocked desktop can open the history and change Preferences, so lock your screen when you step away; history stays encrypted on disk. The `python3-argon2` dependency, used only for the PIN, is dropped (CV-27)

### Fixed

- With auto-clear on, pasting a text item you marked sensitive (or a memory-only text item) from the popup or the tray now starts the auto-clear timer even when ClipVault finds no secret in its text. Images are not auto-cleared. Before, only items with a detected secret were cleared (CV-27)

## [0.3.11] — 2026-12-12

### Security

- Preferences no longer turns the app lock off without the PIN. Turning it off now asks for the current PIN or password, and wrong tries count toward the unlock lockout; a new PIN can only be set after that. While ClipVault is locked, Preferences (from the menu or the tray) shows the unlock screen instead of opening. A damaged `lock.json` now shows a "Turn lock off" button on the lock screen, since no PIN can be checked against it. Forgot the PIN: stop ClipVault (`clipvault stop`) and delete `lock.json` from the ClipVault settings folder (`$XDG_CONFIG_HOME/clipvault/`, by default `~/.config/clipvault/`). If `XDG_CONFIG_HOME` is set elsewhere, also delete `~/.config/clipvault/lock.json` if it exists, or it is copied back at start. For the Snap, the file is `~/snap/clipvault/current/.config/clipvault/lock.json`. The PIN dialog in Preferences names the exact files. Then start ClipVault again (CV-20)
- The tray menu no longer shows or pastes recent clips while ClipVault is locked. Before, after a screen lock, suspend or the idle auto-lock, the tray kept listing the last clips until the next copy, and clicking one pasted it, masked items included; after an unlock it kept saying "Unlock to see history". The tray now updates on every lock and unlock, and a tray paste while locked shows the unlock screen instead (CV-25)
- The daemon now runs inside `clipvault.service`, with its network sandbox (`IPAddressDeny=any`, `RestrictAddressFamilies=AF_UNIX`), in more cases. `clipvault launch` starts it through the user unit when the unit exists, and starts it directly only as a fallback, with a warning. At login, the autostart entry (now `clipvault launch --autostart`) starts the daemon through the unit when the unit is installed, so it no longer races it, and it never opens the popup; older per-user entries are updated the next time `clipvault launch` runs (only their command changes). It honours "Start at login" being off. `clipvault status` says when the running daemon is outside the unit. Starting from the app grid or Super+V while the daemon is stopped still starts it outside the unit (D-Bus activation) (CV-17)

### Fixed

- The `.deb` build no longer depends on the builder's umask. It copied file modes from the clone, so a rebuild on a machine with umask 002 had group-writable files and a different SHA-256 from the release. Every file is now 0644 (launchers and `postinst` 0755), and the reproducible-build check builds one copy from a group-writable clone. To reproduce 0.3.10 or older, run `umask 022` before the build (CV-24)
- A second daemon that finds one already running now exits with status 3, which the user unit treats as a clean exit. Before, the unit restarted every 5 seconds while a daemon started outside it kept running (CV-17)

## [0.3.10] — 2026-12-10

### Security

- Image previews now decode only PNG, JPEG, GIF, WebP and SVG, recognised by their first bytes; other data gets no preview. A 5-byte JPEG XL header copied as an image could make the system's JPEG XL decoder run forever (found by the new GitHub fuzz job, CV-13)

### Fixed

- Turning on GNOME's "Use Extensions" switch while ClipVault is running now enables the ClipVault extension straight away, without restarting ClipVault; the "extensions are turned off" banner goes away, and the "log out and back in" banner clears once GNOME Shell has loaded the extension. The banner now says the ClipVault switch alone has no effect while "Use Extensions" is off, and no longer asks you to log out (CV-9, CV-10)
- The "extensions are turned off" banner now points to the Extensions app and its "Use Extensions" switch (or a `gsettings` command when the app is not installed); it is shown once more even if the old banner was dismissed; it named a Settings → Extensions page that Ubuntu's GNOME Settings does not have
- Settings: a setting change whose save failed is no longer copied into the backup copy (`config.json.last-good`) by a later reload; the copy holds only saved settings
- Lock screen: Backspace, Delete and Enter now reach the PIN field; the history shortcuts no longer catch them while ClipVault is locked, so Enter unlocks (CV-15)
- Lock screen: wrong PINs now lock the entry for 30 seconds, then 2 minutes, then 5 minutes for each later lockout, instead of a fixed 5 minutes; a correct PIN resets this. While locked out, the PIN field and Unlock button are disabled and the time left counts down live. The lockout is still kept in memory only (CV-15)
- Lock screen: a damaged or unreadable lock settings file (`lock.json`) now keeps ClipVault locked instead of turning the lock off. The lock screen says "Lock settings are damaged. Turn the lock off in Preferences and set a new PIN." `lock.json` is now written in one step, so a failed save (for example a full disk) leaves the previous file intact (CV-15)
- Backspace in the history search box edits the search again; it removed the selected clip (CV-15)
- The systemd user service (`clipvault.service`) starts again on systemd 259 (Ubuntu 26.04). It stopped with "Failed to drop capabilities" and restarted forever; one hardening setting is replaced by its parts that a user service may apply, and the service now gives up after 5 failed starts in 2 minutes (CV-16)
- The lock settings file (`lock.json`) now follows `XDG_CONFIG_HOME` (when the new location has no readable `lock.json`, the one in `~/.config/clipvault` is carried over, so an enabled lock stays on), and the test and mutation-testing runs use a throwaway home folder, so they can no longer write a test `lock.json` into your real settings (CV-15)
- UI action inventory check: PyYAML (`python3-yaml`) is now required, with a clear error when it is missing, instead of a fallback parser that could read a malformed value differently; a click test whose only "activation" is text inside a string is rejected (now tested for unittest ids too)

### Changed

- Releases are built and published by GitHub Actions. The `.deb` and `SHA256SUMS` carry GitHub build provenance attestations; verify them with `gh attestation verify` (see the README)

## [0.3.9] — 2026-12-06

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

## [0.3.7] — 2026-12-01

### Added

- Conventional Commits via commitlint + pre-commit `commit-msg` hook; semantic PR title workflow
- Repository access guard (`scripts/check_repo_access.py`) in `ci_local` (CI tooling network only)
- `docs/TESTING.md` rewrite; `ci_local` markdown/JUnit summary attached to releases
- README coverage percent synced by `scripts/check_coverage_readme.py`

### Changed

- Version bump to 0.3.7

## [0.3.6] — 2026-12-01

### Security

- Pip / Snap / Flatpak floor for **cryptography** raised to **>=50.0.2** (OSV-clean; `requirements.lock` with hashes)
- `.deb` still Depends on unversioned **python3-cryptography** (Ubuntu apt 41.x + security backports)
- `ci_local` **dep-vulns** gate (`osv-scanner` + `pip-audit` on declared deps)

### Added

- **Atheris** fuzz targets under `fuzz/` (secrets, crypto/storage, images, config) with seed corpus; time-boxed in `ci_local`
- Hardening from fuzzing: UTF-8 decrypt errors as `ValueError`, huge image dimension reject, config type coercion

### Tests

- `tests/test_fuzz_regressions.py`; `scripts/run_fuzz.sh`; `scripts/check_dep_vulns.sh`
- X11 clipboard smoke: capture via external `xclip` only (no paste-back race); readiness via Gdk/X callbacks + `xdpyinfo`; image capture latency budget (not a perf bug — ownership race)

## [0.3.5] — 2026-12-01

### Added

- Tray menu lists the **last 5 clipboard items** (text truncated; images as thumbnails or `[Image W×H]`); click pastes back; updates live
- Preferences **Show everything (no masking)** (off by default; one-time confirmation; overrides Always-mask)
- Privacy tagline **Encrypted · Offline · No AI** in About, Preferences, and the main window footer (removed from the tray menu)

### Tests

- `smoke_tray_menu.py` (tray-recent action + dbusmenu when SNI is available)
- `smoke_tagline_ui.py`; `tests/test_tray_recent.py`

## [0.3.4] — 2026-12-01

### Added

- **Image thumbnails** in history rows (Gtk.Picture from decrypted bytes in memory only; never written plaintext to disk/cache)
- Larger image preview popover on hover/select; aspect ratio preserved with max-edge scaling
- Image entries respect Always mask / marked-sensitive hiding; paste still restores the original image

### Tests

- `smoke_image_preview.py` + GNOME/installed-`.deb` path: Picture dimensions, light/dark screenshots, no plaintext image files under `~/.cache` or `/tmp`
- `tests/test_image_preview.py` for in-memory decode/scale

## [0.3.3] — 2026-12-01

### Fixed

- **Dark-theme UI icons**: Clear / pin / auto-mask / delete use theme `*-symbolic` names (GTK/libadwaita recolor) instead of solid `#2e3436` pixbufs
- **GNOME Screenshot images**: Shell extension prefers `image/png` (and other image MIME) over `get_text`, matching the X11 monitor — screenshots that also offer a text URI are captured as images
- **Esc closes the history popup** even when search is focused (CAPTURE-phase key + ShortcutController); daemon stays running

### Changed

- New full-color app icon (`io.github.khajanchineeraj.ClipVault`) and monochrome tray symbolic (`clipvault-symbolic`)
- Release/CI **version-sync gate**: user-facing docs and metadata must match `pyproject.toml`

### Tests

- Icon contrast smoke under Xvfb (light + dark Adw schemes, WCAG ≥ 3:1)
- GNOME Wayland installed-`.deb` smoke: `InjectClipboardImagePng` (image+text offer) + text still works after
- Esc / documented shortcut smoke in `smoke_ui.py`

## [0.3.2] — 2026-12-01

### Changed

- **Password auto-mask heuristics**: lean toward masking; strong signals (password-manager MIME hint, mixed-charset tokens, API key prefixes, JWT, PEM) always win; dictionary words / PATH commands / URLs / emails / paths / plain numbers / whitespace stay unmasked unless a strong signal applies
- Password-manager clipboard offers are **captured and masked** by default (opt-in skip remains in Preferences); GNOME Shell extension preserves `x-kde-passwordManagerHint`
- Per-item **Always show / Always mask** override persisted with the encrypted history entry
- **Incognito timer**: choose 5/15/30/60 minutes or until off; remaining time in the window and tray; auto-off at expiry; cleared on logout/daemon restart

### Packaging

- Recommends `wamerican | wordlist` for local dictionary checks (graceful if missing)

### Docs

- README Requirements: supported/tested Ubuntu **24.04 LTS**, **25.10**, and **26.04 LTS** (GNOME Wayland + X11); installed `.deb` non-root smoke on all three via `ci_local.sh`

## [0.3.1] — 2026-12-01

### Fixed

- **Tray icon missing on installed .deb**: spawn `clipvault-tray` (sys.path baked in) or `python -m clipvault.tray_helper` with `PYTHONPATH=/usr/lib/clipvault`; non-zero helper exits go to the journal and `clipvault status`
- Installed-.deb smoke asserts tray helper stays alive, registers a StatusNotifierItem with a real watcher, and `tray-helper.log` has no `ModuleNotFoundError`

## [0.3.0] — 2026-11-30

### Changed

- **Zero manual setup on GNOME Wayland**: .deb ships the Shell extension system-wide; daemon auto-enables it via Gio.Settings (no clobber); one-time in-app banner asks for a single log out/in when needed
- **Start at login on by default**: `systemctl --global enable` + user preset in postinst (Preferences can still disable)

### Fixed

- Fresh installs no longer require `clipvault extension install` or terminal enable steps

## [0.2.9] — 2026-11-30

### Fixed

- **GNOME Wayland clipboard empty**: Mutter has no wlr/ext-data-control — ship Shell extension `clipvault@khajanchineeraj.github.io` (Meta.Selection → D-Bus capture); live UI refresh on new items; systemd `ReadWritePaths` allows installing/enabling the extension + dconf
- **Launcher click did nothing**: DBusActivatable ignored Exec and failed on SystemdService= — D-Bus `.service` now only `Exec=/usr/bin/clipvault-daemon`; absolute `Exec=/usr/bin/clipvault launch`; StartupNotify=false; launch spawns daemon in a new session
- **`clipvault start` while already running**: claim the PID lock before keyring/monitor/tray side effects; tray helper is not spawned until the lock is held, and any helper is killed on conflict
- systemd user unit WantedBy=graphical-session.target + import WAYLAND_DISPLAY / session bus

### Added

- `clipvault extension install|status`; GNOME Wayland smoke (gtk-launch, Application.Activate, Shell clipboard pipeline, SNI)
- Extension D-Bus `InjectClipboardText` for headless capture-path smoke when the seat has no keyboard

## [0.2.8] — 2026-11-30

### Fixed

- App-grid launcher now starts the daemon if needed and shows the popup (`clipvault launch`; `.desktop` `Exec=` + D-Bus service file)
- Duplicate ClipVault icons: stop shipping `clipvault.desktop` symlink next to `io.github.khajanchineeraj.ClipVault.desktop`; remove it in `postinst` and on first daemon start under `~/.local`
- Tray icon missing on Ubuntu GNOME: use absolute SVG + `set_icon_theme_path`, log tray-helper stderr, keep `gir1.2-ayatanaappindicator3-0.1` in Depends
- Autostart helper entries use `NoDisplay=true` so they never appear in the launcher

### Added

- Preferences toggle **Start at login** + CLI `clipvault autostart on|off|status` (systemd user unit when present, else XDG autostart)
- D-Bus activation service `io.github.khajanchineeraj.ClipVault.service`
- Tests: desktop dedupe, autostart round-trip, launch-starts-daemon, mock StatusNotifierWatcher SNI registration (`scripts/smoke_sni.sh`)

## [0.2.7] — 2026-11-30

### Fixed

- Daemon GUI crashed on activate: `icons.install_icon_theme()` called `mkdir` under the read-only package tree (`/usr/lib/clipvault/.../icon-theme`)
- Ship a prebuilt hicolor overlay at build time; runtime only registers search paths (cache fallback under `$XDG_CACHE_HOME/clipvault` if needed); icon setup failures log a warning and continue
- systemd user unit allows `%h/.cache/clipvault` for the icon-theme cache fallback
- Installed-`.deb` smoke: set `PYTHONPATH=/usr/lib/clipvault` so bare `import clipvault` works
- Lintian `debian-changelog-line-too-long` on 0.2.7 changelog entries
- Daemon smoke no longer soft-fails `clipvault show`; fails on tracebacks in logs
- X11/GTK monitor: prefer `image/*` clipboard MIME and reject PNG-looking “text” so images are not stored as text
- `clipvault status`/`stop` no longer crash when `systemctl` is missing (minimal containers)
- Local CI/release without GitHub Actions: `scripts/ci_local.sh`, `scripts/release_local.sh`

### Added

- `scripts/build_icon_theme.py` used by deb / debian / Flatpak / Snap builds
- CI job installs the real `.deb` into clean Ubuntu containers as a non-root user and exercises `clipvault start` / `show` / clipboard capture / `stop`
- `docs/TESTING.md` gap inventory + hard-fail CI rules; coverage.py floor (`.coveragerc`)
- Expanded unit tests (config, CLI, Wayland monitor, GTK monitor, crypto/keyring)
- CI smokes: X11 clipboard, headless Sway Wayland, network isolation (`unshare --net` + strace)
- Reusable `test-suite.yml`; Release workflow `needs:` the suite before publish (attestation may soft-fail on private repos)

## [0.2.6] — 2026-11-30

### Fixed

- Daemon crashed immediately on start: `GLib.getpid()` does not exist in PyGObject — use `os.getpid()`
- Write the PID file atomically under `$XDG_RUNTIME_DIR/clipvault.pid` with mode `0600` (legacy `~/.local/share/clipvault/daemon.pid` cleaned up)
- Closing/hiding the popup no longer stops the daemon (`set_hide_on_close` + `app.hold()`)
- GTK4 image capture used a wrong `Gdk.Texture.download()` call; now uses `save_to_png_bytes()`
- Wayland monitor treated clipboard as line-oriented text (broke multiline); re-fetch full content on each change
- `clipvault stop`/`status` no longer claim a systemd stop succeeded when nothing was running; handle stale PID files
- systemd user unit: remove `MemoryDenyWriteExecute` (breaks CPython); allow writes to `%t` (`XDG_RUNTIME_DIR`)

### Added

- CI smoke test: real daemon under Xvfb + `dbus-run-session` for ~10s, then `status`/`show`/`stop`
- `CLIPVAULT_FORCE_FILE_KEYRING=1` for headless/CI key storage without interactive prompts

## [0.2.5] — 2026-11-30

### Release

- First complete release with correctly named assets (`clipvault_0.2.5_all.deb`, matching `.flatpak` / `.snap`)
- Official Debian source packaging under `debian/` (UNRELEASED `0.2.5-1`) plus sid CI (lintian, autopkgtest)
- Doc wording cleanup (plain privacy / limitation headings)
- Release workflow dry-run support for iterating builds on `main` before tagging

### Earlier 0.2.x tags

The **v0.2.0–v0.2.3** tags were incomplete packaging iterations (Flatpak/Snap/lint fixes). **v0.2.4** published a correctly signed but **misnamed** `.deb` (`clipvault_0.2.1_all.deb` from a stale hardcoded version in `scripts/build_deb.sh`). Prefer **v0.2.5**. Those older GitHub Releases are marked pre-release and kept for history.

## [0.2.4] — 2026-11-30

### Packaging fixes

- Move `flatpak-builder-lint` to a separate runner-host job using `ghcr.io/flathub/flatpak-builder-lint` (Flatpak build container has no Docker CLI and insufficient disk for `org.flatpak.Builder`)
- `scripts/build_deb.sh` later fixed to read version from `pyproject.toml` (this tag’s published `.deb` was still misnamed `clipvault_0.2.1_all.deb`)

## [0.2.3] — 2026-11-30

### Packaging fixes

- CI/Release: after the Flatpak network probe, free GNOME Sdk disk (or use `ghcr.io/flathub/flatpak-builder-lint`) so lint no longer fails with “Delta requires 1.7 GB free space”

## [0.2.2] — 2026-11-30

### Packaging fixes

- Flatpak: GNOME **51** runtime (48 is EOL for Flathub lint); drop automatic `--own-name` / portal `--talk-name` finish-args that fail `flatpak-builder-lint`
- CI: local lint exception for `appid-url-not-reachable` while the GitHub repo is private; network probe runs before lint
- Snap release: skip `cp` when the packed filename already matches `clipvault_${VERSION}_amd64.snap`

## [0.2.1] — 2026-11-30

### Packaging fixes

- Constrain setuptools package discovery to `clipvault*` (Flatpak `pip install .` no longer picks up `snap/`/`data/`/`flathub/`)
- Snap build: replace `python` plugin with `dump` + Ubuntu stage-packages to avoid gnome-extension pip/venv conflict

## [0.2.0] — 2026-11-30

### Packaging / sandbox

- **Flatpak** (`packaging/flatpak/…`): GNOME runtime, **no** `--share=network`; portals for secrets, tray StatusNotifier, Background autostart; offline Python wheels (sha256); AppStream metainfo with screenshots/OARS/branding/developer id; CI build + `flatpak-builder-lint` + in-sandbox TCP connect proof
- **Snap** (`snap/snapcraft.yaml`): strict confinement, **no** `network` / `network-bind` plugs; CI build + plugs check
- **Flathub / Snap Store docs**: `flathub/`, `docs/FLATHUB_SUBMISSION.md`, `docs/SNAP_STORE.md`
- **App adaptations**: detect Flatpak/Snap; skip gsettings shortcut writes; Background portal request on Flatpak; wl-paste probe with GTK fallback; tray/keyring degrade with clear logs
- Release assets now include signed/checksummed `.flatpak` and `.snap` alongside the `.deb`

### Limits

- CI checks packaging constraints and the Flatpak network block; it does **not** exercise tray, `wl-paste --watch`, portal UIs, or keyring prompts on a real GNOME Wayland desktop
- systemd `IPAddressDeny=any` applies to `.deb`/source installs only; sandboxes enforce offline themselves

## [0.1.1] — 2026-11-30

### Security / trust (releases)

- Reproducible `.deb` builds (`SOURCE_DATE_EPOCH`, normalized metadata, deterministic gzip)
- CI job builds the package twice under different TZ/umask/locale and compares SHA-256
- Release assets: `SHA256SUMS`, keyless Sigstore cosign bundles (`.sigstore`), GitHub build provenance attestations (best-effort on private repos)
- README **Verify your download** with `sha256sum`, `cosign verify-blob`, `gh attestation verify`, and local rebuild instructions

### Security / trust (repo)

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
