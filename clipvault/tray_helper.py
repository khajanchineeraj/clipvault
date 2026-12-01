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


def describe_action_state(action: str) -> str:
    """Return the string state of a stateful GTK action, or ''."""
    try:
        r = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                APP_ID,
                "--object-path",
                APP_PATH,
                "--method",
                "org.gtk.Actions.Describe",
                action,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        if r.returncode != 0 or not r.stdout:
            return ""
        # Typical: (true, '', <'Incognito · 4:59'>)
        out = r.stdout.strip()
        if "<'" in out and "'>" in out:
            start = out.index("<'") + 2
            end = out.index("'>", start)
            return out[start:end]
        if '<"' in out and '">' in out:
            start = out.index('<"') + 2
            end = out.index('">', start)
            return out[start:end]
    except Exception:
        return ""
    return ""


def _icon_theme_path() -> str | None:
    """Directory containing a hicolor overlay with clipvault-symbolic."""
    from .icons import TRAY_ICON_NAME, cache_icon_theme_root, packaged_icon_theme_root

    for root in (packaged_icon_theme_root(), cache_icon_theme_root()):
        for sub in ("apps", "status"):
            scalable = root / "hicolor" / "scalable" / sub / f"{TRAY_ICON_NAME}.svg"
            if scalable.is_file():
                return str(root)
    for candidate in (
        Path("/usr/share/icons"),
        Path("/usr/lib/clipvault/clipvault/data/icon-theme"),
    ):
        if (candidate / "hicolor").is_dir() or (candidate / "scalable").is_dir():
            return str(candidate)
    return None


def _absolute_icon_path() -> str | None:
    """Absolute SVG path as last-resort fallback when theme lookup fails."""
    from .icons import TRAY_ICON_NAME, fallback_svg_path, packaged_icon_theme_root

    svg = fallback_svg_path("app")
    if svg and svg.is_file():
        return str(svg.resolve())
    for sub in ("apps", "status"):
        packaged = (
            packaged_icon_theme_root() / "hicolor" / "scalable" / sub / f"{TRAY_ICON_NAME}.svg"
        )
        if packaged.is_file():
            return str(packaged.resolve())
    return None


def build_indicator():
    """Create an AppIndicator using Ayatana or classic AppIndicator3."""
    import gi

    from .icons import TRAY_ICON_NAME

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
    gi.require_version("GLib", "2.0")
    from gi.repository import GLib, Gtk

    # Prefer theme icon *name* so panels can recolor symbolic SVGs. Absolute
    # paths skip recoloring and look wrong on light/dark panels.
    indicator = Ind.Indicator.new(
        "clipvault",
        TRAY_ICON_NAME,
        Ind.IndicatorCategory.APPLICATION_STATUS,
    )

    theme_path = _icon_theme_path()
    if theme_path and hasattr(indicator, "set_icon_theme_path"):
        indicator.set_icon_theme_path(theme_path)
    if hasattr(indicator, "set_icon_full"):
        indicator.set_icon_full(TRAY_ICON_NAME, "ClipVault")
    abs_icon = _absolute_icon_path()
    if theme_path is None and abs_icon and hasattr(indicator, "set_icon_full"):
        indicator.set_icon_full(abs_icon, "ClipVault")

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

    syncing = {"v": False}

    pause = Gtk.CheckMenuItem(label="Pause recording (Incognito)")

    def _on_pause_toggled(*_a):
        if syncing["v"]:
            return
        activate("toggle-incognito")

    pause.connect("toggled", _on_pause_toggled)
    menu.append(pause)

    remaining = Gtk.MenuItem(label="")
    remaining.set_sensitive(False)
    remaining.set_no_show_all(True)
    remaining.set_visible(False)
    menu.append(remaining)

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

    def _refresh_incognito():
        label = describe_action_state("incognito-info")
        syncing["v"] = True
        try:
            if label:
                remaining.set_label(label)
                remaining.set_visible(True)
                if not pause.get_active():
                    pause.set_active(True)
            else:
                remaining.set_label("")
                remaining.set_visible(False)
                if pause.get_active():
                    pause.set_active(False)
        finally:
            syncing["v"] = False
        return True  # keep timeout

    # Refresh every 2s so remaining time stays current
    GLib.timeout_add_seconds(2, _refresh_incognito)

    return indicator, Gtk


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ClipVault tray helper (GTK3)")
    parser.parse_args(argv)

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
