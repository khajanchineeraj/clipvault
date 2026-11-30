"""Command-line interface for ClipVault."""

import argparse
import contextlib
import signal
import subprocess
import sys
import time

from . import APP_ID, APP_PATH
from .paths import (
    legacy_pid_file_path,
    pid_file_path,
    pid_is_alive,
    read_pid_file,
    remove_pid_file,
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
    """Return a live daemon PID from the runtime (or legacy) PID file."""
    for path in (pid_file_path(), legacy_pid_file_path()):
        pid = read_pid_file(path)
        if pid is not None and pid_is_alive(pid):
            return pid
        if pid is not None and path.exists():
            # Stale PID file
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
    return None


def show_window():
    """Toggle the ClipVault popup via D-Bus (fast path)."""
    # Prefer toggle so repeated Super+V / Ctrl+Alt+V closes the window
    if _dbus_activate("toggle"):
        return 0
    if _dbus_activate("show"):
        return 0
    print("ClipVault daemon is not running. Start it with: clipvault start")
    print("Or: systemctl --user start clipvault")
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
    if pid is not None:
        try:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            subprocess.run(["kill", str(pid)], check=True)
            # Wait briefly for clean exit / PID file removal
            for _ in range(20):
                if not pid_is_alive(pid):
                    break
                time.sleep(0.1)
            print(f"Stopped ClipVault daemon (PID {pid})")
            stopped = True
        except Exception as e:
            print(f"Failed to stop daemon PID {pid}: {e}")
            return 1

    remove_pid_file()
    if stopped:
        return 0

    # Nothing was running
    print("ClipVault daemon is not running")
    return 0


def status():
    # Prefer systemd status when the user unit is active
    if _systemd_is_active():
        pid = _resolve_daemon_pid()
        if pid is not None:
            print(f"ClipVault daemon is running (systemd, PID {pid})")
        else:
            print("ClipVault daemon is running (systemd)")
        return 0

    pid = _resolve_daemon_pid()
    if pid is not None:
        print(f"ClipVault daemon is running (PID {pid})")
        return 0

    # Clean any leftover stale files
    remove_pid_file()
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
    sub.add_parser("show", help="Toggle clipboard history window (via D-Bus)")
    sub.add_parser("stop", help="Stop the daemon")
    sub.add_parser("status", help="Check daemon status")
    sub.add_parser("clear", help="Clear clipboard history")
    sub.add_parser("stats", help="Show statistics")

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
