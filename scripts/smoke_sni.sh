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

python3 -m unittest tests.test_sni_registration.TestSNIRegistration -v
echo "SMOKE SNI OK"
