#!/usr/bin/env python3
"""Set the clipboard to *text* plus x-kde-passwordManagerHint=secret (KeePassXC-style).

Used by installed-.deb smoke under Xvfb. Requires GTK4 + a display.
Exits within ~1s so CI cannot hang on Gtk.Application.
"""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402


def main(argv: list[str]) -> int:
    text = argv[1] if len(argv) > 1 else "pm-hint-secret-Ab1!"
    if not Gtk.init_check()[0]:
        print("NO_DISPLAY", file=sys.stderr)
        return 2

    display = Gdk.Display.get_default()
    if not display:
        print("NO_DISPLAY", file=sys.stderr)
        return 2

    clip = display.get_clipboard()
    text_bytes = GLib.Bytes.new(text.encode("utf-8"))
    hint_bytes = GLib.Bytes.new(b"secret")
    providers = [
        Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8", text_bytes),
        Gdk.ContentProvider.new_for_bytes("text/plain", text_bytes),
        Gdk.ContentProvider.new_for_bytes("x-kde-passwordManagerHint", hint_bytes),
        Gdk.ContentProvider.new_for_bytes("application/x-kde-passwordManagerHint", hint_bytes),
    ]
    clip.set_content(Gdk.ContentProvider.new_union(providers))
    print(f"PM_HINT_SET {text!r}", flush=True)

    loop = GLib.MainLoop()

    def _quit():
        loop.quit()
        return False

    GLib.timeout_add(600, _quit)
    GLib.timeout_add(2500, _quit)  # failsafe
    loop.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
