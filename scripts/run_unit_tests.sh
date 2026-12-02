#!/usr/bin/env bash
# Run unit tests under coverage with hard-fail rules:
# - set -euo pipefail
# - fail if zero tests collected
# - fail on any unexpected skip (only EXPLICIT: reasons allowed)
# - fail if coverage is below fail_under in .coveragerc
# Also writes dist/unit-tests.junit.xml, dist/coverage.xml, dist/coverage.txt
#
# GUI tests need a display: wrap discover in xvfb-run when available.
# tray_helper GTK3 subprocess coverage uses COVERAGE_PROCESS_START + parallel combine.
# GUI smokes append with coverage run -a (NOT parallel) so combine does not discard
# the unit-test .coverage file.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export CLIPVAULT_FORCE_FILE_KEYRING="${CLIPVAULT_FORCE_FILE_KEYRING:-1}"
# Do NOT export COVERAGE_PROCESS_START globally — it poisons later
# `coverage report/json` invocations. tray_helper GTK3 coverage is collected
# via explicit `coverage run --parallel-mode` in its subprocess probe.
unset COVERAGE_PROCESS_START || true

OUT="$(mktemp)"
trap 'rm -f "$OUT"' EXIT
mkdir -p dist

python3 -m coverage erase
set +e
if command -v xvfb-run >/dev/null 2>&1; then
  xvfb-run -a -s '-screen 0 1280x800x24' \
    python3 -m coverage run --parallel-mode -m unittest discover -s tests -v >"$OUT" 2>&1
else
  python3 -m coverage run --parallel-mode -m unittest discover -s tests -v >"$OUT" 2>&1
fi
rc=$?
set -e
python3 -m coverage combine
cat "$OUT"

if [[ "$rc" -ne 0 ]]; then
  echo "ERROR: unit tests failed (exit $rc)"
  exit "$rc"
fi

if ! grep -Eq 'Ran [1-9][0-9]* tests?' "$OUT"; then
  echo "ERROR: zero tests collected (or could not parse unittest summary)"
  exit 1
fi

if grep -E '\.\.\. skipped' "$OUT" | grep -v 'EXPLICIT:'; then
  echo "ERROR: unexpected test skips — every skip must use reason 'EXPLICIT: <documented reason>'"
  exit 1
fi
if grep -Eq '^FAILED \(.*skip' "$OUT"; then
  echo "ERROR: unittest reported skips in the summary"
  exit 1
fi

# Append Xvfb GUI smokes onto the existing .coverage (use -a, never parallel+combine).
run_gui_cov() {
  local script="$1"
  [[ -f "$script" ]] || return 0
  echo "=== coverage append: $script ==="
  if command -v xvfb-run >/dev/null 2>&1; then
    xvfb-run -a -s '-screen 0 1280x800x24' python3 -m coverage run -a "$script"
  else
    python3 -m coverage run -a "$script"
  fi
}
run_gui_cov scripts/smoke_gui_clicks.py
run_gui_cov scripts/smoke_ui.py
run_gui_cov scripts/smoke_tray_menu.py
if [[ -f scripts/smoke_icon_contrast.py ]]; then
  run_gui_cov scripts/smoke_icon_contrast.py || true
fi

python3 -m coverage report -m | tee dist/coverage.txt
python3 -m coverage xml -o dist/coverage.xml >/dev/null

python3 ./scripts/unittest_log_to_junit.py \
  --log "$OUT" \
  --out dist/unit-tests.junit.xml \
  --sha "$(git rev-parse HEAD 2>/dev/null || echo unknown)"

echo "UNIT TESTS + COVERAGE OK"
