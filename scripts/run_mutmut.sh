#!/usr/bin/env bash
# Mutation testing for core ClipVault modules (mutmut 2.x + coverage filter).
# Records surviving mutants; fails if survivors exceed tests/mutmut_threshold.txt.
# Threshold may only decrease (ratchet) via intentional commits.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ ! -d "${HOME:-}/.local" ]] && [[ -d /home/ubuntu ]]; then
  export HOME=/home/ubuntu
fi
export HOME="${HOME:-/home/ubuntu}"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PATH="${HOME}/.local/bin:${PATH}"
export CLIPVAULT_FORCE_FILE_KEYRING="${CLIPVAULT_FORCE_FILE_KEYRING:-1}"

THRESHOLD_FILE=tests/mutmut_threshold.txt
REPORT=dist/mutmut-survivors.txt
mkdir -p dist

restore_sources() {
  # mutmut 2 mutates in place; always restore on exit/interrupt
  git -C "$ROOT" checkout -- clipvault/ >/dev/null 2>&1 || true
}
trap restore_sources EXIT INT TERM

if ! command -v mutmut >/dev/null 2>&1; then
  python3 -m pip install -q --user 'mutmut>=2.4,<3'
fi
MUT_VER="$(python3 -c 'import importlib.metadata as m; print(m.version("mutmut"))' 2>/dev/null || echo '?')"
case "$MUT_VER" in
  3*|4*)
    python3 -m pip install -q --user --force-reinstall 'mutmut>=2.4,<3'
    ;;
esac

if [[ "${CLIPVAULT_MUTMUT_FULL:-}" == "1" ]]; then
  PATHS="clipvault/secrets.py,clipvault/crypto.py,clipvault/storage.py,clipvault/lock.py,clipvault/memory_store.py"
else
  # Default CI scope (threshold calibrated here). Full five-module set: CLIPVAULT_MUTMUT_FULL=1
  PATHS="clipvault/secrets.py,clipvault/memory_store.py"
fi
echo "=== mutmut $MUT_VER on: $PATHS (use-coverage) ==="

# Need coverage data for --use-coverage
if [[ ! -f .coverage ]]; then
  python3 -m coverage run -m unittest discover -s tests -q
fi

set +e
# Focused suite keeps mutation wall-time bounded (full discover is ~11s/mutant).
RUNNER="python3 -m unittest   tests.test_secrets tests.test_secrets_detection_extra   tests.test_memory_store tests.test_memory_store_images   tests.test_lock tests.test_lock_pin_paths   tests.test_crypto_keyring tests.test_storage -q"
mutmut run \
  --paths-to-mutate="$PATHS" \
  --use-coverage \
  --runner="$RUNNER" \
  --tests-dir=tests/ \
  --swallow-output \
  2>dist/mutmut.stderr | tee dist/mutmut.stdout
MUT_RC=${PIPESTATUS[0]}
set -e

restore_sources

python3 - <<'PY'
import re
import subprocess
from pathlib import Path

report = Path("dist/mutmut-survivors.txt")
chunks: list[str] = []
survivor_count = 0
try:
    out = subprocess.check_output(["mutmut", "results"], text=True, stderr=subprocess.STDOUT)
except Exception as e:
    out = f"mutmut results failed: {e}\n"
chunks.append(out.strip())
survived_ids: list[str] = []
in_survived = False
for line in out.splitlines():
    if re.search(r"Survived", line, re.I):
        in_survived = True
        m2 = re.search(r"\((\d+)\)", line)
        if m2:
            survivor_count = int(m2.group(1))
        continue
    if in_survived:
        if re.match(r"^\s*(Timeout|Suspicious|Killed|Untested|Bad)", line):
            in_survived = False
            continue
        survived_ids.extend(re.findall(r"\b(\d+)\b", line))
if survivor_count == 0 and survived_ids:
    survivor_count = len(set(survived_ids))
summary = Path("dist/mutmut.stdout").read_text(encoding="utf-8", errors="replace")
chunks.append("--- stdout (tail) ---")
chunks.append(summary[-4000:])
ms = re.findall(r"🙁\s*(\d+)", summary)
if ms:
    survivor_count = int(ms[-1])
chunks.append(f"survivor_ids={','.join(sorted(set(survived_ids), key=lambda x: int(x) if x.isdigit() else 0))}")
chunks.append(f"survivor_count={survivor_count}")
report.write_text("\n".join(chunks) + "\n", encoding="utf-8")
print(f"Parsed survivor_count={survivor_count}")
PY

COUNT=$(python3 -c "import re; t=open('$REPORT').read(); m=re.search(r'survivor_count=(\d+)', t); print(m.group(1) if m else 999)")
if [[ ! -f "$THRESHOLD_FILE" ]]; then
  echo "$COUNT" >"$THRESHOLD_FILE"
  echo "Initialized mutmut threshold at $COUNT"
fi
MAX=$(tr -dc '0-9' <"$THRESHOLD_FILE" | head -c 8)
MAX=${MAX:-0}
echo "Surviving mutants: $COUNT (threshold max $MAX) mutmut_rc=$MUT_RC"
if [[ "$COUNT" -gt "$MAX" ]]; then
  echo "ERROR: surviving mutants $COUNT > threshold $MAX" >&2
  exit 1
fi
echo "MUTMUT OK ($COUNT ≤ $MAX)"
exit 0
