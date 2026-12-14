"""Unit tests for GTK ClipboardMonitor (display-independent helpers)."""

from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

from clipvault.autoclear import OWNED_CLEARED, OWNED_LOST
from clipvault.monitor import ClipboardMonitor, MainLoopTimeout, call_on_main_loop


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


def _run_in_worker(fn):
    """Call ``fn`` on a worker thread while the GLib main loop runs here.

    Fails the test if the worker does not finish within 5 s (never hangs the suite).
    """
    from gi.repository import GLib

    loop = GLib.MainLoop()
    box = {}

    def work():
        try:
            box["value"] = fn()
        except Exception as e:
            box["error"] = e
        finally:
            box["done"] = True
            GLib.idle_add(loop.quit)

    def watchdog():
        box["hung"] = True
        loop.quit()
        return False

    # Earlier GTK tests can leave idle work queued on the default context;
    # run it first so it does not eat the worker's main-loop wait.
    ctx = GLib.MainContext.default()
    deadline = time.monotonic() + 5
    while ctx.pending() and time.monotonic() < deadline:
        ctx.iteration(False)

    threading.Thread(target=work, daemon=True).start()
    watchdog_id = GLib.timeout_add_seconds(5, watchdog)
    loop.run()
    if not box.get("hung"):
        GLib.source_remove(watchdog_id)
    if not box.get("done"):
        raise AssertionError("worker did not finish within 5 s")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _pump_main_loop(seconds=0.2):
    """Let queued idle callbacks run on this (main) thread."""
    from gi.repository import GLib

    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.01)


class TestOwnedClearAndMainLoop(unittest.TestCase):
    """CV-28: GTK clears only our own paste, on the main loop; X11 reads work."""

    def _mon(self):
        mon = ClipboardMonitor()
        mon.clipboard = mock.Mock()
        return mon

    def test_set_clipboard_text_returns_its_provider_as_owner(self):
        mon = self._mon()
        owner = mon.set_clipboard_text("secret")
        mon.clipboard.set_content.assert_called_once_with(owner)

    def test_clear_if_owned_clears_our_paste(self):
        mon = self._mon()
        owner = mon.set_clipboard_text("secret")
        mon.clipboard.get_content.return_value = owner
        self.assertEqual(mon.clear_if_owned(owner), OWNED_CLEARED)
        self.assertEqual(mon.last_text, "")

    def test_clear_if_owned_leaves_a_newer_copy(self):
        mon = self._mon()
        owner = mon.set_clipboard_text("secret")
        mon.clipboard.get_content.return_value = None  # another app owns it now
        mon.clipboard.set_content.reset_mock()
        self.assertEqual(mon.clear_if_owned(owner), OWNED_LOST)
        mon.clipboard.set_content.assert_not_called()

    def test_clear_if_owned_without_clipboard(self):
        mon = ClipboardMonitor()
        self.assertEqual(mon.clear_if_owned(object()), OWNED_LOST)

    def test_call_on_main_loop_from_worker_thread(self):
        main = threading.main_thread()
        self.assertIs(_run_in_worker(lambda: call_on_main_loop(threading.current_thread)), main)

    def test_call_on_main_loop_reraises_errors(self):
        def boom():
            raise ValueError("bad")

        with self.assertRaises(ValueError):
            _run_in_worker(lambda: call_on_main_loop(boom))

    def test_call_on_main_loop_times_out_and_never_runs_late(self):
        """CodeRabbit on PR #60: a timed-out clear must not run later and wipe a newer copy."""
        ran = []
        box = {}

        def work():
            try:
                call_on_main_loop(lambda: ran.append(True), timeout=0.05)
            except MainLoopTimeout as e:
                box["error"] = e

        worker = threading.Thread(target=work)
        with self.assertLogs("clipvault.monitor", level="WARNING"):
            worker.start()
            worker.join(5)
        self.assertIsInstance(box.get("error"), MainLoopTimeout)
        _pump_main_loop()  # the queued callback now gets its turn
        self.assertEqual(ran, [])

    def test_call_on_main_loop_waits_for_a_call_that_already_started(self):
        def slow():
            time.sleep(0.2)
            return 7

        self.assertEqual(_run_in_worker(lambda: call_on_main_loop(slow, timeout=0.05)), 7)

    def test_clear_clipboard_blocking_timeout_raises_and_never_clears_later(self):
        mon = self._mon()
        box = {}

        def work():
            try:
                mon.clear_clipboard_blocking(timeout=0.05)
            except MainLoopTimeout as e:
                box["error"] = e

        worker = threading.Thread(target=work)
        with self.assertLogs("clipvault.monitor", level="WARNING"):
            worker.start()
            worker.join(5)
        self.assertIsInstance(box.get("error"), MainLoopTimeout)
        _pump_main_loop()
        mon.clipboard.set_content.assert_not_called()

    def test_owns_while_the_clipboard_holds_our_provider(self):
        mon = self._mon()
        owner = mon.set_clipboard_text("secret")
        mon.clipboard.get_content.return_value = owner
        self.assertTrue(mon.owns(owner))
        mon.clipboard.get_content.return_value = None
        self.assertFalse(mon.owns(owner))
        self.assertFalse(ClipboardMonitor().owns(owner))

    def test_read_text_blocking_reads_through_the_main_loop(self):
        mon = self._mon()

        def read_async(cancellable, callback):
            callback(mon.clipboard, "result")

        mon.clipboard.read_text_async.side_effect = read_async
        mon.clipboard.read_text_finish.return_value = "on the clipboard"
        self.assertEqual(_run_in_worker(mon.read_text_blocking), "on the clipboard")

    def test_read_text_blocking_failures_return_none(self):
        mon = self._mon()

        def read_async(cancellable, callback):
            callback(mon.clipboard, "result")

        mon.clipboard.read_text_async.side_effect = read_async
        mon.clipboard.read_text_finish.side_effect = RuntimeError("no text")
        self.assertIsNone(_run_in_worker(mon.read_text_blocking))
        mon.clipboard.read_text_async.side_effect = RuntimeError("gone")
        self.assertIsNone(_run_in_worker(mon.read_text_blocking))

    def test_read_text_blocking_times_out(self):
        mon = self._mon()  # read_text_async never calls back
        self.assertIsNone(_run_in_worker(lambda: mon.read_text_blocking(timeout=0.05)))

    def test_read_text_blocking_that_never_started_does_not_start_later(self):
        mon = self._mon()
        box = {}
        worker = threading.Thread(
            target=lambda: box.setdefault("v", mon.read_text_blocking(timeout=0.05))
        )
        worker.start()
        worker.join(5)
        self.assertIsNone(box["v"])
        _pump_main_loop()
        mon.clipboard.read_text_async.assert_not_called()

    def test_read_text_blocking_refuses_main_thread_and_no_clipboard(self):
        self.assertIsNone(self._mon().read_text_blocking())
        self.assertIsNone(_run_in_worker(ClipboardMonitor().read_text_blocking))

    def test_clear_clipboard_blocking_sets_empty_text(self):
        mon = self._mon()
        _run_in_worker(mon.clear_clipboard_blocking)
        self.assertEqual(mon.last_text, "")
        mon.clipboard.set_content.assert_called_once()


if __name__ == "__main__":
    unittest.main()
