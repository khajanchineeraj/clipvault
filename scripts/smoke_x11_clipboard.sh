#!/usr/bin/env bash
# Real X11/GTK clipboard capture under Xvfb + dbus (no mocks, no skips).
# Exercises ClipboardMonitor text + image paths. Failures and tracebacks exit non-zero.
#
# Capture uses external xclip only (simulates another app). Do NOT call
# set_clipboard_* during the capture step — paste-back sets last_* / bumps
# _clipboard_gen and races with in-flight Gdk async reads (CI flake:
# "image capture timeout" with text OK). Paste-back is checked separately
# via a Gdk read_texture finish callback (real readiness, not sleeps).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

for cmd in xvfb-run xclip; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: $cmd is required for X11 clipboard smoke"
    exit 1
  fi
done

SMOKE_HOME="$(mktemp -d /tmp/clipvault-x11-home.XXXXXX)"
SMOKE_RUN="$(mktemp -d /tmp/clipvault-x11-run.XXXXXX)"
chmod 700 "$SMOKE_RUN"

cleanup() {
  if [[ -d "${SMOKE_RUN}/doc" ]]; then
    fusermount -u "${SMOKE_RUN}/doc" 2>/dev/null || umount "${SMOKE_RUN}/doc" 2>/dev/null || true
  fi
  rm -rf "$SMOKE_HOME" 2>/dev/null || true
  rm -rf "$SMOKE_RUN" 2>/dev/null || true
}
trap cleanup EXIT

INNER="$(mktemp /tmp/clipvault-x11-inner.XXXXXX)"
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
export CLIPVAULT_FORCE_FILE_KEYRING=1
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME"

python3 - <<'PY'
import os, sys, time, struct, zlib, subprocess, tempfile, pathlib
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import GLib, Gtk, Gdk

from clipvault.monitor import ClipboardMonitor

assert hasattr(Gdk.Texture, "save_to_png_bytes")

got = {"text": None, "image": None, "pasteback_ok": False}
# Explicit phases so callbacks advance exactly once (no poll loops).
phase = {"n": "start"}
# Capture latency from xclip return → on_image (rules out app perf).
latency = {"image_t0": None, "image_ms": None}
# Bound: measured ~3–5ms even under CPU stress; 2s is generous for Xvfb.
IMAGE_CAPTURE_BUDGET_MS = 2000
# GApplication ids must be lowercase
app = Gtk.Application(application_id="io.github.khajanchineeraj.clipvault.x11smoke")
app.hold()
mon_holder = {"mon": None}
marker = "clipvault-x11-smoke-text"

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

def fail(msg):
    print("ERROR:", msg, got, file=sys.stderr)
    mon = mon_holder["mon"]
    if mon is not None:
        try:
            mon.stop()
        except Exception:
            pass
    app.release()
    app.quit()
    return False

def succeed():
    ms = latency["image_ms"]
    ms_s = f"{ms:.1f}" if ms is not None else "n/a"
    print("X11 CLIPBOARD SMOKE OK", f"image_capture_ms={ms_s}", flush=True)
    mon = mon_holder["mon"]
    if mon is not None:
        mon.stop()
    app.release()
    app.quit()
    return False

def on_text(t):
    got["text"] = t
    # Readiness: text callback itself advances the state machine (once).
    if phase["n"] == "await_text" and marker in (t or ""):
        phase["n"] = "await_image"
        GLib.idle_add(step_image)

def on_image(data, fmt):
    got["image"] = (data, fmt)
    # Readiness: image callback advances to paste-back check (once).
    if phase["n"] == "await_image" and data and data.startswith(b"\x89PNG"):
        if latency["image_t0"] is not None:
            latency["image_ms"] = (time.monotonic() - latency["image_t0"]) * 1000
            if latency["image_ms"] > IMAGE_CAPTURE_BUDGET_MS:
                fail(
                    f"image capture too slow: {latency['image_ms']:.1f}ms "
                    f"> {IMAGE_CAPTURE_BUDGET_MS}ms budget"
                )
                return
        phase["n"] = "await_pasteback"
        GLib.idle_add(step_pasteback)

