"""GNOME Shell push-based clipboard monitor unit tests."""

from __future__ import annotations

import base64
import unittest
from unittest import mock

from clipvault.gnome_monitor import GnomeShellClipboardMonitor


class TestGnomeShellClipboardMonitor(unittest.TestCase):
    def setUp(self):
        self.texts = []
        self.images = []
        self.mon = GnomeShellClipboardMonitor(
            on_text=lambda t, **kw: self.texts.append((t, kw)),
            on_image=lambda d, fmt: self.images.append((d, fmt)),
        )

    def test_ingest_requires_start(self):
        self.assertFalse(self.mon.ingest_text("hi"))
        self.mon.start()
        self.assertTrue(self.mon.ingest_text("hi"))
        self.assertEqual(self.texts[-1][0], "hi")

    def test_duplicate_text_ignored(self):
        self.mon.start()
        self.assertTrue(self.mon.ingest_text("same"))
        self.assertFalse(self.mon.ingest_text("same"))

    def test_paused_blocks(self):
        self.mon.start()
        self.mon.set_paused(True)
        self.assertFalse(self.mon.ingest_text("secret"))
        self.mon.set_paused(False)
        self.assertTrue(self.mon.ingest_text("secret"))

    def test_pm_hint_forwarded(self):
        self.mon.start()
        self.mon.ingest_text("pw", password_manager_hint=True)
        self.assertTrue(self.texts[-1][1].get("password_manager_hint"))

    def test_image_formats(self):
        self.assertEqual(GnomeShellClipboardMonitor._image_format(b"\x89PNG\r\n\x1a\nxx"), "png")
        self.assertEqual(GnomeShellClipboardMonitor._image_format(b"\xff\xd8\xff\x00"), "jpeg")
        self.assertEqual(GnomeShellClipboardMonitor._image_format(b"GIF89a...."), "gif")
        webp = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"x"
        self.assertEqual(GnomeShellClipboardMonitor._image_format(webp), "webp")
        self.assertEqual(GnomeShellClipboardMonitor._image_format(b"<svg></svg>"), "svg+xml")

    def test_ingest_image_b64(self):
        self.mon.start()
        raw = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        ok = self.mon.ingest_image_b64(base64.b64encode(raw).decode())
        self.assertTrue(ok)
        self.assertEqual(self.images[-1][1], "png")
        # duplicate
        self.assertFalse(self.mon.ingest_image_b64(base64.b64encode(raw).decode()))

    def test_set_clipboard_text_calls_wl_copy(self):
        with mock.patch("clipvault.wl_copy.subprocess.Popen") as popen:
            owner = self.mon.set_clipboard_text("hello")
        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0], ["wl-copy", "--foreground"])
        popen.return_value.stdin.write.assert_called_once_with(b"hello")
        self.assertIs(owner, popen.return_value)
        self.assertEqual(self.mon.last_text, "hello")

    def test_owns_asks_the_paster(self):
        self.mon._paster = mock.Mock()
        self.mon._paster.owns.return_value = False
        self.assertFalse(self.mon.owns("proc"))
        self.mon._paster.owns.assert_called_once_with("proc")

    def test_release_all_pastes_asks_the_paster(self):
        self.mon._paster = mock.Mock()
        self.mon.release_all_pastes()
        self.mon._paster.release_all.assert_called_once_with()

    def test_clear_if_owned_releases_through_the_paster(self):
        self.mon._paster = mock.Mock()
        self.mon._paster.release.return_value = "lost"
        self.assertEqual(self.mon.clear_if_owned("proc"), "lost")
        self.mon._paster.release.assert_called_once_with("proc")

    def test_stop(self):
        self.mon.start()
        self.mon.stop()
        self.assertFalse(self.mon.ingest_text("x"))


if __name__ == "__main__":
    unittest.main()
