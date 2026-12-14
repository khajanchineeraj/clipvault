"""Tests for auto-clear of sensitive clipboard content."""

import time
import unittest

from clipvault.autoclear import (
    OWNED_CLEARED,
    OWNED_LOST,
    OWNED_RELEASED,
    AutoClearManager,
)


class TestAutoClearManager(unittest.TestCase):
    """Test AutoClearManager timer and same-item logic."""

    def setUp(self):
        self.cleared = []
        self.countdowns = []
        self.current_hash = "abc123"

        self.mgr = AutoClearManager(
            timeout_seconds=2,
            get_clipboard_hash=lambda: self.current_hash,
            clear_clipboard=lambda: self.cleared.append(True),
            on_countdown=lambda s: self.countdowns.append(s),
            on_cleared=lambda: None,
        )

    def tearDown(self):
        self.mgr.cancel()

    def test_hash_text_deterministic(self):
        h1 = AutoClearManager.hash_text("secret")
        h2 = AutoClearManager.hash_text("secret")
        self.assertEqual(h1, h2)
        self.assertNotEqual(h1, AutoClearManager.hash_text("other"))

    def test_should_clear_same_item(self):
        self.assertTrue(self.mgr.should_clear_same_item("abc", "abc"))
        self.assertFalse(self.mgr.should_clear_same_item("abc", "xyz"))
        self.assertFalse(self.mgr.should_clear_same_item("abc", None))

    def test_disabled_timeout_does_not_schedule(self):
        self.mgr.set_timeout(0)
        self.mgr.schedule("abc123")
        self.assertFalse(self.mgr.is_active())

    def test_schedule_and_clear_same_item(self):
        self.mgr.set_timeout(1)
        self.mgr.schedule("abc123")
        self.assertTrue(self.mgr.is_active())
        time.sleep(1.3)
        self.assertEqual(len(self.cleared), 1)
        self.assertFalse(self.mgr.is_active())

    def test_skip_clear_if_clipboard_changed(self):
        self.mgr.set_timeout(1)
        self.mgr.schedule("abc123")
        # User copied something else
        self.current_hash = "different"
        time.sleep(1.3)
        self.assertEqual(len(self.cleared), 0)

    def test_cancel_prevents_clear(self):
        self.mgr.set_timeout(1)
        self.mgr.schedule("abc123")
        self.mgr.cancel()
        time.sleep(1.3)
        self.assertEqual(len(self.cleared), 0)

    def test_reschedule_replaces_previous(self):
        self.mgr.set_timeout(2)
        self.mgr.schedule("first")
        self.mgr.schedule("abc123")  # replaces
        self.current_hash = "abc123"
        time.sleep(2.3)
        self.assertEqual(len(self.cleared), 1)

    def test_countdown_callback(self):
        self.mgr.set_timeout(2)
        self.mgr.schedule("abc123")
        time.sleep(0.2)
        # Initial countdown should have fired
        self.assertTrue(len(self.countdowns) >= 1)
        self.assertEqual(self.countdowns[0], 2)
        self.mgr.cancel()


