# Testing ClipVault (0.3.9)

How ClipVault is tested, what each gate proves, and how to run everything.

**Hard-fail CI.** Any required test/smoke/lint/coverage/security failure must
fail CI. No `continue-on-error`, no “warn and proceed,” no retries-until-green.

## Run everything

```bash
./scripts/ci_local.sh                 # full suite (includes mutmut)
CLIPVAULT_CI_QUICK=1 ./scripts/ci_local.sh   # PR-style: skips mutmut
```

Full `ci_local` is the release gate (same intent as the reusable GitHub Actions
test suite **plus** mutation testing). On GitHub, `ci.yml` runs that test suite
(without mutmut) on every pull request to `main` and every push to `main`. Exit 0 only when every **required**
step passes. Optional host tools (flatpak-builder, snapcraft) may `SKIP`.
`CLIPVAULT_CI_QUICK=1` skips mutmut for day-to-day / PR-style checks; mutation
testing is full-ci and major/minor releases only (see below).

### Run everything in Docker (no host packages)

```bash
./scripts/ci_docker.sh                         # full suite (includes mutmut)
CLIPVAULT_CI_QUICK=1 ./scripts/ci_docker.sh    # PR-style: skips mutmut
```

Builds `docker/ci/Dockerfile` (Ubuntu 24.04 pinned by digest, same apt set as
the GitHub test suite plus GNOME Shell, sway and Debian build tools) and runs
`ci_local.sh` in it as an unprivileged `ci` user with your uid. The host needs
only Docker: no apt installs, no sudo, no pip. Steps that use `sudo` (GNOME
Wayland smoke installs the `.deb`) do so inside the throwaway container.

The container is `--privileged` and mounts the host Docker socket (nested
installed-`.deb`, debian-sid and network-isolation steps run sibling
containers), so it is host-root equivalent — dev machines only. The repo,
its git common dir and `/tmp` are mounted at their host paths so nested
`docker run -v` paths resolve. `CLIPVAULT_CI_QUICK`,
`CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS`, `CLIPVAULT_FUZZ_SECONDS`, `CLIPVAULT_UPGRADE_FROM` and
`CLIPVAULT_REPO_ACCESS_TOKEN` are forwarded by name only.

After a green run, release-oriented artifacts under `dist/` include:

| Artifact | Role |
|----------|------|
| `ci-report.md` / `ci-report.junit.xml` | High-level step summary (commit + **git tree** hash, run id, PASS/FAIL) |
| `unit-tests.junit.xml` | Per-test unittest detail |
| `coverage.xml` / `coverage.txt` | Coverage measurement used for the floor |

`scripts/release_local.sh` attaches these to the GitHub Release when present.
The high-level report’s **Tree** field is the working tree hashed when the run
**starts** (a temporary index: tracked changes plus untracked, non-ignored
files; the real index is not touched), so a PASS pair is tied to the files that
were tested. It is still not a full content-addressed package input set — see
“Known limits” below.

### `tree-stable` gate

- **Checkpoints:** `ci_local.sh` re-hashes the working tree and re-reads
  `HEAD` after unit tests + coverage, after mutation testing (full runs only),
  and at report time.
- **Fails when:** `HEAD` moved, any file changed, was added or removed, or a
  hash could not be computed at the start or at a checkpoint (for example an
  unreadable, non-ignored file). The FAIL detail names the first checkpoint
  that saw it (`… (tree hash unavailable)` for the last case). The report then
  carries no **Tree** value.
- **Scope:** the gate compares snapshots, so it only sees a change that is
  still there at a checkpoint. An edit made and reverted between two
  checkpoints is not detected, even if a step in that window (mutmut, the
  `.deb` build) read it. It is a guard against accidental edits, not proof
  that no file changed during the run.
- **One run per checkout:** `ci_local.sh` refuses to start while another run
  holds `<git dir>/clipvault-ci.lock` in the same checkout, because a second
  run would delete the first run's `dist/` detail files before its manifest is
  written. Separate git worktrees each have their own lock.
- **Recovery:** do not edit, switch branches or commit in this checkout while
  CI runs (use a separate worktree for other work). Fix unreadable files
  (`git status`, check permissions), then rerun the whole suite. A partial
  rerun cannot turn a drifted run into evidence.

`docs/TESTS.md` is generated from test docstrings
(`python3 scripts/generate_tests_md.py`). CI runs `--check` and **fails** if
stale.

## Test groups (what each proves)

### Version sync

- **Command:** `python3 ./scripts/check_version_sync.py`
- **Proves:** README, man pages, AppStream, changelog, and `pyproject.toml` all
  agree on the current version (no stale `0.x.y` in install docs).

