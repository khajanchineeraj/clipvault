#!/usr/bin/env bash
# Time-boxed Atheris fuzz runs for CI. Exit non-zero on any crash/hang kill.
# Corpus is copied to a temp dir so libFuzzer never mutates the git tree
# (debian-sid / dpkg-source require a clean source tree).
# Usage: ./scripts/run_fuzz.sh [seconds_per_target]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export CLIPVAULT_FORCE_FILE_KEYRING="${CLIPVAULT_FORCE_FILE_KEYRING:-1}"
export GDK_BACKEND="${GDK_BACKEND:-x11}"
export NO_AT_BRIDGE=1
export GTK_A11Y=none

SECS="${1:-60}"
WORKDIR="$(mktemp -d /tmp/clipvault-fuzz-XXXXXX)"
cleanup() { rm -rf "$WORKDIR"; }
trap cleanup EXIT

ART_DIR="$WORKDIR/artifacts"
mkdir -p "$ART_DIR"
# LibFuzzer args — artifacts only under temp dir
FUZZ_ARGS=(-max_total_time="${SECS}" -timeout=10 -rss_limit_mb=1024 -artifact_prefix="${ART_DIR}/")

if ! python3 -c "import atheris" >/dev/null 2>&1; then
  # Not installed here, so a check never changes your Python's packages.
  echo "ERROR: atheris is missing (Python 3.12+). Install the hash-pinned lock:" >&2
  echo "  python3 -m pip install --require-hashes -r requirements/fuzz.txt" >&2
  exit 1
fi

TARGETS=(
  fuzz_secrets
  fuzz_crypto_storage
  fuzz_image
  fuzz_config
)

run_one() {
  local name="$1"
  local script="$ROOT/fuzz/${name}.py"
  local seed_corpus="$ROOT/fuzz/corpus/${name}"
  local run_corpus="$WORKDIR/corpus/${name}"
  mkdir -p "$run_corpus"
  if [[ -d "$seed_corpus" ]]; then
    # Copy seeds; do not write back into the repo
    cp -a "$seed_corpus"/. "$run_corpus"/ 2>/dev/null || true
  fi
  echo ""
  echo "========== fuzz:${name} (${SECS}s) =========="
  local cmd=(python3 "$script" "${FUZZ_ARGS[@]}" "$run_corpus")
  # Image target needs a display for Gdk
  if [[ "$name" == "fuzz_image" ]]; then
    if command -v xvfb-run >/dev/null 2>&1; then
      cmd=(xvfb-run -a -s '-screen 0 800x600x24' python3 "$script" "${FUZZ_ARGS[@]}" "$run_corpus")
    fi
  fi
  set +e
  "${cmd[@]}"
  local rc=$?
  set -e
  # LibFuzzer returns 0 on clean timeout; non-zero on crash / OOM / timeout-of-input
  if [[ "$rc" -ne 0 ]]; then
    echo "FUZZ FAIL: ${name} exit ${rc}" >&2
    ls -la "$ART_DIR" 2>/dev/null || true
    # Preserve crash artifacts for the agent report
    mkdir -p "$ROOT/fuzz/artifacts"
    cp -a "$ART_DIR"/. "$ROOT/fuzz/artifacts/" 2>/dev/null || true
    return "$rc"
  fi
  echo "FUZZ OK: ${name}"
  return 0
}

FAILURES=0
for t in "${TARGETS[@]}"; do
  if ! run_one "$t"; then
    FAILURES=$((FAILURES + 1))
  fi
done

if [[ "$FAILURES" -ne 0 ]]; then
  echo "FUZZ SUMMARY: ${FAILURES} target(s) failed" >&2
  exit 1
fi
echo "FUZZ SUMMARY: all targets clean (${SECS}s each)"
exit 0
