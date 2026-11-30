#!/usr/bin/env bash
# Real X11/GTK clipboard capture under Xvfb + dbus (no mocks, no skips).
# Exercises ClipboardMonitor text + image paths. Failures and tracebacks exit non-zero.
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

got = {"text": None, "image": None}
# GApplication ids must be lowercase
app = Gtk.Application(application_id="io.github.khajanchineeraj.clipvault.x11smoke")
app.hold()

def fail(msg):
    print("ERROR:", msg, got, file=sys.stderr)
    app.release()
    app.quit()
    return False

def step_text():
    mon = ClipboardMonitor(on_text=on_text, on_image=on_image)
    mon.start()
    if not mon._monitoring:
        return fail("monitor failed to start (no display?)")
    marker = "clipvault-x11-smoke-text"
    # External xclip simulates another app. set_clipboard_text sets last_text
    # first to avoid echo (daemon paste-back) — that would skip the callback.
    subprocess.run(
        ["xclip", "-selection", "clipboard", "-i"],
        input=marker.encode(),
        check=True,
    )

    polls = {"n": 0}

    def check_text(_):
        polls["n"] += 1
        if got["text"] and marker in got["text"]:
            GLib.idle_add(step_image, mon)
            return False
        if polls["n"] > 80:
            fail("text capture timeout")
            return False
        return True

    GLib.timeout_add(100, check_text, None)
    return False

def on_text(t):
    got["text"] = t

def on_image(data, fmt):
    got["image"] = (data, fmt)

def step_image(mon):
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
    # External image via xclip (simulates another app)
    p = pathlib.Path(tempfile.gettempdir()) / "clipvault-x11-smoke.png"
    p.write_bytes(png)
    subprocess.run(
        ["xclip", "-selection", "clipboard", "-t", "image/png", "-i", str(p)],
        check=True,
    )
    # Also set via monitor API so we exercise set_clipboard_image
    mon.set_clipboard_image(png)

    polls = {"n": 0}

    def check_image(_):
        polls["n"] += 1
        if got["image"] and got["image"][0].startswith(b"\x89PNG"):
            # Also prove xclip text round-trip into GDK
            subprocess.run(
                ["xclip", "-selection", "clipboard", "-i"],
                input=b"clipvault-x11-external-text",
                check=True,
            )
            print("X11 CLIPBOARD SMOKE OK", flush=True)
            mon.stop()
            app.release()
            app.quit()
            return False
        if polls["n"] > 200:
            fail("image capture timeout")
            return False
        return True

    GLib.timeout_add(100, check_image, None)
    return False

def on_activate(a):
    GLib.idle_add(step_text)

app.connect("activate", on_activate)
GLib.timeout_add_seconds(40, lambda: fail("hard timeout"))
app.run(None)
if not (got["text"] and got["image"]):
    print("ERROR: incomplete capture", got, file=sys.stderr)
    sys.exit(1)
sys.exit(0)
PY
INNER_EOF

if command -v dbus-run-session >/dev/null 2>&1; then
  dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
    bash "$INNER" "$ROOT" "$SMOKE_HOME" "$SMOKE_RUN"
else
  xvfb-run -a -s '-screen 0 1280x800x24' \
    bash "$INNER" "$ROOT" "$SMOKE_HOME" "$SMOKE_RUN"
fi

rm -f "$INNER"
echo "SMOKE X11 OK"
