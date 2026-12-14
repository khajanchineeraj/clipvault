#!/usr/bin/env bash
# Start clipvault.service's hardening under the real systemd user manager (CV-16).
#
# The unit is copied under a throwaway name into $XDG_RUNTIME_DIR/systemd/user
# (a runtime unit dir, so ~/.config/systemd/user is never touched) with ExecStart
# swapped for `sleep`. The smoke fails if the manager cannot apply a directive,
# e.g. 218/CAPABILITIES or 226/NAMESPACE.
#
# Usage: scripts/smoke_systemd_user_unit.sh [unit-file ...]
#        (default: clipvault.service debian/clipvault.user.service)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ "$#" -eq 0 ]; then
  set -- "$ROOT/clipvault.service" "$ROOT/debian/clipvault.user.service"
fi

: "${XDG_RUNTIME_DIR:?XDG_RUNTIME_DIR must be set (needs a systemd user manager)}"
systemctl --user show-environment >/dev/null
echo "systemd: $(systemctl --version | head -n 1)"

UNIT_DIR="$XDG_RUNTIME_DIR/systemd/user"
mkdir -p "$UNIT_DIR"
# Folders are not created here: the unit must start in a home that has none
# of them, as on a fresh install or after the user deleted ClipVault's data.
# A missing ReadWritePaths entry would fail the start with 226/NAMESPACE.
# On a CI runner none of them exist; the unit's ExecStartPre creates
# ClipVault's own folders (that happens in the real home when run locally).

NAME="clipvault-smoke-$$.service"
cleanup() {
  systemctl --user stop "$NAME" >/dev/null 2>&1 || :
  systemctl --user reset-failed "$NAME" >/dev/null 2>&1 || :
  rm -f "$UNIT_DIR/$NAME"
  systemctl --user daemon-reload
}
trap cleanup EXIT

for unit in "$@"; do
  echo "== $unit"
  sed -e 's|^ExecStart=.*|ExecStart=/bin/sleep 30|' \
    -e 's|^Restart=.*|Restart=no|' \
    -e '/^\[Install\]/,$d' \
    "$unit" > "$UNIT_DIR/$NAME"
  systemctl --user daemon-reload
  if ! systemctl --user start "$NAME"; then
    journalctl --user -u "$NAME" --no-pager -n 20 >&2 || :
    echo "FAIL: $unit did not start under the user manager" >&2
    exit 1
  fi
  sleep 2
  state="$(systemctl --user show -p ActiveState --value "$NAME")"
  if [ "$state" != "active" ]; then
    systemctl --user status "$NAME" --no-pager >&2 || :
    echo "FAIL: $unit is $state, expected active" >&2
    exit 1
  fi
  for dir in "$HOME/.local/share/clipvault" "$HOME/.config/clipvault" "$HOME/.cache/clipvault"; do
    if [ ! -d "$dir" ]; then
      echo "FAIL: $unit started but did not create $dir" >&2
      exit 1
    fi
  done
  systemctl --user stop "$NAME"
  echo "ok: $unit starts with its hardening"
done
