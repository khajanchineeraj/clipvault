#!/usr/bin/env python3
"""Separate GTK3 AppIndicator helper for ClipVault.

GTK4 cannot host a GTK3 AppIndicator in-process. This helper runs as its own
process (GTK 3 + Ayatana/AppIndicator3) and activates actions on the main
ClipVault GTK4 app over the session D-Bus.

Shows the last 5 clipboard items (live). Image rows try ImageMenuItem with
in-memory PNG thumbnails (dbusmenu icon-data); falls back to ``[Image W×H]``.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

from . import APP_ID, APP_PATH


def _session_bus():
    import gi

    gi.require_version("Gio", "2.0")
    gi.require_version("GLib", "2.0")
    from gi.repository import Gio

    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def activate(action: str, param: str | None = None) -> None:
    try:
        from gi.repository import GLib

        bus = _session_bus()
        if param is None:
            params = GLib.Variant("(sava{sv})", (action, [], {}))
        else:
            params = GLib.Variant(
                "(sava{sv})",
                (action, [GLib.Variant("s", param)], {}),
            )
        bus.call_sync(
            APP_ID,
            APP_PATH,
            "org.gtk.Actions",
            "Activate",
            params,
            None,
            0,
            3000,
            None,
        )
    except Exception:
        # Fallback to gdbus for environments without Gio call path
        args = [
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
        ]
        if param is None:
            args += ["[]", "{}"]
        else:
            safe = param.replace("\\", "\\\\").replace("'", "'\\''")
            args += [f"[<'{safe}'>]", "{}"]
        subprocess.run(args, check=False, capture_output=True, timeout=3)


def _state_string_from_describe(result) -> str:
    """Extract string state from org.gtk.Actions.Describe reply.

    GLib/GTK may return ``(basv)`` or a nested ``((bgav))`` where the state
    lives in an array-of-variants as a single string element.
    """
    val = result.unpack() if hasattr(result, "unpack") else result
    while isinstance(val, tuple) and len(val) == 1:
        val = val[0]
    if not (isinstance(val, tuple) and len(val) >= 3):
        return ""
    state = val[2]
    if isinstance(state, (list, tuple)) and state:
        state = state[0]
    if isinstance(state, str):
        return state
    if hasattr(state, "get_string"):
        return state.get_string()
    if hasattr(state, "unpack"):
        inner = state.unpack()
        if isinstance(inner, str):
            return inner
        if isinstance(inner, (list, tuple)) and inner and isinstance(inner[0], str):
            return inner[0]
    return ""


def describe_action_state(action: str) -> str:
    """Return the string state of a stateful GTK action, or ''."""
    try:
        from gi.repository import GLib

        bus = _session_bus()
        result = bus.call_sync(
            APP_ID,
            APP_PATH,
            "org.gtk.Actions",
            "Describe",
            GLib.Variant("(s)", (action,)),
            None,  # reply type is ((bgav)) on current GLib/GTK, not (basv)
            0,
            3000,
            None,
        )
        return _state_string_from_describe(result)
    except Exception:
        pass
    # gdbus fallback (best-effort for short strings)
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
        out = r.stdout.strip()
        if "<'" in out and "'>" in out:
            start = out.index("<'") + 2
            end = out.rindex("'>")
            return out[start:end]
        if '<"' in out and '">' in out:
            start = out.index('<"') + 2
            end = out.rindex('">')
            return out[start:end]
    except Exception:
        return ""
    return ""


def _icon_theme_path() -> str | None:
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


def _parse_tray_recent(raw: str) -> dict:
    if not raw:
        return {"items": []}
    # gdbus may escape quotes as \'
    text = raw.replace("\\'", "'").replace('\\"', '"')
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Sometimes Describe wraps with extra escaping
        try:
            return json.loads(bytes(text, "utf-8").decode("unicode_escape"))
        except Exception:
            return {"items": []}


def _make_recent_item(Gtk, GdkPixbuf, item: dict, thumb_ok: dict):
    """Build a menu item for one recent clipboard entry."""
    label = item.get("label") or "(item)"
    kind = item.get("kind")
    thumb_b64 = item.get("thumb_b64")
    use_image = kind == "image" and thumb_b64 and not item.get("masked")

    if use_image and hasattr(Gtk, "ImageMenuItem"):
        try:
            raw = base64.b64decode(thumb_b64)
            loader = GdkPixbuf.PixbufLoader.new_with_type("png")
            loader.write(raw)
            loader.close()
            pixbuf = loader.get_pixbuf()
            if pixbuf is not None:
                mi = Gtk.ImageMenuItem.new_with_label(label)
                mi.set_image(Gtk.Image.new_from_pixbuf(pixbuf))
                mi.set_always_show_image(True)
                thumb_ok["image_menuitem"] = True
                return mi
        except Exception as e:
            thumb_ok["error"] = str(e)
            print(
                f"clipvault-tray: ImageMenuItem thumb failed ({e}); using label",
                file=sys.stderr,
            )
            thumb_ok["fallback_label"] = True

    if use_image:
        # Explicit label fallback for panels that drop icon-data
        w, h = item.get("width") or 0, item.get("height") or 0
        if w and h:
            label = f"[Image {w}×{h}]"
        thumb_ok["fallback_label"] = True

    return Gtk.MenuItem(label=label)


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
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib, Gtk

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
    # Recent history section (rebuilt live) — tagline is NOT in the tray menu.
    recent_header = Gtk.MenuItem(label="Recent")
    recent_header.set_sensitive(False)
    menu.append(recent_header)
    recent_items: list = []
    recent_sep = Gtk.SeparatorMenuItem()
    menu.append(recent_sep)

    open_item = Gtk.MenuItem(label="Open ClipVault")
    open_item.connect("activate", lambda *_: activate("toggle"))
    menu.append(open_item)

    menu.append(Gtk.SeparatorMenuItem())

    syncing = {"v": False}
    thumb_ok = {"image_menuitem": False, "fallback_label": False}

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

    def _clear_recent():
        for it in recent_items:
            menu.remove(it)
        recent_items.clear()

    def _rebuild_recent():
        raw = describe_action_state("tray-recent")
        data = _parse_tray_recent(raw)
        _clear_recent()
        # Insert after recent_header (index 0) / before recent_sep
        insert_at = 1
        if data.get("locked"):
            it = Gtk.MenuItem(label="Unlock to see history")
            it.set_sensitive(False)
            menu.insert(it, insert_at)
            recent_items.append(it)
        elif data.get("incognito") and not data.get("items"):
            it = Gtk.MenuItem(label="Incognito — not recording")
            it.set_sensitive(False)
            menu.insert(it, insert_at)
            recent_items.append(it)
        else:
            items = data.get("items") or []
            if not items:
                it = Gtk.MenuItem(label="No recent items")
                it.set_sensitive(False)
                menu.insert(it, insert_at)
                recent_items.append(it)
            for item in items:
                mi = _make_recent_item(Gtk, GdkPixbuf, item, thumb_ok)
                ref = item.get("id") or ""
                mi.connect("activate", lambda _w, r=ref: activate("paste-recent", r))
                menu.insert(mi, insert_at)
                recent_items.append(mi)
                insert_at += 1
            if data.get("incognito"):
                note = Gtk.MenuItem(label="Incognito on — new copies skipped")
                note.set_sensitive(False)
                menu.insert(note, insert_at)
                recent_items.append(note)
        menu.show_all()
        if thumb_ok.get("image_menuitem"):
            print("clipvault-tray: image thumbs via ImageMenuItem (icon-data)", file=sys.stderr)
        elif thumb_ok.get("fallback_label"):
            print("clipvault-tray: image thumbs using [Image W×H] label fallback", file=sys.stderr)

    def _refresh():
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
        _rebuild_recent()
        return True

    menu.show_all()
    indicator.set_menu(menu)
    # Initial + periodic refresh (history + incognito)
    GLib.timeout_add(400, lambda: (_rebuild_recent(), False)[1])
    GLib.timeout_add_seconds(2, _refresh)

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
