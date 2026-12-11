"""Tests for app lock functionality."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import clipvault.lock as lock_module
from clipvault.lock import LockManager


class TestLockDefaultPath(unittest.TestCase):
    """CV-15: the default lock file must follow XDG_CONFIG_HOME, not ~/.config."""

    def test_default_lock_file_honours_xdg_config_home(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as xdg:
            env = {"HOME": home, "XDG_CONFIG_HOME": xdg}
            with (
                mock.patch.dict(os.environ, env),
                mock.patch.object(Path, "home", return_value=Path(home)),
            ):
                lm = LockManager()
                lm.enable_lock(use_system_auth=False, pin="1234")
            self.assertEqual(lm.lock_file, Path(xdg) / "clipvault" / "lock.json")
            self.assertTrue(lm.lock_file.is_file())
            self.assertFalse((Path(home) / ".config" / "clipvault" / "lock.json").exists())


class TestLegacyLockCarryOver(unittest.TestCase):
    """CV-15 review: moving lock.json to XDG_CONFIG_HOME must not drop an enabled lock."""

    def setUp(self):
        self._home = tempfile.TemporaryDirectory()
        self._xdg = tempfile.TemporaryDirectory()
        self.home = Path(self._home.name)
        self.xdg = Path(self._xdg.name)
        self.legacy_dir = self.home / ".config" / "clipvault"
        self.legacy_dir.mkdir(parents=True)
        legacy = LockManager(config_dir=self.legacy_dir)
        legacy.enable_lock(use_system_auth=False, pin="2468")
        env = {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.xdg)}
        self._patches = [
            mock.patch.dict(os.environ, env),
            mock.patch.object(Path, "home", return_value=self.home),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._home.cleanup()
        self._xdg.cleanup()

    def test_enabled_legacy_lock_is_copied_and_stays_locked(self):
        lm = LockManager()
        new_file = self.xdg / "clipvault" / "lock.json"
        self.assertEqual(lm.lock_file, new_file)
        self.assertTrue(lm.lock_enabled)
        self.assertTrue(lm.is_locked)
        self.assertEqual(oct(new_file.stat().st_mode & 0o777), "0o600")
        self.assertEqual(new_file.read_bytes(), (self.legacy_dir / "lock.json").read_bytes())
        self.assertTrue(lm.unlock("2468")[0])

    def test_existing_xdg_lock_file_wins_over_legacy(self):
        (self.xdg / "clipvault").mkdir()
        (self.xdg / "clipvault" / "lock.json").write_text('{"enabled": false}')
        lm = LockManager()
        self.assertEqual(lm.lock_file, self.xdg / "clipvault" / "lock.json")
        self.assertFalse(lm.lock_enabled)

    def test_copy_failure_uses_legacy_lock_in_place(self):
        with mock.patch("clipvault.lock.os.fsync", side_effect=PermissionError("ro")):
            lm = LockManager()
        self.assertEqual(lm.lock_file, self.legacy_dir / "lock.json")
        self.assertTrue(lm.is_locked)
        self.assertFalse((self.xdg / "clipvault" / "lock.json").exists())

    def test_copy_failing_mid_write_leaves_no_partial_lock_file(self):
        """A copy that dies part-way must not leave a truncated lock.json that a
        later start reads as "no lock" (CodeRabbit on PR #49)."""
        real_fdopen = os.fdopen

        class _DiskFull:
            def __init__(self, f):
                self._f = f

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._f.close()

            def write(self, data):
                self._f.write(data[:5])
                self._f.flush()
                raise OSError(28, "No space left on device")

        def fdopen(fd, mode="r", *a, **k):
            f = real_fdopen(fd, mode, *a, **k)
            return _DiskFull(f) if "w" in mode else f

        with mock.patch("clipvault.lock.os.fdopen", side_effect=fdopen):
            first = LockManager()
        self.assertTrue(first.is_locked)
        self.assertEqual(list((self.xdg / "clipvault").iterdir()), [])
        second = LockManager()
        self.assertTrue(second.lock_enabled)
        self.assertTrue(second.is_locked)
        self.assertTrue(second.unlock("2468")[0])

    def test_failed_save_keeps_the_previous_lock_file(self):
        """A save that fails part-way leaves the old lock.json intact."""
        lm = LockManager(config_dir=self.legacy_dir)
        before = lm.lock_file.read_bytes()
        with mock.patch("clipvault.lock.os.fsync", side_effect=OSError("io")):
            lm.set_auto_lock_minutes(9)
        self.assertEqual(lm.lock_file.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.legacy_dir.iterdir()), ["lock.json"])
        self.assertTrue(LockManager(config_dir=self.legacy_dir).lock_enabled)

    def test_damaged_xdg_lock_is_replaced_by_readable_legacy_lock(self):
        (self.xdg / "clipvault").mkdir()
        (self.xdg / "clipvault" / "lock.json").write_text("{trunc")
        lm = LockManager()
        self.assertEqual(lm.lock_file, self.xdg / "clipvault" / "lock.json")
        self.assertFalse(lm.config_damaged)
        self.assertTrue(lm.is_locked)
        self.assertTrue(lm.unlock("2468")[0])

    def test_damaged_legacy_lock_without_xdg_file_fails_closed(self):
        (self.legacy_dir / "lock.json").write_text("{trunc")
        lm = LockManager()
        self.assertEqual(lm.lock_file, self.legacy_dir / "lock.json")
        self.assertTrue(lm.config_damaged)
        self.assertTrue(lm.is_locked)

    def test_damaged_xdg_and_legacy_locks_fail_closed_on_xdg_file(self):
        (self.legacy_dir / "lock.json").write_text("[]")
        (self.xdg / "clipvault").mkdir()
        (self.xdg / "clipvault" / "lock.json").write_text("")
        lm = LockManager()
        self.assertEqual(lm.lock_file, self.xdg / "clipvault" / "lock.json")
        self.assertTrue(lm.config_damaged)
        self.assertTrue(lm.is_locked)

    def test_saves_fsync_the_directory_after_the_swap(self):
        """CodeRabbit on PR #49: the rename itself must be durable too."""
        import stat

        real_fsync = os.fsync
        synced_dirs = []

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                synced_dirs.append(fd)
            return real_fsync(fd)

        lm = LockManager(config_dir=self.legacy_dir)
        with mock.patch("clipvault.lock.os.fsync", side_effect=fsync):
            lm.set_auto_lock_minutes(7)
        self.assertEqual(len(synced_dirs), 1)
        self.assertEqual(LockManager(config_dir=self.legacy_dir).auto_lock_minutes, 7)

    def test_directory_sync_failure_after_swap_keeps_the_new_file(self):
        lm = LockManager(config_dir=self.legacy_dir)
        with mock.patch("clipvault.lock._fsync_dir", side_effect=OSError("eio")):
            lm.set_auto_lock_minutes(8)
        self.assertEqual(sorted(p.name for p in self.legacy_dir.iterdir()), ["lock.json"])
        self.assertEqual(LockManager(config_dir=self.legacy_dir).auto_lock_minutes, 8)

    def test_directory_sync_failure_during_carry_over_keeps_xdg_file_in_charge(self):
        """CodeRabbit on PR #49: once the XDG copy is in place it must stay the
        file in use, so a later PIN change is not undone at the next start."""
        with mock.patch("clipvault.lock._fsync_dir", side_effect=OSError("eio")):
            lm = LockManager()
        self.assertEqual(lm.lock_file, self.xdg / "clipvault" / "lock.json")
        self.assertTrue(lm.unlock("2468")[0])
        self.assertEqual(lm.disable_lock("2468"), (True, ""))
        lm.enable_lock(use_system_auth=False, pin="1357")
        again = LockManager()
        self.assertEqual(again.lock_file, self.xdg / "clipvault" / "lock.json")
        self.assertTrue(again.unlock("1357")[0])

    def test_no_legacy_lock_uses_xdg_dir_unlocked(self):
        (self.legacy_dir / "lock.json").unlink()
        lm = LockManager()
        self.assertEqual(lm.lock_file, self.xdg / "clipvault" / "lock.json")
        self.assertFalse(lm.lock_enabled)
        self.assertFalse(lm.lock_file.exists())


