#!/usr/bin/env bash
# Prove the ClipVault daemon performs no IPv4/IPv6 networking.
#
# Enforcement (never skipped; hard-fail if none of these work):
#   1. Empty network namespace via:
#        a) unprivileged userns + netns, or
#        b) after `sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0`, or
#        c) `sudo unshare --net`, or
#        d) `docker run --network none` wrapping the same probe
#   2. Under that isolation, `strace -f -e trace=connect,socket,sendto,sendmsg`
#      must contain zero AF_INET / AF_INET6 events.
#   3. Static unit tests (test_no_network.py) separately forbid network imports.
#
# Do not wrap assertions in `|| true`. set -euo pipefail throughout.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "ERROR: $1 is required for network isolation smoke"
    exit 1
  fi
}
need unshare
need strace
need xvfb-run

ISOLATION_MODE=""
UNSHARE_PREFIX=()

try_userns() {
  unshare --user --map-root-user --net true 2>/dev/null
}

if try_userns; then
  ISOLATION_MODE="userns+netns"
  UNSHARE_PREFIX=(unshare --user --map-root-user --net)
elif sudo -n sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 >/dev/null 2>&1 \
  && try_userns; then
  ISOLATION_MODE="sysctl-userns+netns"
  UNSHARE_PREFIX=(unshare --user --map-root-user --net)
elif sudo -n unshare --net true 2>/dev/null; then
  # Enter an empty netns as root, then drop back to the smoke user so
  # clipvault stop / PID file ownership still work (GHA blocks userns).
  ISOLATION_MODE="sudo-unshare-net"
  if command -v setpriv >/dev/null 2>&1; then
    UNSHARE_PREFIX=(
      sudo -n unshare --net --
      setpriv --reuid="$(id -u)" --regid="$(id -g)" --init-groups --
    )
  elif command -v runuser >/dev/null 2>&1; then
    UNSHARE_PREFIX=(sudo -n unshare --net -- runuser -u "$(id -un)" --)
  else
    echo "ERROR: sudo unshare --net needs setpriv or runuser to drop root"
    exit 1
  fi
elif command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  ISOLATION_MODE="docker-network-none"
else
  echo "ERROR: cannot isolate networking — tried userns, sysctl+userns, sudo unshare --net, docker"
  exit 1
fi

echo "Network isolation mode: $ISOLATION_MODE"

SMOKE_HOME="$(mktemp -d /tmp/clipvault-net-home.XXXXXX)"
SMOKE_RUN="$(mktemp -d /tmp/clipvault-net-run.XXXXXX)"
chmod 700 "$SMOKE_RUN"
STRACE_LOG="$SMOKE_HOME/strace.log"
PROBE="$SMOKE_HOME/probe.sh"

