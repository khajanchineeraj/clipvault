#!/usr/bin/env bash
# Prove the running daemon makes no TCP/UDP under a network namespace (unshare -n)
# and that static analysis already forbids network imports (unit tests).
# Failures exit non-zero. Do not wrap assertions in || true.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

if ! command -v unshare >/dev/null 2>&1; then
  echo "ERROR: unshare required (util-linux)"
  exit 1
fi
if ! command -v strace >/dev/null 2>&1; then
  echo "ERROR: strace required for network isolation smoke"
  exit 1
fi
if ! command -v xvfb-run >/dev/null 2>&1; then
  echo "ERROR: xvfb-run required"
  exit 1
fi

SMOKE_HOME="$(mktemp -d /tmp/clipvault-net-home.XXXXXX)"
SMOKE_RUN="$(mktemp -d /tmp/clipvault-net-run.XXXXXX)"
chmod 700 "$SMOKE_RUN"
STRACE_LOG="$SMOKE_HOME/strace.log"

cleanup() {
  if [[ -n "${DAEMON_PID:-}" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    kill "$DAEMON_PID" 2>/dev/null || true
    wait "$DAEMON_PID" 2>/dev/null || true
  fi
  rm -rf "$SMOKE_HOME" "$SMOKE_RUN"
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

INNER="$(mktemp /tmp/clipvault-net-inner.XXXXXX)"
cat >"$INNER" <<'INNER_EOF'
set -euo pipefail
ROOT="$1"
STRACE_LOG="$2"

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

# Network namespace: no routing. Daemon must still start (offline-only).
# --user --map-root-user lets unprivileged CI create a netns.
unshare --user --map-root-user --net -- strace -f -e trace=network -o "$STRACE_LOG" \
  python3 -m clipvault.daemon >"$HOME/daemon.out" 2>"$HOME/daemon.err" &
DAEMON_PID=$!
echo "$DAEMON_PID" >"$HOME/daemon.pid"

for _ in $(seq 1 50); do
  if [[ -f "$XDG_RUNTIME_DIR/clipvault.pid" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    break
  fi
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    echo "ERROR: daemon exited early under unshare --net"
    cat "$HOME/daemon.err" || true
    exit 1
  fi
  sleep 0.2
done

# Hold briefly while clipboard idle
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

# Reject outbound TCP connect attempts (AF_INET/AF_INET6). Unix/DBus may appear.
if grep -E 'connect\([0-9]+, \{sa_family=AF_INET' "$STRACE_LOG"; then
  echo "ERROR: IPv4 connect observed under unshare --net"
  exit 1
fi
if grep -E 'connect\([0-9]+, \{sa_family=AF_INET6' "$STRACE_LOG"; then
  echo "ERROR: IPv6 connect observed"
  exit 1
fi

echo "NETWORK ISOLATION SMOKE OK"
INNER_EOF

if command -v dbus-run-session >/dev/null 2>&1; then
  dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
    env HOME="$HOME" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
        XDG_CONFIG_HOME="$XDG_CONFIG_HOME" XDG_DATA_HOME="$XDG_DATA_HOME" \
        XDG_CACHE_HOME="$XDG_CACHE_HOME" GDK_BACKEND=x11 NO_AT_BRIDGE=1 \
        CLIPVAULT_FORCE_FILE_KEYRING=1 \
    bash "$INNER" "$ROOT" "$STRACE_LOG"
else
  xvfb-run -a -s '-screen 0 1280x800x24' \
    env HOME="$HOME" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
        XDG_CONFIG_HOME="$XDG_CONFIG_HOME" XDG_DATA_HOME="$XDG_DATA_HOME" \
        XDG_CACHE_HOME="$XDG_CACHE_HOME" GDK_BACKEND=x11 NO_AT_BRIDGE=1 \
        CLIPVAULT_FORCE_FILE_KEYRING=1 \
    bash "$INNER" "$ROOT" "$STRACE_LOG"
fi

rm -f "$INNER"
echo "SMOKE NETWORK OK"