class TestForgottenPinRecoveryFiles(unittest.TestCase):
    """CV-20 (CodeRabbit on #54): with XDG_CONFIG_HOME elsewhere, a leftover
    ~/.config/clipvault/lock.json is copied back at start, so it must be named."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name) / "home"
        self.legacy = self.home / ".config" / "clipvault" / "lock.json"
        self.legacy.parent.mkdir(parents=True)
        patcher = mock.patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def test_default_location_names_one_file(self):
        self.legacy.write_text("{}")
        lm = LockManager(config_dir=self.legacy.parent)
        self.assertEqual(lm.recovery_files(), [self.legacy])

    def test_xdg_elsewhere_without_legacy_file_names_one_file(self):
        xdg = Path(self._tmp.name) / "xdg" / "clipvault"
        xdg.mkdir(parents=True)
        lm = LockManager(config_dir=xdg)
        self.assertEqual(lm.recovery_files(), [xdg / "lock.json"])

    def test_xdg_elsewhere_with_legacy_file_names_both(self):
        xdg = Path(self._tmp.name) / "xdg" / "clipvault"
        xdg.mkdir(parents=True)
        self.legacy.write_text("{}")
        lm = LockManager(config_dir=xdg)
        self.assertEqual(lm.recovery_files(), [xdg / "lock.json", self.legacy])


class TestDamagedLockFileFailsClosed(unittest.TestCase):
    """CV-15: a damaged lock.json keeps ClipVault locked; it never turns the lock off."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.file = self.dir / "lock.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _assert_fails_closed(self, lm):
        self.assertTrue(lm.config_damaged)
        self.assertTrue(lm.lock_enabled)
        self.assertTrue(lm.is_locked)
        self.assertFalse(lm.get_lock_status()["use_system_auth"])
        self.assertEqual(
            lm.unlock("1234")[1],
            "Lock settings are damaged. Turn the lock off below, then set a new PIN in Preferences.",
        )
        for pin in ("", "1234", "anything"):
            self.assertEqual(lm.unlock(pin), (False, lock_module.DAMAGED_MESSAGE))
        self.assertEqual(lm.failed_attempts, 0)
        self.assertTrue(lm.is_locked)

    def test_truncated_json_fails_closed(self):
        LockManager(config_dir=self.dir).enable_lock(use_system_auth=False, pin="1234")
        self.file.write_bytes(self.file.read_bytes()[:10])
        self._assert_fails_closed(LockManager(config_dir=self.dir))

    def test_empty_file_fails_closed(self):
        self.file.write_text("")
        self._assert_fails_closed(LockManager(config_dir=self.dir))

    def test_non_object_json_fails_closed(self):
        self.file.write_text('"enabled"')
        self._assert_fails_closed(LockManager(config_dir=self.dir))

    def test_damaged_system_auth_file_does_not_try_pam(self):
        LockManager(config_dir=self.dir)  # dir exists
        self.file.write_text('{"enabled": true, "use_system_auth": tru')
        lm = LockManager(config_dir=self.dir)
        with mock.patch.object(lm, "_verify_system_auth", return_value=True) as pam:
            self.assertEqual(lm.unlock("pw"), (False, lock_module.DAMAGED_MESSAGE))
        pam.assert_not_called()
        self.assertFalse(lm.get_lock_status()["use_system_auth"])

    def test_deeply_nested_json_fails_closed_instead_of_crashing(self):
        """CodeRabbit on PR #49: RecursionError from the decoder must not stop startup."""
        self.file.write_bytes(b'{"x":' * 100_000 + b"0" + b"}" * 100_000)
        # Whether this input raises RecursionError depends on the Python build and
        # stack size (CI's 3.14 decodes it), so raise it here on every version.
        too_deep = RecursionError("maximum recursion depth exceeded while decoding")
        with mock.patch("clipvault.lock.json.loads", side_effect=too_deep):
            lm = LockManager(config_dir=self.dir)
        self._assert_fails_closed(lm)

    def test_settings_change_while_damaged_keeps_the_damaged_file(self):
        """CodeRabbit on PR #49: an auto-lock change must not save the locked
        placeholder over the damaged file and hide the recovery message."""
        self.file.write_text("{bad")
        lm = LockManager(config_dir=self.dir)
        lm.set_auto_lock_minutes(9)
        self.assertEqual(self.file.read_text(), "{bad")
        self._assert_fails_closed(LockManager(config_dir=self.dir))

    def test_unreadable_file_fails_closed(self):
        self.file.write_text('{"enabled": false}')
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
            lm = LockManager(config_dir=self.dir)
        self._assert_fails_closed(lm)

    def test_turning_the_lock_off_or_setting_a_new_pin_recovers(self):
        self.file.write_text("{bad")
        lm = LockManager(config_dir=self.dir)
        self.assertTrue(lm.reset_damaged_lock())
        self.assertFalse(lm.config_damaged)
        self.assertEqual(lm.unlock("x"), (True, ""))
        lm.enable_lock(use_system_auth=False, pin="5678")
        again = LockManager(config_dir=self.dir)
        self.assertFalse(again.config_damaged)
        self.assertTrue(again.unlock("5678")[0])

    def test_new_pin_clears_damage_without_disabling_first(self):
        self.file.write_text("{bad")
        lm = LockManager(config_dir=self.dir)
        lm.enable_lock(use_system_auth=False, pin="5678")
        self.assertFalse(lm.config_damaged)
        self.assertTrue(lm.unlock("5678")[0])