### Dependency vulnerabilities (pip-audit / OSV)

- **Command:** `./scripts/check_dep_vulns.sh`
- **Proves:** Declared pip deps (`requirements.lock` / `requirements.txt`) have
  no known OSV issues; cryptography floor stays OSV-clean. The `.deb` still
  Depends on unversioned apt `python3-cryptography`.

### Lint (ruff + bandit)

- **Commands:** `ruff check`, `ruff format --check`, `bandit -r clipvault -ll`
- **Proves:** Style/correctness gates and medium+ security lint findings are
  clean for packaged Python.

### Unit tests + coverage

- **Command:** `./scripts/run_unit_tests.sh`
- **Proves:** The `tests/` suite passes; coverage for `clipvault/` (unit tests
  plus Xvfb GUI smokes) meets the `.coveragerc` `fail_under` gate. Unexpected
  skips fail the job.
- **README figure:** `<!-- COVERAGE_PCT:NN -->` must match measured total
  (`scripts/check_coverage_readme.py`).

### Atheris fuzzing

- **Command:** `./scripts/run_fuzz.sh` (default 60s per target)
- **Proves:** Secrets/masking, crypto decrypt + history rows, image bytes, and
  config parse do not crash/hang on malformed input. Dev-only (not in `.deb`).
  Corpus stays out of the packaging tree.

### Daemon / tray / clipboard smokes

| Step | Proves |
|------|--------|
| `daemon-smoke` | Daemon starts, D-Bus API, panic wipe, image preview paths |
| `sni-tray` | StatusNotifierItem / tray helper registration |
| `x11-clipboard` | Real Gdk clipboard capture under Xvfb (callback readiness; no paste-back race) |
| `wayland-clipboard` | `wl-paste`/`wl-copy` monitor path |
| `gnome-wayland` | GNOME/Mutter-oriented clipboard helper smoke |

### Network isolation (strace)

- **Command:** `./scripts/smoke_network_isolation.sh`
- **Proves:** Under the systemd-style deny path / smoke harness, the daemon does
  not open network sockets (strace-based). The **application** stays offline;
  only CI tooling may use the network (dep-vuln scanners, repo-access guard).

### AppStream + reproducible `.deb` + desktop entries

- **Proves:** Metainfo validates; two back-to-back `.deb` builds match; the
  package exposes a single visible launcher and cleans legacy desktop files.

### Installed-`.deb` matrix (non-root)

- **Command:** `./scripts/smoke_installed_deb.sh ubuntu:24.04` (also `25.10`, `26.04`)
- **Proves:** The built package installs and smokes as a **non-root** user under
  Xvfb + `dbus-run-session` in clean Ubuntu containers. All three images are
  required; none may be skipped when Docker is available. Destructive tray /
  Preferences actions (panic, quit) run last, and tray quit must stop the daemon.

### Upgrade matrix (previous release → HEAD, real GNOME Keyring)

- **Command:** `./scripts/smoke_upgrade_deb.sh ubuntu:24.04` (also `25.10`, `26.04`;
  optional second arg = previous tag, default: the highest `vX.Y.Z` tag older
  than the current version; the Debian versions must compare as an upgrade)
- **Proves:** The previous release `.deb` (built from its own tag) installs and
  captures clips as a non-root user with an unlocked GNOME Keyring and **no**
  `CLIPVAULT_FORCE_FILE_KEYRING`; `apt install` of the HEAD `.deb` upgrades in
  place; afterwards the key still comes from the keyring (no `.keyfile`),
  pre-upgrade history decrypts, the password-like clip is still detected for
  masking, and the What's new notice is pending once and gone after dismiss.
- **Not covered:** a real logged-in desktop — see the manual check in
  [RELEASING.md](RELEASING.md).

### Debian sid (lintian + autopkgtest)

- **Proves:** `dpkg-buildpackage` + lintian (`--fail-on error,warning`) +
  autopkgtest succeed on `debian:sid` from a clean git archive of HEAD.

### Packaging sandboxes

- **Proves:** Flatpak manifest exists (full builder optional); Snap plugs stay
  strict / no network (unit test; `snapcraft pack` optional).

### Conventional commits (commitlint)

