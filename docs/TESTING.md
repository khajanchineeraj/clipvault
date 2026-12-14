# Testing ClipVault (0.4.2)

How ClipVault is tested, what each gate proves, and how to run everything.

**Hard-fail CI.** Any required test/smoke/lint/coverage/security failure must
fail CI. No `continue-on-error`, no “warn and proceed,” no retries-until-green.

## Where tests run

CI runs on GitHub Actions. `ci.yml` calls the reusable `test-suite.yml` on
every pull request to `main` and every push to `main`; every Test suite job is
a required check in the `protect-main` ruleset, so a PR cannot merge until all
pass. Exit 0 only when every **required** step passes.

Releases run `release.yml` by hand from main: the same test suite, plus
mutation testing for major and minor releases (see
[RELEASING.md](RELEASING.md)).

Each run uploads the `unit-coverage-reports` artifact; a release attaches:

| Artifact | Role |
|----------|------|
| `ci-report.md` / `ci-report.junit.xml` | Step summary of the release run (commit, run id, PASS/FAIL/SKIP per job, repo-access check run) |
| `unit-tests.junit.xml` | Per-test unittest detail |
| `coverage.xml` / `coverage.txt` | Coverage measurement used for the floor |
| `mutmut-survivors.txt` / `mutmut.stdout` | Mutation testing (major/minor releases only) |

Run single gates locally with the commands below (for example
`./scripts/run_unit_tests.sh` or `python3 -m unittest tests.test_storage -v`).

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
  no known OSV issues; cryptography floor stays OSV-clean. pip-audit also scans
  the hashed CI/dev locks (`requirements/ci.txt`, `requirements/fuzz.txt`) that
  CI installs. A failed pip-audit install fails the gate. The `.deb` still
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
- **Hang watchdog:** tests run through `scripts/unittest_watchdog.py`
  (`python -m unittest` plus `faulthandler`). If no new test starts for
  `CLIPVAULT_TEST_TIMEOUT` seconds (default 30; the whole suite takes ~25 s on
  CI), every thread's stack is printed and the run fails. The timer restarts
  at each test start, so one window holds a test plus any fixtures that run
  before the next test (`tearDownClass`, the next `setUpClass`, ...); a hang in
  any of them, or in test discovery, still trips it.
  GUI smokes get the same treatment with `timeout -s ABRT` +
  `PYTHONFAULTHANDLER=1` (`GUI_SMOKE_TIMEOUT`, default 60). The unittest log is
  streamed to the job output as well as saved, so even a killed runner shows
  the last test that started. A hang is a failing test: find it from the
  stack, never re-run to get green.

### Atheris fuzzing

- **Command:** `./scripts/run_fuzz.sh` (default 60s per target)
- **Proves:** Secrets/masking, crypto decrypt + history rows, image bytes, and
  config parse do not crash/hang on malformed input. Dev-only (not in `.deb`).
  Corpus stays out of the packaging tree. Needs Python 3.12+ and
  `requirements/fuzz.txt` (atheris); see `fuzz/README.md`.

### Release provenance files

- **Command:** `python3 ./scripts/release_provenance.py BUNDLE --sigstore OUT.sigstore.json --intoto OUT.intoto.jsonl`
  (run by `release.yml` on each `actions/attest-build-provenance` bundle; unit
  tests in `tests/test_release_provenance.py`)
- **Proves:** each published release carries a Sigstore bundle per attested
  file (`clipvault_X.Y.Z_all.deb.sigstore.json`, `SHA256SUMS.sigstore.json`)
  and one `clipvault_X.Y.Z.intoto.jsonl` with one DSSE envelope per line.
- **Rejects (exit 1, writes nothing):** an empty bundle or one with more than
  one JSON line; no `dsseEnvelope`; payload type other than
  `application/vnd.in-toto+json`; no signatures or a signature without `sig`
  (a structural check only: it does not verify the signature);
  a payload that is not base64 JSON; a predicate type outside
  `https://slsa.dev/provenance/`; or a statement with no subject. The publish
  job then checks that all three files exist and the `.intoto.jsonl` has
  exactly two lines.

### Daemon / tray / clipboard smokes

| Step | Proves |
|------|--------|
| `daemon-smoke` | Daemon starts, D-Bus API, panic wipe, image preview paths |
| `sni-tray` | StatusNotifierItem / tray helper registration |
| `x11-clipboard` | Real Gdk clipboard capture under Xvfb (callback readiness; no paste-back race) |
| `wayland-clipboard` | `wl-paste`/`wl-copy` monitor path |
| `gnome-wayland` | GNOME/Mutter-oriented clipboard helper smoke |
| `systemd-user-unit` | `clipvault.service` (and the Debian copy) starts with its hardening under a real `systemd --user` on Ubuntu 22.04/24.04 (`scripts/smoke_systemd_user_unit.sh`, CV-16) |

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
- **Release gate:** `release.yml` runs `scripts/require_repo_access_check.py`
  and **refuses to publish** unless the newest GitHub check-run named
  `repo access (live)` on the exact release commit SHA has
  `status=completed` and `conclusion=success` (queried via
  `GET /repos/khajanchineeraj/clipvault/commits/<sha>/check-runs`, paginated;
  missing / pending / non-success → fail closed). The check-run id and URL are
  written into the CI report attached to the release.
- **Credential (Actions):** owner fine-grained PAT with enough Administration /
  ruleset visibility for GitHub to **return** `bypass_actors` (missing field →
  fail closed). Prefer Administration: **Read and write** on this repo.
- **CI tooling only.** The ClipVault app itself must not use the network.
- **Known limit:** no PAT can inventory installed GitHub Apps on a repo. The
  gate’s guarantee is **empty `bypass_actors` on `protect-main`** plus
  deletion / non_fast_forward / pull_request rules — not a full App-grant
  census. Documented here deliberately.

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
  | security | 100% line + branch | `secrets`, `crypto`, `storage`, `memory_store`, `sandbox` |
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
| GHA release, major/minor | `release.yml` calls `mutmut.yml` (`workflow_call` only) as a required job; `scripts/release_plan.py` sets `run_mutmut` from the version bump against the latest **published** GitHub Release (a bare tag does not count) |
| GHA release, patch | mutmut is **skipped**; the CI report marks it SKIP ("not run for a patch release") |

There is no scheduled or manual mutmut workflow. `release_plan.py` also
rejects a release version that is not `MAJOR.MINOR.PATCH`, differs from
`pyproject.toml`, already has a tag, or is not newer than the latest tag.

- **Command:** `bash scripts/run_mutmut.sh` (full run, every security module;
  major/minor releases use this)
- **Setup:** install mutmut 2.x from the hash-pinned lock first, in a venv that
  sees the apt GTK bindings (needs apt `python3-venv`;
  `python3 -m venv --system-site-packages .venv`,
  activate it, then `python3 -m pip install --require-hashes -r requirements/ci.txt`);
  the script installs nothing and exits 1 if mutmut 2.x is missing.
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
  `storage`, `memory_store`, `sandbox`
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
  search, pin, delete, filters, shortcuts, and related inventory
  markers.

## Feature matrix notes

See `CHANGELOG.md` for the current release. GUI widgets remain smoke-tested
rather than unit-covered; do not weaken the coverage floor to chase GUI lines.