class TestTurningLockOffNeedsCredential(unittest.TestCase):
    """CV-20: the lock can only be turned off or re-keyed with the current credential."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.lm = LockManager(config_dir=self.dir)
        self.lm.enable_lock(use_system_auth=False, pin="1234")

    def tearDown(self):
        self._tmp.cleanup()

    def _assert_still_on(self):
        self.assertTrue(self.lm.lock_enabled)
        self.assertIsNotNone(self.lm.pin_hash)
        again = LockManager(config_dir=self.dir)
        self.assertTrue(again.lock_enabled)
        self.assertTrue(again.unlock("1234")[0])

    def test_wrong_or_empty_pin_keeps_the_lock_on(self):
        for wrong in ("", "0000", "12345"):
            ok, msg = self.lm.disable_lock(wrong)
            self.assertFalse(ok)
            self.assertTrue(msg.startswith("Incorrect credential."), msg)
        self._assert_still_on()

    def test_wrong_pins_count_toward_the_lockout(self):
        for _ in range(LockManager.MAX_ATTEMPTS):
            self.lm.disable_lock("0000")
        ok, msg = self.lm.disable_lock("1234")
        self.assertFalse(ok)
        self.assertTrue(msg.startswith("Too many failed attempts."), msg)
        self.assertEqual(self.lm.unlock("1234")[1], msg)
        self._assert_still_on()

    def test_correct_pin_turns_the_lock_off_and_saves_it(self):
        self.lm.disable_lock("0000")
        self.assertEqual(self.lm.disable_lock("1234"), (True, ""))
        self.assertFalse(self.lm.lock_enabled)
        self.assertFalse(self.lm.is_locked)
        self.assertIsNone(self.lm.pin_hash)
        self.assertEqual(self.lm.failed_attempts, 0)
        self.assertFalse(LockManager(config_dir=self.dir).lock_enabled)

    def test_turning_off_does_not_unlock_or_record_an_unlock(self):
        self.lm.last_unlock_time = 0
        self.assertFalse(self.lm.disable_lock("0000")[0])
        self.assertTrue(self.lm.is_locked)
        self.assertEqual(self.lm.last_unlock_time, 0)

    def test_system_password_lock_needs_the_password(self):
        with mock.patch.object(self.lm, "_verify_system_auth", return_value=False) as auth:
            self.lm.use_system_auth = True
            self.assertFalse(self.lm.disable_lock("secret")[0])
            auth.assert_called_once_with("secret")
        self.assertTrue(self.lm.lock_enabled)
        with mock.patch.object(self.lm, "_verify_system_auth", return_value=True):
            self.assertEqual(self.lm.disable_lock("secret"), (True, ""))
        self.assertFalse(self.lm.lock_enabled)

    def test_turning_off_an_unset_lock_needs_nothing(self):
        lm = LockManager(config_dir=self.dir / "fresh")
        (self.dir / "fresh").mkdir()
        self.assertEqual(lm.disable_lock(""), (True, ""))
        self.assertFalse(lm.lock_enabled)

    def test_new_pin_while_on_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "current PIN"):
            self.lm.enable_lock(use_system_auth=False, pin="9999")
        self.lm.lock()
        self.assertFalse(self.lm.unlock("9999")[0])
        self._assert_still_on()

    def test_reset_is_refused_for_a_working_lock(self):
        self.assertFalse(self.lm.reset_damaged_lock())
        self._assert_still_on()

    def test_damaged_lock_refuses_every_pin_but_can_be_reset(self):
        (self.dir / "lock.json").write_text("{bad")
        lm = LockManager(config_dir=self.dir)
        self.assertEqual(lm.disable_lock("1234"), (False, lock_module.DAMAGED_MESSAGE))
        self.assertTrue(lm.lock_enabled)
        self.assertEqual((self.dir / "lock.json").read_text(), "{bad")
        self.assertTrue(lm.reset_damaged_lock())
        self.assertFalse(lm.lock_enabled)
        self.assertFalse(lm.is_locked)
        self.assertFalse(lm.config_damaged)
        again = LockManager(config_dir=self.dir)
        self.assertFalse(again.config_damaged)
        self.assertFalse(again.lock_enabled)


class TestLockStateListeners(unittest.TestCase):
    """CV-25: every lock-state change calls the listeners (the tray rebuilds its snapshot)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.lm = LockManager(config_dir=self.dir)
        self.calls = []
        self.lm.add_listener(lambda: self.calls.append(self.lm.is_locked))

    def tearDown(self):
        self._tmp.cleanup()

    def test_turning_the_lock_on_notifies_locked(self):
        self.lm.enable_lock(use_system_auth=False, pin="1234")
        self.assertEqual(self.calls, [True])

    def test_unlock_and_lock_notify_each_change(self):
        self.lm.enable_lock(use_system_auth=False, pin="1234")
        self.lm.unlock("1234")
        self.lm.lock()
        self.assertEqual(self.calls, [True, False, True])

    def test_lock_while_already_locked_does_not_notify(self):
        self.lm.enable_lock(use_system_auth=False, pin="1234")
        self.lm.lock()
        self.assertEqual(self.calls, [True])

    def test_lock_with_the_lock_off_does_not_notify(self):
        self.lm.lock()
        self.assertEqual(self.calls, [])

    def test_wrong_credential_does_not_notify(self):
        self.lm.enable_lock(use_system_auth=False, pin="1234")
        self.lm.unlock("0000")
        self.lm.disable_lock("0000")
        self.assertEqual(self.calls, [True])

    def test_auto_lock_notifies(self):
        self.lm.enable_lock(use_system_auth=False, pin="1234")
        self.lm.unlock("1234")
        self.lm.auto_lock_minutes = 1
        self.lm.last_unlock_time = time.time() - 61
        self.lm.check_auto_lock()
        self.assertEqual(self.calls, [True, False, True])

    def test_turning_the_lock_off_notifies_unlocked(self):
        self.lm.enable_lock(use_system_auth=False, pin="1234")
        self.assertEqual(self.lm.disable_lock("1234"), (True, ""))
        self.assertEqual(self.calls, [True, False])

    def test_resetting_a_damaged_lock_notifies_unlocked(self):
        (self.dir / "lock.json").write_text("{not json")
        lm = LockManager(config_dir=self.dir)
        calls = []
        lm.add_listener(lambda: calls.append(lm.is_locked))
        self.assertTrue(lm.reset_damaged_lock())
        self.assertEqual(calls, [False])

    def test_a_failing_listener_is_logged_and_the_rest_still_run(self):
        def boom():
            raise RuntimeError("tray gone")

        lm = LockManager(config_dir=self.dir)
        calls = []
        lm.add_listener(boom)
        lm.add_listener(lambda: calls.append(lm.is_locked))
        with self.assertLogs("clipvault.lock", level="WARNING") as logs:
            lm.enable_lock(use_system_auth=False, pin="1234")
        self.assertEqual(calls, [True])
        self.assertTrue(lm.is_locked)
        self.assertIn("tray gone", "\n".join(logs.output))