- **Command:** `./scripts/check_commitlint.sh`
- **Proves:** Every commit since the previous `v*` release tag matches
  [Conventional Commits](https://www.conventionalcommits.org/) via commitlint +
  `@commitlint/config-conventional`. Hard-fail on bad messages.
- **Local hook:** `pre-commit install --hook-type commit-msg` (see CONTRIBUTING).
- **PR CI:** `.github/workflows/semantic-pr.yml` checks the PR title
  (`amannn/action-semantic-pull-request`, SHA-pinned) and commitlint on the PR
  range.

### Repository access guard

- **Command:** `CLIPVAULT_REPO_ACCESS_TOKEN=… python3 ./scripts/check_repo_access.py`
- **Proves (live GitHub API, fully paginated listings):** only
  `khajanchineeraj` has push/maintain/admin; `protect-main` is active on
  `~DEFAULT_BRANCH` (default branch not excluded, including glob exclude
  patterns) with an **explicitly returned** empty `bypass_actors` list
  (missing/null `bypass_actors` fails closed — never treated as empty;
  Integration/app bypass actors also fail) and the required rule types
  (deletion / non_fast_forward / pull_request / required_linear_history); no
  writable deploy keys (`read_only` must be present; omitted fails closed); no
  pending invitations.
- **Apps / installations:** there is **no** PAT-accessible REST endpoint that
  lists apps installed on a repository (`GET /repos/.../installations` is not a
  real endpoint; no user-scoped `/user/installations` inventory is used either).
  The guard does **not** call any installations inventory API. It fails closed
  unless the ruleset check confirmed zero `bypass_actors`; with that proof, no
  installed app can push to or delete the default branch without a pull request.
  A `pull_request` rule does **not** by itself prove required approving reviews.
  **Fails** if no token, the API errors, or `bypass_actors` is omitted/non-empty
  — never skips.
- **GitHub Actions (required live proof):** workflow
  `.github/workflows/repo-access.yml`, job name exactly **`repo access (live)`**
  (use that string in the branch protection / ruleset required-status-check
  list). Triggers: `pull_request` → `main`, `push` → `main`,
  `workflow_dispatch`, and a daily `schedule`. Permissions: `contents: read`
  only. Actions are SHA-pinned. The owner admin-read PAT is the repo Actions
  secret `CLIPVAULT_REPO_ACCESS_TOKEN`, injected **only** on the check step
  (Actions `GITHUB_TOKEN` cleared on that step so the checker cannot fall back
  to it). Empty secret → **FAIL** (fail closed), including fork PRs. No
  retries.
- **Local `ci_local`:** may set `CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS=1` to record
  an explicit SKIP when no owner PAT is on the host. `ci_local.sh` still unsets
  `CLIPVAULT_REPO_ACCESS_TOKEN` / `GITHUB_TOKEN` / `GH_TOKEN` from the suite
  environment and injects a token into that one child only when present. The
  checker never silently passes.
- **Release gate:** `scripts/release_local.sh` keeps running the full local
  suite (including docker `.deb` tests) and **allows** local `repo-access`
  SKIP. It **refuses to publish** unless the newest GitHub check-run named
  `repo access (live)` on the exact release commit SHA has
  `status=completed` and `conclusion=success` (queried via
  `GET /repos/khajanchineeraj/clipvault/commits/<sha>/check-runs`, paginated;
  missing / pending / non-success → fail closed). The check-run id and URL are
  written into the CI report attached to the release
  (`scripts/require_repo_access_check.py`).
- **Release asset cleanup:** when a tag's release already exists,
  `release_local.sh` deletes a published CI evidence asset (`ci-report.*`,
  `unit-tests.junit.xml`, `coverage.*`, `mutmut-survivors.txt`,
  `mutmut.stdout`) only if this run's `ci-artifacts.manifest` (the private
  copy staged with the CI report, read once, with matching run id and commit
  and ending with `complete=1`) does not list the file. A failed read is never
  taken as proof. `ci_local.sh` writes the manifest to a temp file and renames it only
  after that last line, so an interrupted run never counts as proof. With no such manifest,
  or when the manifest still lists the file, the asset is kept and the log says
  `Keeping published <name> (no local proof that this run dropped it)`, even if
  this upload set leaves it out. On a release retry, a kept asset is therefore
  normal. Delete it by hand only after checking it is really obsolete.
- **Credential (Actions):** owner fine-grained PAT with enough Administration /
  ruleset visibility for GitHub to **return** `bypass_actors` (missing field →
  fail closed). Prefer Administration: **Read and write** on this repo.
