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
trap 'rm -f "$OUT"' EXIT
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
set +e
if command -v xvfb-run >/dev/null 2>&1; then
  xvfb-run -a -s '-screen 0 1280x800x24' \
    python3 -m coverage run --parallel-mode -m unittest discover -s tests -v >"$OUT" 2>&1
else
  python3 -m coverage run --parallel-mode -m unittest discover -s tests -v >"$OUT" 2>&1
fi
rc=$?
set -e
python3 -m coverage combine
cat "$OUT"

if [[ "$rc" -ne 0 ]]; then
  echo "ERROR: unit tests failed (exit $rc)"
  # Still emit JUnit for CI artifact upload, then exit nonzero.
  write_junit_from_out
  exit "$rc"
fi

if ! grep -Eq 'Ran [1-9][0-9]* tests?' "$OUT"; then
  echo "ERROR: zero tests collected (or could not parse unittest summary)"
  write_junit_from_out
  exit 1
fi

if grep -E '\.\.\. skipped' "$OUT" | grep -v 'EXPLICIT:'; then
  echo "ERROR: unexpected test skips — every skip must use reason 'EXPLICIT: <documented reason>'"
  write_junit_from_out
  exit 1
fi
if grep -Eq '^FAILED \(.*skip' "$OUT"; then
  echo "ERROR: unittest reported skips in the summary"
  write_junit_from_out
  exit 1
fi

# Append Xvfb GUI smokes onto the existing .coverage (use -a, never parallel+combine).
run_gui_cov() {
  local script="$1"
  if [[ ! -f "$script" ]]; then
    echo "ERROR: $script missing; GUI smoke cannot run" >&2
    return 1
  fi
  echo "=== coverage append: $script ==="
  if command -v xvfb-run >/dev/null 2>&1; then
    xvfb-run -a -s '-screen 0 1280x800x24' python3 -m coverage run -a "$script"
  else
    python3 -m coverage run -a "$script"
  fi
}
run_gui_cov scripts/smoke_gui_clicks.py
run_gui_cov scripts/smoke_ui.py

# Tray-menu smoke needs a live daemon (+ usually SNI). If a daemon on the
# caller's session bus already answers Actions.Describe, use it; otherwise run
# the smoke against an isolated short-lived daemon under dbus-run-session +
# Xvfb. Hard rule: the tray smoke either PASSES or FAILS the unit suite. No
# path below may skip it and exit 0 (a missing daemon, a daemon that dies, or
# Actions that never answer are failures).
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

  # Quick probe: existing session daemon answers Actions.Describe?
  # Hard wall-clock timeout — Gio.bus_get_sync can hang forever on a broken bus.
  if timeout 3s python3 - <<'PROBE' 2>/dev/null; then
import sys
try:
    import gi
    gi.require_version("Gio", "2.0")
    gi.require_version("GLib", "2.0")
    from gi.repository import Gio, GLib
    from clipvault import APP_ID, APP_PATH
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    bus.call_sync(
        APP_ID,
        APP_PATH,
        "org.gtk.Actions",
        "Describe",
        GLib.Variant("(s)", ("tray-recent",)),
        None,
        0,
        800,
        None,
    )
except Exception:
    sys.exit(1)
sys.exit(0)
PROBE
    echo "=== tray-menu smoke (existing session daemon) ==="
    run_gui_cov "$script"
    return
  fi

  # No session daemon answered: start an isolated short-lived daemon (private bus + Xvfb).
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
  if kill -0 "$DAEMON_PID" 2>/dev/null; then
    python3 -m clipvault.cli stop >/dev/null 2>&1 || kill "$DAEMON_PID" 2>/dev/null || true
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
python3 -m coverage run -a "$SCRIPT"
trc=$?
set -e
if [[ "$trc" -ne 0 ]]; then
  echo "ERROR: smoke_tray_menu.py failed under isolated daemon (exit $trc)" >&2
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

write_junit_from_out

echo "UNIT TESTS + COVERAGE OK"