class TestLockManager(unittest.TestCase):
    """Test LockManager functionality."""

    def setUp(self):
        """Set up test lock manager."""
        self.temp_dir = tempfile.mkdtemp()
        self.config_dir = Path(self.temp_dir)
        self.lock_mgr = LockManager(config_dir=self.config_dir)

    def tearDown(self):
        """Clean up test directory."""
        import shutil

        shutil.rmtree(self.temp_dir)

    def test_initial_state(self):
        """Test initial lock state."""
        self.assertFalse(self.lock_mgr.lock_enabled)
        self.assertFalse(self.lock_mgr.is_locked)
        self.assertIsNone(self.lock_mgr.pin_hash)

    def test_enable_lock_with_pin(self):
        """Test enabling lock with PIN."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")

        self.assertTrue(self.lock_mgr.lock_enabled)
        self.assertTrue(self.lock_mgr.is_locked)
        self.assertIsNotNone(self.lock_mgr.pin_hash)
        self.assertFalse(self.lock_mgr.use_system_auth)

    def test_pin_too_short(self):
        """Test that short PINs are rejected."""
        with self.assertRaises(ValueError):
            self.lock_mgr.enable_lock(use_system_auth=False, pin="123")

    def test_pin_verification(self):
        """Test PIN verification."""
        pin = "mySecurePin123"
        self.lock_mgr.enable_lock(use_system_auth=False, pin=pin)

        # Correct PIN
        success, msg = self.lock_mgr.unlock(pin)
        self.assertTrue(success)
        self.assertEqual(msg, "")
        self.assertFalse(self.lock_mgr.is_locked)

    def test_incorrect_pin(self):
        """Test incorrect PIN."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")

        success, msg = self.lock_mgr.unlock("wrong")
        self.assertFalse(success)
        self.assertTrue(self.lock_mgr.is_locked)
        self.assertIn("Incorrect", msg)

    def test_rate_limiting(self):
        """Test rate limiting after failed attempts."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")

        # Make MAX_ATTEMPTS failed attempts
        for _i in range(LockManager.MAX_ATTEMPTS):
            success, msg = self.lock_mgr.unlock("wrong")
            self.assertFalse(success)

        # Should be locked out now
        success, msg = self.lock_mgr.unlock("correct")  # Even correct PIN fails
        self.assertFalse(success)
        self.assertIn("Too many", msg)
        self.assertTrue(self.lock_mgr._is_locked_out())

    def test_lockout_expiry(self):
        """Test that lockout expires after timeout."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")

        # Trigger lockout
        for _i in range(LockManager.MAX_ATTEMPTS):
            self.lock_mgr.unlock("wrong")

        self.assertTrue(self.lock_mgr._is_locked_out())

        # Fake time passing by modifying lockout_until
        self.lock_mgr.lockout_until = time.time() - 1

        self.assertFalse(self.lock_mgr._is_locked_out())

        # Should be able to unlock now
        success, msg = self.lock_mgr.unlock("correct")
        self.assertTrue(success)

    def test_lockout_expiry_restores_full_attempt_budget(self):
        """After a lockout expires the user gets exactly MAX_ATTEMPTS new tries."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")
        for _i in range(LockManager.MAX_ATTEMPTS):
            self.lock_mgr.unlock("wrong")
        self.lock_mgr.lockout_until = time.time() - 1

        for _i in range(LockManager.MAX_ATTEMPTS - 1):
            self.lock_mgr.unlock("wrong")
        self.assertFalse(self.lock_mgr._is_locked_out())

        self.lock_mgr.unlock("wrong")
        self.assertTrue(self.lock_mgr._is_locked_out())

    def _fail_until_locked_out(self, now):
        with mock.patch("clipvault.lock.time.time", return_value=now):
            for _i in range(LockManager.MAX_ATTEMPTS):
                ok, msg = self.lock_mgr.unlock("wrong")
                self.assertFalse(ok)
        return msg

    def test_lockout_escalates_30s_2min_then_5min(self):
        """CV-15: lockouts grow 30 s -> 2 min -> 5 min and stay at 5 min."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")
        now = 1_000_000.0
        for expected in (30, 120, 300, 300):
            msg = self._fail_until_locked_out(now)
            self.assertEqual(self.lock_mgr.lockout_until, now + expected)
            minutes, seconds = divmod(expected, 60)
            self.assertEqual(
                msg, f"Too many failed attempts. Try again in {minutes}:{seconds:02d}."
            )
            with mock.patch("clipvault.lock.time.time", return_value=now + expected - 1):
                self.assertEqual(self.lock_mgr.lockout_remaining(), 1)
            now += expected
            with mock.patch("clipvault.lock.time.time", return_value=now):
                self.assertEqual(self.lock_mgr.lockout_remaining(), 0)
        self.assertEqual(self.lock_mgr.lockout_count, 4)

    def test_correct_pin_resets_lockout_escalation(self):
        """CV-15: after a successful unlock the next lockout is 30 s again."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")
        now = 1_000_000.0
        self._fail_until_locked_out(now)
        now += 30
        with mock.patch("clipvault.lock.time.time", return_value=now):
            ok, _msg = self.lock_mgr.unlock("correct")
        self.assertTrue(ok)
        self.assertEqual(self.lock_mgr.lockout_count, 0)
        self.lock_mgr.lock()
        self._fail_until_locked_out(now)
        self.assertEqual(self.lock_mgr.lockout_until, now + 30)

    def test_lockout_is_not_persisted(self):
        """CV-15 decision: the lockout is memory-only; lock.json never stores it."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")
        self._fail_until_locked_out(time.time())
        saved = self.lock_mgr.lock_file.read_text()
        self.assertNotIn("lockout", saved)
        self.assertEqual(LockManager(config_dir=self.config_dir).lockout_remaining(), 0)

    def test_lock_and_unlock(self):
        """Test manual locking and unlocking."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")

        # Unlock
        self.lock_mgr.unlock("1234")
        self.assertFalse(self.lock_mgr.is_locked)

        # Lock again
        self.lock_mgr.lock()
        self.assertTrue(self.lock_mgr.is_locked)

        # Can unlock again
        success, msg = self.lock_mgr.unlock("1234")
        self.assertTrue(success)

    def test_disable_lock(self):
        """Test disabling lock."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")
        self.assertTrue(self.lock_mgr.lock_enabled)

        self.assertEqual(self.lock_mgr.disable_lock("1234"), (True, ""))

        self.assertFalse(self.lock_mgr.lock_enabled)
        self.assertFalse(self.lock_mgr.is_locked)
        self.assertIsNone(self.lock_mgr.pin_hash)

    def test_auto_lock_timeout(self):
        """Test auto-lock after idle timeout."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")
        self.lock_mgr.set_auto_lock_minutes(1)  # 1 minute

        # Unlock
        self.lock_mgr.unlock("1234")
        self.assertFalse(self.lock_mgr.is_locked)

        # Fake time passing
        self.lock_mgr.last_unlock_time = time.time() - 61  # 61 seconds ago

        # Check auto-lock
        self.lock_mgr.check_auto_lock()

        self.assertTrue(self.lock_mgr.is_locked)

    def test_auto_lock_disabled(self):
        """Test that auto-lock can be disabled."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")
        self.lock_mgr.set_auto_lock_minutes(0)  # Disabled

        self.lock_mgr.unlock("1234")

        # Fake lots of time passing
        self.lock_mgr.last_unlock_time = time.time() - 10000

        # Should not auto-lock
        self.lock_mgr.check_auto_lock()
        self.assertFalse(self.lock_mgr.is_locked)

    def test_update_activity(self):
        """Test that activity updates reset auto-lock timer."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")
        self.lock_mgr.unlock("1234")

        old_time = self.lock_mgr.last_unlock_time
        time.sleep(0.1)

        self.lock_mgr.update_activity()

        self.assertGreater(self.lock_mgr.last_unlock_time, old_time)

    def test_config_persistence(self):
        """Test that configuration persists across instances."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")
        self.lock_mgr.set_auto_lock_minutes(10)

        # Create new instance
        new_mgr = LockManager(config_dir=self.config_dir)

        self.assertTrue(new_mgr.lock_enabled)
        self.assertTrue(new_mgr.is_locked)  # Should start locked
        self.assertEqual(new_mgr.auto_lock_minutes, 10)
        self.assertIsNotNone(new_mgr.pin_hash)

    def test_system_auth_persists_across_instances(self):
        """A restart must keep the system-password lock, not fall back to PIN mode."""
        with mock.patch.object(LockManager, "_check_pam_available", return_value=True):
            self.lock_mgr.enable_lock(use_system_auth=True)

        new_mgr = LockManager(config_dir=self.config_dir)

        self.assertTrue(new_mgr.lock_enabled)
        self.assertTrue(new_mgr.use_system_auth)
        self.assertIsNone(new_mgr.pin_hash)

    def test_get_lock_status(self):
        """Test lock status reporting."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="1234")

        status = self.lock_mgr.get_lock_status()

        self.assertTrue(status["enabled"])
        self.assertTrue(status["locked"])
        self.assertFalse(status["use_system_auth"])
        self.assertEqual(status["failed_attempts"], 0)
        self.assertFalse(status["locked_out"])

    def test_pin_hashing_deterministic(self):
        """Test that same PIN doesn't produce same hash (salt)."""
        pin = "test123"

        hash1 = self.lock_mgr._hash_pin(pin)
        hash2 = self.lock_mgr._hash_pin(pin)

        # Different hashes (due to random salt)
        self.assertNotEqual(hash1, hash2)

        # But both verify correctly
        self.lock_mgr.pin_hash = hash1
        self.assertTrue(self.lock_mgr._verify_pin(pin))

        self.lock_mgr.pin_hash = hash2
        self.assertTrue(self.lock_mgr._verify_pin(pin))

    def test_pin_verification_timing_safe(self):
        """Test that PIN verification is timing-safe (constant time)."""
        pin = "correct"
        self.lock_mgr.enable_lock(use_system_auth=False, pin=pin)

        # Both should take similar time (not testing exact timing, just that it doesn't crash)
        start = time.time()
        self.lock_mgr._verify_pin("wrong1")
        time1 = time.time() - start

        start = time.time()
        self.lock_mgr._verify_pin("wrong2")
        time2 = time.time() - start

        # Both operations completed without error
        self.assertGreater(time1, 0)
        self.assertGreater(time2, 0)

    def test_failed_attempts_reset_on_success(self):
        """Test that failed attempts counter resets on successful unlock."""
        self.lock_mgr.enable_lock(use_system_auth=False, pin="correct")

        # Make some failed attempts
        for _i in range(3):
            self.lock_mgr.unlock("wrong")

        self.assertEqual(self.lock_mgr.failed_attempts, 3)

        # Successful unlock
        self.lock_mgr.unlock("correct")

        self.assertEqual(self.lock_mgr.failed_attempts, 0)

    def test_no_pin_no_system_auth(self):
        """Test that enabling lock without PIN or system auth fails."""
        with self.assertRaises(ValueError):
            self.lock_mgr.enable_lock(use_system_auth=False, pin=None)


if __name__ == "__main__":
    unittest.main()
