#!/usr/bin/env bash
# Smoke: tray helper registers a StatusNotifierItem with a mock watcher.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export CLIPVAULT_FORCE_FILE_KEYRING=1
export NO_AT_BRIDGE=1
export GDK_BACKEND=x11

python3 -m unittest tests.test_sni_registration -v
echo "SMOKE SNI OK"
