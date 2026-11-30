"""Detect compositor capabilities for clipboard monitoring."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess

logger = logging.getLogger(__name__)


def is_wayland() -> bool:
    wayland_display = os.environ.get("WAYLAND_DISPLAY")
    xdg_session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    return bool(wayland_display) or xdg_session_type == "wayland"


def _dbus_name_has_owner(name: str) -> bool:
    if not shutil.which("gdbus"):
        return False
    try:
        r = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.freedesktop.DBus",
                "--object-path",
                "/org/freedesktop/DBus",
                "--method",
                "org.freedesktop.DBus.NameHasOwner",
                name,
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0 and "true" in (r.stdout or "").lower()


def is_gnome_shell() -> bool:
    """True when GNOME Shell owns the session bus (Mutter compositor)."""
    desktop = (
        os.environ.get("XDG_CURRENT_DESKTOP", "")
        + ";"
        + os.environ.get("DESKTOP_SESSION", "")
        + ";"
        + os.environ.get("GDMSESSION", "")
    ).lower()
    if "gnome" in desktop and is_wayland():
        # Prefer live bus check when available
        if _dbus_name_has_owner("org.gnome.Shell"):
            return True
        # Bus may not be ready yet during early unit start
        return True
    return _dbus_name_has_owner("org.gnome.Shell")


def data_control_available() -> bool:
    """True if ``wl-paste --watch`` can observe the clipboard (non-Mutter).

    Mutter implements neither wlr-data-control nor ext-data-control, so
    ``wl-paste --watch`` never fires on stock Ubuntu GNOME Wayland.
    """
    if is_gnome_shell():
        return False
    if not shutil.which("wl-paste"):
        return False
    # Probe: ask wl-paste to list types; on GNOME without focus this may still
    # "work" for a one-shot, so also refuse when Shell is present.
    return not _dbus_name_has_owner("org.gnome.Shell")


def choose_monitor_backend() -> str:
    """Return ``gnome-shell``, ``wl-clipboard``, or ``gtk``."""
    if not is_wayland():
        return "gtk"
    if is_gnome_shell() or (
        os.environ.get("XDG_CURRENT_DESKTOP", "").upper().find("GNOME") >= 0 and is_wayland()
    ):
        return "gnome-shell"
    if data_control_available():
        return "wl-clipboard"
    return "gtk"
