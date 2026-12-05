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

# Default release/CI scope: ALL security-critical modules (not a subset).
# Also used to narrow post-run restore (mutmut 2 mutates in place).
MUTATE_PATHS=(
  clipvault/secrets.py
  clipvault/crypto.py
  clipvault/storage.py
  clipvault/lock.py
  clipvault/memory_store.py
  clipvault/sandbox.py
)
PATHS="$(IFS=','; echo "${MUTATE_PATHS[*]}")"

# mutmut 2 rewrites these files in place and the restore below checks them out
# from the index, so refuse to start while they hold uncommitted edits.
DIRTY="$(git -C "$ROOT" status --porcelain -- "${MUTATE_PATHS[@]}")"
if [[ -n "$DIRTY" ]]; then
  echo "ERROR: uncommitted changes in mutated files (commit or stash first):" >&2
  echo "$DIRTY" >&2
  exit 1
fi

# Untracked files present before the run. Mutants can write stray files into
# the checkout (e.g. a db_path mutant creates ./None); remove only new ones.
UNTRACKED_BEFORE="$(mktemp)"
git -C "$ROOT" ls-files --others --exclude-standard -z | sort -z >"$UNTRACKED_BEFORE"

remove_stray_files() {
  local f
  while IFS= read -r -d '' f; do
    echo "Removing stray file written by a mutant: $f" >&2
    rm -f -- "$ROOT/$f"
  done < <(
    git -C "$ROOT" ls-files --others --exclude-standard -z | sort -z \
      | comm -z -13 "$UNTRACKED_BEFORE" -
  )
}

restore_sources() {
  # Narrow restore to mutated paths; log errors instead of swallowing them.
  local out rc=0
  set +e
  out="$(git -C "$ROOT" checkout -- "${MUTATE_PATHS[@]}" 2>&1)"
  rc=$?
  set -e
  if [[ "$rc" -ne 0 ]]; then
    echo "WARNING: narrow mutmut restore failed (rc=$rc): $out" >&2
    set +e
    out="$(git -C "$ROOT" checkout -- clipvault/ 2>&1)"
    rc=$?
    set -e
    if [[ "$rc" -ne 0 ]]; then
      echo "ERROR: failed to restore clipvault/ after mutmut (rc=$rc): $out" >&2
    fi
  fi
}
trap 'restore_sources; remove_stray_files; rm -f "$UNTRACKED_BEFORE"' EXIT INT TERM

if ! command -v mutmut >/dev/null 2>&1; then
  python3 -m pip install -q --user 'mutmut>=2.4,<3'
fi
MUT_VER="$(python3 -c 'import importlib.metadata as m; print(m.version("mutmut"))' 2>/dev/null || echo '?')"
case "$MUT_VER" in
  3*|4*)
    python3 -m pip install -q --user --force-reinstall 'mutmut>=2.4,<3'
    ;;
esac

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
  tests.test_mutmut_kill_security \\
  tests.test_secrets tests.test_secrets_detection_extra \\
  tests.test_memory_store tests.test_memory_store_images \\
  tests.test_lock tests.test_lock_pin_paths \\
  tests.test_crypto_keyring tests.test_storage \\
  tests.test_sandbox_full tests.test_security_critical_coverage -q
EOF
chmod +x "$RUNNER_WRAP"
# Quote runner path safely for shells/spaces (mutmut passes --runner to a shell).
RUNNER_Q="$(printf '%q' "$RUNNER_WRAP")"
mutmut run \
  --paths-to-mutate="$PATHS" \
  --use-coverage \
  --runner="$RUNNER_Q" \
  --tests-dir=tests/ \
  --swallow-output \
  2>dist/mutmut.stderr | tee dist/mutmut.stdout
MUT_RC=${PIPESTATUS[0]}
set -e

restore_sources
remove_stray_files

# Bind the gate to this run: mutmut 2 sets bit 1 of its exit code on a fatal
# error (bits 2/4/8 = survived/timeout/suspicious), and a completed run ends
# its progress line at N/N. A cache left by an earlier run is not evidence.
if (( MUT_RC & 1 )); then
  echo "ERROR: mutmut run failed (exit $MUT_RC; fatal bit set)" >&2
  exit 1
fi
if ! python3 - <<'PY_DONE'
import re, sys
text = open("dist/mutmut.stdout", encoding="utf-8", errors="replace").read()
done = re.findall(r"(\d+)/(\d+)", text)
sys.exit(0 if done and done[-1][0] == done[-1][1] and int(done[-1][1]) > 0 else 1)
PY_DONE
then
  echo "ERROR: mutmut did not report a completed run (no final N/N progress)" >&2
  exit 1
fi

python3 - <<'PY'
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

report = Path("dist/mutmut-survivors.txt")
equiv_path = Path("tests/mutmut_equivalent_survivors.toml")
chunks: list[str] = []

