# ClipVault — project index

Secure, offline clipboard history for Ubuntu/GNOME (Python 3.10+, GTK4/Libadwaita, SQLite + AES-256-GCM). GPL-3.0-or-later (current version: `pyproject.toml`).

## Non-negotiables (from CONTRIBUTING.md)
- No network code, ever. No AI/ML — secret detection is regex + entropy only.
- Everything on disk stays encrypted; sensitive items may be memory-only.
- Runtime deps come from apt (`python3-gi`, `python3-cryptography`, `python3-secretstorage`, `python3-argon2`). `install.sh` and the `.deb` must never pip-install.
- Conventional Commits (commitlint, `commitlint.config.cjs`); keep version in sync across files (`scripts/check_version_sync.py`).
- Hard-fail CI: no `|| true`, retries-until-green or silent skips. A `fix:` commit needs a regression test that fails on its parent (`scripts/check_fix_has_regression.py`); use `docs:`/`ci:`/`chore:` otherwise.
- Release gate is the full `ci_local.sh` (mutmut included) green on the exact HEAD.

## Entry points
| Command | Module |
|---|---|
| `clipvault` | `clipvault/cli.py:main` (also `./clipvault-cli`) |
| `clipvault-daemon` | `clipvault/daemon.py:main` (also `./clipvault-daemon`) |
| `clipvault-tray` | `clipvault/tray_helper.py:main` (separate GTK3 AppIndicator process) |

## Package map (`clipvault/`)
**Core / app**
- `daemon.py` — background daemon, single instance, wires monitors + storage + GUI
- `gui.py` — GTK4/Adw history popup (largest file, ~1260 lines)
- `preferences.py` — Preferences window
- `whats_new.py`, `whats_new_window.py` — offline What's new page + one-time upgrade notice (`data/whats_new.md`, bundled from CHANGELOG)
- `cli.py` — command-line interface
- `config.py` — `config.json` load/coerce; `paths.py` — XDG paths

**Capture**
- `compositor.py` — detect X11 / Wayland capabilities, pick a monitor
- `monitor.py` — base clipboard monitor (X11/GTK)
- `wayland_monitor.py` — `wl-paste --watch` for data-control compositors
- `gnome_monitor.py` — receives captures from the GNOME Shell extension (Mutter)
- `extension.py` — install/enable the Shell extension (`gnome-shell-extension/`)

**Security / storage**
- `crypto.py` — AES-GCM, key in GNOME Keyring or `0600` fallback file
- `storage.py` — encrypted SQLite history (dedupe, pin, search)
- `memory_store.py` — memory-only sensitive items
- `secrets.py` — secret detection + masking
- `lock.py` — app lock (PIN / PAM); `panic.py` — panic wipe
- `autoclear.py` — clear live clipboard after timeout; `incognito.py` — pause recording

**Desktop integration**
- `tray.py`, `tray_helper.py`, `tray_recent.py` — tray menu with last N clips
- `shortcuts.py` — GNOME keyboard shortcut via gsettings
- `autostart.py` — systemd user unit or XDG autostart
- `sandbox.py` — Flatpak/Snap detection and capability limits
- `icons.py`, `image_preview.py`, `desktop_cleanup.py`, `data/` (bundled SVGs, hicolor overlay)

## Other directories
- `tests/` — `unittest` suite, one `test_<module>.py` per module plus packaging/no-network/log-safety tests; `coverage_floors.toml`, `mutmut_equivalent_survivors.toml`, `ui_actions.yaml`
- `scripts/` — CI, smokes, build, release (`ci_local.sh`, `ci_docker.sh`, `run_unit_tests.sh`, `run_mutmut.sh`, `build_deb.sh`, `release_local.sh`, `smoke_*.sh`, `check_*.py` gates)
- `docker/ci/` — local CI runner image used by `scripts/ci_docker.sh`
- `fuzz/` — Atheris harnesses (secrets, crypto/storage, image, config) + seed corpus
- `debian/`, `flathub/`, `packaging/` (Flatpak manifest), `snap/` — distribution packaging
- `data/` — `.desktop`, metainfo, D-Bus service; `clipvault.service` — systemd user unit (`IPAddressDeny=any`)
- `docs/` — `TESTING.md`, `TESTS.md` (generated catalog), `test-plans/`, `RELEASING.md`, `DEBIAN.md`, `FLATHUB_SUBMISSION.md`, `SNAP_STORE.md`
- `.github/workflows/` — ci, test-suite, release, codeql, scorecard, semantic-pr, repo-access, mutmut (weekly)

## Commands
```bash
./scripts/ci_local.sh                          # full local matrix (release gate, incl. mutmut)
./scripts/ci_docker.sh                         # same, inside docker/ci (host needs only Docker)
CLIPVAULT_CI_QUICK=1 ./scripts/ci_local.sh     # skip mutmut (PR-style)
./scripts/run_unit_tests.sh                    # unit tests + coverage floor (.coveragerc)
./scripts/run_mutmut.sh                        # mutation testing on security modules (~6 min on 8 cores)
./scripts/run_mutmut.sh --changed origin/main  # only security modules changed since a ref
python3 -m unittest tests.test_storage -v      # one module
ruff check clipvault tests scripts && ruff format --check
bandit -r clipvault -ll
./scripts/run_fuzz.sh 15                       # fuzz, 15s per target
```

## Code notes
- Ruff: line length 100, rules E/F/I/B/UP/SIM. GTK modules ignore E402 because `gi.require_version()` must run before imports.
- Coverage tiers (`tests/coverage_floors.toml`): security 100% line+branch, core ≥90% line, ui ≥85% line; overall ≥92% line+branch (`.coveragerc` `fail_under`). Every module must be in one tier. Raise minimums by hand; lowering needs a stated reason in the PR. README marker must match the measured %.
- Mutmut survivors must be listed with a reason in `tests/mutmut_equivalent_survivors.toml`; kills must be behavioural, not source-literal.
- Regenerate `docs/TESTS.md` (`scripts/generate_tests_md.py`) and `data/whats_new.md` (`scripts/bundle_whats_new.py`) when tests or the CHANGELOG change.
