"""Tests for auto-clear of sensitive clipboard content."""

import time
import unittest

from clipvault.autoclear import AutoClearManager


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


if __name__ == "__main__":
    unittest.main()
