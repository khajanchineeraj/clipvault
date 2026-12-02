#!/usr/bin/env bash
# Real GTK click paths under Xvfb (eye, search, pin, delete).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export CLIPVAULT_FORCE_FILE_KEYRING=1
chmod +x scripts/smoke_gui_clicks.py
if command -v xvfb-run >/dev/null 2>&1; then
  exec xvfb-run -a -s "-screen 0 1280x800x24" python3 ./scripts/smoke_gui_clicks.py
fi
exec python3 ./scripts/smoke_gui_clicks.py
