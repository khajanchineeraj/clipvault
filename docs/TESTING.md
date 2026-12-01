# Testing ClipVault

This document is the inventory of what we test, what was missing, and the
**hard-fail CI rules**. Any test/smoke/lint/coverage failure must fail CI and
must block a release.

## Hard-fail rules (non-negotiable)

1. **No `continue-on-error`** on any test, smoke, lint, or coverage job/step.
   The only allowed non-fatal step is **build provenance attestation** while
   the GitHub repo is private (Sigstore attestations are often unavailable
   there). Scorecard/CodeQL may keep their own documented soft-fail for
   private-repo limits; they are not release gates.
2. **No `|| true` around test or smoke assertions.** Cleanup/`cat` of logs on
   an already-failing path may use `|| true`; the assertion itself must not.
3. **Shell scripts use `set -euo pipefail`.**
4. **Fail if zero tests are collected** (`scripts/run_unit_tests.sh`).
5. **Unexpected skips are failures.** A skip is allowed only with an
   `EXPLICIT: <documented reason>` message. Env-dependent suites (Wayland,
   X11/GTK, installed `.deb`) **must run in CI**, not skip when the tool is
   missing — install the dependency in the job instead.
6. **Fail on any Python traceback** (or `PermissionError`) in smoke daemon
   logs.
7. **Release `needs:` the full CI test suite** on the tagged commit. The
   Release workflow calls the same reusable test suite; `publish` cannot run
   if any of those jobs fail.
8. **Coverage floor** (`.coveragerc` `fail_under`) fails the unit-test job
   when coverage drops. Do not lower the floor without updating this doc.

## Local full CI (preferred)

When GitHub Actions minutes are exhausted (or to avoid burning quota), run the
full suite on a Linux host/VM with Docker:

```bash
./scripts/ci_local.sh
```

This reproduces the reusable test suite: ruff, bandit, unit+coverage floor,
daemon/X11/Wayland/network smokes, reproducible `.deb`, installed-`.deb` in
`ubuntu:24.04` + `ubuntu:25.10` + `ubuntu:26.04` containers, `debian:sid` lintian+autopkgtest,
snap plugs unittest, and flatpak/snap **builds when the host tools exist**
(otherwise those build steps are `SKIP` with a reason). Any `FAIL` → nonzero
exit; prints a summary table.

Release without GHA:

```bash
./scripts/release_local.sh 0.3.6
```

GHA workflows are **workflow_dispatch-only** so pushes/tags do not auto-spend
minutes. Do not re-enable push triggers without checking the Actions quota.

`ci_local.sh` / `release_local.sh` also run `scripts/check_version_sync.py` so
README, man pages, AppStream, and related docs cannot ship a stale version.

## How to run locally

```bash
# Full suite (same gates as GHA test-suite.yml)
./scripts/ci_local.sh

# Unit + coverage only
./scripts/run_unit_tests.sh

# Daemon + GTK UI under Xvfb
./scripts/smoke_daemon.sh

# X11 clipboard capture (Gtk ClipboardMonitor)
./scripts/smoke_x11_clipboard.sh

# Wayland clipboard (headless Sway/wlroots + wl-clipboard)
# Ubuntu Weston's headless backend does not expose wl_seat; Sway does.
sudo apt install sway wl-clipboard
./scripts/smoke_wayland.sh

# Installed .deb as non-root user (needs Docker)
./scripts/smoke_installed_deb.sh ubuntu:24.04

# Offline / no IPv4/IPv6 (never skipped)
sudo apt install strace
./scripts/smoke_network_isolation.sh
# Enforcement: empty netns (userns, or sysctl+userns, or sudo unshare --net,
# or docker --network none) + strace -e connect,socket,sendto,sendmsg must show
# zero AF_INET/AF_INET6 lines. See “Network isolation enforcement” below.
```

## Coverage

- Tool: `coverage.py` via `scripts/run_unit_tests.sh`
- Config: `.coveragerc` (`source = clipvault`, `fail_under` floor)
- Omitted from the floor (still exercised by smoke):
  - `clipvault/gui.py`, `clipvault/preferences.py` — GTK widget trees
    (`scripts/smoke_ui.py`, installed-`.deb` smoke)
  - `clipvault/tray_helper.py` — separate Ayatana process (`tests/test_tray.py`
    covers degrade/spawn)

Raise `fail_under` when the measured total is comfortably above it.

## Gap inventory (pre → post 0.2.7 audit)