class TestOwnedPasteClear(unittest.TestCase):
    """CV-28: a paste ClipVault made is cleared through ownership, never by a
    separate read-then-clear that could wipe a newer copy."""

    def setUp(self):
        self.cleared = []
        self.reported = []
        self.reads = []
        self.current_hash = "target"
        self.owner_result = OWNED_LOST
        self.owners = []

        def read():
            self.reads.append(True)
            return self.current_hash

        def clear_if_owned(owner):
            self.owners.append(owner)
            if isinstance(self.owner_result, Exception):
                raise self.owner_result
            return self.owner_result

        self.mgr = AutoClearManager(
            timeout_seconds=30,
            get_clipboard_hash=read,
            clear_clipboard=lambda: self.cleared.append(True),
            on_cleared=lambda: self.reported.append(True),
            clear_if_owned=clear_if_owned,
        )

    def tearDown(self):
        self.mgr.cancel()

    def _expire(self, content_hash="target", owner="paste-1"):
        self.mgr.schedule(content_hash, owner=owner)
        self.mgr._timer.cancel()  # fire by hand, not after 30 s
        self.mgr._fire()

    def test_lost_ownership_never_clears_even_with_matching_content(self):
        """Another app copied since our paste: its copy must survive."""
        self.owner_result = OWNED_LOST
        self._expire()
        self.assertEqual(self.owners, ["paste-1"])
        self.assertEqual(self.cleared, [])
        self.assertEqual(self.reads, [])
        self.assertEqual(self.reported, [])

    def test_owner_cleared_needs_no_read_or_clear(self):
        self.owner_result = OWNED_CLEARED
        self._expire()
        self.assertEqual(self.reads, [])
        self.assertEqual(self.cleared, [])
        self.assertEqual(self.reported, [True])

    def test_released_and_gone_is_reported_cleared(self):
        self.owner_result = OWNED_RELEASED
        self.current_hash = None  # nothing left on the clipboard
        self._expire()
        self.assertEqual(self.cleared, [])
        self.assertEqual(self.reported, [True])

    def test_released_but_other_content_is_left_alone(self):
        self.owner_result = OWNED_RELEASED
        self.current_hash = "someone-else"
        self._expire()
        self.assertEqual(self.cleared, [])

    def test_released_but_still_present_is_cleared(self):
        """A clipboard manager kept a copy after we stopped serving it."""
        self.owner_result = OWNED_RELEASED
        self._expire()
        self.assertEqual(self.cleared, [True])
        self.assertEqual(self.reported, [True])

    def test_unknown_or_failing_owner_check_falls_back_to_content_check(self):
        for result in (None, RuntimeError("boom")):
            with self.subTest(result=result):
                self.cleared.clear()
                self.owner_result = result
                self._expire()
                self.assertEqual(self.cleared, [True])

    def test_without_owner_uses_content_check(self):
        self._expire(owner=None)
        self.assertEqual(self.owners, [])
        self.assertEqual(self.cleared, [True])

    def test_read_failure_after_release_skips(self):
        self.owner_result = OWNED_RELEASED

        def broken():
            raise OSError("no clipboard")

        self.mgr.get_clipboard_hash = broken
        self._expire()
        self.assertEqual(self.cleared, [])
        self.assertEqual(self.reported, [])


class TestClipboardChangeNotice(unittest.TestCase):
    """CV-28: a capture of other content cancels the pending clear."""

    def setUp(self):
        self.mgr = AutoClearManager(timeout_seconds=30)

    def tearDown(self):
        self.mgr.cancel()

    def test_other_content_cancels(self):
        self.mgr.schedule("secret", owner="paste")
        self.mgr.notice_clipboard_change("newer-copy")
        self.assertFalse(self.mgr.is_active())

    def test_same_content_keeps_the_timer(self):
        self.mgr.schedule("secret")
        self.mgr.notice_clipboard_change("secret")
        self.assertTrue(self.mgr.is_active())

    def test_nothing_pending_is_a_no_op(self):
        self.mgr.notice_clipboard_change("anything")
        self.assertFalse(self.mgr.is_active())


class TestStaleCaptureAndCountdownReset(unittest.TestCase):
    """CodeRabbit on PR #60: a capture read before our paste must not cancel its
    clear while our paste still owns the clipboard, and a cancel resets the hint."""

    def setUp(self):
        self.countdowns = []
        self.owned = True
        self.checked = []

        def still_owned(owner):
            self.checked.append(owner)
            if isinstance(self.owned, Exception):
                raise self.owned
            return self.owned

        self.mgr = AutoClearManager(
            timeout_seconds=30,
            on_countdown=self.countdowns.append,
            still_owned=still_owned,
        )

    def tearDown(self):
        self.mgr.cancel()

    def test_stale_capture_keeps_the_clear_while_we_own_the_clipboard(self):
        self.mgr.schedule("secret", owner="paste")
        self.mgr.notice_clipboard_change("older-content")
        self.assertTrue(self.mgr.is_active())
        self.assertEqual(self.checked, ["paste"])
        self.assertEqual(self.countdowns, [30])  # no reset

    def test_capture_after_losing_ownership_cancels_and_resets_the_hint(self):
        self.owned = False
        self.mgr.schedule("secret", owner="paste")
        self.mgr.notice_clipboard_change("newer-copy")
        self.assertFalse(self.mgr.is_active())
        self.assertEqual(self.countdowns, [30, 0])

    def test_unknown_or_failing_ownership_check_cancels(self):
        for owned in (None, RuntimeError("boom")):
            with self.subTest(owned=owned):
                self.owned = owned
                self.mgr.schedule("secret", owner="paste")
                self.mgr.notice_clipboard_change("newer-copy")
                self.assertFalse(self.mgr.is_active())

    def test_capture_of_another_apps_copy_cancels_without_asking(self):
        self.mgr.schedule("secret")  # no owner: another app copied it
        self.mgr.notice_clipboard_change("newer-copy")
        self.assertFalse(self.mgr.is_active())
        self.assertEqual(self.checked, [])
        self.assertEqual(self.countdowns, [30, 0])

    def test_owned_paste_without_ownership_hook_cancels(self):
        mgr = AutoClearManager(timeout_seconds=30)
        mgr.schedule("secret", owner="paste")
        mgr.notice_clipboard_change("newer-copy")
        self.assertFalse(mgr.is_active())

    def test_a_reschedule_during_the_check_is_not_cancelled(self):
        def still_owned(owner):
            self.mgr.schedule("next-secret", owner="paste-2")
            return False

        self.mgr.still_owned = still_owned
        self.mgr.schedule("secret", owner="paste-1")
        self.mgr.notice_clipboard_change("newer-copy")
        self.assertTrue(self.mgr.is_active())

    def test_a_cancel_during_the_check_stays_cancelled(self):
        def still_owned(owner):
            self.mgr.cancel()
            return False

        self.mgr.still_owned = still_owned
        self.mgr.schedule("secret", owner="paste")
        self.mgr.notice_clipboard_change("newer-copy")
        self.assertFalse(self.mgr.is_active())
        self.assertEqual(self.countdowns, [30])  # nothing pending: no extra reset


