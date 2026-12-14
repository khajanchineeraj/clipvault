#!/usr/bin/env bash
# Mutation testing for ALL security-critical ClipVault modules (mutmut 2.x).
# Major/minor releases (release.yml → mutmut.yml) and local runs only; not on PRs.
# Every surviving mutant must be killed by a behavioural test OR listed in
# tests/mutmut_equivalent_survivors.toml under [equivalent] (truly no observable
# behaviour change) or [accepted_untested] (behaviour differs; impractical to
# test — reason required). Survivor count may only ratchet down
# (tests/mutmut_threshold.txt). No source-file / exact-line freeze kills.
#
# Usage:
#   scripts/run_mutmut.sh                  # full run: every security module
#   scripts/run_mutmut.sh --changed REF    # only security modules changed since REF
#
# Speed (CV-14): each module runs in its own throwaway copy, in parallel
# (CLIPVAULT_MUTMUT_JOBS, default: number of CPUs). Each mutant runs only the
# tests that execute its line (mutmut_config.py, per-test coverage contexts
# from scripts/mutmut_coverage.py) and stops at the first failing test.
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

usage() {
  sed -n '10,12p' "$0" | sed 's/^# \{0,1\}//'
}

CHANGED_REF=""
while (($#)); do
  case "$1" in
    --changed)
      if [[ $# -lt 2 || -z "$2" ]]; then
        echo "ERROR: --changed needs a git ref" >&2
        exit 2
      fi
      CHANGED_REF="$2"
      shift 2
      ;;
    --changed=*)
      CHANGED_REF="${1#--changed=}"
      if [[ -z "$CHANGED_REF" ]]; then
        echo "ERROR: --changed needs a git ref" >&2
        exit 2
      fi
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

THRESHOLD_FILE="$ROOT/tests/mutmut_threshold.txt"
EQUIV_FILE="$ROOT/tests/mutmut_equivalent_survivors.toml"
# A --changed run is local feedback, never release evidence: it writes to its
# own directory so it cannot remove or replace a full run's files in dist/.
if [[ -n "$CHANGED_REF" ]]; then
  OUT="$ROOT/dist/mutmut-changed"
else
  OUT="$ROOT/dist"
fi
REPORT="$OUT/mutmut-survivors.txt"
MUT_STDOUT="$OUT/mutmut.stdout"
MUT_STDERR="$OUT/mutmut.stderr"
mkdir -p "$OUT"
rm -f "$REPORT" "$MUT_STDOUT" "$MUT_STDERR" "$OUT"/mutmut-cache*.sqlite

# Default release/CI scope: ALL security-critical modules (not a subset).
ALL_PATHS=(
  clipvault/secrets.py
  clipvault/crypto.py
  clipvault/storage.py
  clipvault/memory_store.py
  clipvault/sandbox.py
)
# The mutmut test set (also setup.cfg [mutmut] runner). Kill tests first.
TEST_MODULES=(
  tests.test_mutmut_kill_security
  tests.test_secrets tests.test_secrets_detection_extra
  tests.test_memory_store tests.test_memory_store_images
  tests.test_crypto_keyring tests.test_storage
  tests.test_sandbox_full tests.test_security_critical_coverage
)

MUTATE_PATHS=()
if [[ -n "$CHANGED_REF" ]]; then
  # Only a full run may set the threshold; a subset count is not a full-run limit.
  if [[ ! -f "$THRESHOLD_FILE" ]]; then
    echo "ERROR: $THRESHOLD_FILE is missing; restore it, or run a full mutmut run to set it" >&2
    exit 1
  fi
  if ! git -C "$ROOT" rev-parse --verify --quiet "${CHANGED_REF}^{commit}" >/dev/null; then
    echo "ERROR: --changed: not a commit: $CHANGED_REF" >&2
    exit 2
  fi
  # Committed and uncommitted changes since REF.
  CHANGED_FILES="$(git -C "$ROOT" diff --name-only "$CHANGED_REF" -- "${ALL_PATHS[@]}")"
  for p in "${ALL_PATHS[@]}"; do
    if grep -qxF "$p" <<<"$CHANGED_FILES"; then
      MUTATE_PATHS+=("$p")
    fi
  done
  if [[ ${#MUTATE_PATHS[@]} -eq 0 ]]; then
    echo "MUTMUT SKIP: no security module changed since $CHANGED_REF (full run: no --changed)"
    exit 0
  fi
else
  MUTATE_PATHS=("${ALL_PATHS[@]}")
fi

JOBS="${CLIPVAULT_MUTMUT_JOBS:-$(nproc)}"
if ! [[ "$JOBS" =~ ^[1-9][0-9]*$ ]]; then
  echo "ERROR: CLIPVAULT_MUTMUT_JOBS must be a positive integer (got '$JOBS')" >&2
  exit 2
fi

# mutmut 2 rewrites sources in place and mutants can write stray files, so it
# runs in throwaway copies of the checkout (tracked + untracked, not ignored:
# exactly the files under test), one per module. The developer's checkout is
# never mutated, restored or cleaned, and every run starts with an empty
# .mutmut-cache and fresh coverage data, so results come only from the current
# test suite.
WORK="$(mktemp -d /tmp/clipvault-mutmut.XXXXXX)"
# Each module's worker runs as its own job (set -m: own process group), so an
# interrupt can stop a worker with its mutmut and test processes before the
# work copies are removed.
set -m
cleanup() {
  local pgid
  for pgid in $(jobs -pr); do
    kill -TERM -- "-$pgid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
BASE="$WORK/base"
mkdir -p "$BASE"
git -C "$ROOT" ls-files -co --exclude-standard -z \
  | (cd "$ROOT" && tar --null -T - -cf -) \
  | tar -xf - -C "$BASE"
cd "$BASE"

# This script does not install anything into your Python: prepare it first with
# the hash-pinned lock (mutmut 2.x), e.g. in a venv:
#   python3 -m pip install --require-hashes -r requirements/ci.txt
MUT_VER="$(python3 -c 'import importlib.metadata as m; print(m.version("mutmut"))' 2>/dev/null || echo '?')"
case "$MUT_VER" in
  2.*) ;;
  *)
    echo "ERROR: mutmut 2.x is required (found: $MUT_VER)." >&2
    echo "Install it with: python3 -m pip install --require-hashes -r requirements/ci.txt" >&2
    exit 1
    ;;
esac

echo "=== mutmut $MUT_VER on: ${MUTATE_PATHS[*]} (jobs=$JOBS, use-coverage, fresh cache per module) ==="

# --use-coverage data for exactly this source (never a stale .coverage), with
# one coverage context per test for mutmut_config.py's test selection.
export PYTHONPATH="$BASE"
python3 scripts/mutmut_coverage.py

# One copy per module. Coverage stores absolute paths, so point each copy's
# .coverage at its own files.
declare -a NAMES=()
for p in "${MUTATE_PATHS[@]}"; do
  name="$(basename "$p" .py)"
  NAMES+=("$name")
  dir="$WORK/$name"
  cp -a "$BASE" "$dir"
  python3 - "$dir/.coverage" "$BASE" "$dir" <<'PY_REPATH'
import sqlite3
import sys

db, old, new = sys.argv[1], sys.argv[2].rstrip("/") + "/", sys.argv[3].rstrip("/") + "/"
con = sqlite3.connect(db)
rows = con.execute("SELECT id, path FROM file").fetchall()
for fid, path in rows:
    if not path.startswith(old):
        sys.exit(f"ERROR: unexpected coverage path outside the work copy: {path}")
    con.execute("UPDATE file SET path = ? WHERE id = ?", (new + path[len(old):], fid))
con.commit()
con.close()
PY_REPATH
  # Wrapper avoids shell-quoting bugs when mutmut invokes the runner. With no
  # arguments it runs the whole mutmut test set (baseline and fallback); with
  # test ids (from mutmut_config.py) only those. -f: stop at the first failure.
  cat >"$dir/mutmut_runner.sh" <<EOF
#!/bin/bash
export PYTHONPATH="$dir"
export CLIPVAULT_FORCE_FILE_KEYRING="\${CLIPVAULT_FORCE_FILE_KEYRING:-1}"
cd "$dir"
if [[ \$# -eq 0 ]]; then
  set -- ${TEST_MODULES[*]}
fi
exec python3 -m unittest -f -q "\$@"
EOF
  chmod +x "$dir/mutmut_runner.sh"
done

run_module() {
  local name="$1" path="$2"
  local dir="$WORK/$name"
  local runner_q
  runner_q="$(printf '%q' "$dir/mutmut_runner.sh")"
  local start=$SECONDS rc=0
  (
    cd "$dir"
    export PYTHONPATH="$dir"
    export CLIPVAULT_MUTMUT_RUNNER="$runner_q"
    export CLIPVAULT_MUTMUT_TEST_MODULES="${TEST_MODULES[*]}"
    # Parallel copies must not share per-user state, and mutants (for example of
    # a default path) must never reach the real home (CV-15). PATH and
    # PYTHONUSERBASE keep the real ~/.local tools visible.
    export PYTHONUSERBASE="${PYTHONUSERBASE:-$(python3 -m site --user-base)}"
    export HOME="$dir/.home"
    # This subshell is the left side of `||`, so set -e does not stop it.
    mkdir -p "$HOME" || exit 1
    export XDG_CONFIG_HOME="$dir/.xdg/config" XDG_DATA_HOME="$dir/.xdg/data"
    export XDG_CACHE_HOME="$dir/.xdg/cache" XDG_STATE_HOME="$dir/.xdg/state"
    mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$XDG_STATE_HOME" || exit 1
    exec mutmut run \
      --paths-to-mutate="$path" \
      --use-coverage \
      --runner="$runner_q" \
      --tests-dir=tests/ \
      --swallow-output \
      >"$dir/mutmut.stdout" 2>"$dir/mutmut.stderr"
  ) || rc=$?
  echo "$rc" >"$dir/mutmut.rc"
  echo "--- $path: mutmut exit $rc in $((SECONDS - start))s"
}

RUN_START=$SECONDS
running=0
for i in "${!NAMES[@]}"; do
  if ((running >= JOBS)); then
    wait -n
    running=$((running - 1))
  fi
  run_module "${NAMES[$i]}" "${MUTATE_PATHS[$i]}" &
  running=$((running + 1))
done
wait
echo "=== mutmut finished in $((SECONDS - RUN_START))s ==="

# Keep each run's cache and output beside the report (the work copies are
# deleted on exit). If an archive copy fails, keep the work copies and fail:
# they are the only evidence.
MUT_RC=0
for i in "${!NAMES[@]}"; do
  name="${NAMES[$i]}"
  dir="$WORK/$name"
  if ! { cp -f "$dir/.mutmut-cache" "$OUT/mutmut-cache-$name.sqlite" \
    && { echo "=== ${MUTATE_PATHS[$i]} ==="; cat "$dir/mutmut.stdout"; } >>"$MUT_STDOUT" \
    && { echo "=== ${MUTATE_PATHS[$i]} ==="; cat "$dir/mutmut.stderr"; } >>"$MUT_STDERR"; }; then
    trap - EXIT INT TERM
    echo "ERROR: could not archive mutmut results for $name to $OUT; kept them in $WORK" >&2
    exit 1
  fi
done

# Bind the gate to this run: mutmut 2 sets bit 1 of its exit code on a fatal
# error (bits 2/4/8 = survived/timeout/suspicious), and a completed run ends
# its progress line at N/N.
for i in "${!NAMES[@]}"; do
  name="${NAMES[$i]}"
  dir="$WORK/$name"
  rc="$(cat "$dir/mutmut.rc")"
  MUT_RC=$((MUT_RC | rc))
  if ((rc & 1)); then
    echo "ERROR: mutmut run failed for ${MUTATE_PATHS[$i]} (exit $rc; fatal bit set)" >&2
    tail -20 "$dir/mutmut.stderr" >&2
    exit 1
  fi
  # Timeouts and suspicious mutants are unresolved results, never a pass.
  if ((rc & 4)) || ((rc & 8)); then
    echo "ERROR: mutmut reported timeout/suspicious mutants for ${MUTATE_PATHS[$i]} (exit $rc); resolve them" >&2
    exit 1
  fi
  if ! MOD_STDOUT="$dir/mutmut.stdout" python3 - <<'PY_DONE'
import os, re, sys
text = open(os.environ["MOD_STDOUT"], encoding="utf-8", errors="replace").read()
done = re.findall(r"(\d+)/(\d+)", text)
sys.exit(0 if done and done[-1][0] == done[-1][1] and int(done[-1][1]) > 0 else 1)
PY_DONE
  then
    echo "ERROR: mutmut did not report a completed run for ${MUTATE_PATHS[$i]} (no final N/N progress)" >&2
    exit 1
  fi
done

MUT_DIRS="$(for n in "${NAMES[@]}"; do echo "$WORK/$n"; done)" \
MUTATED_FILES="$(printf '%s\n' "${MUTATE_PATHS[@]}")" \
REPORT="$REPORT" EQUIV_FILE="$EQUIV_FILE" MUT_STDOUT="$MUT_STDOUT" python3 - <<'PY'
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

report = Path(os.environ["REPORT"])
equiv_path = Path(os.environ["EQUIV_FILE"])
mut_dirs = [Path(d) for d in os.environ["MUT_DIRS"].split("\n") if d]
mutated_files = {f for f in os.environ["MUTATED_FILES"].split("\n") if f}
chunks: list[str] = []

# Survivor rows: prefer sqlite identities (file, line, mutation index). Numeric
# cache IDs alone never authorize an allowlist hit (IDs drift across caches).
# Every allowlist entry names one exact mutant: file:LINE:INDEX, where INDEX
# is mutmut's per-line mutation index. A line-only entry would also allow any
# new mutant added on that line later.
IDENTITY_RE = re.compile(r"^(?P<file>[\w./\-]+\.py):(?P<line>\d+):(?P<idx>\d+)\s*[—\-]")


def _norm_file(path: str) -> str:
    p = path.replace("\\", "/")
    if "clipvault/" in p:
        p = p[p.index("clipvault/") :]
    return p


def load_survivors_from_cache(cache: Path, tag: str) -> list[dict]:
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
                "id": f"{tag}#{mid}",
                "file": _norm_file(str(filename)),
                "line": int(line_number),
                "index": int(mindex),
            }
        )
    return out


def collect(work: Path) -> tuple[list[dict], bool]:
    """Survivors of one module's run; False if they cannot be collected."""
    tag = work.name
    survivors: list[dict] = []
    cache = work / ".mutmut-cache"
    cache_ok = cache.is_file()
    if cache_ok:
        try:
            survivors = load_survivors_from_cache(cache, tag)
        except Exception as e:
            chunks.append(f"[{tag}] cache identity join failed: {e}")
            cache_ok = False

    # Machine-readable IDs (avoids parsing "(N)" / "101-103" from human results).
    result_ids_ok = False
    id_mismatch = False
    try:
        rid_out = subprocess.check_output(
            ["mutmut", "result-ids", "survived"],
            text=True,
            stderr=subprocess.STDOUT,
            cwd=work,
        ).strip()
        result_ids_ok = True
        rid_ids = [f"{tag}#{x}" for x in rid_out.split() if x.isdigit()]
        if not survivors and rid_ids:
            survivors = [{"id": i, "file": "", "line": 0, "index": -1} for i in rid_ids]
        elif survivors and rid_ids:
            # Prefer cache identities; ensure ID set matches result-ids when both exist.
            cache_ids = {s["id"] for s in survivors}
            if cache_ids != set(rid_ids):
                id_mismatch = True
                chunks.append(
                    f"NOTE: [{tag}] .mutmut-cache survived IDs differ from "
                    f"`mutmut result-ids survived` (cache={sorted(cache_ids)} "
                    f"result-ids={rid_ids})"
                )
    except Exception as e:
        chunks.append(f"[{tag}] mutmut result-ids survived failed: {e}")

    results_ok = False
    try:
        out = subprocess.check_output(
            ["mutmut", "results"], text=True, stderr=subprocess.STDOUT, cwd=work
        )
        results_ok = True
    except Exception as e:
        out = f"mutmut results failed: {e}\n"
    chunks.append(f"--- [{tag}] mutmut results ---")
    chunks.append(out.strip())

    # Survivor identities must come from the cache this run wrote, and agree with
    # `mutmut result-ids survived` from the same cache.
    if not (cache_ok and result_ids_ok and not id_mismatch):
        return survivors, False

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
        survivors = [
            {"id": f"{tag}#{i}", "file": "", "line": 0, "index": -1}
            for i in sorted(set(survived_ids), key=int)
        ]

    if not survivors and results_ok:
        if not re.search(r"no survivors|0 survived|Survived\s*\(0\)", out, re.I):
            if len(out.strip()) < 8:
                print(
                    f"ERROR: [{tag}] mutmut results output unusable; cannot gate survivors",
                    file=sys.stderr,
                )
                return survivors, False
    return survivors, True


survivors: list[dict] = []
for work in mut_dirs:
    got, ok = collect(work)
    if not ok:
        print(
            f"ERROR: cannot collect mutmut results for {work.name} "
            "(need readable .mutmut-cache and matching `mutmut result-ids survived`)",
            file=sys.stderr,
        )
        report.write_text("\n".join(chunks) + "\n", encoding="utf-8")
        raise SystemExit(1)
    survivors.extend(got)

summary = Path(os.environ["MUT_STDOUT"]).read_text(encoding="utf-8", errors="replace")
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
                f"'path/file.py:LINE:INDEX — ...' (one exact mutant)",
                file=sys.stderr,
            )
            raise SystemExit(2)
        entry = {
            "legacy_id": kid if kid.isdigit() else None,
            "file": _norm_file(m.group("file")),
            "line": int(m.group("line")),
            "index": int(m.group("idx")),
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
    return (
        _norm_file(surv["file"]) == entry["file"]
        and int(surv["line"]) == entry["line"]
        and int(surv.get("index", -1)) == entry["index"]
    )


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

# Only entries for modules mutated in this run can be stale (--changed runs a subset).
stale = [
    identity_key(e["file"], e["line"], e["index"])
    for e in allowed_entries
    if e["file"] in mutated_files
    and identity_key(e["file"], e["line"], e["index"]) not in matched_entry_keys
]

survivor_count = len(survivors)
uniq_ids = [s["id"] for s in survivors]
chunks.append(f"mutated_files={','.join(sorted(mutated_files))}")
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
        "with 'file.py:LINE:INDEX — reason'):"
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
