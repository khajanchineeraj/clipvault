"""Icon helpers: prefer theme symbolic names (GTK-recolored), bundled SVG fallback.

The hicolor overlay under ``data/icon-theme`` is built at *package build*
time (see ``scripts/build_icon_theme.py``). Runtime never writes under the
install tree — it only registers a prebuilt search path, or as a last resort
materializes a copy under ``$XDG_CACHE_HOME/clipvault``.

UI buttons use ``set_icon_name`` so Adwaita/libadwaita recolor ``*-symbolic``
icons in light, dark, and high-contrast themes. Pixbuf loading of solid-fill
SVGs is intentionally avoided for interactive controls (that broke dark theme
contrast in 0.3.2).
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

APP_ICON_NAME = "io.github.khajanchineeraj.ClipVault"
TRAY_ICON_NAME = "clipvault-symbolic"

# Logical roles → stock Adwaita symbolic names on Ubuntu 24.04/25.10/26.04
ICON_NAMES = {
    "app": TRAY_ICON_NAME,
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

FALLBACK_SVGS = {
    "app": TRAY_ICON_NAME,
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


_INDEX_THEME = (
    "[Icon Theme]\nName=ClipVaultFallback\n"
    "Comment=ClipVault app + tray icons (Adwaita supplies UI symbolics)\n"
    "Directories=scalable/apps,scalable/status\n"
    "\n[scalable/apps]\nSize=128\nType=Scalable\nMinSize=1\nMaxSize=512\n"
    "\n[scalable/status]\nSize=16\nType=Scalable\nMinSize=1\nMaxSize=256\n"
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


def app_icon_svg_path() -> Path | None:
    path = icons_dir() / f"{APP_ICON_NAME}.svg"
    return path if path.is_file() else None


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
        apps = hicolor / "scalable" / "apps"
        status = hicolor / "scalable" / "status"
        apps.mkdir(parents=True, exist_ok=True)
        status.mkdir(parents=True, exist_ok=True)
        (hicolor / "index.theme").write_text(_INDEX_THEME, encoding="utf-8")
        # Only app + tray — do not shadow Adwaita UI symbolics.
        tray = src_icons / f"{TRAY_ICON_NAME}.svg"
        if tray.is_file():
            shutil.copy2(tray, apps / f"{TRAY_ICON_NAME}.svg")
            shutil.copy2(tray, status / f"{TRAY_ICON_NAME}.svg")
        app = src_icons / f"{APP_ICON_NAME}.svg"
        if app.is_file():
            shutil.copy2(app, apps / f"{APP_ICON_NAME}.svg")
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
    """Set a Gtk.Button / MenuButton icon via theme name (symbolic recolor).

    Prefer ``set_icon_name`` so GTK/libadwaita recolor ``*-symbolic`` icons for
    light, dark, and high-contrast. Only fall back to a pixbuf when the theme
    cannot resolve the name at all.
    """
    from gi.repository import GdkPixbuf, Gtk

    try:
        install_icon_theme()
        name = resolve_icon_name(role)
        if hasattr(button, "set_icon_name"):
            button.set_icon_name(name)
            child = button.get_child()
            if isinstance(child, Gtk.Image):
                child.set_pixel_size(size)
            return
        # Exotic widgets: Image child with icon-name
        img = Gtk.Image.new_from_icon_name(name)
        img.set_pixel_size(size)
        button.set_child(img)
        if not _theme_has(name, button):
            path = fallback_svg_path(role)
            if path is not None:
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), size, size)
                    img.set_from_pixbuf(pixbuf)
                except Exception:
                    pass
    except Exception as e:
        logger.warning("set_button_icon(%s) failed: %s", role, e)


def make_image(role: str, size: int = 16):
    """Create a Gtk.Image from a theme icon name (symbolic when available)."""
    from gi.repository import GdkPixbuf, Gtk

    try:
        install_icon_theme()
        name = resolve_icon_name(role)
        img = Gtk.Image.new_from_icon_name(name)
        img.set_pixel_size(size)
        if not _theme_has(name, img):
            path = fallback_svg_path(role)
            if path is not None:
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), size, size)
                    img.set_from_pixbuf(pixbuf)
                except Exception:
                    pass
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