# Survivor rows: prefer sqlite identities (file, line, mutation index). Numeric
# cache IDs alone never authorize an allowlist hit (IDs drift across caches).
IDENTITY_RE = re.compile(
    r"^(?P<file>[\w./\-]+\.py):(?P<line>\d+)(?::(?P<idx>\d+))?\s*[—\-]"
)


def _norm_file(path: str) -> str:
    p = path.replace("\\", "/")
    if "clipvault/" in p:
        p = p[p.index("clipvault/") :]
    return p


def load_survivors_from_cache(cache: Path) -> list[dict]:
    con = sqlite3.connect(cache)
    rows = con.execute(
        """
        SELECT m.id, sf.filename, l.line_number, m."index"
        FROM Mutant m
        JOIN Line l ON m.line = l.id
        JOIN SourceFile sf ON l.sourcefile = sf.id
        WHERE m.status = 'bad_survived'
        ORDER BY m.id
        """
    ).fetchall()
    con.close()
    out = []
    for mid, filename, line_number, mindex in rows:
        out.append(
            {
                "id": str(mid),
                "file": _norm_file(str(filename)),
                "line": int(line_number),
                "index": int(mindex),
            }
        )
    return out


survivors: list[dict] = []
cache = Path(".mutmut-cache")
cache_ok = cache.is_file()
if cache_ok:
    try:
        survivors = load_survivors_from_cache(cache)
    except Exception as e:
        chunks.append(f"cache identity join failed: {e}")
        cache_ok = False

# Machine-readable IDs (avoids parsing "(N)" / "101-103" from human results).
result_ids_ok = False
id_mismatch = False
try:
    rid_out = subprocess.check_output(
        ["mutmut", "result-ids", "survived"],
        text=True,
        stderr=subprocess.STDOUT,
    ).strip()
    result_ids_ok = True
    rid_ids = [x for x in rid_out.split() if x.isdigit()]
    if not survivors and rid_ids:
        survivors = [{"id": i, "file": "", "line": 0, "index": -1} for i in rid_ids]
    elif survivors and rid_ids:
        # Prefer cache identities; ensure ID set matches result-ids when both exist.
        cache_ids = {s["id"] for s in survivors}
        if cache_ids != set(rid_ids):
            id_mismatch = True
            chunks.append(
                "NOTE: .mutmut-cache survived IDs differ from "
                f"`mutmut result-ids survived` (cache={sorted(cache_ids, key=int)} "
                f"result-ids={rid_ids})"
            )
except Exception as e:
    chunks.append(f"mutmut result-ids survived failed: {e}")

results_ok = False
try:
    out = subprocess.check_output(["mutmut", "results"], text=True, stderr=subprocess.STDOUT)
    results_ok = True
except Exception as e:
    out = f"mutmut results failed: {e}\n"
chunks.append(out.strip())

# Survivor identities must come from the cache this run wrote, and agree with
# `mutmut result-ids survived` from the same cache.
collected = cache_ok and result_ids_ok and not id_mismatch
if not collected:
    print(
        "ERROR: cannot collect mutmut results "
        "(need readable .mutmut-cache and matching `mutmut result-ids survived`)",
        file=sys.stderr,
    )
    report.write_text("\n".join(chunks) + "\n", encoding="utf-8")
    raise SystemExit(1)

# Last-resort textual parse only when we have zero IDs from cache/result-ids.
if not survivors and results_ok:
    survived_ids: list[str] = []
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
            # Drop bare "(N)" section counts by ignoring numbers in parentheses.
            line_wo_counts = re.sub(r"\(\s*\d+\s*\)", " ", line_wo_ranges)
            survived_ids.extend(re.findall(r"\b(\d+)\b", line_wo_counts))
    survivors = [{"id": i, "file": "", "line": 0, "index": -1} for i in sorted(set(survived_ids), key=int)]

if not survivors and results_ok:
    if not re.search(r"no survivors|0 survived|Survived\s*\(0\)", out, re.I):
        if len(out.strip()) < 8:
            print("ERROR: mutmut results output unusable; cannot gate survivors", file=sys.stderr)
            report.write_text("\n".join(chunks) + "\n", encoding="utf-8")
            raise SystemExit(1)

summary = Path("dist/mutmut.stdout").read_text(encoding="utf-8", errors="replace")
chunks.append("--- stdout (tail) ---")
chunks.append(summary[-4000:])


def load_allowlist(path: Path) -> tuple[list[dict], list[dict]]:
    """Parse allowlist; authorization uses source identity from the reason text."""
    equivalent: list[dict] = []
    accepted: list[dict] = []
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
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        kid = k.strip().strip('"').strip("'")
        reason = v.strip().strip('"').strip("'")
        if not reason:
            continue
        m = IDENTITY_RE.match(reason)
        if not m:
            print(
                f"ERROR: allowlist entry {kid!r} reason must start with "
                f"'path/file.py:LINE — ...' or 'path/file.py:LINE:INDEX — ...'",
                file=sys.stderr,
            )
            raise SystemExit(2)
        entry = {
            "legacy_id": kid if kid.isdigit() else None,
            "file": _norm_file(m.group("file")),
            "line": int(m.group("line")),
            "index": int(m.group("idx")) if m.group("idx") is not None else None,
            "reason": reason,
        }
        (equivalent if section == "equivalent" else accepted).append(entry)
    return equivalent, accepted


