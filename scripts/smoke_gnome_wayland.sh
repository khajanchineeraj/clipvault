#!/usr/bin/env bash
# Real GNOME Shell Wayland smoke: headless Mutter + ClipVault Shell extension
# + daemon. Asserts launcher/D-Bus Activate, clipboard capture, and SNI.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
chmod +x "$ROOT/scripts/smoke_gnome_wayland.sh" \
         "$ROOT/scripts/smoke_gnome_wayland_inner.py" \
         "$ROOT/scripts/fake_logind.py" \
         "$ROOT/scripts/sni_mock_watcher_probe.py"

for cmd in gnome-shell wl-copy dbus-run-session gtk-launch; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: $cmd required for GNOME Wayland smoke"
    exit 1
  fi
done

SMOKE_HOME="$(mktemp -d /tmp/clipvault-gnome-home.XXXXXX)"
SMOKE_RUN="$(mktemp -d /tmp/clipvault-gnome-run.XXXXXX)"
chmod 700 "$SMOKE_RUN"
EXT_UUID="clipvault@khajanchineeraj.github.io"
EXT_SRC="$ROOT/gnome-shell-extension/${EXT_UUID}"
WAYLAND_DISPLAY_NAME="wayland-0"
FAKE_LOGIND_PID=""

cleanup() {
  if [[ -n "${FAKE_LOGIND_PID:-}" ]]; then
    sudo -n kill "$FAKE_LOGIND_PID" 2>/dev/null || true
  fi
  if [[ "${CLIPVAULT_KEEP_SMOKE:-}" == "1" ]]; then
    echo "KEEP_SMOKE HOME=$SMOKE_HOME RUN=$SMOKE_RUN" >&2
    return 0
  fi
  # Avoid sticky doc/ mount noise
  rm -rf "$SMOKE_HOME" 2>/dev/null || true
  rm -rf "$SMOKE_RUN" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "$SMOKE_HOME/.local/share/gnome-shell/extensions" \
  "$SMOKE_HOME/.config" "$SMOKE_HOME/.cache"
cp -a "$EXT_SRC" "$SMOKE_HOME/.local/share/gnome-shell/extensions/${EXT_UUID}"

export HOME="$SMOKE_HOME"
export XDG_RUNTIME_DIR="$SMOKE_RUN"
export XDG_CONFIG_HOME="$SMOKE_HOME/.config"
export XDG_DATA_HOME="$SMOKE_HOME/.local/share"
export XDG_CACHE_HOME="$SMOKE_HOME/.cache"
# NOTE: gsettings needs a session bus; enablement is done inside
# smoke_gnome_wayland_inner.py under dbus-run-session.

# Headless gnome-shell needs org.freedesktop.login1; provide a mock when logind is broken
if ! busctl status org.freedesktop.login1 >/dev/null 2>&1; then
  echo "Starting fake org.freedesktop.login1 (logind unavailable)…"
  sudo -n python3 "$ROOT/scripts/fake_logind.py" >/tmp/clipvault-fake-logind.out 2>/tmp/clipvault-fake-logind.err &
  FAKE_LOGIND_PID=$!
  sleep 1
  if ! kill -0 "$FAKE_LOGIND_PID" 2>/dev/null; then
    echo "ERROR: fake_logind failed to start"
    cat /tmp/clipvault-fake-logind.err || true
    exit 1
  fi
fi

echo "Running under dbus-run-session…"
dbus-run-session -- env \
  ROOT="$ROOT" \
  EXT_UUID="$EXT_UUID" \
  HOME="$SMOKE_HOME" \
  XDG_RUNTIME_DIR="$SMOKE_RUN" \
  XDG_CONFIG_HOME="$SMOKE_HOME/.config" \
  XDG_DATA_HOME="$SMOKE_HOME/.local/share" \
  XDG_CACHE_HOME="$SMOKE_HOME/.cache" \
  XDG_CURRENT_DESKTOP=GNOME \
  XDG_SESSION_TYPE=wayland \
  WAYLAND_DISPLAY="$WAYLAND_DISPLAY_NAME" \
  CLIPVAULT_FORCE_FILE_KEYRING=1 \
  NO_AT_BRIDGE=1 \
  python3 "$ROOT/scripts/smoke_gnome_wayland_inner.py"

echo "OUTER: GNOME WAYLAND SMOKE DONE"
