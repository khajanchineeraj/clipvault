"""Unit tests for GTK ClipboardMonitor (display-independent helpers)."""

from __future__ import annotations

import unittest
from unittest import mock

from clipvault.monitor import ClipboardMonitor


class TestClipboardMonitorHelpers(unittest.TestCase):
    def test_password_hint_detection(self):
        mon = ClipboardMonitor()
        formats = mock.Mock()
        formats.get_mime_types.return_value = ["text/plain", "x-kde-passwordManagerHint"]
        clipboard = mock.Mock()
        clipboard.get_formats.return_value = formats
        self.assertTrue(mon._has_password_hint(clipboard))

    def test_no_password_hint(self):
        mon = ClipboardMonitor()
        formats = mock.Mock()
        formats.get_mime_types.return_value = ["text/plain", "text/html"]
        clipboard = mock.Mock()
        clipboard.get_formats.return_value = formats
        self.assertFalse(mon._has_password_hint(clipboard))

    def test_password_hint_formats_error(self):
        mon = ClipboardMonitor()
        clipboard = mock.Mock()
        clipboard.get_formats.side_effect = RuntimeError("no formats")
        self.assertFalse(mon._has_password_hint(clipboard))

    def test_set_paused(self):
        mon = ClipboardMonitor()
        mon.set_paused(True)
        self.assertTrue(mon.paused)
        mon.set_paused(False)
        self.assertFalse(mon.paused)

    def test_on_clipboard_changed_respects_pause(self):
        mon = ClipboardMonitor(paused=True)
        mon._monitoring = True
        clipboard = mock.Mock()
        mon._on_clipboard_changed(clipboard)
        clipboard.read_text_async.assert_not_called()

    def test_on_clipboard_changed_captures_password_hint(self):
        """PM MIME offers are captured (masked later), not skipped by default."""
        mon = ClipboardMonitor()
        mon._monitoring = True
        clipboard = mock.Mock()
        with (
            mock.patch.object(mon, "_has_password_hint", return_value=True),
            mock.patch.object(mon, "_has_image_offer", return_value=False),
        ):
            mon._on_clipboard_changed(clipboard)
        clipboard.read_text_async.assert_called_once()
        self.assertTrue(mon._pending_pm_hint)

    def test_on_clipboard_changed_skips_password_when_configured(self):
        mon = ClipboardMonitor()
        mon._monitoring = True
        mon.skip_password_managers = True
        clipboard = mock.Mock()
        with mock.patch.object(mon, "_has_password_hint", return_value=True):
            mon._on_clipboard_changed(clipboard)
        clipboard.read_text_async.assert_not_called()

    def test_on_text_read_callback(self):
        seen = []
        mon = ClipboardMonitor(on_text=seen.append)
        clipboard = mock.Mock()
        clipboard.read_text_finish.return_value = "hello-x11"
        mon._on_text_read(clipboard, mock.Mock())
        self.assertEqual(seen, ["hello-x11"])
        self.assertEqual(mon.last_text, "hello-x11")

    def test_on_text_read_falls_through_to_texture(self):
        mon = ClipboardMonitor()
        clipboard = mock.Mock()
        clipboard.read_text_finish.side_effect = Exception("no text")
        mon._on_text_read(clipboard, mock.Mock())
        clipboard.read_texture_async.assert_called_once()

    def test_png_magic_text_falls_through_to_texture(self):
        seen = []
        mon = ClipboardMonitor(on_text=seen.append)
        clipboard = mock.Mock()
        clipboard.read_text_finish.return_value = "\x89PNG\r\n\x1a\n"
        mon._on_text_read(clipboard, mock.Mock())
        self.assertEqual(seen, [])
        clipboard.read_texture_async.assert_called_once()

    def test_has_image_offer(self):
        mon = ClipboardMonitor()
        formats = mock.Mock()
        formats.get_mime_types.return_value = ["image/png", "text/plain"]
        clipboard = mock.Mock()
        clipboard.get_formats.return_value = formats
        self.assertTrue(mon._has_image_offer(clipboard))

    def test_clipboard_changed_prefers_image_mime(self):
        mon = ClipboardMonitor()
        mon._monitoring = True
        clipboard = mock.Mock()
        with (
            mock.patch.object(mon, "_has_password_hint", return_value=False),
            mock.patch.object(mon, "_has_image_offer", return_value=True),
        ):
            mon._on_clipboard_changed(clipboard)
        clipboard.read_texture_async.assert_called_once()
        clipboard.read_text_async.assert_not_called()

    def test_on_texture_read_uses_save_to_png_bytes(self):
        seen = []
        mon = ClipboardMonitor(on_image=lambda d, f: seen.append((d, f)))
        gbytes = mock.Mock()
        gbytes.get_data.return_value = b"\x89PNG\r\n\x1a\nxxxx"
        texture = mock.Mock()
        texture.save_to_png_bytes.return_value = gbytes
        clipboard = mock.Mock()
        clipboard.read_texture_finish.return_value = texture
        mon._on_texture_read(clipboard, mock.Mock())
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], "png")
        texture.save_to_png_bytes.assert_called_once()

    def test_stale_texture_read_ignored_after_gen_bump(self):
        """In-flight reads from a previous clipboard owner must not fire on_image."""
        seen = []
        mon = ClipboardMonitor(on_image=lambda d, f: seen.append((d, f)))
        mon._clipboard_gen = 1
        gbytes = mock.Mock()
        gbytes.get_data.return_value = b"\x89PNG\r\n\x1a\nstale"
        texture = mock.Mock()
        texture.save_to_png_bytes.return_value = gbytes
        clipboard = mock.Mock()
        clipboard.read_texture_finish.return_value = texture
        mon._on_texture_read(clipboard, mock.Mock(), gen=0)
        self.assertEqual(seen, [])
        clipboard.read_texture_finish.assert_not_called()

    def test_set_clipboard_text_bumps_generation(self):
        mon = ClipboardMonitor()
        mon.clipboard = mock.Mock()
        before = mon._clipboard_gen
        mon.set_clipboard_text("paste-back")
        self.assertEqual(mon._clipboard_gen, before + 1)
        self.assertEqual(mon.last_text, "paste-back")
        mon.clipboard.set_content.assert_called_once()

    def test_set_clipboard_text_noop_without_clipboard(self):
        mon = ClipboardMonitor()
        mon.clipboard = None
        mon.set_clipboard_text("x")  # must not raise


if __name__ == "__main__":
    unittest.main()
