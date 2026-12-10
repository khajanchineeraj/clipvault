#!/usr/bin/env bash
# Real daemon smoke test under Xvfb + dbus-run-session (no mocks).
# Starts ClipVault, asserts it stays alive ~10s, runs status/show/stop.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
chmod +x "$ROOT/scripts/smoke_daemon.sh" "$ROOT/scripts/smoke_ui.py" 2>/dev/null || true

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
SMOKE_HOME="$(mktemp -d /tmp/clipvault-smoke-home.XXXXXX)"
SMOKE_RUN="$(mktemp -d /tmp/clipvault-smoke-run.XXXXXX)"
chmod 700 "$SMOKE_RUN"

cleanup() {
  local pid
  for pidfile in "$SMOKE_RUN/clipvault.pid"; do
    if [[ -f "$pidfile" ]]; then
      pid="$(tr -d '[:space:]' <"$pidfile" || true)"
      if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
      fi
    fi
  done
  rm -rf "$SMOKE_HOME" "$SMOKE_RUN"
}
trap cleanup EXIT

echo "Smoke HOME=$SMOKE_HOME"
echo "Smoke XDG_RUNTIME_DIR=$SMOKE_RUN"

# Inner script runs inside dbus + xvfb so the session bus and display match.
INNER="$(mktemp /tmp/clipvault-smoke-inner.XXXXXX)"
cat >"$INNER" <<'INNER_EOF'
set -euo pipefail
ROOT="$1"
SMOKE_HOME="$2"
SMOKE_RUN="$3"

export HOME="$SMOKE_HOME"
export XDG_RUNTIME_DIR="$SMOKE_RUN"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_DATA_HOME="$HOME/.local/share"
export XDG_CACHE_HOME="$HOME/.cache"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export GDK_BACKEND=x11
export NO_AT_BRIDGE=1
# Avoid interactive keyring prompts under headless CI/Xvfb.
export CLIPVAULT_FORCE_FILE_KEYRING=1
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME"

python3 -m clipvault.daemon >"$HOME/daemon.out" 2>"$HOME/daemon.err" &
DAEMON_PID=$!

