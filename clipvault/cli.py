"""Command-line interface for ClipVault."""

import argparse
import contextlib
import os
import re
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import APP_ID, APP_PATH
from .paths import (
    legacy_pid_file_path,
    pid_file_lock,
    pid_file_path,
    pid_is_alive,
    read_pid_file,
)


def _dbus_activate(action: str) -> bool:
    """Activate a GTK action on the running daemon via D-Bus. Returns True on success."""
    try:
        subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                APP_ID,
                "--object-path",
                APP_PATH,
                "--method",
                "org.gtk.Actions.Activate",
                action,
                "[]",
                "{}",
            ],
            check=True,
            capture_output=True,
            timeout=3,
        )
        return True
    except Exception:
        return False


def _systemd_is_active() -> bool:
    try:
        r = subprocess.run(
            ["systemctl", "--user", "is-active", "clipvault"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        # Minimal containers / non-systemd environments
        return False
    return r.returncode == 0 and r.stdout.strip() == "active"


def _systemd_stop() -> bool:
    try:
        r = subprocess.run(
            ["systemctl", "--user", "stop", "clipvault"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return False
    return r.returncode == 0


def _resolve_daemon_pid() -> int | None:
    """Return a live daemon PID from the runtime (or legacy) PID file.

    Reads and stale-file deletes run under the PID-file lock, so a daemon that
    claims the file meanwhile keeps it (CV-18).
    """
    with pid_file_lock(pid_file_path()):
        for path in (pid_file_path(), legacy_pid_file_path()):
            pid = read_pid_file(path)
            if pid is not None and pid_is_alive(pid):
                return pid
            if pid is not None and path.exists():
                # Stale PID file
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
    return None


def _remove_stale_pid_files() -> None:
    """Remove PID files whose process is gone; keep one a live daemon owns.

    The check and the delete run under the PID-file lock: a daemon that claims
    the file in between (e.g. D-Bus activation right after ``stop``) waits for
    the lock, so its new record is never deleted (CV-18).
    """
    with pid_file_lock(pid_file_path()):
        for path in (pid_file_path(), legacy_pid_file_path()):
            pid = read_pid_file(path)
            if pid is not None and pid_is_alive(pid):
                continue
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)


def _dbus_name_has_owner() -> bool:
    """True if the ClipVault application owns its session-bus name."""
    try:
        r = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.freedesktop.DBus",
                "--object-path",
                "/org/freedesktop/DBus",
                "--method",
                "org.freedesktop.DBus.NameHasOwner",
                APP_ID,
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0 and "true" in (r.stdout or "").lower()


def _dbus_daemon_pid() -> int | None:
    """PID of the process that owns ClipVault's session-bus name, or None.

    Finds a running daemon whose PID file is gone (CV-18).
    """
    try:
        r = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.freedesktop.DBus",
                "--object-path",
                "/org/freedesktop/DBus",
                "--method",
                "org.freedesktop.DBus.GetConnectionUnixProcessID",
                APP_ID,
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    if r.returncode != 0:
        return None
    m = re.search(r"\(uint32 (\d+),\)", r.stdout or "")
    pid = int(m.group(1)) if m else 0
    return pid if pid > 0 else None


# Python options that take no value, alone or combined (``-u``, ``-Es``).
_PYTHON_PLAIN_FLAG_LETTERS = frozenset("bBdEIOPqsSuv")


def _runs_clipvault_daemon(args: list[str]) -> bool:
    """True if command line *args* runs the ClipVault daemon (CV-18).

    Accepted: ``clipvault-daemon`` and ``clipvault start`` run directly or by
    Python as a script, ``python -m clipvault.daemon`` and ``python -m
    clipvault.cli start``. Anything else, including another program that only
    names ClipVault in its arguments, is rejected.
    """

    def is_entry(target: str, after: list[str]) -> bool:
        name = Path(target).name
        if name == "clipvault-daemon" or target.endswith("clipvault/daemon.py"):
            return True
        return name == "clipvault" and after == ["start"]

    if not args:
        return False
    if is_entry(args[0], args[1:]):
        return True
    if not Path(args[0]).name.startswith("python"):
        return False
    rest = args[1:]
    while rest:
        opt = rest[0]
        if opt == "--":
            rest = rest[1:]
            break
        if opt == "-m":
            module, after = rest[1:2], rest[2:]
            return module == ["clipvault.daemon"] or (
                module in (["clipvault.cli"], ["clipvault"]) and after == ["start"]
            )
        if not opt.startswith("-") or opt == "-":
            break
        if opt in ("-X", "-W", "--check-hash-based-pycs"):
            rest = rest[2:]  # the option's value is the next argument
        elif opt.startswith(("-X", "-W")) or set(opt[1:]) <= _PYTHON_PLAIN_FLAG_LETTERS:
            rest = rest[1:]
        else:
            return False  # -c or an option we can't read: not the daemon
    return bool(rest) and rest[0] != "-" and is_entry(rest[0], rest[1:])


def _is_clipvault_daemon(pid: int) -> bool:
    """True if *pid* is a ClipVault daemon run by this user (CV-18).

    Checked before the bus name's owner is signalled or reported, so a PID
    that was reused, or another program holding the name, is left alone.
    """
    try:
        if os.stat(f"/proc/{pid}").st_uid != os.getuid():
            return False
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False
    args = [a.decode(errors="replace") for a in raw.split(b"\0") if a]
    return _runs_clipvault_daemon(args)


def _pidfd_exited(fd: int, timeout: float) -> bool:
    """Wait up to *timeout* s for the process behind pidfd *fd* to exit."""
    readable, _, _ = select.select([fd], [], [], timeout)
    return bool(readable)


def _stop_bus_owner() -> bool | None:
    """Stop the daemon that owns the bus name when its PID file is gone (CV-18).

    The signal goes through a pidfd, so it can only reach the process whose
    identity was checked. True: stopped. False: not stopped (message printed).
    None: nothing left to stop.
    """
    pid = _dbus_daemon_pid()
    if pid is None:
        if _dbus_name_has_owner():
            print(
                "ClipVault is running (it owns its D-Bus name), but its PID could not be "
                "found, so it was not stopped"
            )
            return False
        return None
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return None  # it exited before we got to it
    except (AttributeError, OSError) as e:
        print(f"Failed to stop daemon PID {pid}: {e}")
        return False
    try:
        # An open pidfd pins the PID number, so if the bus name still reports
        # this PID now, the pidfd is its owner and not a process that reused it.
        if _dbus_daemon_pid() != pid:
            if not _dbus_name_has_owner():
                return None
            print("ClipVault's D-Bus name changed owner during the stop, so nothing was stopped")
            return False
        if not _is_clipvault_daemon(pid):
            if _pidfd_exited(fd, 0):
                return None
            print(
                f"The owner of ClipVault's D-Bus name (PID {pid}) is not a ClipVault daemon "
                "of yours, so it was not stopped"
            )
            return False
        try:
            signal.pidfd_send_signal(fd, signal.SIGTERM)
        except ProcessLookupError:
            return None
        if not _pidfd_exited(fd, 5.0):
            print(f"ClipVault daemon (PID {pid}) did not exit within 5 s; it is still running")
            return False
        print(f"Stopped ClipVault daemon (PID {pid})")
        return True
    finally:
        os.close(fd)


def _systemd_start() -> bool:
    try:
        r = subprocess.run(
            ["systemctl", "--user", "start", "clipvault.service"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0


def _wait_for_daemon(timeout: float = 8.0, *, activate: bool = True) -> bool:
    """Wait until the daemon owns its D-Bus name or a live PID appears.

    ``activate=False`` never sends a D-Bus action (login start: no popup).
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _dbus_name_has_owner():
            return True
        if _resolve_daemon_pid() is not None and _dbus_name_has_owner():
            return True
        # NameHasOwner can lag the PID file by a beat
        if _resolve_daemon_pid() is not None:
            time.sleep(0.15)
            if _dbus_name_has_owner() or (activate and _dbus_activate("show")):
                return True
        time.sleep(0.15)
    return _dbus_name_has_owner()


def _spawn_daemon_background() -> None:
    """Start the daemon out-of-process (survives launcher exit)."""
    import os
    import shutil

    # Absolute paths — GNOME app-grid PATH is minimal
    candidates = []
    which = shutil.which("clipvault-daemon")
    if which:
        candidates.append(which)
    for p in ("/usr/bin/clipvault-daemon", "/usr/local/bin/clipvault-daemon"):
        if p not in candidates:
            candidates.append(p)
    for path in candidates:
        if not os.path.isfile(path):
            continue
        subprocess.Popen(
            [path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            cwd=os.path.expanduser("~"),
        )
        return
    from .paths import python_module_argv, python_module_env

    subprocess.Popen(
        python_module_argv("clipvault.daemon"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=python_module_env(),
        cwd=os.path.expanduser("~"),
    )


def show_window():
    """Toggle the ClipVault popup via D-Bus (fast path)."""
    # Prefer toggle so repeated Super+V / Ctrl+Alt+V closes the window
    if _dbus_activate("toggle"):
        return 0
    if _dbus_activate("show"):
        return 0
    print("ClipVault daemon is not running. Start it with: clipvault launch")
    print("Or: systemctl --user start clipvault")
    return 1


def _systemd_unit_available() -> bool:
    from .autostart import _systemd_unit_available as unit_available

    return unit_available()


def _systemd_reset_failed() -> None:
    """Clear a failed unit (e.g. start limit hit) so an explicit launch can start it."""
    try:
        r = subprocess.run(
            ["systemctl", "--user", "is-failed", "clipvault.service"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0:
            subprocess.run(
                ["systemctl", "--user", "reset-failed", "clipvault.service"],
                capture_output=True,
                timeout=5,
            )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass


def _on_host() -> bool:
    """False inside Flatpak/Snap, which have their own sandbox and no user unit."""
    from .sandbox import detect_sandbox

    return detect_sandbox().kind == "host"


def _start_daemon() -> bool:
    """Start the daemon, inside ``clipvault.service`` whenever the unit exists.

    The unit carries the network sandbox (``IPAddressDeny=any``,
    ``RestrictAddressFamilies=AF_UNIX``); a direct spawn does not. Spawn
    directly only when there is no unit, or the unit does not come up, so the
    launcher still works.
    """
    if _systemd_unit_available():
        _systemd_reset_failed()
        # Passive wait: an activating D-Bus call could start the daemon outside the unit
        if _systemd_start() and _wait_for_daemon(10.0, activate=False):
            return True
        if _dbus_name_has_owner():
            return True
        print(
            "clipvault.service did not start; starting the daemon outside it "
            "(no network sandbox). See: systemctl --user status clipvault",
            file=sys.stderr,
        )
    elif _on_host():
        print(
            "clipvault.service is not installed; starting the daemon outside it "
            "(no network sandbox)",
            file=sys.stderr,
        )
    try:
        _spawn_daemon_background()
    except OSError as e:
        print(f"Failed to start ClipVault: {e}")
        return False
    if not _wait_for_daemon(10.0):
        print("ClipVault started but did not become ready on D-Bus in time.")
        print("Try: clipvault status")
        return False
    return True


def _upgrade_user_autostart() -> None:
    """Migrate an older per-user autostart entry (runs outside the unit's sandbox)."""
    from .autostart import upgrade_user_autostart

    with contextlib.suppress(OSError):
        upgrade_user_autostart()


def _start_at_login_preferred() -> bool:
    """The Preferences "Start at login" switch (default on).

    Read here because a daemon in the unit cannot always hide the per-user
    autostart entry (the unit's ProtectHome makes ~/.config/autostart
    read-only), so the entry may still run after the switch is turned off.
    """
    try:
        from .config import Config

        return bool(Config().get("start_at_login", True))
    except Exception:
        return True


def _save_start_at_login(want: bool) -> None:
    """Keep the Preferences switch in step with ``clipvault autostart on|off``."""
    try:
        from .config import Config

        Config().set("start_at_login", want)
    except Exception as e:
        print(f"Warning: could not save the Start at login setting: {e}", file=sys.stderr)


def autostart_launch() -> int:
    """Login start from the XDG autostart entry (``clipvault launch --autostart``).

    With the user unit installed, ask systemd to start it. That is idempotent,
    so it cannot race the unit's own login start (graphical-session.target),
    and it still starts the daemon, with its network sandbox, in a session that
    never reaches that target. There is no direct-spawn fallback here. Without
    a unit, start the daemon directly. Never shows the popup.
    """
    _upgrade_user_autostart()
    if not _start_at_login_preferred():
        return 0
    if _dbus_name_has_owner() or _resolve_daemon_pid() is not None:
        return 0
    if _systemd_unit_available():
        return 0 if _systemd_start() else 1
    try:
        _spawn_daemon_background()
    except OSError as e:
        print(f"Failed to start ClipVault: {e}")
        return 1
    return 0 if _wait_for_daemon(10.0, activate=False) else 1


def launch_app():
    """Ensure the daemon is running (single-instance), then show the popup.

    Used by the application launcher and ``clipvault launch``. Starts the
    daemon via the user unit when it exists (see ``_start_daemon``).
    """
    _upgrade_user_autostart()
    if _dbus_name_has_owner():
        if _dbus_activate("toggle") or _dbus_activate("show"):
            return 0

    if _resolve_daemon_pid() is not None:
        if _wait_for_daemon(4.0) and (_dbus_activate("toggle") or _dbus_activate("show")):
            return 0

    if _resolve_daemon_pid() is None and not _dbus_name_has_owner():
        if not _start_daemon():
            return 1
    elif not _wait_for_daemon(10.0):
        if _resolve_daemon_pid() is not None or _dbus_name_has_owner():
            print("ClipVault is running but not ready on D-Bus. Try: clipvault status")
            return 1
        # The existing daemon exited while we waited: start a new one.
        if not _start_daemon():
            return 1

    # Prefer "show" on first launch so a hidden window becomes visible
    if _dbus_activate("show") or _dbus_activate("toggle"):
        return 0
    print("ClipVault is running but the popup could not be shown.")
    return 1


def autostart_cmd(action: str) -> int:
    """CLI: clipvault autostart on|off|status."""
    from . import autostart as autostart_mod

    if action == "status":
        enabled = autostart_mod.is_enabled()
        print("on" if enabled else "off")
        return 0 if enabled else 1
    if action in ("on", "enable"):
        result = autostart_mod.set_enabled(True)
        if not result["ok"]:
            print(f"Failed ({result['method']}): {result['detail']}")
            return 1
        _save_start_at_login(True)
        print(f"Start at login enabled ({result['method']})")
        return 0
    if action in ("off", "disable"):
        result = autostart_mod.set_enabled(False)
        if not result["ok"]:
            print(f"Failed ({result['method']}): {result['detail']}")
            return 1
        _save_start_at_login(False)
        print(f"Start at login disabled ({result['method']})")
        return 0
    print(f"Unknown autostart action: {action}")
    return 1


def stop_daemon():
    stopped = False

    if _systemd_is_active():
        if _systemd_stop():
            print("Stopped ClipVault (systemd)")
            stopped = True
        else:
            print("Failed to stop ClipVault via systemctl --user stop clipvault")
            return 1

    pid = _resolve_daemon_pid()
    if pid is None and _dbus_name_has_owner():
        # No PID file, but a daemon still owns the bus name: stop it there (CV-18).
        result = _stop_bus_owner()
        if result is False:
            return 1
        stopped = stopped or bool(result)
    if pid is not None:
        try:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            subprocess.run(["kill", str(pid)], check=True)
            # Wait for a clean exit (the daemon removes its own PID file)
            for _ in range(50):
                if not pid_is_alive(pid):
                    break
                time.sleep(0.1)
        except Exception as e:
            if pid_is_alive(pid):
                print(f"Failed to stop daemon PID {pid}: {e}")
                return 1
            # It exited before the signal reached it: that is a stop too.
        if pid_is_alive(pid):
            # Keep its PID file: a new daemon must not start next to it.
            print(f"ClipVault daemon (PID {pid}) did not exit within 5 s; it is still running")
            return 1
        print(f"Stopped ClipVault daemon (PID {pid})")
        stopped = True

    _remove_stale_pid_files()
    if stopped:
        return 0

    # Nothing was running
    print("ClipVault daemon is not running")
    return 0


def _print_tray_status() -> None:
    """Best-effort tray helper status from the log / process table."""
    import subprocess

    from .paths import data_dir

    log = data_dir() / "tray-helper.log"
    # Look for a live python tray helper / clipvault-tray
    helper_pids: list[int] = []
    try:
        r = subprocess.run(
            ["pgrep", "-f", r"(clipvault-tray|clipvault\.tray_helper)"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if r.returncode == 0:
            for line in (r.stdout or "").splitlines():
                line = line.strip()
                if line.isdigit():
                    helper_pids.append(int(line))
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass

    if helper_pids:
        print(f"Tray helper: running (PID {', '.join(str(p) for p in helper_pids)})")
    else:
        print("Tray helper: not running")
        if log.is_file():
            try:
                tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]
            except OSError:
                tail = []
            bad = [
                ln
                for ln in tail
                if "ModuleNotFoundError" in ln or "Traceback" in ln or ln.startswith("ERROR:")
            ]
            if bad:
                print(f"Tray helper log ({log}):")
                for ln in bad[-4:]:
                    print(f"  {ln}")
            elif tail:
                print(f"Tray helper log: {log}")


def _pid_in_unit(pid: int) -> bool | None:
    """True if ``pid`` runs inside clipvault.service (its cgroup); None if unknown."""
    try:
        text = Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8")
    except OSError:
        return None
    return any(line.endswith("/clipvault.service") for line in text.splitlines())


def _report_running(pid: int, note: str = "") -> None:
    """Print that daemon *pid* runs, and warn when it is outside clipvault.service."""
    extra = f"; {note}" if note else ""
    in_unit = _pid_in_unit(pid)
    if in_unit:
        print(f"ClipVault daemon is running (systemd, PID {pid}{extra})")
    elif in_unit is False and _on_host():
        print(
            f"ClipVault daemon is running (PID {pid}{extra}) outside clipvault.service: "
            "no network sandbox"
        )
        if _systemd_unit_available():
            print("Move it under the service: clipvault stop && clipvault launch")
        else:
            print("clipvault.service is not installed")
    elif in_unit is None and _on_host():
        print(
            f"ClipVault daemon is running (PID {pid}{extra}); whether it runs inside "
            "clipvault.service is unknown"
        )
    else:
        print(f"ClipVault daemon is running (PID {pid}{extra})")


def status():
    pid = _resolve_daemon_pid()
    if pid is not None:
        _report_running(pid)
        _print_tray_status()
        return 0

    if _systemd_is_active():
        print("ClipVault daemon is running (systemd)")
        _print_tray_status()
        return 0

    # Clean any leftover stale files
    _remove_stale_pid_files()
    if _dbus_name_has_owner():
        # Running, but its PID file is gone (CV-18).
        pid = _dbus_daemon_pid()
        if pid is not None and _is_clipvault_daemon(pid):
            _report_running(pid, "its PID file is missing")
        else:
            print(
                "ClipVault is running (it owns its D-Bus name), but its process could not "
                "be identified: its PID file is missing, and whether it runs inside "
                "clipvault.service is unknown"
            )
        _print_tray_status()
        return 0
    print("ClipVault daemon is not running")
    return 1


def clear_history():
    from .crypto import CryptoManager, get_keyring_manager
    from .storage import ClipboardStorage

    crypto = CryptoManager()
    keyring = get_keyring_manager()
    key = keyring.retrieve_key()
    if not key:
        print("No encryption key found")
        return 1
    crypto.set_key(key)
    storage = ClipboardStorage(crypto_manager=crypto)
    storage.clear_history(keep_pinned=True)
    print("Clipboard history cleared (pinned items kept)")
    return 0


def stats():
    from .crypto import CryptoManager, get_keyring_manager
    from .storage import ClipboardStorage

    crypto = CryptoManager()
    keyring = get_keyring_manager()
    key = keyring.retrieve_key()
    if not key:
        print("No encryption key found — history empty or not initialized")
        return 1
    crypto.set_key(key)
    storage = ClipboardStorage(crypto_manager=crypto)
    s = storage.get_stats()
    print("ClipVault Statistics:")
    print(f"  Total entries: {s['total']}")
    print(f"  Pinned: {s['pinned']}")
    print(f"  Text entries: {s['text']}")
    print(f"  Image entries: {s['images']}")
    return 0


def panic_cmd(yes: bool = False):
    if not yes:
        answer = input(
            "PANIC WIPE will destroy all history and the encryption key. Type YES to confirm: "
        )
        if answer.strip() != "YES":
            print("Aborted")
            return 1

    # Prefer asking running daemon (has memory store)
    if _dbus_activate("panic"):
        print("Panic wipe triggered via running daemon")
        return 0

    # Standalone wipe
    from .crypto import CryptoManager, get_keyring_manager
    from .memory_store import MemorySensitiveStore
    from .panic import PanicWipe

    crypto = CryptoManager()
    keyring = get_keyring_manager()
    key = keyring.retrieve_key()
    if key:
        crypto.set_key(key)

    results = PanicWipe(
        crypto_manager=crypto,
        keyring_manager=keyring,
        memory_store=MemorySensitiveStore(),
        clear_clipboard=lambda: subprocess.run(
            ["wl-copy", "--clear"], capture_output=True, check=False
        ),
    ).wipe()
    print("Panic wipe completed:")
    for k, v in results.items():
        print(f"  {k}: {'ok' if v else 'failed'}")
    return 0


def shortcut_cmd(action: str, binding: str = None, move_super_v: bool = False):
    from .config import Config
    from .shortcuts import DEFAULT_BINDING, ShortcutManager

    mgr = ShortcutManager()
    config = Config()

    if action == "install":
        result = mgr.install(
            binding=binding or config.keyboard_shortcut or DEFAULT_BINDING,
            move_super_v=move_super_v,
        )
        config.set("keyboard_shortcut", result["binding"])
        print(f"Installed shortcut: {result['binding']} → clipvault show")
        for note in result.get("notes", []):
            print(f"  note: {note}")
        return 0
    elif action == "remove":
        if mgr.uninstall():
            print("Removed ClipVault keyboard shortcut")
        else:
            print("No ClipVault shortcut found")
        return 0
    elif action == "show":
        existing = mgr.find_clipvault_binding()
        if existing:
            print(f"Path: {existing[0]}")
            print(f"Binding: {existing[1]}")
        else:
            print("No ClipVault shortcut installed")
            print(f"Suggested: {DEFAULT_BINDING}")
        return 0
    else:
        print(f"Unknown shortcut action: {action}")
        return 1


def main():
    parser = argparse.ArgumentParser(description="ClipVault - Secure clipboard history manager")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("start", help="Start the daemon")
    launch_p = sub.add_parser(
        "launch",
        help="Start the daemon if needed (single-instance), then show the popup",
    )
    launch_p.add_argument(
        "--autostart",
        action="store_true",
        help="Login start: start clipvault.service if installed; never show the popup",
    )
    sub.add_parser("show", help="Toggle clipboard history window (via D-Bus)")
    sub.add_parser("stop", help="Stop the daemon")
    sub.add_parser("status", help="Check daemon status")
    sub.add_parser("clear", help="Clear clipboard history")
    sub.add_parser("stats", help="Show statistics")

    as_p = sub.add_parser("autostart", help="Enable/disable start at login")
    as_p.add_argument("action", choices=["on", "off", "status", "enable", "disable"])

    ext_p = sub.add_parser(
        "extension",
        help="Install/enable the GNOME Shell clipboard-capture extension",
    )
    ext_p.add_argument("action", choices=["install", "status"])

    panic_p = sub.add_parser("panic", help="Panic wipe all history and encryption key")
    panic_p.add_argument("--yes", action="store_true", help="Skip confirmation")

    sc = sub.add_parser("shortcut", help="Manage GNOME keyboard shortcut")
    sc.add_argument("action", choices=["install", "remove", "show"])
    sc.add_argument("--binding", help="Accelerator e.g. '<Control><Alt>v'")
    sc.add_argument(
        "--move-super-v",
        action="store_true",
        help="If using Super+V, clear it from the message tray first",
    )

    args = parser.parse_args()

    if not args.command:
        return show_window()
    if args.command == "start":
        from .daemon import main as daemon_main

        return daemon_main()
    if args.command == "launch":
        if args.autostart:
            return autostart_launch()
        return launch_app()
    if args.command == "show":
        return show_window()
    if args.command == "stop":
        return stop_daemon()
    if args.command == "status":
        return status()
    if args.command == "clear":
        return clear_history()
    if args.command == "stats":
        return stats()
    if args.command == "autostart":
        return autostart_cmd(args.action)
    if args.command == "extension":
        from . import extension as ext_mod

        if args.action == "install":
            # Fallback only — the .deb ships the extension system-wide and the
            # daemon auto-enables it on start.
            result = ext_mod.enable()
            print(result.get("detail") or result)
            if result.get("message"):
                print(result["message"])
            elif result.get("needs_relogin"):
                print(ext_mod.RELOGIN_MESSAGE)
            return 0 if result.get("ok") else 1
        st = ext_mod.status()
        print(f"uuid: {st['uuid']}")
        print(f"installed: {st['installed']}")
        print(f"enabled: {st['enabled']}")
        print(f"active: {st.get('active')}")
        print(f"needs_relogin: {st.get('needs_relogin')}")
        print(f"path: {st['path']}")
        return 0 if st["installed"] else 1
    if args.command == "panic":
        return panic_cmd(yes=args.yes)
    if args.command == "shortcut":
        return shortcut_cmd(
            args.action, getattr(args, "binding", None), getattr(args, "move_super_v", False)
        )
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
