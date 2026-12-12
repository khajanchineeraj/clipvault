"""Old app-lock files are deleted on start (CV-27)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import lock_cleanup


class TestLockCleanup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.legacy = self.home / ".config" / "clipvault"
        self.xdg = self.home / "xdg" / "clipvault"
        self.legacy.mkdir(parents=True)
        self.xdg.mkdir(parents=True)
        self._home = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        self._home.start()

    def tearDown(self):
        self._home.stop()
        self.tmp.cleanup()

    def test_deletes_lock_json_in_xdg_and_legacy_folders(self):
        """A leftover lock.json kept the app locked after an upgrade; it must go."""
        (self.xdg / "lock.json").write_text('{"enabled": true}')
        (self.legacy / "lock.json").write_text('{"enabled": true}')
        (self.xdg / ".lock.json.abc.tmp").write_text("{}")
        removed = lock_cleanup.remove_leftover_lock_files(self.xdg)
        self.assertEqual(
            removed,
            [
                self.xdg / "lock.json",
                self.xdg / ".lock.json.abc.tmp",
                self.legacy / "lock.json",
            ],
        )
        self.assertFalse((self.xdg / "lock.json").exists())
        self.assertFalse((self.xdg / ".lock.json.abc.tmp").exists())
        self.assertFalse((self.legacy / "lock.json").exists())

    def test_keeps_other_files(self):
        (self.legacy / "config.json").write_text("{}")
        (self.legacy / ".config.json.lock").write_text("")
        (self.legacy / "lock.json.bak").write_text("{}")
        self.assertEqual(lock_cleanup.remove_leftover_lock_files(self.legacy), [])
        self.assertTrue((self.legacy / "config.json").exists())
        self.assertTrue((self.legacy / ".config.json.lock").exists())
        self.assertTrue((self.legacy / "lock.json.bak").exists())

    def test_nothing_to_do_without_lock_files_or_folders(self):
        self.assertEqual(lock_cleanup.remove_leftover_lock_files(self.home / "missing"), [])

    def test_default_folder_is_the_xdg_config_dir(self):
        (self.xdg / "lock.json").write_text("{}")
        with mock.patch.object(lock_cleanup.paths, "config_dir", return_value=self.xdg):
            self.assertEqual(lock_cleanup.leftover_lock_files(), [self.xdg / "lock.json"])

    def test_legacy_folder_checked_once_when_it_is_the_config_dir(self):
        (self.legacy / "lock.json").write_text("{}")
        self.assertEqual(lock_cleanup.leftover_lock_files(self.legacy), [self.legacy / "lock.json"])

    def test_dangling_symlink_is_removed(self):
        (self.legacy / "lock.json").symlink_to(self.home / "gone.json")
        self.assertEqual(
            lock_cleanup.remove_leftover_lock_files(self.legacy), [self.legacy / "lock.json"]
        )
        self.assertFalse((self.legacy / "lock.json").is_symlink())

    def test_undeletable_file_is_logged_and_skipped(self):
        (self.legacy / "lock.json").write_text("{}")
        with (
            mock.patch.object(Path, "unlink", side_effect=PermissionError("denied")),
            self.assertLogs("clipvault.lock_cleanup", level="WARNING") as logs,
        ):
            self.assertEqual(lock_cleanup.remove_leftover_lock_files(self.legacy), [])
        self.assertIn("Could not delete old app-lock file", logs.output[0])

    def test_file_gone_before_delete_is_skipped(self):
        (self.legacy / "lock.json").write_text("{}")
        with mock.patch.object(Path, "unlink", side_effect=FileNotFoundError):
            self.assertEqual(lock_cleanup.remove_leftover_lock_files(self.legacy), [])


if __name__ == "__main__":
    unittest.main()