| Area | Before | After | How tested |
|------|--------|-------|------------|
| Unit suite size | ~133 methods | ≥185 methods | `unittest` + coverage |
| Line coverage (`clipvault/`, omit GUI) | ~34% full-source / ~62% imported-only | ≥58% (floor 52→58) | `coverage report --fail-under` |
| `config.py` | 0% | unit tests | `tests/test_config.py` |
| `cli.py` | ~11% | helpers + main | `tests/test_cli.py` |
| `wayland_monitor.py` | 0% / never in CI | unit + headless Sway smoke | `tests/test_wayland_monitor.py`, `smoke_wayland.sh` |
| `monitor.py` (X11/GTK) | 0% | unit + Xvfb smoke | `tests/test_monitor.py`, `smoke_x11_clipboard.sh` |
| Crypto / file keyring | partial | roundtrip + force-file | `tests/test_crypto_keyring.py` |
| Daemon lifecycle / PID / UI | smoke only, `show \|\| true` | hard-fail smoke + traceback gate | `smoke_daemon.sh` |
| Installed `.deb` | import broken (`ModuleNotFoundError`) | `PYTHONPATH=/usr/lib/clipvault`, text+image | `smoke_installed_deb.sh` |
| Network isolation | static AST only | `unshare --net` + strace | `smoke_network_isolation.sh`, `test_no_network.py` |
| Packaging | reproducible + lintian + flatpak/snap | unchanged, still hard-fail | CI jobs |
| Release gate | built assets without needing CI suite | `needs: [ci]` reusable suite | `release.yml` |

## CI jobs (reusable workflow)

`.github/workflows/test-suite.yml` is called from:

- `ci.yml` (push/PR to `main`)
- `release.yml` (tag `v*` / dry-run) — **`publish` needs this suite**

Jobs:

| Job | What |
|-----|------|
| `test` | ruff, bandit, unit+coverage, daemon smoke, X11 clipboard, Sway Wayland, network isolation, AppStream |
| `reproducible-deb` | bit-for-bit `.deb` |
| `installed-deb` | Ubuntu 24.04 + 25.10 + 26.04 container smoke (all required) |
| `debian` | `dpkg-buildpackage` + lintian + autopkgtest |
| `flatpak` / `flatpak-lint` / `snap` | sandbox packaging gates |

## Network isolation enforcement

`scripts/smoke_network_isolation.sh` is a hard-fail CI step. It is **not**
skipped when userns is blocked. Order of isolation backends:

1. `unshare --user --map-root-user --net` (unprivileged)
2. `sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0` then retry (1)
3. `sudo unshare --net` then `setpriv`/`runuser` back to the smoke UID
   (so the daemon is not root and `clipvault stop` works)
4. `docker run --network none …` (same probe inside the container)

If none of those work, the script exits non-zero — **never skipped**. Under
whatever backend succeeded, the daemon is started with:

`strace -f -e trace=connect,socket,sendto,sendmsg`

and the log must contain **no** `AF_INET` / `AF_INET6` events (AF_UNIX for
D-Bus is fine). An empty strace log is also a failure. Complement:
`tests/test_no_network.py` (static import/URL bans).

## Explicit skips

Do **not** use `unittest.skip*` / `pytest.mark.skip` for missing display,
Wayland, or packages. Install them in CI. If a skip is ever required, the
reason string **must** start with `EXPLICIT:` and be listed here with owner
approval.

*(None currently.)*

## Password auto-mask + Incognito (0.3.2)

| Area | How tested |
|------|------------|
| Heuristics table (PM hint, tokens, JWT/PEM/API, `sunshine`, passphrase, `htop`, URL/email/path/number) | `tests/test_secrets.py` (injectable dict/PATH) |
| Mask override always_show / always_mask | `tests/test_secrets.py` + storage `mask_override` column |
| Incognito timer 5/15/30/60 / until-off + expiry | `tests/test_incognito.py` (injectable clock) |
| Sticky incognito cleared on daemon start | installed-`.deb` smoke writes `incognito_mode=true` then relaunches |
| PM MIME capture on real clipboard | installed-`.deb` smoke: `scripts/set_clipboard_pm_hint.py` + daemon log / detector |

## Feature matrix (0.3.6)

