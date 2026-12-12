"""Raise coverage for clipvault.monitor and clipvault.wayland_monitor."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from clipvault.monitor import ClipboardMonitor
from clipvault.wayland_monitor import WaylandClipboardMonitor, is_wayland


class TestMonitorCoverage(unittest.TestCase):
    def test_start_stop_no_display(self):
        mon = ClipboardMonitor()
        with mock.patch("clipvault.monitor.Gdk.Display.get_default", return_value=None):
            mon.start()
            self.assertFalse(mon._monitoring)
        mon._monitoring = True
        mon.stop()
        self.assertFalse(mon._monitoring)

    def test_start_already_monitoring(self):
        mon = ClipboardMonitor()
        mon._monitoring = True
        with mock.patch("clipvault.monitor.Gdk.Display.get_default") as get_disp:
            mon.start()  # early return — must not touch display
            get_disp.assert_not_called()
        self.assertTrue(mon._monitoring)

    def test_start_no_clipboard(self):
        display = mock.Mock()
        display.get_clipboard.return_value = None
        with mock.patch("clipvault.monitor.Gdk.Display.get_default", return_value=display):
            mon = ClipboardMonitor()
            mon.start()
            self.assertFalse(mon._monitoring)

    def test_start_connects(self):
        clipboard = mock.Mock()
        display = mock.Mock()
        display.get_clipboard.return_value = clipboard
        with mock.patch("clipvault.monitor.Gdk.Display.get_default", return_value=display):
            mon = ClipboardMonitor()
            mon.start()
            self.assertTrue(mon._monitoring)
            clipboard.connect.assert_called_once()
            mon.start()  # second call no-op
            clipboard.connect.assert_called_once()
            mon.stop()
            self.assertFalse(mon._monitoring)

    def test_start_exception(self):
        with mock.patch(
            "clipvault.monitor.Gdk.Display.get_default",
            side_effect=RuntimeError("display"),
        ):
            mon = ClipboardMonitor()
            mon.start()
            self.assertFalse(mon._monitoring)
            self.assertIsNone(mon.clipboard)

    def test_looks_like_binary_text(self):
        self.assertFalse(ClipboardMonitor._looks_like_binary_text(""))
        self.assertTrue(ClipboardMonitor._looks_like_binary_text("\x89PNG"))
        self.assertTrue(ClipboardMonitor._looks_like_binary_text("PNG\r\nxxxx"))
        self.assertTrue(ClipboardMonitor._looks_like_binary_text("a\x00b"))
        noisy = "".join(chr(i) for i in range(1, 9)) * 20
        self.assertTrue(ClipboardMonitor._looks_like_binary_text(noisy))
        self.assertFalse(ClipboardMonitor._looks_like_binary_text("normal text"))

    def test_has_image_offer_empty_and_error(self):
        mon = ClipboardMonitor()
        clipboard = mock.Mock()
        clipboard.get_formats.return_value = None
        self.assertFalse(mon._has_image_offer(clipboard))
        clipboard.get_formats.side_effect = RuntimeError("x")
        self.assertFalse(mon._has_image_offer(clipboard))

    def test_on_text_read_stale_gen(self):
        mon = ClipboardMonitor(on_text=lambda *_a, **_k: None)
        mon._clipboard_gen = 2
        clipboard = mock.Mock()
        mon._on_text_read(clipboard, mock.Mock(), gen=1)
        clipboard.read_text_finish.assert_not_called()

    def test_on_text_read_password_hint_kwarg(self):
        seen = []

        def on_text(text, password_manager_hint=False):
            seen.append((text, password_manager_hint))

        mon = ClipboardMonitor(on_text=on_text)
        mon._pending_pm_hint = True
        clipboard = mock.Mock()
        clipboard.read_text_finish.return_value = "secret"
        mon._on_text_read(clipboard, mock.Mock())
        self.assertEqual(seen, [("secret", True)])

    def test_on_texture_duplicate_and_empty(self):
        seen = []
        mon = ClipboardMonitor(on_image=lambda d, f: seen.append(d))
        gbytes = mock.Mock()
        gbytes.get_data.return_value = b"pngdata"
        texture = mock.Mock()
        texture.save_to_png_bytes.return_value = gbytes
        clipboard = mock.Mock()
        clipboard.read_texture_finish.return_value = texture
        mon._on_texture_read(clipboard, mock.Mock())
        self.assertEqual(len(seen), 1)
        self.assertEqual(mon.last_image_hash, hash(b"pngdata"))
        mon._on_texture_read(clipboard, mock.Mock())  # duplicate hash
        self.assertEqual(len(seen), 1)

        texture.save_to_png_bytes.return_value = None
        mon.last_image_hash = None
        mon._on_texture_read(clipboard, mock.Mock())
        self.assertEqual(len(seen), 1)
        self.assertIsNone(mon.last_image_hash)

        clipboard.read_texture_finish.side_effect = Exception("no img")
        mon._on_texture_read(clipboard, mock.Mock())
        self.assertEqual(len(seen), 1)

    def test_set_clipboard_image_paths(self):
        mon = ClipboardMonitor()
        mon.clipboard = None
        mon.set_clipboard_image(b"x")  # no-op
        self.assertIsNone(mon.last_image_hash)

        mon.clipboard = mock.Mock()
        # Failure path
        with mock.patch(
            "clipvault.monitor.GdkPixbuf.PixbufLoader.new_with_type",
            side_effect=RuntimeError("bad"),
        ):
            mon.set_clipboard_image(b"\x89PNG")
        mon.clipboard.set_content.assert_not_called()
        self.assertIsNone(mon.last_image_hash)

        loader = mock.Mock()
        pixbuf = mock.Mock()
        loader.get_pixbuf.return_value = pixbuf
        texture = mock.Mock()
        gbytes = mock.Mock()
        gbytes.get_data.return_value = b"encoded-png"
        texture.save_to_png_bytes.return_value = gbytes
        with (
            mock.patch(
                "clipvault.monitor.GdkPixbuf.PixbufLoader.new_with_type",
                return_value=loader,
            ),
            mock.patch("clipvault.monitor.Gdk.Texture.new_for_pixbuf", return_value=texture),
            mock.patch(
                "clipvault.monitor.Gdk.ContentProvider.new_for_value", return_value=mock.Mock()
            ),
        ):
            mon.set_clipboard_image(b"\x89PNG\r\n")
            mon.clipboard.set_content.assert_called()
            self.assertEqual(mon.last_image_hash, hash(b"encoded-png"))


class TestWaylandMonitorCoverage(unittest.TestCase):
    def test_is_wayland_false(self):
        with mock.patch.dict(
            os.environ,
            {"WAYLAND_DISPLAY": "", "XDG_SESSION_TYPE": "x11"},
            clear=False,
        ):
            os.environ["WAYLAND_DISPLAY"] = ""
            self.assertFalse(is_wayland())

    def test_check_wl_paste_ok(self):
        mon = WaylandClipboardMonitor()
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            return_value=mock.Mock(returncode=0),
        ):
            self.assertTrue(mon._check_wl_paste())

    def test_start_stop_with_threads(self):
        mon = WaylandClipboardMonitor()
        started = {"text": False, "image": False}

        def fake_monitor_text():
            started["text"] = True

        def fake_monitor_image():
            started["image"] = True

        with (
            mock.patch.object(mon, "_check_wl_paste", return_value=True),
            mock.patch.object(mon, "_monitor_text", side_effect=fake_monitor_text),
            mock.patch.object(mon, "_monitor_image", side_effect=fake_monitor_image),
        ):
            mon.start()
            self.assertTrue(mon._monitoring)
            self.assertIsNotNone(mon._text_thread)
            self.assertIsNotNone(mon._image_thread)
            # Wait threads
            mon._text_thread.join(timeout=1)
            mon._image_thread.join(timeout=1)
            self.assertTrue(started["text"])
            self.assertTrue(started["image"])
            self.assertTrue(mon._monitoring)  # fakes do not clear the flag

        proc = mock.Mock()
        mon._text_process = proc
        mon._image_process = proc
        mon._monitoring = True
        mon.stop()
        self.assertFalse(mon._monitoring)
        self.assertEqual(proc.terminate.call_count, 2)
        # Already monitoring → start early-return path
        mon._monitoring = True
        with mock.patch.object(mon, "_check_wl_paste", return_value=True) as check:
            mon.start()  # returns early
            check.assert_not_called()
        self.assertTrue(mon._monitoring)

    def test_monitor_text_loop(self):
        from clipvault.wayland_monitor import _WATCH_MARK

        mon = WaylandClipboardMonitor()
        mon._monitoring = True

        # The watcher fixture ends the loop itself, so the test terminates even
        # if _fetch_text is never called.
        def lines():
            yield _WATCH_MARK
            yield b"noise\n"
            yield _WATCH_MARK
            mon._monitoring = False

        proc = mock.Mock()
        proc.stdout = lines()
        with (
            mock.patch.object(mon, "_spawn_watch", return_value=proc),
            mock.patch.object(mon, "_fetch_text") as fetch,
        ):
            mon.paused = False
            mon._monitor_text()
        # One fetch per change mark; non-mark lines are ignored.
        self.assertEqual(fetch.call_count, 2)
        self.assertIs(mon._text_process, proc)

    def test_monitor_text_paused_skips(self):
        from clipvault.wayland_monitor import _WATCH_MARK

        mon = WaylandClipboardMonitor()
        mon._monitoring = True
        mon.paused = True

        def lines():
            yield _WATCH_MARK
            mon._monitoring = False
            yield _WATCH_MARK

        proc = mock.Mock()
        proc.stdout = lines()
        with (
            mock.patch.object(mon, "_spawn_watch", return_value=proc),
            mock.patch.object(mon, "_fetch_text") as fetch,
        ):
            mon._monitor_text()
        fetch.assert_not_called()

    def test_monitor_text_exception_retries(self):
        mon = WaylandClipboardMonitor()
        mon._monitoring = True
        calls = {"n": 0}
        sleeps = []

        def boom(*_a, **_k):
            calls["n"] += 1
            if calls["n"] >= 2:
                mon._monitoring = False
            raise RuntimeError("spawn fail")

        with (
            mock.patch.object(mon, "_spawn_watch", side_effect=boom),
            mock.patch(
                "clipvault.wayland_monitor.time.sleep", side_effect=lambda s: sleeps.append(s)
            ),
        ):
            mon._monitor_text()
        self.assertEqual(calls["n"], 2)
        self.assertEqual(sleeps, [1])

    def test_monitor_image_loop(self):
        from clipvault.wayland_monitor import _WATCH_MARK

        mon = WaylandClipboardMonitor()
        mon._monitoring = True

        def lines():
            yield _WATCH_MARK
            mon._monitoring = False

        proc = mock.Mock()
        proc.stdout = lines()
        with (
            mock.patch.object(mon, "_spawn_watch", return_value=proc),
            mock.patch.object(mon, "_fetch_image") as fetch,
        ):
            mon._monitor_image()
        fetch.assert_called_once_with()
        self.assertIs(mon._image_process, proc)

    def test_clipboard_has_pm_hint(self):
        mon = WaylandClipboardMonitor()
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            return_value=mock.Mock(
                returncode=0,
                stdout=b"text/plain\nx-kde-passwordManagerHint\n",
            ),
        ):
            self.assertTrue(mon._clipboard_has_pm_hint())
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            return_value=mock.Mock(returncode=1, stdout=b""),
        ):
            self.assertFalse(mon._clipboard_has_pm_hint())
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            side_effect=RuntimeError("x"),
        ):
            self.assertFalse(mon._clipboard_has_pm_hint())

    def test_fetch_text_pm_skip_and_hint(self):
        skip_seen = []
        mon = WaylandClipboardMonitor(on_text=lambda *a, **k: skip_seen.append(a))
        mon.skip_password_managers = True
        with (
            mock.patch.object(mon, "_clipboard_has_pm_hint", return_value=True),
            mock.patch("clipvault.wayland_monitor.subprocess.run") as run,
        ):
            mon._fetch_text()
        # Skipping must not read the clipboard contents at all.
        run.assert_not_called()
        self.assertEqual(skip_seen, [])
        self.assertIsNone(mon.last_text)

        seen = []

        def on_text(text, password_manager_hint=False):
            seen.append((text, password_manager_hint))

        mon = WaylandClipboardMonitor(on_text=on_text)
        with (
            mock.patch.object(mon, "_clipboard_has_pm_hint", return_value=True),
            mock.patch(
                "clipvault.wayland_monitor.subprocess.run",
                return_value=mock.Mock(returncode=0, stdout=b"pw"),
            ),
        ):
            mon._fetch_text()
        self.assertEqual(seen, [("pw", True)])
        self.assertEqual(mon.last_text, "pw")

        # empty / error — last_text unchanged, callback not re-fired
        seen.clear()
        with (
            mock.patch.object(mon, "_clipboard_has_pm_hint", return_value=False),
            mock.patch(
                "clipvault.wayland_monitor.subprocess.run",
                return_value=mock.Mock(returncode=1, stdout=b""),
            ),
        ):
            mon._fetch_text()
        self.assertEqual(seen, [])
        self.assertEqual(mon.last_text, "pw")
        with (
            mock.patch.object(mon, "_clipboard_has_pm_hint", return_value=False),
            mock.patch(
                "clipvault.wayland_monitor.subprocess.run",
                side_effect=RuntimeError("x"),
            ),
        ):
            mon._fetch_text()
        self.assertEqual(seen, [])
        self.assertEqual(mon.last_text, "pw")

    def test_fetch_image_errors_and_dup(self):
        seen = []
        mon = WaylandClipboardMonitor(on_image=lambda d, f: seen.append((d, f)))
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            return_value=mock.Mock(returncode=1, stdout=b""),
        ):
            mon._fetch_image()
        self.assertEqual(seen, [])
        self.assertIsNone(mon.last_image_hash)
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            side_effect=RuntimeError("x"),
        ):
            mon._fetch_image()
        self.assertEqual(seen, [])
        png = b"abc"
        mon.last_image_hash = hash(png)
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            return_value=mock.Mock(returncode=0, stdout=png),
        ):
            mon._fetch_image()
        self.assertEqual(seen, [])  # duplicate hash skipped
        self.assertEqual(mon.last_image_hash, hash(png))

    def test_set_clipboard_image_and_text_errors(self):
        mon = WaylandClipboardMonitor()
        with (
            mock.patch(
                "clipvault.wayland_monitor.subprocess.run",
                side_effect=RuntimeError("fail"),
            ),
            mock.patch("clipvault.wl_copy.subprocess.Popen", side_effect=RuntimeError("fail")),
        ):
            self.assertIsNone(mon.set_clipboard_text("x"))
            # last_text / last_image_hash are assigned before subprocess runs
            self.assertEqual(mon.last_text, "x")
            mon.set_clipboard_image(b"png")
            self.assertEqual(mon.last_image_hash, hash(b"png"))
        with mock.patch(
            "clipvault.wayland_monitor.subprocess.run",
            return_value=mock.Mock(returncode=0),
        ):
            mon.set_clipboard_image(b"png-bytes")
            self.assertEqual(mon.last_image_hash, hash(b"png-bytes"))


if __name__ == "__main__":
    unittest.main()
