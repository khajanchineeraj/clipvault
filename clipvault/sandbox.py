"""Detect Flatpak / Snap sandboxes and advertise capability limits.

Honest notes
------------
- ``systemd`` ``IPAddressDeny=any`` applies only to the .deb / source user
  service. Inside Flatpak and Snap, isolation comes from the sandbox itself
  (no ``--share=network`` / no ``network`` plugs).
- Background clipboard via ``wl-paste --watch`` *may* work when Wayland is
  shared and ``wl-clipboard`` is present in the sandbox; CI does not exercise
  a real GNOME Wayland session. GTK capture while focused remains the fallback.
- GNOME custom keybindings via ``gsettings`` are typically blocked in
  sandboxes. Prefer the GlobalShortcuts portal when available; otherwise the
  user must bind a shortcut manually in Settings.
- Tray AppIndicator needs StatusNotifier talk-names and a host panel
  extension; it degrades to "no tray" when unavailable.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SandboxInfo:
    """Runtime sandbox environment."""

    kind: str  # "host" | "flatpak" | "snap"
    app_path: str | None = None

    @property
    def is_sandboxed(self) -> bool:
        return self.kind in ("flatpak", "snap")

    @property
    def uses_systemd_network_block(self) -> bool:
        """True when the .deb/source systemd unit is the network control."""
        return self.kind == "host"

    @property
    def network_enforced_by(self) -> str:
        if self.kind == "flatpak":
            return "flatpak-finish-args (no --share=network)"
        if self.kind == "snap":
            return "snap strict confinement (no network plugs)"
        return "systemd user unit IPAddressDeny=any"

    @property
    def can_write_gsettings_shortcuts(self) -> bool:
        """Sandboxes usually cannot install GNOME custom keybindings."""
        return not self.is_sandboxed

    @property
    def prefers_background_portal(self) -> bool:
        return self.kind == "flatpak"

    @property
    def clipboard_watch_notes(self) -> str:
        if self.kind == "flatpak":
            return (
                "Flatpak shares the Wayland socket; wl-paste --watch may work if "
                "wl-clipboard is bundled. Not verified on a real GNOME desktop in CI. "
                "GTK clipboard while focused still works."
            )
        if self.kind == "snap":
            return (
                "Snap with wayland/x11 plugs: wl-paste --watch may work if "
                "wl-clipboard is staged. Not verified on a real GNOME desktop in CI. "
                "GTK clipboard while focused still works."
            )
        return "Host install: wl-paste --watch on Wayland; GTK monitor on X11."


def detect_sandbox() -> SandboxInfo:
    """Return the current sandbox kind (host / flatpak / snap)."""
    if Path("/.flatpak-info").exists() or os.environ.get("FLATPAK_ID"):
        app = os.environ.get("FLATPAK_ID") or _flatpak_id_from_info()
        return SandboxInfo(kind="flatpak", app_path=app)
    if os.environ.get("SNAP") or os.environ.get("SNAP_NAME"):
        return SandboxInfo(kind="snap", app_path=os.environ.get("SNAP_NAME"))
    return SandboxInfo(kind="host")


def _flatpak_id_from_info() -> str | None:
    try:
        text = Path("/.flatpak-info").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("name="):
            return line.split("=", 1)[1].strip()
    return None


def request_background_portal(app_id: str, reason: str = "Clipboard history") -> bool:
    """Best-effort xdg-desktop-portal Background request (Flatpak).

    Returns True if the portal call was attempted without raising. Does not
    guarantee the user approved background/autostart — that needs a desktop
    session with xdg-desktop-portal (not exercised in headless CI).
    """
    info = detect_sandbox()
    if not info.prefers_background_portal:
        return False
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        opts = {
            "reason": GLib.Variant("s", reason),
            "autostart": GLib.Variant("b", True),
            "commandline": GLib.Variant("as", ["clipvault-daemon"]),
            "dbus-activatable": GLib.Variant("b", False),
        }
        bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Background",
            "RequestBackground",
            GLib.Variant("(sa{sv})", ("", opts)),
            None,
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
        logger.info("Requested Background portal autostart for %s", app_id)
        return True
    except Exception as e:
        logger.info("Background portal unavailable: %s", e)
        return False


def probe_wl_paste() -> bool:
    """Return True if ``wl-paste`` is executable on PATH."""
    from shutil import which

    return which("wl-paste") is not None
