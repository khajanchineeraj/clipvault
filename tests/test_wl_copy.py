"""wl-copy paster keeps the serving process so auto-clear can release it (CV-28)."""

from __future__ import annotations

import subprocess
import unittest
from unittest import mock

from clipvault.autoclear import OWNED_LOST, OWNED_RELEASED
from clipvault.wl_copy import WlCopyPaster


def _proc(alive=True):
    proc = mock.Mock()
    proc.poll.return_value = None if alive else 0
    return proc


class TestWlCopyPaster(unittest.TestCase):
    def test_owns_while_wl_copy_still_serves_the_paste(self):
        paster = WlCopyPaster()
        self.assertTrue(paster.owns(_proc(alive=True)))
        self.assertFalse(paster.owns(_proc(alive=False)))

    def test_paste_starts_foreground_wl_copy_and_feeds_text(self):
        proc = _proc()
        popen = mock.Mock(return_value=proc)
        paster = WlCopyPaster(popen=popen)
        self.assertIs(paster.paste_text("secret"), proc)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["wl-copy", "--foreground"])
        self.assertEqual(kwargs["stdin"], subprocess.PIPE)
        proc.stdin.write.assert_called_once_with(b"secret")
        proc.stdin.close.assert_called_once_with()

    def test_paste_failure_returns_none(self):
        paster = WlCopyPaster(popen=mock.Mock(side_effect=OSError("no wl-copy")))
        with self.assertLogs("clipvault.wl_copy", level="ERROR"):
            self.assertIsNone(paster.paste_text("x"))

    def test_release_of_exited_process_means_another_app_copied(self):
        """wl-copy exits once another app copies: never clear in that case."""
        proc = _proc(alive=False)
        paster = WlCopyPaster(popen=mock.Mock(return_value=proc))
        paster.paste_text("x")
        self.assertEqual(paster.release(proc), OWNED_LOST)
        proc.terminate.assert_not_called()
        self.assertEqual(paster._procs, [])

    def test_release_stops_the_process_still_serving_our_paste(self):
        proc = _proc()
        paster = WlCopyPaster(popen=mock.Mock(return_value=proc))
        paster.paste_text("x")
        self.assertEqual(paster.release(proc), OWNED_RELEASED)
        proc.terminate.assert_called_once_with()
        proc.wait.assert_called_once()
        proc.kill.assert_not_called()
        self.assertEqual(paster._procs, [])

    def test_release_all_stops_every_paste_before_a_panic_clear(self):
        """CodeRabbit on PR #60: a pending paste must not publish after Panic Wipe."""
        live, stuck, done = _proc(), _proc(), _proc(alive=False)
        stuck.wait.side_effect = [subprocess.TimeoutExpired("wl-copy", 2), 0]
        paster = WlCopyPaster(popen=mock.Mock(side_effect=[live, stuck, done]))
        for text in ("a", "b", "c"):
            paster.paste_text(text)
        paster.release_all()
        live.terminate.assert_called_once_with()
        stuck.kill.assert_called_once_with()
        done.terminate.assert_not_called()
        self.assertEqual(paster._procs, [])

    def test_release_all_tries_every_paste_and_reports_a_failure(self):
        """CodeRabbit on PR #60: one stuck paste must not stop the rest or hide the failure."""
        broken, live = _proc(), _proc()
        broken.terminate.side_effect = OSError("denied")
        paster = WlCopyPaster(popen=mock.Mock(side_effect=[broken, live]))
        paster.paste_text("a")
        paster.paste_text("b")
        with self.assertRaises(RuntimeError):
            paster.release_all()
        live.terminate.assert_called_once_with()
        self.assertEqual(paster._procs, [broken])

    def test_a_failed_write_stops_the_child_instead_of_leaving_it_untracked(self):
        """CodeRabbit on PR #60: a live child after a failed transfer must not publish later."""
        proc = _proc()
        proc.stdin.write.side_effect = BrokenPipeError("pipe")
        paster = WlCopyPaster(popen=mock.Mock(return_value=proc))
        self.assertIsNone(paster.paste_text("secret"))
        proc.terminate.assert_called_once_with()
        self.assertEqual(paster._procs, [])

    def test_release_kills_a_process_that_ignores_terminate(self):
        proc = _proc()
        proc.wait.side_effect = [subprocess.TimeoutExpired("wl-copy", 2), 0]
        paster = WlCopyPaster(popen=mock.Mock(return_value=proc))
        self.assertEqual(paster.release(proc), OWNED_RELEASED)
        proc.kill.assert_called_once_with()

    def test_finished_processes_are_reaped_on_the_next_paste(self):
        old, new = _proc(), _proc()
        paster = WlCopyPaster(popen=mock.Mock(side_effect=[old, new]))
        paster.paste_text("a")
        old.poll.return_value = 0  # replaced by another copy, exited
        paster.paste_text("b")
        self.assertEqual(paster._procs, [new])

    def test_default_popen_is_subprocess(self):
        with mock.patch("clipvault.wl_copy.subprocess.Popen") as popen:
            WlCopyPaster().paste_text("x")
        popen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
