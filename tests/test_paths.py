"""Unit tests for PID file / XDG helpers (no display required)."""

from __future__ import annotations

import errno
import fcntl
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from clipvault import paths


class TestPidFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runtime = Path(self.tmp.name) / "run"
        self.runtime.mkdir()
        self.env = {
            "XDG_RUNTIME_DIR": str(self.runtime),
            "XDG_DATA_HOME": str(Path(self.tmp.name) / "data"),
            "XDG_CONFIG_HOME": str(Path(self.tmp.name) / "config"),
            "HOME": str(Path(self.tmp.name) / "home"),
        }
        Path(self.env["HOME"]).mkdir()

    def test_write_pid_atomic_mode_0600(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            path = paths.write_pid_file()
            self.assertEqual(path, self.runtime / "clipvault.pid")
            self.assertTrue(path.exists())
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)
            self.assertEqual(paths.read_pid_file(path), os.getpid())
            self.assertFalse(path.with_suffix(path.suffix + ".tmp").exists())

    def test_claim_rejects_live_pid(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            paths.write_pid_file(pid=os.getpid())
            # Simulate another process seeing our live PID
            with mock.patch("clipvault.paths.os.getpid", return_value=os.getpid() + 99999):
                ok, msg = paths.claim_pid_file()
            self.assertFalse(ok)
            self.assertIn("already running", msg)

    def test_claim_replaces_stale_pid(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            stale = self.runtime / "clipvault.pid"
            stale.write_text("1\n", encoding="utf-8")  # PID 1 may be alive; force dead check
            with mock.patch("clipvault.paths.pid_is_alive", return_value=False):
                ok, msg = paths.claim_pid_file()
            self.assertTrue(ok)
            self.assertEqual(paths.read_pid_file(), os.getpid())

    def test_glib_has_no_getpid(self):
        # Regression guard for the 0.2.5 crash
        import gi

        gi.require_version("GLib", "2.0")
        from gi.repository import GLib

        self.assertFalse(hasattr(GLib, "getpid"))


class TestPidFileLock(unittest.TestCase):
    """CV-18: PID-file reads and writes/deletes run under one shared lock."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.target = self.dir / "clipvault.pid"
        self.legacy = self.dir / "legacy.pid"
        patcher = mock.patch("clipvault.paths.legacy_pid_file_path", return_value=self.legacy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _hold_lock(self):
        """Take the PID-file lock the way another process would."""
        fd = os.open(str(self.dir / "clipvault.pid.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def test_claim_waits_while_another_process_holds_the_lock(self):
        fd = self._hold_lock()
        results = []
        worker = threading.Thread(target=lambda: results.append(paths.claim_pid_file(self.target)))
        worker.start()
        try:
            worker.join(0.3)
            self.assertTrue(worker.is_alive(), "claim must wait for the PID-file lock")
            self.assertFalse(self.target.exists())
        finally:
            os.close(fd)
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertTrue(results[0][0])
        self.assertEqual(paths.read_pid_file(self.target), os.getpid())

    def test_remove_waits_while_another_process_holds_the_lock(self):
        self.target.write_text(f"{os.getpid()}\n", encoding="utf-8")
        fd = self._hold_lock()
        worker = threading.Thread(target=paths.remove_pid_file, args=(self.target,))
        worker.start()
        try:
            worker.join(0.3)
            self.assertTrue(worker.is_alive(), "cleanup must wait for the PID-file lock")
            self.assertTrue(self.target.exists())
        finally:
            os.close(fd)
        worker.join(5)
        self.assertFalse(self.target.exists())

    def test_daemon_cleanup_keeps_a_newer_daemons_pid_file(self):
        """A daemon's own cleanup must not delete the record of one that started since."""
        self.target.write_text("424242\n", encoding="utf-8")
        self.legacy.write_text("434343\n", encoding="utf-8")
        with mock.patch("clipvault.paths.pid_is_alive", return_value=True):
            paths.remove_pid_file(self.target)
        self.assertEqual(paths.read_pid_file(self.target), 424242)
        self.assertEqual(paths.read_pid_file(self.legacy), 434343)

    def test_cleanup_removes_own_dead_and_unreadable_pid_files(self):
        self.target.write_text(f"{os.getpid()}\n", encoding="utf-8")
        self.legacy.write_text("424242\n", encoding="utf-8")
        with mock.patch("clipvault.paths.pid_is_alive", return_value=False):
            paths.remove_pid_file(self.target)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.legacy.exists())

        self.target.write_text("not a pid", encoding="utf-8")
        paths.remove_pid_file(self.target)
        self.assertFalse(self.target.exists())
        paths.remove_pid_file(self.target)  # missing files are fine

    def test_lock_file_is_private_and_kept(self):
        with paths.pid_file_lock(self.target):
            pass
        lock = self.dir / "clipvault.pid.lock"
        self.assertTrue(lock.exists())
        self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o600)

    def test_lock_is_reentrant_in_one_thread(self):
        """A SIGTERM handler that cleans up during the claim must not deadlock."""
        self.target.write_text(f"{os.getpid()}\n", encoding="utf-8")

        def nested():
            with paths.pid_file_lock(self.target):
                paths.remove_pid_file(self.target)

        worker = threading.Thread(target=nested)
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertFalse(self.target.exists())
        # The lock is free again afterwards.
        fd = self._hold_lock()
        os.close(fd)

    def test_lock_creates_a_missing_runtime_dir(self):
        target = self.dir / "new" / "clipvault.pid"
        with paths.pid_file_lock(target):
            pass
        self.assertTrue((self.dir / "new" / "clipvault.pid.lock").exists())

    def test_lock_file_left_too_open_is_made_private(self):
        lock = self.dir / "clipvault.pid.lock"
        lock.write_text("", encoding="utf-8")
        os.chmod(lock, 0o644)
        with paths.pid_file_lock(self.target):
            pass
        self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o600)

    def test_lock_does_not_follow_a_symlinked_lock_file(self):
        elsewhere = self.dir / "elsewhere"
        (self.dir / "clipvault.pid.lock").symlink_to(elsewhere)
        with self.assertLogs("clipvault.paths", level="WARNING"):
            ok, _ = paths.claim_pid_file(self.target)
        self.assertTrue(ok)
        self.assertFalse(elsewhere.exists(), "the lock must not create the symlink's target")
        self.assertEqual(paths.read_pid_file(self.target), os.getpid())

    def test_claim_and_cleanup_still_work_when_the_lock_cannot_be_opened(self):
        (self.dir / "clipvault.pid.lock").mkdir()  # opening it fails
        with self.assertLogs("clipvault.paths", level="WARNING"):
            ok, _ = paths.claim_pid_file(self.target)
        self.assertTrue(ok)
        with self.assertLogs("clipvault.paths", level="WARNING"):
            paths.remove_pid_file(self.target)
        self.assertFalse(self.target.exists())

    def test_claim_and_cleanup_still_work_when_the_lock_cannot_be_taken(self):
        real_flock = fcntl.flock

        def refuse_exclusive(fd, op):
            if op == fcntl.LOCK_EX:
                raise OSError(errno.ENOLCK, "No locks available")
            return real_flock(fd, op)

        with mock.patch("fcntl.flock", side_effect=refuse_exclusive):
            with self.assertLogs("clipvault.paths", level="WARNING"):
                ok, _ = paths.claim_pid_file(self.target)
            self.assertTrue(ok)
            with self.assertLogs("clipvault.paths", level="WARNING"):
                paths.remove_pid_file(self.target)
        self.assertFalse(self.target.exists())


class TestRuntimeDirFallback(unittest.TestCase):
    """CV-18: the shared-/tmp fallback runtime dir must be a directory we own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for patcher in (
            mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": ""}),
            mock.patch("clipvault.paths.tempfile.gettempdir", return_value=str(self.dir)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_fallback_is_created_private(self):
        path = paths.runtime_dir()
        self.assertEqual(path, self.dir / f"clipvault-runtime-{os.getuid()}")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)

    def test_fallback_symlink_planted_by_someone_else_is_refused(self):
        planted = self.dir / "planted"
        planted.mkdir()
        (self.dir / f"clipvault-runtime-{os.getuid()}").symlink_to(planted)
        with self.assertRaises(RuntimeError):
            paths.runtime_dir()

    def test_fallback_owned_by_another_user_is_refused(self):
        (self.dir / "clipvault-runtime-4242").mkdir(mode=0o777)
        with mock.patch("clipvault.paths.os.getuid", return_value=4242):
            with self.assertRaises(RuntimeError):
                paths.runtime_dir()


if __name__ == "__main__":
    unittest.main()