class TestScheduleGenerations(unittest.TestCase):
    """CodeRabbit's second review of PR #60: a check or a timer that started
    before a newer schedule must not cancel or take that newer clear."""

    def tearDown(self):
        self.mgr.cancel()

    def test_ownerless_reschedule_during_the_check_is_not_cancelled(self):
        """An image notice racing a newer sensitive text capture (both ownerless)."""
        self.mgr = AutoClearManager(timeout_seconds=30)
        self.mgr.schedule("text-a")
        real_lock = self.mgr._lock
        mgr = self.mgr

        class _ReplaceOnSecondEntry:
            entries = 0

            def __enter__(self):
                type(self).entries += 1
                if type(self).entries == 2:
                    mgr._lock = real_lock
                    mgr.schedule("text-c")  # newer capture lands between the checks
                return real_lock.__enter__()

            def __exit__(self, *exc):
                return real_lock.__exit__(*exc)

        self.mgr._lock = _ReplaceOnSecondEntry()
        self.mgr.notice_clipboard_change("image-b")
        self.mgr._lock = real_lock
        self.assertTrue(self.mgr.is_active())
        self.assertEqual(self.mgr._target_hash, "text-c")

    def test_a_timer_that_fired_for_an_older_schedule_does_nothing(self):
        cleared = []
        self.mgr = AutoClearManager(
            timeout_seconds=30,
            get_clipboard_hash=lambda: "paste-2",
            clear_clipboard=lambda: cleared.append(True),
        )
        self.mgr.schedule("paste-1")
        old = self.mgr._generation
        self.mgr.schedule("paste-2")
        self.mgr._fire(generation=old)  # the old timer was already running
        self.assertEqual(cleared, [])
        self.assertTrue(self.mgr.is_active())
        self.assertEqual(self.mgr._target_hash, "paste-2")

    def test_stale_capture_does_not_replace_the_clear_of_our_live_paste(self):
        """A sensitive capture read before our paste would schedule without an owner."""
        self.mgr = AutoClearManager(timeout_seconds=30, still_owned=lambda owner: True)
        self.mgr.schedule("our-paste", owner="proc")
        self.mgr.schedule("stale-capture")
        self.assertEqual(self.mgr._target_hash, "our-paste")
        self.assertEqual(self.mgr._owner, "proc")

    def test_capture_replaces_the_clear_once_our_paste_is_gone(self):
        self.mgr = AutoClearManager(timeout_seconds=30, still_owned=lambda owner: False)
        self.mgr.schedule("our-paste", owner="proc")
        self.mgr.schedule("new-secret")
        self.assertEqual(self.mgr._target_hash, "new-secret")
        self.assertIsNone(self.mgr._owner)

    def test_a_paste_scheduled_during_the_ownership_check_survives(self):
        """CodeRabbit's third review: re-decide against the newer paste, not replace it."""
        checked = []

        def still_owned(owner):
            checked.append(owner)
            if owner == "proc-1":
                self.mgr.schedule("paste-2", owner="proc-2")  # our next paste lands now
            return True

        self.mgr = AutoClearManager(timeout_seconds=30, still_owned=still_owned)
        self.mgr.schedule("paste-1", owner="proc-1")
        self.mgr.schedule("capture")
        self.assertEqual(checked, ["proc-1", "proc-2"])
        self.assertEqual(self.mgr._target_hash, "paste-2")
        self.assertEqual(self.mgr._owner, "proc-2")


if __name__ == "__main__":
    unittest.main()
