#!/usr/bin/env bash
# Runs inside a clean Ubuntu container (see smoke_upgrade_deb.sh):
#   1. install the previous release .deb (/old), capture clips with the real
#      GNOME Keyring as a non-root user;
#   2. apt-upgrade to the current .deb (/new);
#   3. verify history decrypts with the same keyring key (no file fallback),
#      the password-like clip is still detected for masking, and the What's
#      new notice is pending exactly once.
# Any failure exits non-zero. Do not wrap test commands in `|| true`.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends \
  ca-certificates \
  python3 python3-gi python3-gi-cairo \
  python3-cryptography python3-secretstorage python3-argon2 \
  gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 gir1.2-secret-1 \
  gir1.2-ayatanaappindicator3-0.1 \
  adwaita-icon-theme librsvg2-common \
  xvfb dbus-x11 xclip gnome-keyring libglib2.0-bin \
  adduser sudo

OLD_DEB="$(ls -1 /old/clipvault_*_all.deb | head -1)"
NEW_DEB="$(ls -1 /new/clipvault_*_all.deb | head -1)"
OLD_VER="$(dpkg-deb -f "$OLD_DEB" Version)"
NEW_VER="$(dpkg-deb -f "$NEW_DEB" Version)"

echo "Installing previous release $OLD_DEB"
apt-get install -y "$OLD_DEB"
test "$(dpkg-query -W -f='${Version}' clipvault)" = "$OLD_VER"

if ! id -u clipvault >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" clipvault
fi
SMOKE_USER=clipvault
UID_NUM="$(id -u "$SMOKE_USER")"
install -d -o "$SMOKE_USER" -g "$SMOKE_USER" -m 700 "/run/user/${UID_NUM}"

USER_SCRIPT="$(mktemp)"
cat >"$USER_SCRIPT" <<'USEREOF'
set -euo pipefail
PHASE="$1"
# Real GNOME Keyring: never the file-key fallback in this smoke.
unset CLIPVAULT_FORCE_FILE_KEYRING
export GDK_BACKEND=x11
export NO_AT_BRIDGE=1
export PYTHONPATH=/usr/lib/clipvault
# PASSWORD_CLIP / PLAIN_CLIP come from run_user_phase (same values both phases).
KEYFILE="$HOME/.local/share/clipvault/.keyfile"

# Login keyring, unlocked for this D-Bus session without a prompter: a
# non-empty password (an empty one triggers gcr-prompter, which has no
# display under dbus-activation) and "login" as the default collection.
mkdir -p "$HOME/.local/share/keyrings"
printf 'login' >"$HOME/.local/share/keyrings/default"
eval "$(printf 'clipvault-smoke' | gnome-keyring-daemon --unlock --components=secrets)"
export GNOME_KEYRING_CONTROL

start_daemon() {
  clipvault-daemon >"$HOME/daemon-$PHASE.log" 2>&1 &
  DAEMON_PID=$!
  # The pid file is written before the clipboard monitor starts; a fixture
  # copied before that is never reported. Both 0.3.7 and this release log
  # "ClipVault daemon started" right after monitor.start().
  for _ in $(seq 1 100); do
    grep -q "ClipVault daemon started" "$HOME/daemon-$PHASE.log" && return 0
    kill -0 "$DAEMON_PID" 2>/dev/null || break
    sleep 0.2
  done
  echo "ERROR: daemon did not report its monitor running ($PHASE)"
  cat "$HOME/daemon-$PHASE.log"
  exit 1
}

stop_daemon() {
  clipvault stop
  for _ in $(seq 1 30); do
    kill -0 "$DAEMON_PID" 2>/dev/null || return 0
    sleep 0.2
  done
  echo "ERROR: daemon still alive after stop ($PHASE)"
  exit 1
}

