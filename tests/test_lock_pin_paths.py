"""PIN lock edge paths: re-enable, disable, persistence, empty unlock."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from clipvault.lock import LockManager


class TestLockPinPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)
        self.lock = LockManager(config_dir=self.cfg)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reenable_with_new_pin(self):
        self.lock.enable_lock(use_system_auth=False, pin="abcd")
        self.lock.unlock("abcd")
        self.assertEqual(self.lock.disable_lock("abcd"), (True, ""))
        self.lock.enable_lock(use_system_auth=False, pin="newpin1")
        ok, _ = self.lock.unlock("newpin1")
        self.assertTrue(ok)
        self.lock.lock()
        ok2, _ = self.lock.unlock("abcd")
        self.assertFalse(ok2)

    def test_disable_lock_clears_state(self):
        self.lock.enable_lock(use_system_auth=False, pin="abcd")
        self.assertEqual(self.lock.disable_lock("abcd"), (True, ""))
        self.assertFalse(self.lock.lock_enabled)
        self.assertFalse(self.lock.is_locked)
        self.assertIsNone(self.lock.pin_hash)

    def test_persist_across_instances(self):
        self.lock.enable_lock(use_system_auth=False, pin="persist1")
        again = LockManager(config_dir=self.cfg)
        self.assertTrue(again.lock_enabled)
        ok, msg = again.unlock("persist1")
        self.assertTrue(ok, msg)

    def test_empty_pin_rejected_on_enable(self):
        with self.assertRaises(ValueError):
            self.lock.enable_lock(use_system_auth=False, pin="")

    def test_unlock_when_disabled_succeeds(self):
        ok, msg = self.lock.unlock("anything")
        self.assertTrue(ok)
        self.assertEqual(msg, "")

    def test_lock_when_enabled(self):
        self.lock.enable_lock(use_system_auth=False, pin="abcd")
        self.lock.unlock("abcd")
        self.assertFalse(self.lock.is_locked)
        self.lock.lock()
        self.assertTrue(self.lock.is_locked)


if __name__ == "__main__":
    unittest.main()