| Feature | How tested |
|---------|------------|
| Theme-aware Clear / pin / mask / delete icons (light + dark) | `scripts/smoke_icon_contrast.py` (Xvfb, Adw FORCE_LIGHT/DARK, WCAG ≥ 3:1) |
| App icon + tray symbolic | `scripts/build_icon_theme.py` + packaged `hicolor` apps/status; desktop `Icon=` |
| GNOME Screenshot `image/png` (image wins over text URI) | `smoke_gnome_wayland_inner.py` `InjectClipboardImagePng` on installed `.deb` |
| Text capture still works after image | same GNOME Wayland smoke run |
| Esc closes popup; daemon stays up | `scripts/smoke_ui.py` (CAPTURE Escape + search focused) |
| Documented shortcuts Ctrl+P / Delete | `scripts/smoke_ui.py` |
| Version sync (no stale README/man/metainfo) | `scripts/check_version_sync.py` in `ci_local` + `release_local` |
| Image thumbnails + hover preview (in-memory) | `scripts/smoke_image_preview.py`; GNOME Wayland + installed-`.deb` after image/png inject |
| No plaintext image files in cache/tmp | `smoke_image_preview.py` scans `~/.cache` + `/tmp` |
| Tray recent 5 items + paste-recent | `scripts/smoke_tray_menu.py` (tray-recent + dbusmenu when SNI up) |
| Tray image item (GNOME AppIndicator) | Helper tries `Gtk.ImageMenuItem` with in-memory PNG (`icon-data`); on GNOME/dbusmenu panels that drop icons, falls back to `[Image W×H]` label and logs which path worked (`clipvault-tray: …`) |
| Tagline in About/Prefs/window, not tray | `scripts/smoke_tagline_ui.py` (About `comments`, Preferences About row, main footer; tray builder has no tagline) |
| Show everything (no masking) | `tests/test_tray_recent.py` + `tests/test_secrets.py`; Preferences confirmation; persists via `config.show_everything` |
| Tagline light/dark legibility | `smoke_tagline_ui.py` screenshots FORCE_LIGHT + FORCE_DARK |
| Pip cryptography ≥50.0.2 (OSV-clean) + hashed lock | `scripts/check_dep_vulns.sh` (`osv-scanner` + `pip-audit`); `.deb` keeps unversioned apt `python3-cryptography` |
| Atheris fuzz (secrets / crypto+storage / images / config) | `fuzz/*.py` + `fuzz/corpus/`; `scripts/run_fuzz.sh` (60s/target in `ci_local`); `tests/test_fuzz_regressions.py` |

| Installed `.deb` matrix | `ubuntu:24.04` + `25.10` + `26.04` (required) |

## Remaining gaps (accepted post-0.2.7; tracked here)

Inventory baseline (~133 tests) closed the highest-impact holes above.
Still thin / smoke-only — follow up without lowering the coverage floor:

| Area | Notes |
|------|--------|
| `daemon.py` unit | Lifecycle covered by smokes; session lock/suspend D-Bus signals untested in isolation |
| `gui.py` / `preferences.py` | Widget trees omitted from coverage floor; `smoke_ui.py` + installed-`.deb` |
| `tray_helper.py` | Separate process; spawn/degrade in `test_tray.py` only |
| Gnome Keyring path | CI forces file keyring; libsecret store/retrieve needs a real session |
| `auto_expire_days` pruning | Storage max/pin covered; expire-by-age path not |
| systemd hardening asserts | MDWE/`ReadWritePaths` checked; `IPAddressDeny` / address families not |
| PAM / system-auth lock | PIN path covered; system auth untested |
| scrypt lock fallback | argon2 preferred when installed; scrypt not forced in CI |

## Bugs found and fixed during this audit

| Bug | Symptom | Fix |
|-----|---------|-----|
| Installed smoke `import clipvault` | `ModuleNotFoundError` under bare `python3` | Set `PYTHONPATH=/usr/lib/clipvault` in installed smoke |
| Lintian `debian-changelog-line-too-long` | Debian job failed | Wrap `debian/changelog` entries |
| Soft-fail `clipvault show \|\| true` | Daemon/UI regressions could pass CI | Require `show`; fail on traceback |
| Icon theme mkdir under `/usr` | `PermissionError` for `.deb` users | Prebuilt theme; cache-only materialize (0.2.7) |
| GHA `unshare --user` blocked | Network smoke failed (`uid_map` EPERM) | Fall back to `sudo unshare --net` |
| Installed-deb `show` race | D-Bus name not owned yet after PID write | Wait for `NameHasOwner` before `show` |

## Related docs

- [CONTRIBUTING.md](../CONTRIBUTING.md) — contributor testing policy
- [RELEASING.md](RELEASING.md) — tag only after green CI
- [SECURITY.md](../SECURITY.md) — offline / encryption guarantees
