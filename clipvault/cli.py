"""Command-line interface for ClipVault."""

import argparse
import sys
import signal
import logging
from pathlib import Path
import subprocess


def show_window():
    """Show the ClipVault window."""
    # Try to activate via D-Bus
    try:
        subprocess.run([
            "gdbus", "call",
            "--session",
            "--dest", "com.example.ClipVault",  # TODO: Update with final app ID
            "--object-path", "/com/clipvault/app",
            "--method", "org.gtk.Actions.Activate",
            "show", "[]", "{}"
        ], check=True, capture_output=True)
        return 0
    except subprocess.CalledProcessError:
        # Daemon might not be running, start it
        print("Starting ClipVault daemon...")
        from .daemon import main
        main()
        return 0


def stop_daemon():
    """Stop the running daemon."""
    pid_file = Path.home() / ".local" / "share" / "clipvault" / "daemon.pid"
    
    if not pid_file.exists():
        print("ClipVault daemon is not running")
        return 1
    
    try:
        with open(pid_file) as f:
            pid = int(f.read().strip())
        
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        subprocess.run(["kill", str(pid)], check=True)
        print(f"Stopped ClipVault daemon (PID {pid})")
        return 0
        
    except Exception as e:
        print(f"Failed to stop daemon: {e}")
        return 1


def status():
    """Check daemon status."""
    pid_file = Path.home() / ".local" / "share" / "clipvault" / "daemon.pid"
    
    if not pid_file.exists():
        print("ClipVault daemon is not running")
        return 1
    
    try:
        with open(pid_file) as f:
            pid = int(f.read().strip())
        
        # Check if process is actually running
        subprocess.run(["ps", "-p", str(pid)], check=True, capture_output=True)
        print(f"ClipVault daemon is running (PID {pid})")
        return 0
        
    except (subprocess.CalledProcessError, ValueError):
        print("ClipVault daemon PID file exists but process is not running")
        pid_file.unlink()
        return 1


def clear_history():
    """Clear clipboard history."""
    from .storage import ClipboardStorage
    storage = ClipboardStorage()
    storage.clear_history(keep_pinned=True)
    print("Clipboard history cleared (pinned items kept)")
    return 0


def stats():
    """Show statistics."""
    from .storage import ClipboardStorage
    storage = ClipboardStorage()
    stats = storage.get_stats()
    
    print("ClipVault Statistics:")
    print(f"  Total entries: {stats['total']}")
    print(f"  Pinned: {stats['pinned']}")
    print(f"  Text entries: {stats['text']}")
    print(f"  Image entries: {stats['images']}")
    
    return 0


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="ClipVault - Clipboard history manager"
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Command to run")
    
    # Start daemon
    start_parser = subparsers.add_parser("start", help="Start the daemon")
    
    # Show window
    show_parser = subparsers.add_parser("show", help="Show clipboard history window")
    
    # Stop daemon
    stop_parser = subparsers.add_parser("stop", help="Stop the daemon")
    
    # Status
    status_parser = subparsers.add_parser("status", help="Check daemon status")
    
    # Clear history
    clear_parser = subparsers.add_parser("clear", help="Clear clipboard history")
    
    # Statistics
    stats_parser = subparsers.add_parser("stats", help="Show statistics")
    
    args = parser.parse_args()
    
    if not args.command:
        # Default to showing window
        return show_window()
    
    if args.command == "start":
        from .daemon import main as daemon_main
        return daemon_main()
    elif args.command == "show":
        return show_window()
    elif args.command == "stop":
        return stop_daemon()
    elif args.command == "status":
        return status()
    elif args.command == "clear":
        return clear_history()
    elif args.command == "stats":
        return stats()
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
