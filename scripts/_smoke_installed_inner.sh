#!/usr/bin/env bash
# Runs inside a clean Ubuntu container: install the .deb, then exercise the
# installed binaries as a non-root user under Xvfb + dbus-run-session.
# Any failure exits non-zero. Do not wrap test commands in `|| true`.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends \
  ca-certificates \
  python3 python3-gi python3-gi-cairo \
  python3-cryptography python3-secretstorage python3-argon2 \
  gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
  gir1.2-ayatanaappindicator3-0.1 \
  adwaita-icon-theme librsvg2-common wl-clipboard \
  xvfb dbus-x11 xclip libglib2.0-bin \
  adduser sudo

DEB="$(ls -1 /deb/clipvault_*_all.deb | head -1)"
echo "Installing $DEB"
apt-get install -y "$DEB"

python3 --version

if ! id -u clipvault >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" clipvault
fi
SMOKE_USER=clipvault
UID_NUM="$(id -u "$SMOKE_USER")"

for path in \
  /usr/lib/clipvault \
  /usr/lib/clipvault/clipvault \
  /usr/lib/clipvault/clipvault/data \
  /usr/lib/clipvault/clipvault/data/icon-theme; do
  if sudo -u "$SMOKE_USER" test -w "$path"; then
    echo "ERROR: $path is writable by $SMOKE_USER"
    ls -lad "$path"
    exit 1
  fi
done

test -f /usr/lib/clipvault/clipvault/data/icon-theme/hicolor/index.theme
test -f /usr/lib/clipvault/clipvault/data/icon-theme/hicolor/scalable/actions/edit-paste-symbolic.svg

set +e
sudo -u "$SMOKE_USER" bash -c 'echo x > /usr/lib/clipvault/clipvault/data/icon-theme/PROBE' 2>/dev/null
write_rc=$?
set -e
if [[ "$write_rc" -eq 0 ]]; then
  echo "ERROR: non-root user wrote under install tree"
  rm -f /usr/lib/clipvault/clipvault/data/icon-theme/PROBE
  exit 1
fi

install -d -o "$SMOKE_USER" -g "$SMOKE_USER" -m 700 "/run/user/${UID_NUM}"
install -d -o "$SMOKE_USER" -g "$SMOKE_USER" "/home/${SMOKE_USER}"

INNER_USER_SCRIPT="$(mktemp)"
cat >"$INNER_USER_SCRIPT" <<'USEREOF'
set -euo pipefail
export CLIPVAULT_FORCE_FILE_KEYRING=1
export GDK_BACKEND=x11
export NO_AT_BRIDGE=1
export PYTHONPATH=/usr/lib/clipvault
mkdir -p "$HOME/.local/share/clipvault" "$HOME/.config/clipvault" "$HOME/.cache/clipvault"

echo "Using $(command -v clipvault) / $(command -v clipvault-daemon)"
python3 - <<'PY'
import clipvault, pathlib
p = pathlib.Path(clipvault.__file__).resolve()
print("clipvault module:", p)
assert str(p).startswith("/usr/lib/clipvault"), p
PY

clipvault-daemon >"$HOME/daemon.out" 2>"$HOME/daemon.err" &
DAEMON_PID=$!

