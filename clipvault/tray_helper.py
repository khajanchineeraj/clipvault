#!/usr/bin/env python3
"""Separate GTK3 AppIndicator helper for ClipVault.

GTK4 cannot host a GTK3 AppIndicator in-process. This helper runs as its own
process (GTK 3 + Ayatana/AppIndicator3) and activates actions on the main
ClipVault GTK4 app over the session D-Bus.

On Ubuntu 22.04/24.04 GNOME, enable the AppIndicator/Ayatana extension
(``ubuntu-appindicators@ubuntu.com``). If no indicator library is present,
exits 0 quietly (graceful degrade).
"""

from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
from pathlib import Path

from . import APP_ID, APP_PATH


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


def _icon_theme_path() -> str | None:
    """Directory containing a hicolor overlay with edit-paste-symbolic."""
    from .icons import cache_icon_theme_root, packaged_icon_theme_root

    for root in (packaged_icon_theme_root(), cache_icon_theme_root()):
        scalable = root / "hicolor" / "scalable" / "apps" / "edit-paste-symbolic.svg"
        if scalable.is_file():
            return str(root)
    # System hicolor (adwaita / packaged share/icons)
    for candidate in (
        Path("/usr/share/icons"),
        Path("/usr/lib/clipvault/clipvault/data/icon-theme"),
    ):
        if (candidate / "hicolor").is_dir() or (candidate / "scalable").is_dir():
            return str(candidate)
    return None


def _absolute_icon_path() -> str | None:
    """Prefer an absolute SVG/PNG path AppIndicator can load without a theme."""
    from .icons import fallback_svg_path, packaged_icon_theme_root

    svg = fallback_svg_path("app")
    if svg and svg.is_file():
        return str(svg.resolve())
    packaged = (
        packaged_icon_theme_root() / "hicolor" / "scalable" / "apps" / "edit-paste-symbolic.svg"
    )
    if packaged.is_file():
        return str(packaged.resolve())
    return None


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

    abs_icon = _absolute_icon_path()
    # Start with a theme name; then pin theme path / absolute icon so the panel
    # can resolve it even when the helper runs under a sandboxed daemon.
    icon_name = abs_icon if abs_icon else "edit-paste-symbolic"
    indicator = Ind.Indicator.new(
        "clipvault",
        icon_name,
        Ind.IndicatorCategory.APPLICATION_STATUS,
    )

    theme_path = _icon_theme_path()
    if theme_path and hasattr(indicator, "set_icon_theme_path"):
        indicator.set_icon_theme_path(theme_path)
    if abs_icon and hasattr(indicator, "set_icon_full"):
        # Absolute path is the reliable path on Ubuntu GNOME + Ayatana
        indicator.set_icon_full(abs_icon, "ClipVault")
    elif hasattr(indicator, "set_icon_full"):
        indicator.set_icon_full("edit-paste-symbolic", "ClipVault")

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

    # Make sure diagnostic output reaches the daemon log when stderr is a pipe
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(line_buffering=True)  # type: ignore[attr-defined]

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

    print(
        f"clipvault-tray: indicator active (pid={os.getpid()})",
        file=sys.stderr,
    )
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
