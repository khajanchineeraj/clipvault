#!/usr/bin/env python3
"""Set the Wayland/X11 clipboard via GTK (works on Mutter without wl-copy seat)."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402


def main(argv: list[str]) -> int:
    text = argv[1] if len(argv) > 1 else "smoke-clipboard"
    app = Gtk.Application(application_id="io.github.khajanchineeraj.ClipVault.SmokeClipboard")

    def on_activate(application: Gtk.Application) -> None:
        win = Gtk.ApplicationWindow(application=application)
        win.set_default_size(1, 1)
        win.set_decorated(False)
        win.present()
        display = Gdk.Display.get_default()
        assert display is not None
        clipboard = display.get_clipboard()
        clipboard.set(text)
        # Keep the window briefly so the compositor sees us as owner
        GLib.timeout_add(2500, application.quit)

    app.connect("activate", on_activate)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