- **CI tooling only.** The ClipVault app itself must not use the network.
- **Known limits (v0.3.7 CodeRabbit advisories — addressed or documented):**
  1. **Reports vs immutable package inputs:** reports now record commit + 
     `git write-tree`. They still do not hash every file that `build_deb.sh`
     may copy from an unclean tree; `release_local.sh` already refuses dirty
     trees. Edits by concurrent writers in the same checkout fail
     `tree-stable` (above) only if they are still present at a checkpoint.
  2. **Early-probe token exposure:** `ci_local.sh` / `release_local.sh` capture
     then **unset** policy tokens **before** docker probes and pip installs;
     publication uses a separate `PUBLISH_TOKEN` only inside `gh_publish`.
  3. **Release notes/assets atomicity:** new releases use one `gh release create`
     with notes+assets. Existing-tag refresh **uploads assets first**, then
     edits notes (checksums). GitHub has no transactional notes+assets API;
     mid-failure requires a retry — never delete the release/tag.
  4. **App grants outside the gate:** no PAT can inventory installed GitHub Apps
     on a repo. The gate’s guarantee is **empty `bypass_actors` on
     `protect-main`** plus deletion / non_fast_forward / pull_request rules —
     not a full App-grant census. Documented here deliberately.

## Coverage floor

- Tool: `coverage.py` via `scripts/run_unit_tests.sh` (unit discover **plus**
  Xvfb GUI smokes so `gui.py` / `preferences.py` / `tray_helper.py` are
  measured — they are **not** omitted).
- Config: `.coveragerc` `fail_under = 92` — the one overall gate, line +
  branch combined.
- README shows the measured integer percent and a sync marker
  (`<!-- COVERAGE_PCT:NN -->`).
- **Tiers:** `tests/coverage_floors.toml` puts every `clipvault/` module in
  exactly one tier. `scripts/check_coverage_floors.py` fails if a module is in
  no tier or two tiers, a listed module has no coverage data, or a module is
  below its tier's line minimum (exact percent, no rounding).

  | Tier | Minimum | Modules |
  |---|---|---|
  | security | 100% line + branch | `secrets`, `crypto`, `storage`, `lock`, `memory_store`, `sandbox` |
  | core | 90% line | CLI, config, daemon, capture monitors, extension, tray, panic, … |
  | ui | 85% line | `gui`, `preferences`, `tray_helper`, `whats_new_window`, `shortcuts`, `autoclear`, `desktop_cleanup` |

  Branch coverage of the security tier is gated by
  `scripts/check_security_coverage.py`, which reads the module list from the
  same file.
- **Changing a minimum:** raise a tier or `fail_under` by editing it. There is
  no automatic per-file ratchet. Lowering one needs a stated reason in the PR.
- **Pragma exclusions:** every `# pragma: no cover` must have an inline reason
  and an entry in `tests/coverage_exclusions.toml`
  (`scripts/check_coverage_exclusions.py`).

## UI action inventory

- **File:** `tests/ui_actions.yaml` — every user-facing control (buttons, menu
  items, shortcuts, tray items) with a mapped real GUI click test.
- **Check:** `python3 scripts/check_ui_action_inventory.py`
- **Fails when:** an inventory entry lacks a click test; any `self._on_*`
  handler bound in `clipvault/gui.py` (signal `connect()`, action tables,
  controllers) is not named **exactly** by an inventory `source`
  (`path::handler`) and is not in the script's `NOT_USER_ACTIONS` list with a
  reason; the statement tagged `# <marker>` in the smoke does not perform an
  activation (`emit`, `activate_action`, `set_active`, a handler call, …) — a
  name in `ACTION_MARKERS`, a docstring, a comment-only line or e.g.
  `print("ready")  # marker` does not count. A `click_test` may also be a
  dotted unittest id (`tests.test_mod.Class.test_x`) whose method is defined in
  that class. Adding a button without an inventory row (or without a smoke)
  fails CI.

## Fix-commit regression gate

- **Check:** `python3 scripts/check_fix_has_regression.py`
- For each `fix:` / `fix(scope):` commit since the PR base (or merge-base with
  `main`), CI runs the new/changed tests against the **parent** tree’s
  `clipvault/` package and requires **at least one failing test method**
  (`FAIL:`/`ERROR: test_…`). Import errors, `setUpClass`/`setUpModule` errors,
  crashes and timeouts are harness errors, not proof.
- **Opt-out (explicit only):**
  - Commit body: `Regression-Test: not-applicable` plus a reason (prefer
    relabeling as `docs:` / `chore:` instead), or
  - PR label `skip-fix-regression` (non-behavioural fixes only), or
  - `CLIPVAULT_SKIP_FIX_REGRESSION=1` for local emergencies.
- Smoke-only fixes still need a unit regression when practical (smoke-only →
  fail the gate so authors add a unit case).

## Test plans (test-plan-first)

- **Convention:** `docs/test-plans/<feature>.md` — short list of behaviours and
  failure cases, each mapped to `test:` (unittest id) or `smoke:`
  (`scripts/….py::marker`).
