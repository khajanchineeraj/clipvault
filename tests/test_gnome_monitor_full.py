"""Close remaining gnome_monitor.py gaps (svg default, errors, image set)."""

from __future__ import annotations

import base64
import unittest
from unittest import mock

from clipvault.gnome_monitor import GnomeShellClipboardMonitor


class TestGnomeMonitorGaps(unittest.TestCase):
    def setUp(self):
        self.texts = []
        self.images = []
        self.mon = GnomeShellClipboardMonitor(
            on_text=lambda t, **kw: self.texts.append((t, kw)),
            on_image=lambda d, fmt: self.images.append((d, fmt)),
        )

    def test_on_text_without_pm_hint(self):
        self.mon.start()
        self.assertTrue(self.mon.ingest_text("plain"))
        self.assertEqual(self.texts[-1], ("plain", {}))

    def test_image_format_default_and_xml_svg(self):
        self.assertEqual(GnomeShellClipboardMonitor._image_format(b"????"), "png")
        self.assertEqual(
            GnomeShellClipboardMonitor._image_format(b"  <?xml version='1.0'?><svg/>"),
            "svg+xml",
        )

    def test_ingest_image_paused_and_empty(self):
        self.mon.start()
        self.mon.set_paused(True)
        self.assertFalse(self.mon.ingest_image_b64(base64.b64encode(b"\x89PNG").decode()))
        self.mon.set_paused(False)
        self.assertFalse(self.mon.ingest_image_b64(""))  # empty after decode
        # invalid base64 with validate=False usually still returns bytes; force error
        with mock.patch("base64.b64decode", side_effect=ValueError("bad")):
            self.assertFalse(self.mon.ingest_image_b64("@@@@"))

    def test_ingest_image_without_callback(self):
        mon = GnomeShellClipboardMonitor(on_text=None, on_image=None)
        mon.start()
        raw = b"\x89PNG\r\n\x1a\nxx"
        self.assertTrue(mon.ingest_image_b64(base64.b64encode(raw).decode()))

    def test_set_clipboard_text_failure(self):
        with mock.patch("clipvault.wl_copy.subprocess.Popen", side_effect=OSError("no wl")):
            self.assertIsNone(self.mon.set_clipboard_text("x"))
        self.assertEqual(self.mon.last_text, "x")

    def test_set_clipboard_image_success_and_fail(self):
        data = b"\x89PNG\r\n\x1a\n"
        with mock.patch("clipvault.gnome_monitor.subprocess.run") as run:
            self.mon.set_clipboard_image(data)
            run.assert_called()
        self.assertEqual(self.mon.last_image_hash, hash(data))
        with mock.patch("clipvault.gnome_monitor.subprocess.run", side_effect=RuntimeError("x")):
            self.mon.set_clipboard_image(data)


if __name__ == "__main__":
    unittest.main()
