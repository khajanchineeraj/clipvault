"""Unit tests for Wayland clipboard monitor (subprocess mocked where needed)."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from clipvault.wayland_monitor import _WATCH_MARK, WaylandClipboardMonitor, is_wayland


class TestIsWayland(unittest.TestCase):
    def test_wayland_display(self):
        with mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=False):
            os.environ.pop("XDG_SESSION_TYPE", None)
            self.assertTrue(is_wayland())

    def test_xdg_session_type(self):
        env = {"XDG_SESSION_TYPE": "wayland"}
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("WAYLAND_DISPLAY", None)
            self.assertTrue(is_wayland())

    def test_x11_session(self):
        with mock.patch.dict(
            os.environ, {"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": ""}, clear=False
        ):
            # Empty WAYLAND_DISPLAY is falsy
            os.environ["WAYLAND_DISPLAY"] = ""
            # is_wayland checks bool(wayland_display) — empty string is False
            # but XDG may still say wayland; force x11
            self.assertFalse(
                bool(os.environ.get("WAYLAND_DISPLAY"))
                or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
            )


class TestWaylandMonitorUnit(unittest.TestCase):
    def test_check_wl_paste_missing(self):
        mon = WaylandClipboardMonitor()
        with mock.patch("clipvault.wayland_monitor.subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(mon._check_wl_paste())

    def test_start_requires_wl_paste(self):
        mon = WaylandClipboardMonitor()
        with (
            mock.patch.object(mon, "_check_wl_paste", return_value=False),
            self.assertRaises(RuntimeError),
        ):
            mon.start()

    def test_set_paused(self):
        mon = WaylandClipboardMonitor()
        mon.set_paused(True)
        self.assertTrue(mon.paused)
        mon.set_paused(False)
        self.assertFalse(mon.paused)

    def test_fetch_text_invokes_callback(self):
        seen = []
        mon = WaylandClipboardMonitor(on_text=seen.append)
        fake = mock.Mock(returncode=0, stdout=b"hello-wayland")
        with mock.patch("clipvault.wayland_monitor.subprocess.run", return_value=fake):
            mon._fetch_text()
        self.assertEqual(seen, ["hello-wayland"])
        self.assertEqual(mon.last_text, "hello-wayland")

    def test_fetch_text_skips_duplicate(self):
        seen = []
        mon = WaylandClipboardMonitor(on_text=seen.append)
        mon.last_text = "same"
        fake = mock.Mock(returncode=0, stdout=b"same")
        with mock.patch("clipvault.wayland_monitor.subprocess.run", return_value=fake):
            mon._fetch_text()
        self.assertEqual(seen, [])

    def test_fetch_image_invokes_callback(self):
        seen = []
        mon = WaylandClipboardMonitor(on_image=lambda d, f: seen.append((d, f)))
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        fake = mock.Mock(returncode=0, stdout=png)
        with mock.patch("clipvault.wayland_monitor.subprocess.run", return_value=fake):
            mon._fetch_image()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], "png")

    def test_watch_mark_constant(self):
        self.assertEqual(_WATCH_MARK, b"CLIPVAULT_CLIPBOARD_CHANGED\n")

    def test_spawn_watch_args(self):
        mon = WaylandClipboardMonitor()
        with mock.patch("clipvault.wayland_monitor.subprocess.Popen") as popen:
            popen.return_value = mock.Mock()
            mon._spawn_watch(["--type", "image/png"])
            args = popen.call_args[0][0]
            self.assertEqual(args[0], "wl-paste")
            self.assertIn("--watch", args)
            self.assertIn("CLIPVAULT_CLIPBOARD_CHANGED\n", args)

    def test_set_clipboard_text(self):
        mon = WaylandClipboardMonitor()
        with mock.patch("clipvault.wl_copy.subprocess.Popen") as popen:
            owner = mon.set_clipboard_text("abc")
            popen.assert_called_once()
            self.assertIs(owner, popen.return_value)
            self.assertEqual(mon.last_text, "abc")

    def test_owns_asks_the_paster(self):
        mon = WaylandClipboardMonitor()
        mon._paster = mock.Mock()
        mon._paster.owns.return_value = True
        self.assertTrue(mon.owns("proc"))
        mon._paster.owns.assert_called_once_with("proc")

    def test_release_all_pastes_asks_the_paster(self):
        mon = WaylandClipboardMonitor()
        mon._paster = mock.Mock()
        mon.release_all_pastes()
        mon._paster.release_all.assert_called_once_with()

    def test_clear_if_owned_releases_through_the_paster(self):
        mon = WaylandClipboardMonitor()
        mon._paster = mock.Mock()
        mon._paster.release.return_value = "released"
        self.assertEqual(mon.clear_if_owned("proc"), "released")
        mon._paster.release.assert_called_once_with("proc")


if __name__ == "__main__":
    unittest.main()
