#!/usr/bin/env bash
# Time-boxed Atheris fuzz runs for CI. Exit non-zero on any crash/hang kill.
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
# LibFuzzer args
FUZZ_ARGS=(-max_total_time="${SECS}" -timeout=10 -rss_limit_mb=1024 -artifact_prefix="${ROOT}/fuzz/artifacts/")

if ! python3 -c "import atheris" >/dev/null 2>&1; then
  echo "Installing atheris (dev-only)…"
  python3 -m pip install -q 'atheris>=2.3.0'
fi

mkdir -p "$ROOT/fuzz/artifacts"

TARGETS=(
  fuzz_secrets
  fuzz_crypto_storage
  fuzz_image
  fuzz_config
)

run_one() {
  local name="$1"
  local script="$ROOT/fuzz/${name}.py"
  local corpus="$ROOT/fuzz/corpus/${name}"
  mkdir -p "$corpus"
  echo ""
  echo "========== fuzz:${name} (${SECS}s) =========="
  local cmd=(python3 "$script" "${FUZZ_ARGS[@]}" "$corpus")
  # Image target needs a display for Gdk
  if [[ "$name" == "fuzz_image" ]]; then
    if command -v xvfb-run >/dev/null 2>&1; then
      cmd=(xvfb-run -a -s '-screen 0 800x600x24' python3 "$script" "${FUZZ_ARGS[@]}" "$corpus")
    fi
  fi
  set +e
  "${cmd[@]}"
  local rc=$?
  set -e
  # LibFuzzer returns 0 on clean timeout; non-zero on crash / OOM / timeout-of-input
  if [[ "$rc" -ne 0 ]]; then
    echo "FUZZ FAIL: ${name} exit ${rc}" >&2
    ls -la "$ROOT/fuzz/artifacts/" 2>/dev/null || true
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
