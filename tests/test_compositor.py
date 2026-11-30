"""Compositor detection for clipboard backends."""

from __future__ import annotations

import unittest
from unittest import mock

from clipvault import compositor


class TestChooseMonitorBackend(unittest.TestCase):
    def test_gnome_wayland_uses_shell_extension(self):
        with mock.patch.dict(
            "os.environ",
            {
                "XDG_CURRENT_DESKTOP": "ubuntu:GNOME",
                "WAYLAND_DISPLAY": "wayland-0",
                "XDG_SESSION_TYPE": "wayland",
            },
            clear=False,
        ):
            self.assertEqual(compositor.choose_monitor_backend(), "gnome-shell")

    def test_x11_uses_gtk(self):
        with (
            mock.patch.dict(
                "os.environ",
                {"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "", "XDG_CURRENT_DESKTOP": "GNOME"},
                clear=False,
            ),
            mock.patch.object(compositor, "is_wayland", return_value=False),
        ):
            self.assertEqual(compositor.choose_monitor_backend(), "gtk")

    def test_non_gnome_wayland_prefers_wl_clipboard(self):
        with (
            mock.patch.object(compositor, "is_wayland", return_value=True),
            mock.patch.object(compositor, "is_gnome_shell", return_value=False),
            mock.patch.object(compositor, "data_control_available", return_value=True),
            mock.patch.dict("os.environ", {"XDG_CURRENT_DESKTOP": "sway"}, clear=False),
        ):
            self.assertEqual(compositor.choose_monitor_backend(), "wl-clipboard")


if __name__ == "__main__":
    unittest.main()