- **Check:** `python3 scripts/check_test_plans.py`
- Plans exist for eye/mask override, memory-only actions, and (on the What’s
  new branch) What’s new.

## Mutation testing

Mutation testing is **not** on the PR / shared test-suite path. It runs only:

| When | How |
|------|-----|
| Full local CI / release | `./scripts/ci_local.sh` (default) → `scripts/run_mutmut.sh`; `release_local.sh` always uses this |
| Quick / PR-style local | `CLIPVAULT_CI_QUICK=1 ./scripts/ci_local.sh` — **skips** mutmut |
| GHA release, major/minor | `release.yml` calls `mutmut.yml` (`workflow_call` only) as a required job; `scripts/release_plan.py` sets `run_mutmut` from the version bump against the latest **published** GitHub Release (a bare tag does not count) |
| GHA release, patch | mutmut is **skipped**; the CI report marks it SKIP ("not run for a patch release") |

There is no scheduled or manual mutmut workflow. `release_plan.py` also
rejects a release version that is not `MAJOR.MINOR.PATCH`, differs from
`pyproject.toml`, already has a tag, or is not newer than the latest tag.

- **Command:** `bash scripts/run_mutmut.sh` (full run, every security module;
  major/minor releases use this)
- **Changed-files mode:** `bash scripts/run_mutmut.sh --changed <ref>` mutates
  only the security modules changed since `<ref>` (committed and uncommitted),
  e.g. `--changed origin/main` before opening a PR. It exits 0 with
  `MUTMUT SKIP` when none changed. Survivors are gated the same way; stale
  allowlist entries are reported only for the modules it mutated. It is a
  quick local check, not release evidence: its report, logs and caches go to
  `dist/mutmut-changed/`, so it never removes or replaces a full run's files
  in `dist/`.
- **Speed:** each module runs in its own copy, in parallel
  (`CLIPVAULT_MUTMUT_JOBS`, default: number of CPUs). Coverage is recorded
  with one context per test (`scripts/mutmut_coverage.py`), and the mutmut hook
  `mutmut_config.py` runs each mutant against only the tests in the mutmut
  test set that execute the mutated line, stopping at the first failure
  (`unittest -f`). Lines executed outside a test (imports, class/module
  fixtures) or by no test in the set get the whole set. A test that never
  executes a line cannot detect a change to it, so results match a run of the
  whole set.
- **Isolation:** runs in throwaway copies of the checkout (tracked + untracked,
  not ignored), one per module, each with an **empty** `.mutmut-cache` and
  freshly generated coverage, so release evidence comes only from
  the current tests. The developer checkout is never mutated, restored or
  cleaned. Timeout or suspicious mutants fail the gate. Each module's cache is
  kept as `dist/mutmut-cache-<module>.sqlite`.
- **Targets (default = all security-critical):** `secrets`, `crypto`,
  `storage`, `lock`, `memory_store`, `sandbox`
- **Kill rule:** survivors must be killed by **behavioural** assertions
  (inputs→outputs, errors, boundaries, side effects) — not by reading the
  module source and asserting exact lines/literals.
- **Survivors:** every survivor must be killed **or** listed in
  `tests/mutmut_equivalent_survivors.toml` under **`[equivalent]`** (truly no
  observable behaviour change — e.g. log-message text) or
  **`[accepted_untested]`** (behaviour can differ but is impractical to test
  here — reason required per mutant). Each entry names one exact mutant as
  `clipvault/file.py:LINE:INDEX — reason` (INDEX = mutmut's per-line mutation
  index), so a new mutant on an allowlisted line is never allowed implicitly.
  The gate fails on any unlisted survivor.
  There is no residual/baseline allowlist.
- **Threshold:** `tests/mutmut_threshold.txt` — surviving mutant count may only
  go **down** within a methodology. After the v0.3.8 switch to behavioural-only
  kills (no source-literal freezes), the floor was re-baselined to the
  survivors of that run; further runs must ratchet down from there. Survivors
  are written to `dist/mutmut-survivors.txt` and appended to `dist/ci-report.md`.

## GUI click smoke

- **Command:** `./scripts/smoke_gui_clicks.sh` (Xvfb)
- **Proves:** real GTK clicks for eye/mask (disk + memory-only persistence),
  search, pin, delete, filters, unlock, shortcuts, and related inventory
  markers.

## Feature matrix notes

See `CHANGELOG.md` for the current release. GUI widgets remain smoke-tested
rather than unit-covered; do not weaken the coverage floor to chase GUI lines.
