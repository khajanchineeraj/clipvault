#!/usr/bin/env bash
# Run unit tests under coverage with hard-fail rules:
# - set -euo pipefail
# - fail if zero tests collected
# - fail on any unexpected skip (only EXPLICIT: reasons allowed)
# - fail if coverage is below fail_under in .coveragerc
# Also writes dist/unit-tests.junit.xml, dist/coverage.xml, dist/coverage.txt
#
# GUI tests need a display: wrap discover in xvfb-run when available.
# tray_helper GTK3 subprocess coverage uses COVERAGE_PROCESS_START + parallel combine.
# GUI smokes append with coverage run -a (NOT parallel) so combine does not discard
# the unit-test .coverage file.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export CLIPVAULT_FORCE_FILE_KEYRING="${CLIPVAULT_FORCE_FILE_KEYRING:-1}"
# Do NOT export COVERAGE_PROCESS_START globally — it poisons later
# `coverage report/json` invocations. tray_helper GTK3 coverage is collected
# via explicit `coverage run --parallel-mode` in its subprocess probe.
unset COVERAGE_PROCESS_START || true

OUT="$(mktemp)"
# Tests run with a throwaway HOME and XDG dirs so none can write the user's real
# ~/.config/clipvault (CV-15). PYTHONUSERBASE keeps pip --user packages visible.
TEST_HOME="$(mktemp -d /tmp/clipvault-unit-home.XXXXXX)"
trap 'rm -rf "$OUT" "$TEST_HOME"' EXIT
TEST_ENV=(
  "PYTHONUSERBASE=${PYTHONUSERBASE:-$(python3 -m site --user-base)}"
  "HOME=$TEST_HOME"
  "XDG_CONFIG_HOME=$TEST_HOME/.config"
  "XDG_DATA_HOME=$TEST_HOME/.local/share"
  "XDG_CACHE_HOME=$TEST_HOME/.cache"
  "XDG_STATE_HOME=$TEST_HOME/.local/state"
)
mkdir -p dist

write_junit_from_out() {
  # The per-test JUnit file is a release asset: failing to write it fails the run.
  if ! python3 ./scripts/unittest_log_to_junit.py \
    --log "$OUT" \
    --out dist/unit-tests.junit.xml \
    --sha "$(git rev-parse HEAD 2>/dev/null || echo unknown)"; then
    echo "ERROR: could not write dist/unit-tests.junit.xml from the unittest log" >&2
    return 1
  fi
}

python3 -m coverage erase
# unittest_watchdog.py = python -m unittest + a per-test hang watchdog: a test
# that runs longer than CLIPVAULT_TEST_TIMEOUT (default 30s) dumps all thread
# stacks and exits 1. The log is streamed (tee) to the job output as well as
# saved, so a runner that gets killed still shows the last test started.
UNITTEST_CMD=(python3 -m coverage run --parallel-mode scripts/unittest_watchdog.py discover -s tests -v)
set +e
if command -v xvfb-run >/dev/null 2>&1; then
  env "${TEST_ENV[@]}" xvfb-run -a -s '-screen 0 1280x800x24' "${UNITTEST_CMD[@]}" 2>&1 | tee "$OUT"
else
  env "${TEST_ENV[@]}" "${UNITTEST_CMD[@]}" 2>&1 | tee "$OUT"
fi
pipe_rc=("${PIPESTATUS[@]}")
set -e
rc="${pipe_rc[0]}"
if [[ "${pipe_rc[1]}" -ne 0 ]]; then
  echo "ERROR: could not save the unittest log (tee exit ${pipe_rc[1]})" >&2
  exit 1
fi
# Write this run's per-test JUnit now, before coverage combine and the GUI
# smokes, so it exists for upload whichever later gate fails.
junit_rc=0
write_junit_from_out || junit_rc=$?
python3 -m coverage combine

if [[ "$rc" -ne 0 ]]; then
  echo "ERROR: unit tests failed (exit $rc)"
  exit "$rc"
fi
if [[ "$junit_rc" -ne 0 ]]; then
  exit 1
fi

if ! grep -Eq 'Ran [1-9][0-9]* tests?' "$OUT"; then
  echo "ERROR: zero tests collected (or could not parse unittest summary)"
  exit 1
fi

if grep -E '\.\.\. skipped' "$OUT" | grep -v 'EXPLICIT:'; then
  echo "ERROR: unexpected test skips — every skip must use reason 'EXPLICIT: <documented reason>'"
  exit 1
fi
if grep -Eq '^FAILED \(.*skip' "$OUT"; then
  echo "ERROR: unittest reported skips in the summary"
  exit 1
fi

# Append Xvfb GUI smokes onto the existing .coverage (use -a, never parallel+combine).
export GUI_SMOKE_TIMEOUT="${GUI_SMOKE_TIMEOUT:-60}"
if [[ ! "$GUI_SMOKE_TIMEOUT" =~ ^[1-9][0-9]*$ ]]; then
  echo "ERROR: GUI_SMOKE_TIMEOUT must be a whole number of seconds > 0, got '$GUI_SMOKE_TIMEOUT'" >&2
  exit 1
