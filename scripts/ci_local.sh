#!/usr/bin/env bash
# Local reproduction of the hard-fail test matrix.
# Release gate (with mutmut); GitHub Actions runs the same suite on every PR.
# Usage:
#   ./scripts/ci_local.sh                 # full suite (includes mutmut)
#   CLIPVAULT_CI_QUICK=1 ./scripts/ci_local.sh   # skip mutmut (PR-style)
# Mutation testing is a release/full-ci gate only (also weekly GHA mutmut.yml).
# Exit 0 only if every required step passes. Prints a summary table.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export HOME="${HOME:-/home/ubuntu}"
export CLIPVAULT_FORCE_FILE_KEYRING="${CLIPVAULT_FORCE_FILE_KEYRING:-1}"

# Scope repo-policy credentials to the access-check process only — before any
# host probes (docker) or package installs can inherit them.
REPO_ACCESS_TOKEN_FOR_CHECK="${CLIPVAULT_REPO_ACCESS_TOKEN:-${GITHUB_TOKEN:-${GH_TOKEN:-}}}"
unset CLIPVAULT_REPO_ACCESS_TOKEN GITHUB_TOKEN GH_TOKEN || true

run_repo_access_check() {
  if [[ -n "$REPO_ACCESS_TOKEN_FOR_CHECK" ]]; then
    # Inject only into this child; suite env stays scrubbed.
    env -u GITHUB_TOKEN -u GH_TOKEN \
      CLIPVAULT_REPO_ACCESS_TOKEN="$REPO_ACCESS_TOKEN_FOR_CHECK" \
      python3 ./scripts/check_repo_access.py
  else
    # Last resort: process-local `gh auth token` (no exported suite token).
    python3 ./scripts/check_repo_access.py
  fi
}

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  if sudo -n docker info >/dev/null 2>&1; then
    DOCKER=(sudo -n docker)
  else
    DOCKER=()
  fi
fi

