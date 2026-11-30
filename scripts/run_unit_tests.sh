#!/usr/bin/env bash
# Run unit tests under coverage with hard-fail rules:
# - set -euo pipefail
# - fail if zero tests collected
# - fail on any unexpected skip (only EXPLICIT: reasons allowed)
# - fail if coverage is below fail_under in .coveragerc
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

OUT="$(mktemp)"
trap 'rm -f "$OUT"' EXIT

python3 -m coverage erase
set +e
python3 -m coverage run -m unittest discover -s tests -v >"$OUT" 2>&1
rc=$?
set -e
cat "$OUT"

if [[ "$rc" -ne 0 ]]; then
  echo "ERROR: unit tests failed (exit $rc)"
  exit "$rc"
fi

if ! grep -Eq 'Ran [1-9][0-9]* tests?' "$OUT"; then
  echo "ERROR: zero tests collected (or could not parse unittest summary)"
  exit 1
fi

# Unexpected skips are failures. Allowed only with reason starting with EXPLICIT:
# Match unittest skip result lines only (not test method names containing "skip").
if grep -E '\.\.\. skipped' "$OUT" | grep -v 'EXPLICIT:'; then
  echo "ERROR: unexpected test skips — every skip must use reason 'EXPLICIT: <documented reason>'"
  exit 1
fi
if grep -Eq '^FAILED \(.*skip' "$OUT"; then
  echo "ERROR: unittest reported skips in the summary"
  exit 1
fi

# .coveragerc fail_under makes this non-zero when below the floor
python3 -m coverage report -m

echo "UNIT TESTS + COVERAGE OK"
