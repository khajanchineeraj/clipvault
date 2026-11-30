"""Icon helpers: prefer Adwaita symbolic names, fall back to bundled SVGs.

The hicolor overlay under ``data/icon-theme`` is built at *package build*
time (see ``scripts/build_icon_theme.py``). Runtime never writes under the
install tree — it only registers a prebuilt search path, or as a last resort
materializes a copy under ``$XDG_CACHE_HOME/clipvault``.
"""

from __future__ import annotations

import logging
import os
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

_ROUTING = {
    "security-high-symbolic": "status",
    "security-medium-symbolic": "status",
    "network-offline-symbolic": "status",
    "system-lock-screen-symbolic": "status",
    "dialog-warning-symbolic": "status",
    "preferences-system-symbolic": "categories",
    "preferences-other-symbolic": "categories",
    "input-keyboard-symbolic": "devices",
    "user-trash-symbolic": "places",
}

_INDEX_THEME = (
    "[Icon Theme]\nName=ClipVaultFallback\nComment=Bundled symbolic fallbacks\n"
    "Directories=scalable/actions,scalable/status,scalable/categories,"
    "scalable/devices,scalable/places\n"
    "\n[scalable/actions]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
    "\n[scalable/status]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
    "\n[scalable/categories]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
    "\n[scalable/devices]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
    "\n[scalable/places]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
)

_theme_installed = False


def icons_dir() -> Path:
    """Directory containing bundled SVG fallbacks (read-only in packages)."""
    return Path(__file__).resolve().parent / "data" / "icons"


def packaged_icon_theme_root() -> Path:
    """Prebuilt theme shipped next to the package (read-only under /usr)."""
    return Path(__file__).resolve().parent / "data" / "icon-theme"


def cache_icon_theme_root() -> Path:
    """Writable fallback under $XDG_CACHE_HOME/clipvault/icon-theme."""
    base = os.environ.get("XDG_CACHE_HOME")
    root = Path(base) if base else Path.home() / ".cache"
    return root / "clipvault" / "icon-theme"


def resolve_icon_name(role: str) -> str:
    """Return a theme icon name for *role*."""
    return ICON_NAMES.get(role, role)


def fallback_svg_path(role: str) -> Path | None:
    """Path to bundled SVG for *role*, if present."""
    name = FALLBACK_SVGS.get(role, resolve_icon_name(role))
    path = icons_dir() / (name if name.endswith(".svg") else f"{name}.svg")
    return path if path.exists() else None


def _theme_looks_complete(root: Path) -> bool:
    index = root / "hicolor" / "index.theme"
    if not index.is_file():
        return False
    return any((root / "hicolor").rglob("*.svg"))


def _is_system_path(path: Path) -> bool:
    """True if *path* lives under a typical read-only install prefix."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    for prefix in (Path("/usr"), Path("/app"), Path("/snap")):
        try:
            if resolved == prefix or prefix in resolved.parents:
                return True
        except OSError:
            continue
    return False


def _materialize_theme_to_cache(src_icons: Path) -> Path | None:
    """Build a hicolor overlay under $XDG_CACHE_HOME only."""
    dest = cache_icon_theme_root()
    if _is_system_path(dest):
        logger.warning("Icon cache path unexpectedly under system prefix: %s", dest)
        return None
    try:
        hicolor = dest / "hicolor"
        dirs = {
            "actions": hicolor / "scalable" / "actions",
            "status": hicolor / "scalable" / "status",
            "categories": hicolor / "scalable" / "categories",
            "devices": hicolor / "scalable" / "devices",
            "places": hicolor / "scalable" / "places",
        }
        for d in dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        (hicolor / "index.theme").write_text(_INDEX_THEME, encoding="utf-8")
        for name in BUNDLED_SYMBOLIC:
            svg = src_icons / f"{name}.svg"
            if not svg.exists():
                continue
            category = _ROUTING.get(name, "actions")
            shutil.copy2(svg, dirs[category] / f"{name}.svg")
        return dest
    except OSError as e:
        logger.warning("Could not materialize icon theme at %s: %s", dest, e)
        return None


def _register_search_path(root: Path) -> bool:
    from gi.repository import Gdk, Gtk

    display = Gdk.Display.get_default()
    if display is None:
        return False
    theme = Gtk.IconTheme.get_for_display(display)
    if theme is None:
        return False
    search_root = str(root)
    current = list(theme.get_search_path() or [])
    if search_root not in current:
        theme.add_search_path(search_root)
    return True


def install_icon_theme() -> Path | None:
    """Register bundled SVGs with Gtk.IconTheme (read-only; never raises).

    Prefer a prebuilt ``data/icon-theme`` shipped with the package. If that is
    missing (editable source checkout), materialize under ``$XDG_CACHE_HOME``.
    Any failure is logged and ignored so the GUI stays up.
    """
    global _theme_installed
    if _theme_installed:
        return None

    try:
        from gi.repository import Gdk

        if Gdk.Display.get_default() is None:
            return None

        packaged = packaged_icon_theme_root()
        if _theme_looks_complete(packaged):
            if _register_search_path(packaged):
                _theme_installed = True
                logger.debug("Using packaged icon theme at %s", packaged)
                return packaged

        src = icons_dir()
        cache = cache_icon_theme_root()
        if not _theme_looks_complete(cache) and src.is_dir():
            _materialize_theme_to_cache(src)
        if _theme_looks_complete(cache) and _register_search_path(cache):
            _theme_installed = True
            logger.debug("Using cached icon theme at %s", cache)
            return cache

        logger.warning("No ClipVault icon theme available; relying on desktop theme only")
        _theme_installed = True
        return None
    except Exception as e:
        logger.warning("Icon theme setup failed (continuing without it): %s", e)
        _theme_installed = True
        return None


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

    try:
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
    except Exception as e:
        logger.warning("set_button_icon(%s) failed: %s", role, e)


def make_image(role: str, size: int = 16):
    """Create a Gtk.Image, preferring bundled solid-fill SVGs."""
    from gi.repository import GdkPixbuf, Gtk

    try:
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
    except Exception as e:
        logger.warning("make_image(%s) failed: %s", role, e)
        return Gtk.Image()


def ensure_image_fallback(img, role: str, size: int = 16) -> None:
    """If the theme icon is missing, load the bundled SVG into *img*."""
    from gi.repository import GdkPixbuf

    try:
        install_icon_theme()
        name = resolve_icon_name(role)
        if _theme_has(name, img):
            return
        path = fallback_svg_path(role)
        if path is None:
            return
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), size, size)
        img.set_from_pixbuf(pixbuf)
    except Exception as e:
        logger.warning("ensure_image_fallback(%s) failed: %s", role, e)
