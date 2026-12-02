#!/usr/bin/env bash
# Mutation testing for ALL security-critical ClipVault modules (mutmut 2.x).
# Release / full ci_local / weekly GHA only — not on PR or CLIPVAULT_CI_QUICK=1.
# Every surviving mutant must be killed by a behavioural test OR listed in
# tests/mutmut_equivalent_survivors.toml under [equivalent] (truly no observable
# behaviour change) or [accepted_untested] (behaviour differs; impractical to
# test — reason required). Survivor count may only ratchet down
# (tests/mutmut_threshold.txt). No source-file / exact-line freeze kills.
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
EQUIV_FILE=tests/mutmut_equivalent_survivors.toml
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

# Default release/CI scope: ALL security-critical modules (not a subset).
PATHS="clipvault/secrets.py,clipvault/crypto.py,clipvault/storage.py,clipvault/lock.py,clipvault/memory_store.py,clipvault/sandbox.py"
echo "=== mutmut $MUT_VER on: $PATHS (use-coverage) ==="

# Need coverage data for --use-coverage
if [[ ! -f .coverage ]]; then
  python3 -m coverage run -m unittest discover -s tests -q
fi

set +e
# Focused suite keeps mutation wall-time bounded; includes security coverage pack.
# Wrapper avoids shell-quoting bugs when mutmut invokes the runner.
RUNNER_WRAP="$ROOT/dist/mutmut_runner.sh"
mkdir -p dist
cat >"$RUNNER_WRAP" <<EOF
#!/bin/bash
export PYTHONPATH="$ROOT\${PYTHONPATH:+:\$PYTHONPATH}"
export CLIPVAULT_FORCE_FILE_KEYRING="\${CLIPVAULT_FORCE_FILE_KEYRING:-1}"
cd "$ROOT"
exec python3 -m unittest \\
  tests.test_mutmut_constant_contracts \\
  tests.test_mutmut_kill_security \\
  tests.test_secrets tests.test_secrets_detection_extra \\
  tests.test_memory_store tests.test_memory_store_images \\
  tests.test_lock tests.test_lock_pin_paths \\
  tests.test_crypto_keyring tests.test_storage \\
  tests.test_sandbox_full tests.test_security_critical_coverage -q
EOF
chmod +x "$RUNNER_WRAP"
mutmut run \
  --paths-to-mutate="$PATHS" \
  --use-coverage \
  --runner="$RUNNER_WRAP" \
  --tests-dir=tests/ \
  --swallow-output \
  2>dist/mutmut.stderr | tee dist/mutmut.stdout
MUT_RC=${PIPESTATUS[0]}
set -e

restore_sources

python3 - <<'PY'
import re
import sqlite3
import subprocess
from pathlib import Path

report = Path("dist/mutmut-survivors.txt")
equiv_path = Path("tests/mutmut_equivalent_survivors.toml")
chunks: list[str] = []

# Prefer mutmut's sqlite cache (IDs are exact). Textual `mutmut results`
# collapses ranges (221-223) and prints per-file counts that look like IDs.
survived_ids: list[str] = []
survivor_count = 0
cache = Path(".mutmut-cache")
if cache.is_file():
    rows = sqlite3.connect(cache).execute(
        "SELECT id FROM Mutant WHERE status = 'bad_survived' ORDER BY id"
    ).fetchall()
    survived_ids = [str(r[0]) for r in rows]
    survivor_count = len(survived_ids)

try:
    out = subprocess.check_output(["mutmut", "results"], text=True, stderr=subprocess.STDOUT)
except Exception as e:
    out = f"mutmut results failed: {e}\n"
chunks.append(out.strip())

if survivor_count == 0:
    # Fallback: expand ranges like 221-223; ignore "(N)" section counts.
    in_survived = False
    for line in out.splitlines():
        if re.search(r"Survived", line, re.I):
            in_survived = True
            continue
        if in_survived:
            if re.match(r"^\s*(Timeout|Suspicious|Killed|Untested|Bad)", line):
                in_survived = False
                continue
            if re.match(r"^\s*----\s+", line):
                continue
            for a, b in re.findall(r"\b(\d+)\s*-\s*(\d+)\b", line):
                survived_ids.extend(str(i) for i in range(int(a), int(b) + 1))
            line_wo_ranges = re.sub(r"\b\d+\s*-\s*\d+\b", " ", line)
            survived_ids.extend(re.findall(r"\b(\d+)\b", line_wo_ranges))
    survived_ids = sorted(set(survived_ids), key=int)
    survivor_count = len(survived_ids)

summary = Path("dist/mutmut.stdout").read_text(encoding="utf-8", errors="replace")
chunks.append("--- stdout (tail) ---")
chunks.append(summary[-4000:])

# Allowlist: [equivalent] + [accepted_untested] (legacy [survivors] = equivalent).
def load_allowlist(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    equivalent: dict[str, str] = {}
    accepted: dict[str, str] = {}
    if not path.is_file():
        return equivalent, accepted
    section = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip().lower()
            if name in ("equivalent", "survivors"):
                section = "equivalent"
            elif name in ("accepted_untested", "accepted"):
                section = "accepted"
            else:
                section = None
            continue
        if section is None or not line or line.startswith("#"):
            continue
        if "=" in line:
            k, _, v = line.partition("=")
            kid = k.strip().strip('"').strip("'")
            reason = v.strip().strip('"').strip("'")
            if kid.isdigit() and reason:
                if section == "equivalent":
                    equivalent[kid] = reason
                else:
                    accepted[kid] = reason
    return equivalent, accepted

equivalent, accepted = load_allowlist(equiv_path)
allowed = {**equivalent, **accepted}
overlap = sorted(set(equivalent) & set(accepted), key=int)
uniq = sorted(set(survived_ids), key=lambda x: int(x) if x.isdigit() else 0)
unlisted = [i for i in uniq if i not in allowed]
stale = [i for i in allowed if i not in set(uniq)]
chunks.append(f"survivor_ids={','.join(uniq)}")
chunks.append(f"survivor_count={survivor_count}")
chunks.append(f"listed_equivalent={','.join(sorted(equivalent, key=int))}")
chunks.append(f"listed_accepted_untested={','.join(sorted(accepted, key=int))}")
chunks.append(f"unlisted_survivors={','.join(unlisted)}")
chunks.append(f"stale_allowlist_entries={','.join(stale)}")
report.write_text("\n".join(chunks) + "\n", encoding="utf-8")
print(
    f"Parsed survivor_count={survivor_count} unlisted={len(unlisted)} "
    f"equivalent={len(equivalent)} accepted_untested={len(accepted)} stale={len(stale)}"
)
if overlap:
    print("ERROR: mutant ids listed in both [equivalent] and [accepted_untested]:")
    for i in overlap:
        print(f"  - mutant {i}")
    raise SystemExit(2)
if unlisted:
    print(
        "ERROR: unlisted surviving mutants "
        "(kill behaviourally, or list under [equivalent] / [accepted_untested]):"
    )
    for i in unlisted:
        print(f"  - mutant {i}")
    raise SystemExit(2)
if stale:
    print("WARNING: allowlist has stale ids (remove when convenient):")
    for i in stale:
        bucket = "equivalent" if i in equivalent else "accepted_untested"
        print(f"  - {i} [{bucket}]: {allowed.get(i)}")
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
echo "MUTMUT OK ($COUNT ≤ $MAX; all survivors listed as equivalent with reasons, or none)"
exit 0