check_keyring_key() {
  python3 - <<'PY'
import logging
import sys

logging.basicConfig(level=logging.INFO)
from clipvault.crypto import GnomeKeyringManager, get_keyring_manager

mgr = get_keyring_manager()
if not isinstance(mgr, GnomeKeyringManager):
    sys.exit(f"ERROR: expected GNOME Keyring manager, got {type(mgr).__name__}")
if not mgr.retrieve_key():
    sys.exit("ERROR: no encryption key in GNOME Keyring")
print("KEYRING KEY PRESENT OK")
PY
  if [[ -e "$KEYFILE" ]]; then
    echo "ERROR: file-key fallback used ($KEYFILE exists) despite a working keyring"
    exit 1
  fi
}

if [[ "$PHASE" == "before" ]]; then
  start_daemon
  printf '%s' "$PLAIN_CLIP" | xclip -selection clipboard -i
  sleep 2
  printf '%s' "$PASSWORD_CLIP" | xclip -selection clipboard -i
  sleep 2
  printf '%s' "clipvault-upgrade-smoke-last" | xclip -selection clipboard -i
  sleep 2
  stop_daemon
  check_keyring_key
  echo "BEFORE-UPGRADE PHASE OK"
  exit 0
fi

# --- after upgrade ---
check_keyring_key

# What's new: config dir from the old release exists and has no install
# marker, so the upgrade must surface the notice — and keep it until seen.
python3 - <<'PY'
from clipvault import __version__, whats_new
from clipvault.config import Config

cfg = Config()
assert cfg.config_dir_existed_on_load, "config dir from previous release missing"
assert whats_new.should_show_notice(cfg), "What's new notice not shown after upgrade"
cfg = Config()
assert whats_new.should_show_notice(cfg), "notice must stay until dismissed"
whats_new.mark_notice_seen(cfg)
cfg = Config()
assert not whats_new.should_show_notice(cfg), "notice shown again after dismiss"
print(f"WHATS NEW UPGRADE NOTICE OK ({__version__})")
PY

start_daemon
python3 - <<'PY'
import os
import sys

from clipvault.crypto import CryptoManager, get_keyring_manager
from clipvault.secrets import SecretDetector
from clipvault.storage import ClipboardStorage

password_clip = os.environ["PASSWORD_CLIP"]
plain_clip = os.environ["PLAIN_CLIP"]
crypto = CryptoManager()
crypto.set_key(get_keyring_manager().retrieve_key())
hist = ClipboardStorage(crypto_manager=crypto).get_history(limit=50)
texts = [e.get("text") for e in hist if e.get("type") == "text"]
if plain_clip not in texts:
    sys.exit(f"ERROR: pre-upgrade clip not readable after upgrade: {texts!r}")
print("PRE-UPGRADE HISTORY DECRYPTS OK")
sensitive, reason = SecretDetector().is_sensitive(password_clip)
if not sensitive:
    sys.exit("ERROR: password-like clip no longer detected for masking")
# Memory-only (default) keeps it off disk; if persisted it must be flagged.
for e in hist:
    if e.get("text") == password_clip and not e.get("marked_sensitive"):
        sys.exit("ERROR: password-like clip stored on disk without sensitive flag")
print(f"PASSWORD MASKING OK ({reason})")
PY
stop_daemon
echo "AFTER-UPGRADE PHASE OK"
USEREOF
chmod 755 "$USER_SCRIPT"

run_user_phase() {
  sudo -u "$SMOKE_USER" -H \
    env HOME="/home/${SMOKE_USER}" \
        XDG_RUNTIME_DIR="/run/user/${UID_NUM}" \
        PASSWORD_CLIP='Xq9!vT4#mZ2$wL7&pR' \
        PLAIN_CLIP='clipvault-upgrade-smoke-plain' \
    dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
      bash "$USER_SCRIPT" "$1"
}

run_user_phase before

echo "Upgrading to $NEW_DEB"
apt-get install -y "$NEW_DEB"
test "$(dpkg-query -W -f='${Version}' clipvault)" = "$NEW_VER"

run_user_phase after
rm -f "$USER_SCRIPT"
echo "INNER UPGRADE SMOKE OK ($OLD_VER -> $NEW_VER)"