cleanup() {
  if [[ -n "${DAEMON_PID:-}" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    kill "$DAEMON_PID" 2>/dev/null || true
    wait "$DAEMON_PID" 2>/dev/null || true
  fi
  # xdg-document-portal may leave a FUSE "doc" mount under XDG_RUNTIME_DIR
  if [[ -n "${SMOKE_RUN:-}" && -d "${SMOKE_RUN}/doc" ]]; then
    fusermount -u "${SMOKE_RUN}/doc" 2>/dev/null || umount "${SMOKE_RUN}/doc" 2>/dev/null || true
  fi
  rm -rf "$SMOKE_HOME" 2>/dev/null || true
  rm -rf "$SMOKE_RUN" 2>/dev/null || true
}
trap cleanup EXIT

export HOME="$SMOKE_HOME"
export XDG_RUNTIME_DIR="$SMOKE_RUN"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_DATA_HOME="$HOME/.local/share"
export XDG_CACHE_HOME="$HOME/.cache"
export GDK_BACKEND=x11
export NO_AT_BRIDGE=1
export CLIPVAULT_FORCE_FILE_KEYRING=1
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME"

cat >"$PROBE" <<'PROBE_EOF'
set -euo pipefail
ROOT="$1"
STRACE_LOG="$2"
shift 2
ISOLATION=("$@")

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

# strace always runs as the smoke user (outside sudo) so the log is readable.
# Isolation wraps only the daemon; -f follows into the netns child.
# ISOLATION args already include any required "--" before the command.
DAEMON_CMD=(
  env
  HOME="$HOME"
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR"
  XDG_CONFIG_HOME="$XDG_CONFIG_HOME"
  XDG_DATA_HOME="$XDG_DATA_HOME"
  XDG_CACHE_HOME="$XDG_CACHE_HOME"
  GDK_BACKEND=x11
  NO_AT_BRIDGE=1
  CLIPVAULT_FORCE_FILE_KEYRING=1
  PYTHONPATH="$PYTHONPATH"
  DISPLAY="${DISPLAY:-}"
  DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-}"
  python3 -m clipvault.daemon
)
if [[ "${#ISOLATION[@]}" -gt 0 ]]; then
  strace -f -e trace=connect,socket,sendto,sendmsg -o "$STRACE_LOG" \
    "${ISOLATION[@]}" "${DAEMON_CMD[@]}" \
    >"$HOME/daemon.out" 2>"$HOME/daemon.err" &
else
  strace -f -e trace=connect,socket,sendto,sendmsg -o "$STRACE_LOG" \
    "${DAEMON_CMD[@]}" \
    >"$HOME/daemon.out" 2>"$HOME/daemon.err" &
fi
DAEMON_PID=$!
echo "$DAEMON_PID" >"$HOME/daemon.pid"

for _ in $(seq 1 50); do
  if [[ -f "$XDG_RUNTIME_DIR/clipvault.pid" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    break
  fi
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    echo "ERROR: daemon exited early under network isolation"
    cat "$HOME/daemon.err" || true
    cat "$HOME/daemon.out" || true
    exit 1
  fi
  sleep 0.2
done

sleep 3

if grep -E 'Traceback \(most recent call last\)' "$HOME/daemon.err" "$HOME/daemon.out" 2>/dev/null; then
  echo "ERROR: traceback in network-isolation smoke"
  exit 1
fi

python3 -m clipvault.cli stop
for _ in $(seq 1 30); do
  kill -0 "$DAEMON_PID" 2>/dev/null || break
  sleep 0.1
done
if kill -0 "$DAEMON_PID" 2>/dev/null; then
  echo "ERROR: daemon still alive after stop"
  exit 1
fi
wait "$DAEMON_PID" 2>/dev/null || true

if [[ ! -s "$STRACE_LOG" ]]; then
  echo "ERROR: strace log missing or empty — cannot assert no-network"
  ls -la "$HOME" || true
  exit 1
fi

if grep -E 'AF_INET6?' "$STRACE_LOG"; then
  echo "ERROR: AF_INET/AF_INET6 observed in strace (connect/socket/send) — network use detected"
  exit 1
fi

echo "NETWORK ISOLATION SMOKE OK (strace: no AF_INET/AF_INET6)"
PROBE_EOF
chmod +x "$PROBE"

run_under_display() {
  if command -v dbus-run-session >/dev/null 2>&1; then
    dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' "$@"
  else
    xvfb-run -a -s '-screen 0 1280x800x24' "$@"
  fi
}

if [[ "$ISOLATION_MODE" == "docker-network-none" ]]; then
  docker run --rm --network none \
    -v "$ROOT:$ROOT:ro" \
    -v "$SMOKE_HOME:$SMOKE_HOME" \
    -v "$SMOKE_RUN:$SMOKE_RUN" \
    -e HOME="$SMOKE_HOME" \
    -e XDG_RUNTIME_DIR="$SMOKE_RUN" \
    -e XDG_CONFIG_HOME="$SMOKE_HOME/.config" \
    -e XDG_DATA_HOME="$SMOKE_HOME/.local/share" \
    -e XDG_CACHE_HOME="$SMOKE_HOME/.cache" \
    -e GDK_BACKEND=x11 \
    -e NO_AT_BRIDGE=1 \
    -e CLIPVAULT_FORCE_FILE_KEYRING=1 \
    -e PYTHONPATH="$ROOT" \
    -w "$ROOT" \
    ubuntu:24.04 \
    bash -c "
      set -euo pipefail
      export DEBIAN_FRONTEND=noninteractive
      apt-get update -qq
      apt-get install -y -qq --no-install-recommends \
        python3 python3-gi python3-gi-cairo \
        python3-cryptography python3-secretstorage python3-argon2 \
        gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
        xvfb dbus-x11 strace >/dev/null
      mkdir -p \"\$HOME/.config\" \"\$HOME/.local/share\" \"\$HOME/.cache\"
      if command -v dbus-run-session >/dev/null; then
        dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
          bash '$PROBE' '$ROOT' '$STRACE_LOG'
      else
        xvfb-run -a -s '-screen 0 1280x800x24' \
          bash '$PROBE' '$ROOT' '$STRACE_LOG'
      fi
    "
else
  run_under_display \
    env HOME="$HOME" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
        XDG_CONFIG_HOME="$XDG_CONFIG_HOME" XDG_DATA_HOME="$XDG_DATA_HOME" \
        XDG_CACHE_HOME="$XDG_CACHE_HOME" GDK_BACKEND=x11 NO_AT_BRIDGE=1 \
        CLIPVAULT_FORCE_FILE_KEYRING=1 \
    bash "$PROBE" "$ROOT" "$STRACE_LOG" "${UNSHARE_PREFIX[@]}"
fi

echo "SMOKE NETWORK OK (mode=$ISOLATION_MODE)"
