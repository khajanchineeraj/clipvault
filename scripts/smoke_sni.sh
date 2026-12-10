#!/usr/bin/env bash
# Smoke: tray helper registers a StatusNotifierItem with a mock watcher.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export CLIPVAULT_FORCE_FILE_KEYRING=1
export CLIPVAULT_RUN_SNI=1
export NO_AT_BRIDGE=1
export GDK_BACKEND=x11
chmod +x "$ROOT/scripts/sni_mock_watcher_probe.py" "$ROOT/scripts/smoke_sni.sh"

# A skipped test (no Xvfb, no dbus-run-session, probe exit 77) is a failure
# here: the smoke exists to prove registration, not to pass without running.
LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT
python3 -m unittest tests.test_sni_registration.TestSNIRegistration -v 2>&1 | tee "$LOG"
if grep -q 'skipped' "$LOG"; then
  echo "ERROR: SNI smoke was skipped; it must run (needs Xvfb + dbus-run-session)" >&2
  exit 1
fi
echo "SMOKE SNI OK"