# One run per checkout: a second run would delete this run's dist/ detail
# files before its manifest is written. The lock is held by a small helper
# whose descriptor child processes do not inherit (a leftover background
# process cannot keep it), and is released when this shell exits.
CI_LOCK="$(git rev-parse --absolute-git-dir)/clipvault-ci.lock"
exec {CI_LOCK_FD}< <(python3 -c '
import fcntl, os, sys, time
lock = open(sys.argv[1], "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("busy", flush=True)
    sys.exit(0)
print("locked", flush=True)
while True:
    try:
        os.kill(int(sys.argv[2]), 0)
    except ProcessLookupError:
        break
    time.sleep(1)
' "$CI_LOCK" "$$")
CI_LOCK_STATE=""
read -r CI_LOCK_STATE <&"$CI_LOCK_FD" || CI_LOCK_STATE="" # helper died: treated as not locked
if [[ "$CI_LOCK_STATE" != "locked" ]]; then
  echo "ERROR: another ci_local.sh run is using this checkout ($CI_LOCK)." >&2
  echo "Wait for it to finish, or run CI from a separate git worktree." >&2
  exit 1
fi

declare -a STEP_NAMES=()
declare -a STEP_STATUS=()
declare -a STEP_NOTES=()
FAILURES=0
COVERAGE_PCT="n/a"
RESULTS_TSV="$(mktemp /tmp/clipvault-ci-results.XXXXXX)"
# Detail artifacts (unit JUnit, coverage, mutmut) are staged here while the
# package smokes rebuild dist/, then restored for the report.
DETAIL_DIR="$(mktemp -d /tmp/clipvault-ci-detail.XXXXXX)"
trap 'rm -f "$RESULTS_TSV"; rm -rf "$DETAIL_DIR"' EXIT
DETAIL_ARTIFACTS=(unit-tests.junit.xml coverage.xml coverage.txt mutmut-survivors.txt mutmut.stdout)
# Never let a previous run's detail files attach to this run's report.
mkdir -p dist
for f in "${DETAIL_ARTIFACTS[@]}" ci-artifacts.manifest ci-artifacts.manifest.tmp; do
  rm -f "dist/$f"
done

record() {
  local name="$1" status="$2" note="${3:-}"
  STEP_NAMES+=("$name")
  STEP_STATUS+=("$status")
  STEP_NOTES+=("$note")
  printf "%s\t%s\t%s\n" "$name" "$status" "$note" >>"$RESULTS_TSV"
  if [[ "$status" == "FAIL" ]]; then
    FAILURES=$((FAILURES + 1))
  fi
}

run_required() {
  local name="$1"
  shift
  echo ""
  echo "========== $name =========="
  local rc=0
  set +e
  "$@"
  rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    record "$name" "PASS" ""
  else
    record "$name" "FAIL" "exit $rc"
  fi
}

# Hash of the worktree as it is now (tracked + untracked, not ignored).
worktree_tree() {
  local tmp_index tree=""
  if tmp_index="$(mktemp 2>/dev/null)"; then
    # Isolate from the real index so we do not stage developer changes.
    if GIT_INDEX_FILE="$tmp_index" git read-tree HEAD >/dev/null 2>&1 \
      && GIT_INDEX_FILE="$tmp_index" git add -A >/dev/null 2>&1; then
      tree="$(GIT_INDEX_FILE="$tmp_index" git write-tree 2>/dev/null)" || tree=""
    fi
    rm -f "$tmp_index"
  fi
  # No hash (unreadable file, git error): fail, so the caller cannot compare
  # two empty results and call the tree unchanged.
  [[ -n "$tree" ]] || return 1
  printf '%s' "$tree"
}

# The report describes the files the suite ran on: take HEAD and the tree now,
# before any step runs, and require them unchanged after the steps that
# produce release evidence (unit tests, mutation testing) and at report time.
HEAD_SHA="$(git rev-parse HEAD)"
TREE_AT_START="$(worktree_tree)" || TREE_AT_START=""
TREE_DRIFT=""
# A missing hash (now or at the start) counts as drift: tree-stable then FAILs.
check_tree_unchanged() {
  local now
  [[ -z "$TREE_DRIFT" ]] || return 0
  if [[ -z "$TREE_AT_START" ]] || ! now="$(worktree_tree)"; then
    TREE_DRIFT="$1 (tree hash unavailable)"
  elif [[ "$(git rev-parse HEAD)" != "$HEAD_SHA" || "$now" != "$TREE_AT_START" ]]; then
    TREE_DRIFT="$1"
  fi
}

# PASS only with the proof file ci_docker.sh's check container wrote for this HEAD.
repo_access_proven() {
  local proof="${CLIPVAULT_REPO_ACCESS_PROOF:-}"
  [[ -n "$proof" && -f "$proof" ]] || return 1
  grep -qx "result=PASS" "$proof" && grep -qx "head=${HEAD_SHA}" "$proof"
}

echo "ClipVault local CI — HEAD=$(git rev-parse --short "$HEAD_SHA")"
echo "Full SHA: $HEAD_SHA"
echo "Repo: $ROOT"
echo "Docker: ${DOCKER[*]:-UNAVAILABLE}"

python3 -m pip install -q --upgrade pip >/dev/null
python3 -m pip install -q ruff bandit coverage >/dev/null
if ! python3 -m pip install -q -r requirements.txt >/dev/null; then
  echo "ERROR: could not install requirements.txt; runtime deps must be importable for CI" >&2
  exit 1
fi

chmod +x scripts/*.sh scripts/smoke_ui.py scripts/build_icon_theme.py 2>/dev/null || true

run_required "version-sync" python3 ./scripts/check_version_sync.py
run_required "commitlint" ./scripts/check_commitlint.sh
if repo_access_proven; then
  echo ""
  echo "========== repo-access =========="
  echo "Live repo-access passed for this commit in ci_docker.sh's separate check container."
  record "repo-access" "PASS" "checked by ci_docker.sh in a separate container (token never in the runner)"
elif [[ "${CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS:-}" == "1" ]]; then
  echo ""
  echo "========== repo-access =========="
  echo "LIVE REPO-ACCESS NOT RUN on this host (CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS=1)."
  echo "Run with owner PAT: CLIPVAULT_REPO_ACCESS_TOKEN=… python3 ./scripts/check_repo_access.py"
  record "repo-access" "SKIP" "live check not run on this host (no owner PAT here)"
else
  run_required "repo-access" run_repo_access_check
fi
run_required "dep-vulns" ./scripts/check_dep_vulns.sh
run_required "ruff-check" ruff check clipvault tests scripts fuzz
run_required "ruff-format" ruff format --check clipvault tests scripts fuzz
run_required "bandit" bandit -r clipvault -ll
run_required "unit+coverage" ./scripts/run_unit_tests.sh
check_tree_unchanged "unit+coverage"
# README coverage figure must match the measurement from unit+coverage
if [[ -f .coverage ]]; then
  COVERAGE_PCT="$(python3 -m coverage report --format=total 2>/dev/null | tr -dc '0-9' || echo n/a)"
fi
run_required "coverage-readme" python3 ./scripts/check_coverage_readme.py
run_required "coverage-floors" python3 ./scripts/check_coverage_floors.py
run_required "coverage-exclusions" python3 ./scripts/check_coverage_exclusions.py
run_required "security-coverage" python3 ./scripts/check_security_coverage.py
run_required "ui-action-inventory" python3 ./scripts/check_ui_action_inventory.py
run_required "test-plans" python3 ./scripts/check_test_plans.py
run_required "fix-regression" python3 ./scripts/check_fix_has_regression.py
run_required "tests-catalog" python3 ./scripts/generate_tests_md.py --check
run_required "whats-new-bundle" python3 ./scripts/bundle_whats_new.py --check
# Mutation testing: release / full ci_local only — never the quick path.
# Set CLIPVAULT_CI_QUICK=1 to skip (day-to-day / PR-style local checks).
# release_local.sh always runs the full suite (mutmut included).
if [[ "${CLIPVAULT_CI_QUICK:-0}" == "1" ]]; then
  echo ""
  echo "========== mutmut =========="
  echo "SKIP: CLIPVAULT_CI_QUICK=1 (mutation testing is release/full-ci only)"
  record "mutmut" "SKIP" "CLIPVAULT_CI_QUICK=1; run full ci_local or scripts/run_mutmut.sh"
else
  # Surviving-mutant threshold ratchet; every survivor listed with a reason
  run_required "mutmut" bash ./scripts/run_mutmut.sh
  check_tree_unchanged "mutmut"
fi

# Atheris fuzz targets (dev-only); time-boxed; fail on crash
run_required "atheris-fuzz" ./scripts/run_fuzz.sh "${CLIPVAULT_FUZZ_SECONDS:-60}"
run_required "daemon-smoke" ./scripts/smoke_daemon.sh
run_required "gui-clicks" ./scripts/smoke_gui_clicks.sh
run_required "whats-new-clicks" ./scripts/smoke_whats_new_clicks.sh
run_required "sni-tray" ./scripts/smoke_sni.sh
run_required "x11-clipboard" ./scripts/smoke_x11_clipboard.sh
run_required "wayland-clipboard" ./scripts/smoke_wayland.sh
run_required "gnome-wayland" ./scripts/smoke_gnome_wayland.sh
run_required "network-isolation" ./scripts/smoke_network_isolation.sh

if command -v appstreamcli >/dev/null 2>&1; then
  run_required "appstream" appstreamcli validate --no-net \
    data/io.github.khajanchineeraj.ClipVault.metainfo.xml
else
  record "appstream" "SKIP" "appstreamcli not installed"
fi

# Package builds and the installed-.deb smokes wipe dist/: keep this run's
# detail artifacts outside it until the report is written.
for f in "${DETAIL_ARTIFACTS[@]}"; do
  if [[ -f "dist/$f" ]]; then
    cp -a "dist/$f" "$DETAIL_DIR/$f"
  fi
done

run_required "reproducible-deb" ./scripts/check_reproducible_deb.sh
# Uses dist/*.deb from the reproducible build (SKIP_BUILD=1)
run_required "deb-desktop-entries" env SKIP_BUILD=1 ./scripts/check_deb_desktop_entries.sh

if [[ "${#DOCKER[@]}" -eq 0 ]]; then
  record "installed-deb:24.04" "FAIL" "docker unavailable"
  record "installed-deb:25.10" "FAIL" "docker unavailable"
  record "installed-deb:26.04" "FAIL" "docker unavailable"
  record "upgrade-deb:24.04" "FAIL" "docker unavailable"
  record "upgrade-deb:25.10" "FAIL" "docker unavailable"
  record "upgrade-deb:26.04" "FAIL" "docker unavailable"
  record "debian-sid" "FAIL" "docker unavailable"
else
  # Installed-.deb matrix (non-root): all three must pass; do not silently skip.
  # upgrade-deb: previous release tag -> HEAD with the real GNOME Keyring.
  run_required "installed-deb:24.04" ./scripts/smoke_installed_deb.sh ubuntu:24.04
  run_required "upgrade-deb:24.04" ./scripts/smoke_upgrade_deb.sh ubuntu:24.04
  run_required "installed-deb:25.10" ./scripts/smoke_installed_deb.sh ubuntu:25.10
  run_required "upgrade-deb:25.10" ./scripts/smoke_upgrade_deb.sh ubuntu:25.10

  if ! "${DOCKER[@]}" pull ubuntu:26.04 >/tmp/clipvault-pull-2604.log 2>&1; then
    echo "ERROR: ubuntu:26.04 image unavailable (required for installed-.deb matrix)" >&2
    cat /tmp/clipvault-pull-2604.log >&2 || true
    record "installed-deb:26.04" "FAIL" "ubuntu:26.04 image unavailable"
    record "upgrade-deb:26.04" "FAIL" "ubuntu:26.04 image unavailable"
  else
    run_required "installed-deb:26.04" ./scripts/smoke_installed_deb.sh ubuntu:26.04
    run_required "upgrade-deb:26.04" ./scripts/smoke_upgrade_deb.sh ubuntu:26.04
  fi

  debian_sid_job() {
    # Build from a clean git archive of HEAD so host-side fuzz/CI junk
    # (mutated corpus, caches) never dirties dpkg-source.
    local work
    work="$(mktemp -d /tmp/clipvault-debian-XXXXXX)"
    mkdir -p "$work/build/clipvault"
    git -C "$ROOT" archive HEAD | tar -x -C "$work/build/clipvault"
    # Recreate a minimal git repo so `git archive` inside the container works
    git -C "$work/build/clipvault" init -q
    git -C "$work/build/clipvault" config user.email "ci@localhost"
    git -C "$work/build/clipvault" config user.name "ci"
    git -C "$work/build/clipvault" add -A
    git -C "$work/build/clipvault" commit -q -m "sid-packaging"
    "${DOCKER[@]}" pull debian:sid >/tmp/clipvault-pull-sid.log 2>&1
    "${DOCKER[@]}" run --rm \
      -v "$work/build:/build" \
      -w /build/clipvault \
      debian:sid \
      bash -c '
        set -euo pipefail
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -qq
        apt-get install -y -qq --no-install-recommends \
          ca-certificates git \
          build-essential debhelper dh-python pybuild-plugin-pyproject \
          python3-all python3-setuptools python3-gi \
          devscripts lintian dpkg-dev fakeroot \
          autopkgtest apt-utils >/dev/null
        git config --global --add safe.directory /build/clipvault
        VERSION="$(dpkg-parsechangelog -S Version | cut -d- -f1)"
        git archive --format=tar --prefix="clipvault-${VERSION}/" HEAD \
          -- . ":(exclude)debian" \
          | gzip -n > "/build/clipvault_${VERSION}.orig.tar.gz"
        dpkg-buildpackage -us -uc
        lintian -EvIL +pedantic --fail-on error,warning /build/*.changes
        apt-get install -y -qq --no-install-recommends /build/clipvault_*.deb >/dev/null
        autopkgtest -B \
          --output-dir=/tmp/autopkgtest-clipvault \
          /build/clipvault_*.dsc -- null
        echo "DEBIAN SID PACKAGING OK"
      '
    rc=$?
    # Build tree may contain root-owned files from the container
    sudo -n rm -rf "$work" 2>/dev/null || rm -rf "$work" || true
    return "$rc"
  }
  run_required "debian-sid" debian_sid_job
fi

# Flatpak: full builder often needs flathub SDKs + lots of disk; assert manifest only if builder missing
run_required "flatpak-manifest-exists" test -f packaging/flatpak/io.github.khajanchineeraj.ClipVault.yml
if command -v flatpak-builder >/dev/null 2>&1; then
  # --state-dir outside the repo: the default .flatpak-builder/ in the checkout
  # would change the tree and fail tree-stable.
  FLATPAK_STATE="$(mktemp -d /tmp/clipvault-flatpak-state.XXXXXX)"
  run_required "flatpak-builder" flatpak-builder --user --force-clean \
    --state-dir="$FLATPAK_STATE" \
    /tmp/clipvault-flatpak-build \
    packaging/flatpak/io.github.khajanchineeraj.ClipVault.yml
  rm -rf "$FLATPAK_STATE"
else
  record "flatpak-builder" "SKIP" "flatpak-builder not installed on host"
fi

run_required "snap-plugs-unittest" python3 -m unittest tests.test_packaging_sandbox.TestSnapcraft -v
if command -v snapcraft >/dev/null 2>&1; then
  run_required "snapcraft-pack" snapcraft pack
else
  record "snapcraft-pack" "SKIP" "snapcraft not installed on host"
fi

check_tree_unchanged "report"
if [[ -n "$TREE_DRIFT" ]]; then
  record "tree-stable" "FAIL" "files or HEAD changed during the run (seen after $TREE_DRIFT)"
else
  record "tree-stable" "PASS" ""
fi

echo ""
echo "==================== LOCAL CI SUMMARY ===================="
printf "%-32s %-6s %s\n" "STEP" "STATUS" "NOTE"
printf "%-32s %-6s %s\n" "--------------------------------" "------" "----"
for i in "${!STEP_NAMES[@]}"; do
  printf "%-32s %-6s %s\n" "${STEP_NAMES[$i]}" "${STEP_STATUS[$i]}" "${STEP_NOTES[$i]}"
done
echo "=========================================================="
echo "HEAD=${HEAD_SHA}"
echo "Required FAIL count: $FAILURES"

# Persist machine-readable + human summary for release assets
mkdir -p dist
for f in "${DETAIL_ARTIFACTS[@]}"; do
  if [[ -f "$DETAIL_DIR/$f" ]]; then
    cp -a "$DETAIL_DIR/$f" "dist/$f"
  fi
done
UBUNTU_IMAGES="24.04,25.10,26.04"
# Bind the report to the tree hashed before the run (worktree contents, not
# merely the index); a run whose files changed meanwhile gets no tree.
TREE_SHA=""
if [[ -z "$TREE_DRIFT" ]]; then
  TREE_SHA="$TREE_AT_START"
fi
if [[ -z "$TREE_SHA" ]]; then
  echo "WARNING: no stable worktree hash for Tree=; leaving it empty" >&2
fi
python3 ./scripts/write_ci_report.py \
  --results "$RESULTS_TSV" \
  --md dist/ci-report.md \
  --junit dist/ci-report.junit.xml \
  --sha "$HEAD_SHA" \
  --tree "${TREE_SHA:-}" \
  --coverage "${COVERAGE_PCT}%" \
  --ubuntu "$UBUNTU_IMAGES"
# Bind this run's detail artifacts to its report: release_local.sh publishes
# only files listed here with a matching run id, commit and hash.
# Written to a temp file and renamed only after the closing "complete=1" line,
# so an interrupted run never leaves a manifest that looks like a full list.
RUN_ID="$(sed -n 's/^- \*\*Run ID:\*\* `\([^`]*\)`.*/\1/p' dist/ci-report.md | head -1)"
{
  echo "run_id=${RUN_ID}"
  echo "commit=${HEAD_SHA}"
  for f in "${DETAIL_ARTIFACTS[@]}"; do
    if [[ -f "dist/$f" ]]; then
      (cd dist && sha256sum "$f")
    fi
  done
  echo "complete=1"
} >dist/ci-artifacts.manifest.tmp
mv -f dist/ci-artifacts.manifest.tmp dist/ci-artifacts.manifest
# Attach per-test detail + coverage artifacts when unit step produced them.
if [[ -f dist/unit-tests.junit.xml ]]; then
  echo "Unit JUnit detail: dist/unit-tests.junit.xml"
fi
if [[ -f dist/coverage.xml ]]; then
  echo "Coverage XML: dist/coverage.xml"
fi
if [[ -f dist/coverage.txt ]]; then
  echo "Coverage text: dist/coverage.txt"
fi
if [[ -f dist/mutmut-survivors.txt ]]; then
  echo "Mutmut survivors: dist/mutmut-survivors.txt"
  if [[ -f dist/ci-report.md ]]; then
    {
      echo ""
      echo "## Mutation testing"
      echo ""
      echo '```'
      cat dist/mutmut-survivors.txt
      echo '```'
    } >>dist/ci-report.md
  fi
fi

# SKIPs: optional host tools (flatpak-builder, snapcraft, appstream),
# live repo-access without PAT, and mutmut when CLIPVAULT_CI_QUICK=1.
if [[ "$FAILURES" -gt 0 ]]; then
  echo "LOCAL CI FAILED"
  exit 1
fi
echo "LOCAL CI GREEN"
exit 0
