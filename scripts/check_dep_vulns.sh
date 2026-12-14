#!/usr/bin/env bash
# Fail if declared pip dependencies have known OSV vulnerabilities.
# Scans requirements.lock (exact pins) and verifies the cryptography floor
# in requirements.txt / pyproject.toml is not below the locked clean release.
#
# Tools: osv-scanner (preferred), pip-audit (optional). Offline-safe once the
# vulnerability DB is cached; network needed for first DB fetch only.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

LOCK="${ROOT}/requirements.lock"
REQ="${ROOT}/requirements.txt"
PYPROJECT="${ROOT}/pyproject.toml"

if [[ ! -f "$LOCK" ]]; then
  echo "ERROR: missing $LOCK" >&2
  exit 1
fi

# Extract locked cryptography version
LOCKED_CRYPTO="$(
  python3 - <<'PY'
from pathlib import Path
import re
text = Path("requirements.lock").read_text(encoding="utf-8")
m = re.search(r"(?m)^cryptography==([0-9][^\s\\]+)", text)
if not m:
    raise SystemExit("cryptography pin missing from requirements.lock")
print(m.group(1))
PY
)"
echo "Locked cryptography==${LOCKED_CRYPTO}"

# Ensure requirements.txt / pyproject floors are >= locked version
python3 - <<PY
import re
import sys
from pathlib import Path

locked = tuple(int(x) for x in "${LOCKED_CRYPTO}".split("."))

def parse_floor(spec: str):
    m = re.search(r"cryptography\s*>=\s*([0-9]+(?:\.[0-9]+)*)", spec)
    if not m:
        return None
    return tuple(int(x) for x in m.group(1).split("."))

req = Path("requirements.txt").read_text(encoding="utf-8")
floor = parse_floor(req)
if floor is None:
    print("ERROR: requirements.txt missing cryptography>=… floor", file=sys.stderr)
    sys.exit(1)
if floor < locked:
    print(f"ERROR: requirements.txt floor {floor} < locked {locked}", file=sys.stderr)
    sys.exit(1)

pp = Path("pyproject.toml").read_text(encoding="utf-8")
floor_pp = parse_floor(pp)
if floor_pp is None:
    print("ERROR: pyproject.toml missing cryptography>=… floor", file=sys.stderr)
    sys.exit(1)
if floor_pp < locked:
    print(f"ERROR: pyproject.toml floor {floor_pp} < locked {locked}", file=sys.stderr)
    sys.exit(1)

# Debian must stay unversioned so Ubuntu apt 41.x remains installable
control = Path("debian/control").read_text(encoding="utf-8")
if re.search(r"python3-cryptography\s*\(", control):
    print("ERROR: debian/control must not version-pin python3-cryptography", file=sys.stderr)
    sys.exit(1)
if "python3-cryptography" not in control:
    print("ERROR: debian/control missing python3-cryptography Depends", file=sys.stderr)
    sys.exit(1)
print(f"Floor OK (>= {'.'.join(map(str, floor))}); debian Depends unversioned OK")
PY

FAILURES=0

run_osv() {
  local tool=""
  if command -v osv-scanner >/dev/null 2>&1; then
    tool=osv-scanner
  elif [[ -x "${HOME}/.local/bin/osv-scanner" ]]; then
    tool="${HOME}/.local/bin/osv-scanner"
  fi
  if [[ -z "$tool" ]]; then
    echo "NOTE: osv-scanner not installed; attempting install to ~/.local/bin"
    mkdir -p "${HOME}/.local/bin"
    local url="https://github.com/google/osv-scanner/releases/download/v2.3.1/osv-scanner_linux_amd64"
    if curl -fsSL "$url" -o "${HOME}/.local/bin/osv-scanner"; then
      chmod +x "${HOME}/.local/bin/osv-scanner"
      tool="${HOME}/.local/bin/osv-scanner"
    else
      echo "ERROR: osv-scanner unavailable" >&2
      return 1
    fi
  fi
  echo "=== osv-scanner (${tool}) ==="
  # Scan the hashed lock (exact versions Scorecard/OSV can resolve)
  if ! "$tool" --lockfile="requirements.txt:${LOCK}"; then
    return 1
  fi
  # Also scan the declared mins file (should resolve to clean floor)
  if ! "$tool" --lockfile="requirements.txt:${REQ}"; then
    return 1
  fi
  return 0
}

run_pip_audit() {
  if ! python3 -c "import pip_audit" >/dev/null 2>&1; then
    # Not installed here, so a check never changes your Python's packages.
    # A missing pip-audit fails the gate (CI installs requirements/ci.txt first).
    echo "ERROR: pip-audit is missing. Install the hash-pinned lock:" >&2
    echo "  python3 -m pip install --require-hashes -r requirements/ci.txt" >&2
    return 1
  fi
  # --disable-pip: look up the pinned versions without installing into a venv
  # (works because every file here is hashed). The CI and fuzz locks are
  # scanned too, since CI installs them.
  local lock
  for lock in "$LOCK" "${ROOT}/requirements/ci.txt" "${ROOT}/requirements/fuzz.txt"; do
    echo "=== pip-audit (${lock#"${ROOT}"/}, --disable-pip) ==="
    if ! python3 -m pip_audit -r "$lock" --disable-pip; then
      return 1
    fi
  done
  return 0
}

if ! run_osv; then
  echo "osv-scanner FAILED" >&2
  FAILURES=$((FAILURES + 1))
fi

if ! run_pip_audit; then
  echo "pip-audit FAILED" >&2
  FAILURES=$((FAILURES + 1))
fi

if [[ "$FAILURES" -ne 0 ]]; then
  echo "DEP VULN CHECK FAILED (${FAILURES})" >&2
  exit 1
fi
echo "DEP VULN CHECK OK (cryptography==${LOCKED_CRYPTO}, osv-scanner + pip-audit clean)"
exit 0