for _ in $(seq 1 60); do
  if [[ -f "${XDG_RUNTIME_DIR}/clipvault.pid" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    break
  fi
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    echo "ERROR: installed daemon exited early"
    echo "----- stdout -----"; cat "$HOME/daemon.out" || true
    echo "----- stderr -----"; cat "$HOME/daemon.err" || true
    exit 1
  fi
  sleep 0.2
done

fail_on_traceback() {
  if grep -E 'PermissionError|Traceback \(most recent call last\)' \
      "$HOME/daemon.err" "$HOME/daemon.out" \
      "$HOME/.local/share/clipvault/daemon.log" 2>/dev/null; then
    echo "ERROR: traceback/permission error in daemon logs"
    exit 1
  fi
}

dump_daemon() {
  echo "----- daemon.out -----"; cat "$HOME/daemon.out" || true
  echo "----- daemon.err -----"; cat "$HOME/daemon.err" || true
  echo "----- daemon.log -----"; cat "$HOME/.local/share/clipvault/daemon.log" || true
}

# Wait until the GTK app owns its D-Bus name (PID file alone is too early).
APP_ID="io.github.khajanchineeraj.ClipVault"
for _ in $(seq 1 60); do
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    echo "ERROR: daemon died before D-Bus registration"
    dump_daemon
    exit 1
  fi
  if gdbus call --session --dest org.freedesktop.DBus \
      --object-path /org/freedesktop/DBus \
      --method org.freedesktop.DBus.NameHasOwner "$APP_ID" 2>/dev/null \
      | grep -q true; then
    break
  fi
  sleep 0.2
done
if ! gdbus call --session --dest org.freedesktop.DBus \
    --object-path /org/freedesktop/DBus \
    --method org.freedesktop.DBus.NameHasOwner "$APP_ID" 2>/dev/null \
    | grep -q true; then
  echo "ERROR: daemon never claimed D-Bus name $APP_ID"
  dump_daemon
  exit 1
fi

# Trigger do_activate (icon theme path) — must succeed via D-Bus
if ! clipvault show; then
  echo "ERROR: clipvault show failed"
  dump_daemon
  exit 1
fi
sleep 1
fail_on_traceback

printf '%s' "clipvault-installed-smoke-text" | xclip -selection clipboard -i
sleep 2

python3 - <<'PY'
import struct, zlib, pathlib
def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
raw = b"\x00\x00\x00\x00"
png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
path = pathlib.Path.home() / "smoke.png"
path.write_bytes(png)
print(path)
PY
xclip -selection clipboard -t image/png -i "$HOME/smoke.png"
sleep 2

clipvault stats

python3 - <<'PY'
import os, sys
sys.path.insert(0, "/usr/lib/clipvault")
os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"
from clipvault.crypto import CryptoManager, get_keyring_manager
from clipvault.storage import ClipboardStorage
crypto = CryptoManager()
key = get_keyring_manager().retrieve_key()
assert key, "encryption key missing"
crypto.set_key(key)
storage = ClipboardStorage(crypto_manager=crypto)
hist = storage.get_history(limit=50)
texts = [e.get("text") for e in hist if e.get("type") == "text"]
# storage uses content_type "image/png" (not bare "image")
images = [e for e in hist if str(e.get("type", "")).startswith("image/")]
print("history texts:", texts)
print("image entries:", len(images), [e.get("type") for e in images])
assert any(t and "clipvault-installed-smoke-text" in t for t in texts), hist
# PNG must not be stored as text
assert not any(t and t.startswith("\x89PNG") for t in texts if t), texts
print("TEXT CAPTURE OK")
assert images, f"expected at least one image/* history entry, got {hist!r}"
assert any(e.get("data", b"").startswith(b"\x89PNG") for e in images), images
print("IMAGE CAPTURE OK")
PY

# Close popup; daemon must stay alive
clipvault show
sleep 1
if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
  echo "ERROR: daemon died after closing popup"
  cat "$HOME/daemon.err" || true
  exit 1
fi
clipvault status

clipvault stop
for _ in $(seq 1 30); do
  kill -0 "$DAEMON_PID" 2>/dev/null || break
  sleep 0.2
done
if kill -0 "$DAEMON_PID" 2>/dev/null; then
  echo "ERROR: daemon still alive after stop"
  exit 1
fi

fail_on_traceback
echo "USER SMOKE OK"
USEREOF

chmod 755 "$INNER_USER_SCRIPT"
chown "$SMOKE_USER:$SMOKE_USER" "$INNER_USER_SCRIPT"

sudo -u "$SMOKE_USER" -H \
  env CLIPVAULT_FORCE_FILE_KEYRING=1 \
      HOME="/home/${SMOKE_USER}" \
      XDG_RUNTIME_DIR="/run/user/${UID_NUM}" \
      PYTHONPATH=/usr/lib/clipvault \
  dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
    bash "$INNER_USER_SCRIPT"

rm -f "$INNER_USER_SCRIPT"
echo "INNER SMOKE OK"
