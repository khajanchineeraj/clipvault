#!/usr/bin/env bash
# Real Wayland clipboard smoke under headless Sway (no mocks, no skips).
# Requires: sway, wl-clipboard. Any failure or traceback exits non-zero.
# (Weston headless on Ubuntu 24.04 does not expose wl_seat; Sway/wlroots does.)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

for cmd in sway wl-copy wl-paste; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: $cmd is required for Wayland smoke (install sway wl-clipboard)"
    exit 1
  fi
done

SMOKE_HOME="$(mktemp -d /tmp/clipvault-wl-home.XXXXXX)"
SMOKE_RUN="$(mktemp -d /tmp/clipvault-wl-run.XXXXXX)"
chmod 700 "$SMOKE_RUN"
SWAY_LOG="$SMOKE_HOME/sway.log"

cleanup() {
  if [[ -n "${SWAY_PID:-}" ]] && kill -0 "$SWAY_PID" 2>/dev/null; then
    kill "$SWAY_PID" 2>/dev/null || true
    wait "$SWAY_PID" 2>/dev/null || true
  fi
  rm -rf "$SMOKE_HOME" "$SMOKE_RUN"
}
trap cleanup EXIT

export HOME="$SMOKE_HOME"
export XDG_RUNTIME_DIR="$SMOKE_RUN"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_DATA_HOME="$HOME/.local/share"
export XDG_CACHE_HOME="$HOME/.cache"
export WLR_BACKENDS=headless
export WLR_LIBINPUT_NO_DEVICES=1
export XDG_SESSION_TYPE=wayland
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME"

# Minimal sway config: no bar (avoids bus noise)
mkdir -p "$XDG_CONFIG_HOME/sway"
cat >"$XDG_CONFIG_HOME/sway/config" <<'EOF'
output * bg #000000 solid_color
bar {
  status_command echo
}
EOF

sway >"$SWAY_LOG" 2>&1 &
SWAY_PID=$!

WAYLAND_DISPLAY=""
for _ in $(seq 1 50); do
  for sock in "$XDG_RUNTIME_DIR"/wayland-*; do
    if [[ -S "$sock" && "$sock" != *.lock ]]; then
      WAYLAND_DISPLAY="$(basename "$sock")"
      break 2
    fi
  done
  if ! kill -0 "$SWAY_PID" 2>/dev/null; then
    echo "ERROR: sway exited early"
    cat "$SWAY_LOG" || true
    exit 1
  fi
  sleep 0.1
done

if [[ -z "$WAYLAND_DISPLAY" ]]; then
  echo "ERROR: no Wayland socket from sway"
  cat "$SWAY_LOG" || true
  exit 1
fi
export WAYLAND_DISPLAY
sleep 0.3

# Prove seat + clipboard work before exercising ClipVault
printf '%s' "seat-probe" | wl-copy
got="$(wl-paste --no-newline || true)"
if [[ "$got" != "seat-probe" ]]; then
  echo "ERROR: wl-copy/wl-paste probe failed (got='$got')"
  cat "$SWAY_LOG" || true
  exit 1
fi

python3 - <<'PY'
import struct, subprocess, sys, time, threading, zlib
from clipvault.wayland_monitor import WaylandClipboardMonitor, is_wayland

assert is_wayland(), "expected Wayland session env"
assert WaylandClipboardMonitor(None, None)._check_wl_paste(), "wl-paste missing"

got = {"text": None, "image": None}
lock = threading.Lock()

def on_text(t):
    with lock:
        got["text"] = t

def on_image(data, fmt):
    with lock:
        got["image"] = (data, fmt)

def wait_text(pred, timeout=8):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with lock:
            if got["text"] is not None and pred(got["text"]):
                return True
        time.sleep(0.15)
    return False

mon = WaylandClipboardMonitor(on_text=on_text, on_image=on_image)
mon.start()
time.sleep(0.5)

# External wl-copy simulates another app (set_clipboard_text sets last_text
# first to avoid echo — correct for the daemon, wrong for capture smoke).
marker = "clipvault-wayland-smoke-text"
subprocess.run(["wl-copy"], input=marker.encode(), check=True)
if not wait_text(lambda t: marker in t):
    print("ERROR: text callback not fired", got, file=sys.stderr)
    mon.stop()
    sys.exit(1)

multi = "line1\nline2\nline3"
subprocess.run(["wl-copy"], input=multi.encode(), check=True)
if not wait_text(lambda t: t == multi):
    print("ERROR: multiline text not preserved", got, file=sys.stderr)
    mon.stop()
    sys.exit(1)

def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(
        ">I", zlib.crc32(tag + data) & 0xffffffff
    )
raw = b"\x00\x00\x00\x00"
png = (
    b"\x89PNG\r\n\x1a\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(raw))
    + chunk(b"IEND", b"")
)
subprocess.run(["wl-copy", "--type", "image/png"], input=png, check=True)
deadline = time.time() + 10
while time.time() < deadline:
    with lock:
        if got["image"] and got["image"][0].startswith(b"\x89PNG"):
            break
    time.sleep(0.15)
else:
    print("ERROR: image callback not fired", got, file=sys.stderr)
    mon.stop()
    sys.exit(1)

# set_clipboard_text still must succeed (paste-back path)
mon.set_clipboard_text("paste-back-ok")
assert mon.last_text == "paste-back-ok"

mon.set_paused(True)
assert mon.paused is True
mon.set_paused(False)
mon.stop()
print("WAYLAND SMOKE OK", flush=True)
PY

echo "SMOKE WAYLAND OK"