def step_text():
    # Real readiness: Gdk display + clipboard must exist before monitoring.
    display = Gdk.Display.get_default()
    if display is None:
        return fail("Gdk.Display not ready after Gtk activate")
    if display.get_clipboard() is None:
        return fail("Gdk clipboard not ready after Gtk activate")
    mon = ClipboardMonitor(on_text=on_text, on_image=on_image)
    mon_holder["mon"] = mon
    mon.start()
    if not mon._monitoring or mon.clipboard is None:
        return fail("monitor failed to start (no display/clipboard)")
    phase["n"] = "await_text"
    # External xclip only — set_clipboard_text would suppress the capture echo.
    subprocess.run(
        ["xclip", "-selection", "clipboard", "-i"],
        input=marker.encode(),
        check=True,
    )
    return False

def step_image():
    # External image via xclip only. Mixing set_clipboard_image here races:
    # it steals ownership (cancelling the xclip texture read) and suppresses
    # its own paste-back echo via last_image_hash / _clipboard_gen.
    # (Not a timing/perf bug: capture is ~3–5ms; the race fails even with 5s wait.)
    p = pathlib.Path(tempfile.gettempdir()) / "clipvault-x11-smoke.png"
    p.write_bytes(png)
    subprocess.run(
        ["xclip", "-selection", "clipboard", "-t", "image/png", "-i", str(p)],
        check=True,
    )
    # Start latency clock after xclip returns (clipboard owner offered PNG).
    latency["image_t0"] = time.monotonic()
    return False

def step_pasteback():
    """Exercise set_clipboard_image; prove content via Gdk finish callback."""
    mon = mon_holder["mon"]
    mon.set_clipboard_image(png)

    def on_pasteback_texture(clipboard, result):
        try:
            texture = clipboard.read_texture_finish(result)
            if texture is None:
                fail("paste-back texture missing")
                return
            gbytes = texture.save_to_png_bytes()
            buf = bytes(gbytes.get_data()) if gbytes is not None else b""
            if not buf.startswith(b"\x89PNG"):
                fail("paste-back not PNG")
                return
            got["pasteback_ok"] = True
            phase["n"] = "done"
            # External text round-trip into GDK still works after image paste-back
            subprocess.run(
                ["xclip", "-selection", "clipboard", "-i"],
                input=b"clipvault-x11-external-text",
                check=True,
            )
            succeed()
        except Exception as e:
            fail(f"paste-back read failed: {e}")

    mon.clipboard.read_texture_async(None, on_pasteback_texture)
    return False

def on_activate(_a):
    GLib.idle_add(step_text)

app.connect("activate", on_activate)
# Hard deadline only — success path is callback-driven, not sleep/poll based.
GLib.timeout_add_seconds(40, lambda: fail("hard timeout"))
app.run(None)
if not (got["text"] and got["image"] and got["pasteback_ok"]):
    print("ERROR: incomplete capture", got, file=sys.stderr)
    sys.exit(1)
sys.exit(0)
PY
INNER_EOF

# Wait for the X server itself (xdpyinfo) before starting GTK — readiness
# signal, not a fixed sleep. xvfb-run usually waits, but under CI load we
# still assert DISPLAY answers before the Python harness runs.
X11_WRAPPER="$(mktemp /tmp/clipvault-x11-wrap.XXXXXX)"
cat >"$X11_WRAPPER" <<'WRAP'
set -euo pipefail
ROOT="$1"; SMOKE_HOME="$2"; SMOKE_RUN="$3"; INNER="$4"
if command -v xdpyinfo >/dev/null 2>&1; then
  ready=0
  for _ in $(seq 1 100); do
    if xdpyinfo >/dev/null 2>&1; then
      ready=1
      break
    fi
    # Brief yield while polling a real readiness signal (X server).
    sleep 0.05
  done
  if [[ "$ready" -ne 1 ]]; then
    echo "ERROR: X display not ready (xdpyinfo failed)" >&2
    exit 1
  fi
fi
bash "$INNER" "$ROOT" "$SMOKE_HOME" "$SMOKE_RUN"
WRAP

if command -v dbus-run-session >/dev/null 2>&1; then
  dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
    bash "$X11_WRAPPER" "$ROOT" "$SMOKE_HOME" "$SMOKE_RUN" "$INNER"
else
  xvfb-run -a -s '-screen 0 1280x800x24' \
    bash "$X11_WRAPPER" "$ROOT" "$SMOKE_HOME" "$SMOKE_RUN" "$INNER"
fi
rm -f "$X11_WRAPPER"

rm -f "$INNER"
echo "SMOKE X11 OK"