for _ in $(seq 1 50); do
  if [[ -f "$XDG_RUNTIME_DIR/clipvault.pid" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    break
  fi
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    echo "ERROR: daemon exited early"
    echo "----- stdout -----"; cat "$HOME/daemon.out" || true
    echo "----- stderr -----"; cat "$HOME/daemon.err" || true
    exit 1
  fi
  sleep 0.2
done

if [[ ! -f "$XDG_RUNTIME_DIR/clipvault.pid" ]]; then
  echo "ERROR: PID file not created"
  cat "$HOME/daemon.err" || true
  exit 1
fi

mode=$(stat -c '%a' "$XDG_RUNTIME_DIR/clipvault.pid")
if [[ "$mode" != "600" ]]; then
  echo "ERROR: PID file mode is $mode, expected 600"
  exit 1
fi

file_pid="$(tr -d '[:space:]' <"$XDG_RUNTIME_DIR/clipvault.pid")"
if [[ "$file_pid" != "$DAEMON_PID" ]]; then
  echo "ERROR: PID file has $file_pid, daemon is $DAEMON_PID"
  exit 1
fi

echo "Daemon up (PID $DAEMON_PID); holding ~10s..."
sleep 10

if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
  echo "ERROR: daemon died during hold window"
  cat "$HOME/daemon.err" || true
  exit 1
fi

python3 -m clipvault.cli status
# D-Bus activate must succeed — do not wrap in || true
python3 -m clipvault.cli show

# launch should work against an already-running daemon (single-instance)
python3 -m clipvault.cli launch

fail_on_traceback() {
  if grep -E 'Traceback \(most recent call last\)|PermissionError' \
      "$HOME/daemon.err" "$HOME/daemon.out" \
      "$HOME/.local/share/clipvault/daemon.log" 2>/dev/null; then
    echo "ERROR: traceback/permission error in daemon smoke logs"
    exit 1
  fi
}
fail_on_traceback

# Separate process UI smoke (own app-id; does not share the daemon)
python3 "$ROOT/scripts/smoke_ui.py"
fail_on_traceback

# Icon contrast (light + dark) — needs ImageMagick `import`
if command -v import >/dev/null 2>&1; then
  CLIPVAULT_CONTRAST_OUT="${CLIPVAULT_CONTRAST_OUT:-/tmp/clipvault-icon-contrast}" \
    python3 "$ROOT/scripts/smoke_icon_contrast.py"
  CLIPVAULT_IMAGE_PREVIEW_OUT="${CLIPVAULT_IMAGE_PREVIEW_OUT:-/tmp/clipvault-image-preview}" \
    python3 "$ROOT/scripts/smoke_image_preview.py"
  python3 "$ROOT/scripts/smoke_tagline_ui.py"
else
  echo "ERROR: ImageMagick import required for icon contrast / image preview smoke"
  exit 1
fi
fail_on_traceback

# Stop via CLI (SIGTERM + PID file cleanup)
python3 -m clipvault.cli stop
for _ in $(seq 1 30); do
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    break
  fi
  sleep 0.2
done

if kill -0 "$DAEMON_PID" 2>/dev/null; then
  echo "ERROR: daemon still alive after stop"
  kill -9 "$DAEMON_PID" 2>/dev/null || true
  exit 1
fi
wait "$DAEMON_PID" 2>/dev/null || true

if [[ -f "$XDG_RUNTIME_DIR/clipvault.pid" ]]; then
  echo "ERROR: PID file not removed after stop"
  exit 1
fi

# Stale PID must not block a fresh start
echo "999999" >"$XDG_RUNTIME_DIR/clipvault.pid"
chmod 600 "$XDG_RUNTIME_DIR/clipvault.pid"

python3 -m clipvault.daemon >"$HOME/daemon2.out" 2>"$HOME/daemon2.err" &
DAEMON_PID=$!
for _ in $(seq 1 50); do
  if [[ -f "$XDG_RUNTIME_DIR/clipvault.pid" ]]; then
    got="$(tr -d '[:space:]' <"$XDG_RUNTIME_DIR/clipvault.pid")"
    if [[ "$got" == "$DAEMON_PID" ]]; then
      break
    fi
  fi
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    echo "ERROR: restart after stale PID failed"
    cat "$HOME/daemon2.err" || true
    exit 1
  fi
  sleep 0.2
done

python3 -m clipvault.cli stop
wait "$DAEMON_PID" 2>/dev/null || true

# Dual-start: second start must refuse while first is alive
python3 -m clipvault.daemon >"$HOME/daemon3.out" 2>"$HOME/daemon3.err" &
DAEMON_PID=$!
for _ in $(seq 1 50); do
  [[ -f "$XDG_RUNTIME_DIR/clipvault.pid" ]] && break
  sleep 0.1
done
set +e
python3 -m clipvault.daemon >"$HOME/daemon-dup.out" 2>"$HOME/daemon-dup.err"
dup_rc=$?
set -e
if [[ "$dup_rc" -ne 3 ]]; then
  echo "ERROR: second daemon start should exit 3 (already running), got $dup_rc"
  exit 1
fi
grep -qi "already running" "$HOME/daemon-dup.err" \
  || grep -qi "already running" "$HOME/daemon-dup.out" \
  || { echo "ERROR: expected 'already running' message"; cat "$HOME/daemon-dup.err"; exit 1; }

python3 -m clipvault.cli stop
wait "$DAEMON_PID" 2>/dev/null || true

echo "SMOKE OK"
INNER_EOF

if command -v dbus-run-session >/dev/null 2>&1; then
  dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
    bash "$INNER" "$ROOT" "$SMOKE_HOME" "$SMOKE_RUN"
else
  xvfb-run -a -s '-screen 0 1280x800x24' \
    bash "$INNER" "$ROOT" "$SMOKE_HOME" "$SMOKE_RUN"
fi

rm -f "$INNER"
