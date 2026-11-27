"""Icon helpers: prefer Adwaita symbolic names, fall back to bundled SVGs."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

# Logical roles → stock Adwaita symbolic names on Ubuntu 22.04/24.04
ICON_NAMES = {
    "app": "edit-paste-symbolic",
    "clear": "edit-clear-all-symbolic",
    "menu": "open-menu-symbolic",
    "search": "system-search-symbolic",
    "trash": "user-trash-symbolic",
    "pin": "view-pin-symbolic",
    "reveal": "view-reveal-symbolic",
    "conceal": "view-conceal-symbolic",
    "lock": "system-lock-screen-symbolic",
    "security": "security-high-symbolic",
    "security-medium": "security-medium-symbolic",
    "network-offline": "network-offline-symbolic",
    "preferences": "preferences-system-symbolic",
    "preferences-other": "preferences-other-symbolic",
    "keyboard": "input-keyboard-symbolic",
    "about": "help-about-symbolic",
    "warning": "dialog-warning-symbolic",
    "add": "list-add-symbolic",
}

# Every symbolic name we ship as a bundled SVG under data/icons/
BUNDLED_SYMBOLIC = (
    "edit-paste-symbolic",
    "edit-clear-all-symbolic",
    "open-menu-symbolic",
    "system-search-symbolic",
    "user-trash-symbolic",
    "view-pin-symbolic",
    "view-reveal-symbolic",
    "view-conceal-symbolic",
    "system-lock-screen-symbolic",
    "security-high-symbolic",
    "security-medium-symbolic",
    "network-offline-symbolic",
    "preferences-system-symbolic",
    "preferences-other-symbolic",
    "input-keyboard-symbolic",
    "help-about-symbolic",
    "dialog-warning-symbolic",
    "list-add-symbolic",
)

FALLBACK_SVGS = {
    "app": "edit-paste-symbolic",
    "pin": "view-pin-symbolic",
    "reveal": "view-reveal-symbolic",
    "conceal": "view-conceal-symbolic",
    "lock": "system-lock-screen-symbolic",
    "clear": "edit-clear-all-symbolic",
    "trash": "user-trash-symbolic",
    "security": "security-high-symbolic",
    "security-medium": "security-medium-symbolic",
    "network-offline": "network-offline-symbolic",
    "menu": "open-menu-symbolic",
    "search": "system-search-symbolic",
    "preferences": "preferences-system-symbolic",
    "preferences-other": "preferences-other-symbolic",
    "keyboard": "input-keyboard-symbolic",
    "about": "help-about-symbolic",
    "warning": "dialog-warning-symbolic",
    "add": "list-add-symbolic",
}

_theme_installed = False


def icons_dir() -> Path:
    """Directory containing bundled SVG fallbacks."""
    return Path(__file__).resolve().parent / "data" / "icons"


def resolve_icon_name(role: str) -> str:
    """Return a theme icon name for *role*."""
    return ICON_NAMES.get(role, role)


def fallback_svg_path(role: str) -> Path | None:
    """Path to bundled SVG for *role*, if present."""
    name = FALLBACK_SVGS.get(role, resolve_icon_name(role))
    path = icons_dir() / (name if name.endswith(".svg") else f"{name}.svg")
    return path if path.exists() else None


def install_icon_theme() -> Path | None:
    """Register bundled SVGs as a local hicolor overlay for Gtk.IconTheme.

    Call once after a Gdk display exists. Ensures ``set_icon_name`` /
    PreferencesPage tab icons resolve even when the desktop theme is incomplete
    (e.g. headless Xvfb without a full GNOME session).

    Prefer theme lookup over raw Pixbuf SVG loads: Adwaita symbolic SVGs use
    ``currentColor`` and render as blank/broken triangles via GdkPixbuf.
    """
    global _theme_installed
    if _theme_installed:
        return None

    from gi.repository import Gdk, Gtk

    display = Gdk.Display.get_default()
    if display is None:
        return None

    src = icons_dir()
    if not src.is_dir():
        return None

    root = src.parent / "icon-theme"
    scalable = root / "hicolor" / "scalable" / "actions"
    status = root / "hicolor" / "scalable" / "status"
    cats = root / "hicolor" / "scalable" / "categories"
    devices = root / "hicolor" / "scalable" / "devices"
    places = root / "hicolor" / "scalable" / "places"
    for d in (scalable, status, cats, devices, places):
        d.mkdir(parents=True, exist_ok=True)

    index = root / "hicolor" / "index.theme"
    if not index.exists():
        index.write_text(
            "[Icon Theme]\nName=ClipVaultFallback\nComment=Bundled symbolic fallbacks\n"
            "Directories=scalable/actions,scalable/status,scalable/categories,"
            "scalable/devices,scalable/places\n"
            "\n[scalable/actions]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
            "\n[scalable/status]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
            "\n[scalable/categories]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
            "\n[scalable/devices]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
            "\n[scalable/places]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n",
            encoding="utf-8",
        )

    routing = {
        "security-high-symbolic": status,
        "security-medium-symbolic": status,
        "network-offline-symbolic": status,
        "system-lock-screen-symbolic": status,
        "dialog-warning-symbolic": status,
        "preferences-system-symbolic": cats,
        "preferences-other-symbolic": cats,
        "input-keyboard-symbolic": devices,
        "user-trash-symbolic": places,
    }
    for name in BUNDLED_SYMBOLIC:
        svg = src / f"{name}.svg"
        if not svg.exists():
            continue
        dest_dir = routing.get(name, scalable)
        dest = dest_dir / f"{name}.svg"
        if not dest.exists() or dest.stat().st_mtime < svg.stat().st_mtime:
            shutil.copy2(svg, dest)

    theme = Gtk.IconTheme.get_for_display(display)
    search = list(theme.get_search_path() or [])
    root_s = str(root)
    if root_s not in search:
        theme.add_search_path(root_s)
    _theme_installed = True
    logger.debug("Installed bundled icon theme at %s", root)
    return root


def _theme_has(name: str, widget=None) -> bool:
    from gi.repository import Gdk, Gtk

    display = None
    if widget is not None and hasattr(widget, "get_display"):
        display = widget.get_display()
    if display is None:
        display = Gdk.Display.get_default()
    if display is None:
        return False
    theme = Gtk.IconTheme.get_for_display(display)
    return bool(theme and theme.has_icon(name))


def set_button_icon(button, role: str, size: int = 16) -> None:
    """Set a Gtk.Button icon from bundled SVG when possible, else theme name."""
    from gi.repository import GdkPixbuf, Gtk

    install_icon_theme()
    name = resolve_icon_name(role)
    path = fallback_svg_path(role)
    if path is not None:
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), size, size)
            button.set_child(Gtk.Image.new_from_pixbuf(pixbuf))
            return
        except Exception:
            pass
    button.set_icon_name(name)


def make_image(role: str, size: int = 16):
    """Create a Gtk.Image, preferring bundled solid-fill SVGs.

    Under headless/Xvfb some Adwaita theme icons report ``has_icon`` but still
    paint as the missing-image placeholder. Bundled SVGs (with hard fills) via
    GdkPixbuf+librsvg are reliable when ``librsvg2-common`` is installed.
    """
    from gi.repository import GdkPixbuf, Gtk

    install_icon_theme()
    name = resolve_icon_name(role)
    path = fallback_svg_path(role)
    if path is not None:
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), size, size)
            return Gtk.Image.new_from_pixbuf(pixbuf)
        except Exception:
            pass
    img = Gtk.Image.new_from_icon_name(name)
    img.set_pixel_size(size)
    return img


def ensure_image_fallback(img, role: str, size: int = 16) -> None:
    """If the theme icon is missing, load the bundled SVG into *img*."""
    from gi.repository import GdkPixbuf

    install_icon_theme()
    name = resolve_icon_name(role)
    if _theme_has(name, img):
        return
    path = fallback_svg_path(role)
    if path is None:
        return
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), size, size)
        img.set_from_pixbuf(pixbuf)
    except Exception:
        pass