fi
run_gui_cov() {
  local script="$1"
  if [[ ! -f "$script" ]]; then
    echo "ERROR: $script missing; GUI smoke cannot run" >&2
    return 1
  fi
  echo "=== coverage append: $script ==="
  # Hang guard: after GUI_SMOKE_TIMEOUT seconds, SIGABRT + PYTHONFAULTHANDLER
  # dump the smoke's Python stacks and `timeout` fails the run (exit 124).
  if command -v xvfb-run >/dev/null 2>&1; then
    PYTHONFAULTHANDLER=1 xvfb-run -a -s '-screen 0 1280x800x24' \
      timeout -s ABRT -- "$GUI_SMOKE_TIMEOUT" python3 -m coverage run -a "$script"
  else
    PYTHONFAULTHANDLER=1 timeout -s ABRT -- "$GUI_SMOKE_TIMEOUT" python3 -m coverage run -a "$script"
  fi
}
run_gui_cov scripts/smoke_gui_clicks.py
run_gui_cov scripts/smoke_ui.py
# Opens the What's new page (whats_new_window.py) from the banner and the menu.
run_gui_cov scripts/smoke_whats_new_clicks.py

# Tray-menu smoke needs a live daemon (+ usually SNI). It always runs against
# an isolated short-lived daemon from this checkout under dbus-run-session +
# Xvfb (CLIPVAULT_RUN_TRAY_SMOKE=1 is only for the installed-.deb container
# smoke, where the installed daemon is the one under test). Hard rule: the
# tray smoke either PASSES or FAILS the unit suite. No path below may skip it
# and exit 0 (a missing daemon, a daemon that dies, or Actions that never
# answer are failures).
run_tray_menu_smoke() {
  local script=scripts/smoke_tray_menu.py
  if [[ ! -f "$script" ]]; then
    echo "ERROR: $script missing; tray-menu smoke cannot run" >&2
    return 1
  fi

  if [[ "${CLIPVAULT_RUN_TRAY_SMOKE:-0}" == "1" ]]; then
    run_gui_cov "$script"
    return
  fi

  # Always an isolated daemon from this checkout on a private bus: the smoke
  # sends clear-history, panic and quit, which must never reach (or certify)
  # a developer's live session daemon or an installed ClipVault.
  if ! command -v dbus-run-session >/dev/null 2>&1; then
    echo "ERROR: dbus-run-session not found; cannot start the isolated daemon for the tray-menu smoke (install dbus-daemon / dbus-x11)" >&2
    return 1
  fi
  if [[ -z "${DISPLAY:-}" ]] && ! command -v xvfb-run >/dev/null 2>&1; then
    echo "ERROR: no DISPLAY and xvfb-run not found; cannot give the isolated tray-menu daemon a display (install xvfb)" >&2
    return 1
  fi

  echo "=== tray-menu smoke (isolated daemon) ==="
  local smoke_home smoke_run inner
  smoke_home="$(mktemp -d /tmp/clipvault-tray-smoke-home.XXXXXX)"
  smoke_run="$(mktemp -d /tmp/clipvault-tray-smoke-run.XXXXXX)"
  chmod 700 "$smoke_run"
  inner="$(mktemp /tmp/clipvault-tray-smoke-inner.XXXXXX)"
  # Capture user-site before HOME rewrite — pip --user installs (coverage)
  # live under the real home; isolated HOME would hide them from python3 -m.
  local user_site
  user_site="$(python3 -c 'import site; print(site.getusersitepackages())' 2>/dev/null || true)"
  cat >"$inner" <<'INNER'
set -euo pipefail
ROOT="$1"
SMOKE_HOME="$2"
SMOKE_RUN="$3"
SCRIPT="$4"
USER_SITE="${5:-}"
export HOME="$SMOKE_HOME"
export XDG_RUNTIME_DIR="$SMOKE_RUN"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_DATA_HOME="$HOME/.local/share"
export XDG_CACHE_HOME="$HOME/.cache"
export PYTHONPATH="$ROOT${USER_SITE:+:$USER_SITE}${PYTHONPATH:+:$PYTHONPATH}"
export GDK_BACKEND=x11
export NO_AT_BRIDGE=1
export CLIPVAULT_FORCE_FILE_KEYRING=1
# Avoid xdg-desktop-portal blocking the GTK/GIO main loop on D-Bus Activate/
# Describe during short-lived CI smokes (portal stubs time out ~25s).
export GTK_USE_PORTAL=0
export GIO_USE_PORTALS=0
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME"

# Optional mock StatusNotifierWatcher so tray helper can register.
if [[ -f "$ROOT/scripts/sni_watcher_hold.py" ]]; then
  python3 "$ROOT/scripts/sni_watcher_hold.py" >/dev/null 2>&1 &
  sleep 0.3
fi

python3 -m clipvault.daemon >"$HOME/daemon.out" 2>"$HOME/daemon.err" &
DAEMON_PID=$!
cleanup() {
  # Bounded: ask the daemon to stop, give it 5s, then SIGKILL and reap.
  if kill -0 "$DAEMON_PID" 2>/dev/null; then
    timeout 5s python3 -m clipvault.cli stop >/dev/null 2>&1 || true
    for _ in $(seq 1 25); do
      kill -0 "$DAEMON_PID" 2>/dev/null || break
      sleep 0.2
    done
    if kill -0 "$DAEMON_PID" 2>/dev/null; then
      echo "WARN: isolated daemon ignored stop; sending SIGKILL" >&2
      kill -KILL "$DAEMON_PID" 2>/dev/null || true
    fi
    wait "$DAEMON_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

for _ in $(seq 1 50); do
  if [[ -f "$XDG_RUNTIME_DIR/clipvault.pid" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    break
  fi
  if ! kill -0 "$DAEMON_PID" 2>/dev/null; then
    echo "ERROR: isolated daemon exited early; tray-menu smoke FAILED" >&2
    echo "----- daemon stdout -----"; cat "$HOME/daemon.out" || true
    echo "----- daemon stderr -----"; cat "$HOME/daemon.err" || true
    exit 1
  fi
  sleep 0.2
done
if [[ ! -f "$XDG_RUNTIME_DIR/clipvault.pid" ]]; then
  echo "ERROR: isolated daemon did not create PID file; tray-menu smoke FAILED" >&2
  echo "----- daemon stdout -----"; cat "$HOME/daemon.out" || true
  echo "----- daemon stderr -----"; cat "$HOME/daemon.err" || true
  exit 1
fi

# Wait until org.gtk.Actions.Describe(tray-recent) answers. The PID file is
# claimed at the very start of daemon main(), before the GtkApplication
# registers on the session bus, so PID alone is not ready. This is a startup
# wait with a hard deadline, not a retry of the smoke: if Actions never
# respond, the tray-menu smoke FAILED (print daemon output, exit non-zero).
if ! python3 - <<'READY'
import sys, time
try:
    import gi
    gi.require_version("Gio", "2.0")
    gi.require_version("GLib", "2.0")
    from gi.repository import Gio, GLib
    from clipvault import APP_ID, APP_PATH
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    deadline = time.time() + 20
    last = None
    while time.time() < deadline:
        try:
            bus.call_sync(
                APP_ID,
                APP_PATH,
                "org.gtk.Actions",
                "Describe",
                GLib.Variant("(s)", ("tray-recent",)),
                None,
                0,
                1500,
                None,
            )
            sys.exit(0)
        except Exception as e:
            last = e
            time.sleep(0.4)
    print(f"ERROR: tray-recent Actions not ready ({last}); tray-menu smoke FAILED")
    sys.exit(1)
except Exception as e:
    print(f"ERROR: tray readiness probe failed ({e}); tray-menu smoke FAILED")
    sys.exit(1)
READY
then
  echo "----- daemon stdout -----"; cat "$HOME/daemon.out" || true
  echo "----- daemon stderr -----"; cat "$HOME/daemon.err" || true
  exit 1
fi

set +e
PYTHONFAULTHANDLER=1 timeout -s ABRT -- "${GUI_SMOKE_TIMEOUT:-60}" python3 -m coverage run -a "$SCRIPT"
trc=$?
set -e
if [[ "$trc" -ne 0 ]]; then
  echo "ERROR: smoke_tray_menu.py failed under isolated daemon (exit $trc)" >&2
  echo "----- daemon stdout -----"; cat "$HOME/daemon.out" || true
  echo "----- daemon stderr -----"; cat "$HOME/daemon.err" || true
  exit "$trc"
fi
exit 0
INNER

  set +e
  if command -v xvfb-run >/dev/null 2>&1; then
    dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' \
      bash "$inner" "$ROOT" "$smoke_home" "$smoke_run" "$ROOT/$script" "$user_site"
  else
    dbus-run-session -- bash "$inner" "$ROOT" "$smoke_home" "$smoke_run" "$ROOT/$script" "$user_site"
  fi
  local trc=$?
  set -e
  rm -f "$inner"
  rm -rf "$smoke_home" "$smoke_run"
  if [[ "$trc" -ne 0 ]]; then
    return "$trc"
  fi
}
run_tray_menu_smoke

# Icon contrast is a required smoke: its failure fails the unit suite.
run_gui_cov scripts/smoke_icon_contrast.py

python3 -m coverage report -m | tee dist/coverage.txt
python3 -m coverage xml -o dist/coverage.xml >/dev/null

echo "UNIT TESTS + COVERAGE OK"