def identity_key(file: str, line: int, index: int | None) -> str:
    if index is None or index < 0:
        return f"{file}:{line}"
    return f"{file}:{line}:{index}"


def entry_matches(surv: dict, entry: dict) -> bool:
    if not surv.get("file") or surv.get("line", 0) <= 0:
        return False
    if _norm_file(surv["file"]) != entry["file"] or int(surv["line"]) != entry["line"]:
        return False
    if entry["index"] is None:
        return True
    return int(surv.get("index", -1)) == entry["index"]


equivalent, accepted = load_allowlist(equiv_path)
allowed_entries = equivalent + accepted
# Overlap: same source identity in both sections
eq_keys = {identity_key(e["file"], e["line"], e["index"]) for e in equivalent}
ac_keys = {identity_key(e["file"], e["line"], e["index"]) for e in accepted}
overlap = sorted(eq_keys & ac_keys)

unlisted: list[str] = []
matched_entry_keys: set[str] = set()
for s in survivors:
    hit = next((e for e in allowed_entries if entry_matches(s, e)), None)
    label = (
        f"{s['id']}@{identity_key(s['file'], s['line'], s.get('index'))}"
        if s.get("file")
        else s["id"]
    )
    if hit is None:
        # Without source identity we cannot authorize by numeric id alone.
        unlisted.append(label)
    else:
        matched_entry_keys.add(identity_key(hit["file"], hit["line"], hit["index"]))

stale = [
    identity_key(e["file"], e["line"], e["index"])
    for e in allowed_entries
    if identity_key(e["file"], e["line"], e["index"]) not in matched_entry_keys
]

survivor_count = len(survivors)
uniq_ids = [s["id"] for s in survivors]
chunks.append(f"survivor_ids={','.join(uniq_ids)}")
chunks.append(
    "survivor_identities="
    + ",".join(
        identity_key(s["file"], s["line"], s.get("index")) if s.get("file") else s["id"]
        for s in survivors
    )
)
chunks.append(f"survivor_count={survivor_count}")
chunks.append(f"listed_equivalent={len(equivalent)}")
chunks.append(f"listed_accepted_untested={len(accepted)}")
chunks.append(f"unlisted_survivors={','.join(unlisted)}")
chunks.append(f"stale_allowlist_entries={','.join(stale)}")
chunks.append("results_collected=1")
report.write_text("\n".join(chunks) + "\n", encoding="utf-8")
print(
    f"Parsed survivor_count={survivor_count} unlisted={len(unlisted)} "
    f"equivalent={len(equivalent)} accepted_untested={len(accepted)} stale={len(stale)}"
)
if overlap:
    print("ERROR: source identities listed in both [equivalent] and [accepted_untested]:")
    for i in overlap:
        print(f"  - {i}")
    raise SystemExit(2)
if any(not s.get("file") for s in survivors) and survivors:
    print(
        "ERROR: survived mutants lack source identities from .mutmut-cache; "
        "cannot authorize allowlist entries by numeric id alone",
        file=sys.stderr,
    )
    raise SystemExit(2)
if unlisted:
    print(
        "ERROR: unlisted surviving mutants "
        "(kill behaviourally, or list under [equivalent] / [accepted_untested] "
        "with 'file.py:LINE — reason'):"
    )
    for i in unlisted:
        print(f"  - mutant {i}")
    raise SystemExit(2)
if stale:
    print("WARNING: allowlist has stale identities (remove when convenient):")
    for i in stale:
        print(f"  - {i}")
PY

COUNT=$(python3 -c "import re; t=open('$REPORT').read(); m=re.search(r'survivor_count=(\d+)', t); print(m.group(1) if m else 999)")
if ! grep -q 'results_collected=1' "$REPORT"; then
  echo "ERROR: mutmut survivor collection did not complete" >&2
  exit 1
fi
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
# Respect mutmut non-zero exit unless survivors were properly collected and gated.
if [[ "$MUT_RC" -ne 0 ]]; then
  if grep -q 'results_collected=1' "$REPORT" && [[ "$COUNT" -le "$MAX" ]]; then
    echo "NOTE: mutmut exited $MUT_RC but survivors collected and gated OK ($COUNT ≤ $MAX)"
  else
    echo "ERROR: mutmut exited $MUT_RC and survivors were not properly collected/gated" >&2
    exit 1
  fi
fi
echo "MUTMUT OK ($COUNT ≤ $MAX; all survivors listed as equivalent with reasons, or none)"
exit 0
