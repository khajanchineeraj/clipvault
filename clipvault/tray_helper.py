#!/usr/bin/env python3
"""Separate GTK3 AppIndicator helper for ClipVault.

GTK4 cannot host a GTK3 AppIndicator in-process. This helper runs as its own
process (GTK 3 + Ayatana/AppIndicator3) and activates actions on the main
ClipVault GTK4 app over the session D-Bus.

On Ubuntu 22.04/24.04 GNOME, enable the AppIndicator/Ayatana extension.
If no indicator library is present, exits 0 quietly (graceful degrade).
"""

from __future__ import annotations

import argparse
import subprocess
import sys

APP_ID = "com.example.ClipVault"  # TODO: final app id
APP_PATH = "/com/example/ClipVault"


def activate(action: str) -> None:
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
        check=False,
        capture_output=True,
        timeout=3,
    )


def build_indicator():
    """Create an AppIndicator using Ayatana or classic AppIndicator3."""
    import gi

    Ind = None
    for ns in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(ns, "0.1")
            Ind = __import__(f"gi.repository.{ns}", fromlist=[ns])
            break
        except (ValueError, ImportError):
            continue

    if Ind is None:
        return None, None

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    indicator = Ind.Indicator.new(
        "clipvault",
        "edit-paste-symbolic",
        Ind.IndicatorCategory.APPLICATION_STATUS,
    )
    indicator.set_status(Ind.IndicatorStatus.ACTIVE)
    indicator.set_title("ClipVault")

    menu = Gtk.Menu()

    status = Gtk.MenuItem(label="Encrypted · Offline · No AI")
    status.set_sensitive(False)
    menu.append(status)
    menu.append(Gtk.SeparatorMenuItem())

    open_item = Gtk.MenuItem(label="Open ClipVault")
    open_item.connect("activate", lambda *_: activate("toggle"))
    menu.append(open_item)

    menu.append(Gtk.SeparatorMenuItem())

    pause = Gtk.CheckMenuItem(label="Pause recording (Incognito)")
    pause.connect("toggled", lambda *_: activate("toggle-incognito"))
    menu.append(pause)

    menu.append(Gtk.SeparatorMenuItem())

    clear_item = Gtk.MenuItem(label="Clear history…")
    clear_item.connect("activate", lambda *_: activate("clear-history"))
    menu.append(clear_item)

    panic_item = Gtk.MenuItem(label="Panic wipe…")
    panic_item.connect("activate", lambda *_: activate("panic"))
    menu.append(panic_item)

    menu.append(Gtk.SeparatorMenuItem())

    prefs = Gtk.MenuItem(label="Preferences")
    prefs.connect("activate", lambda *_: activate("preferences"))
    menu.append(prefs)

    about = Gtk.MenuItem(label="About")
    about.connect("activate", lambda *_: activate("about"))
    menu.append(about)

    menu.append(Gtk.SeparatorMenuItem())

    quit_item = Gtk.MenuItem(label="Quit")
    quit_item.connect("activate", lambda *_: activate("quit"))
    menu.append(quit_item)

    menu.show_all()
    indicator.set_menu(menu)
    return indicator, Gtk


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ClipVault tray helper (GTK3)")
    parser.parse_args(argv)

    try:
        indicator, Gtk = build_indicator()
    except Exception as e:
        print(f"clipvault-tray: indicator unavailable: {e}", file=sys.stderr)
        return 0

    if indicator is None:
        print(
            "clipvault-tray: no AppIndicator/Ayatana library; exiting",
            file=sys.stderr,
        )
        return 0

    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
