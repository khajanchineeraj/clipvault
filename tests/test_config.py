"""Tests for clipvault.config.Config."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from clipvault import config as config_mod
from clipvault import whats_new
from clipvault.config import Config


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults(self):
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 1000)
        self.assertTrue(cfg.auto_mask_secrets)
        self.assertFalse(cfg.show_everything)
        self.assertFalse(cfg.skip_password_managers)
        self.assertFalse(cfg.incognito_mode)
        self.assertEqual(cfg.auto_clear_seconds, 30)
        self.assertTrue(cfg.memory_only_sensitive)
        self.assertTrue(cfg.enable_tray_icon)
        self.assertIn("KeePassXC", cfg.ignored_apps)

    def test_set_persists(self):
        cfg = Config(config_path=self.path)
        cfg.set("max_history", 42)
        self.assertTrue(self.path.exists())
        reloaded = Config(config_path=self.path)
        self.assertEqual(reloaded.max_history, 42)
        self.assertEqual(reloaded.get("max_history"), 42)

    def test_load_partial_merge(self):
        self.path.write_text(json.dumps({"incognito_mode": True, "auto_clear_seconds": 10}))
        cfg = Config(config_path=self.path)
        self.assertTrue(cfg.incognito_mode)
        self.assertEqual(cfg.auto_clear_seconds, 10)
        # Unspecified keys keep defaults
        self.assertEqual(cfg.max_history, 1000)

    def test_corrupt_file_falls_back(self):
        self.path.write_text("{not-json")
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 1000)

    def test_keyboard_shortcut_property(self):
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.keyboard_shortcut, "<Control><Alt>v")
        cfg.set("keyboard_shortcut", "<Super>v")
        self.assertEqual(Config(config_path=self.path).keyboard_shortcut, "<Super>v")

    def test_bool_coercion_from_strings(self):
        self.path.write_text(
            json.dumps(
                {
                    "show_everything": "yes",
                    "auto_mask_secrets": "0",
                    "memory_only_sensitive": "true",
                }
            )
        )
        cfg = Config(config_path=self.path)
        self.assertTrue(cfg.show_everything)
        self.assertFalse(cfg.auto_mask_secrets)
        self.assertTrue(cfg.memory_only_sensitive)

    def test_ignored_apps_string_coercion(self):
        self.path.write_text(json.dumps({"ignored_apps": "SoloApp"}))
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.ignored_apps, ["SoloApp"])


class TestConfigSaveSafety(unittest.TestCase):
    """Atomic, interruption-safe and multi-writer-safe config saves."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "clipvault"
        self.path = self.dir / "config.json"

    def _existing(self) -> bytes:
        Config(config_path=self.path).set("max_history", 77)
        return self.path.read_bytes()

    def _leftover_tmp(self) -> list[str]:
        return [p.name for p in self.dir.iterdir() if p.name.endswith(".tmp")]

    def test_fsync_failure_keeps_original_and_removes_tmp(self):
        before = self._existing()
        cfg = Config(config_path=self.path)
        with mock.patch("clipvault.config.os.fsync", side_effect=OSError("disk")):
            cfg.set("max_history", 5)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self._leftover_tmp(), [])

    def test_replace_failure_keeps_original_and_removes_tmp(self):
        before = self._existing()
        cfg = Config(config_path=self.path)
        with mock.patch("clipvault.config.os.replace", side_effect=OSError("busy")):
            cfg.set("max_history", 5)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self._leftover_tmp(), [])

    def test_two_writers_keep_each_others_keys(self):
        """Daemon and CLI each hold a Config; neither save drops the other's key."""
        daemon = Config(config_path=self.path)
        cli = Config(config_path=self.path)
        cli.set("auto_clear_seconds", 10)
        daemon.set("whats_new_seen_version", "9.9.9")
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["auto_clear_seconds"], 10)
        self.assertEqual(on_disk["whats_new_seen_version"], "9.9.9")

    def test_explicit_set_to_baseline_value_wins_over_disk(self):
        """Turning auto-mask back on must stick even if another writer turned it off."""
        gui = Config(config_path=self.path)
        Config(config_path=self.path).set("auto_mask_secrets", False)
        gui.set("auto_mask_secrets", True)
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIs(on_disk["auto_mask_secrets"], True)
        self.assertIs(Config(config_path=self.path).auto_mask_secrets, True)

    def test_unreadable_existing_file_is_not_replaced(self):
        """A failed read must not let a save overwrite settings it never saw."""
        before = self._existing()
        cfg = Config(config_path=self.path)
        with mock.patch("clipvault.config.json.load", side_effect=OSError("EIO")):
            cfg.set("whats_new_seen_version", "9.9.9")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self._leftover_tmp(), [])

    def test_save_syncs_directory_after_replace(self):
        cfg = Config(config_path=self.path)
        calls = []
        real_replace = __import__("os").replace
        with (
            mock.patch(
                "clipvault.config.os.replace",
                side_effect=lambda *a: (
                    calls.append(("replace", Path(a[1]).name)),
                    real_replace(*a),
                ),
            ),
            mock.patch(
                "clipvault.config._fsync_dir", side_effect=lambda d: calls.append(("fsync", d))
            ),
        ):
            cfg.set("max_history", 5)
        # config.json first and durable, then the last good copy.
        self.assertEqual(
            calls,
            [
                ("replace", "config.json"),
                ("fsync", self.dir),
                ("replace", "config.json.last-good"),
            ],
        )

    def test_reload_is_not_mistaken_for_a_local_edit(self):
        """A GUI reload must not later write Show everything back on."""
        gui = Config(config_path=self.path)
        cli = Config(config_path=self.path)
        cli.set("show_everything", True)
        gui.load()  # history/tray refresh
        cli.set("show_everything", False)
        gui.set("whats_new_seen_version", "9.9.9")
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIs(on_disk["show_everything"], False)

    def test_malformed_file_is_kept_before_replacement(self):
        self.dir.mkdir(parents=True)
        self.path.write_text('{"auto_mask_secrets": false,', encoding="utf-8")
        cfg = Config(config_path=self.path)
        cfg.set("whats_new_seen_version", "9.9.9")
        backups = sorted(self.dir.glob("config.json.corrupt-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), '{"auto_mask_secrets": false,')
        self.assertEqual(
            json.loads(self.path.read_text(encoding="utf-8"))["whats_new_seen_version"], "9.9.9"
        )

    def test_second_malformed_recovery_keeps_first_backup(self):
        self.dir.mkdir(parents=True)
        # Same timestamp for both: the second backup must get its own name.
        with mock.patch("clipvault.config.time.strftime", return_value="20261206-100000"):
            for text in ("{bad one", "{bad two"):
                self.path.write_text(text, encoding="utf-8")
                Config(config_path=self.path).set("whats_new_seen_version", "9.9.9")
        kept = sorted(p.read_text(encoding="utf-8") for p in self.dir.glob("config.json.corrupt-*"))
        self.assertEqual(kept, ["{bad one", "{bad two"])

    def test_malformed_recovery_failure_keeps_active_file(self):
        self.dir.mkdir(parents=True)
        self.path.write_text("{bad", encoding="utf-8")
        real_replace = __import__("os").replace

        def fail_final_replace(src, dst):
            # Only the step that puts the new file in place fails; the backup
            # copy and any temp files still behave normally.
            if Path(dst) == self.path:
                raise OSError("busy")
            return real_replace(src, dst)

        with mock.patch("clipvault.config.os.replace", side_effect=fail_final_replace):
            cfg = Config(config_path=self.path)
            cfg.set("whats_new_seen_version", "9.9.9")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{bad")
        self.assertEqual(len(list(self.dir.glob("config.json.corrupt-*"))), 1)
        self.assertEqual(self._leftover_tmp(), [])

    def test_reload_after_failed_save_drops_pending_edit(self):
        """A failed save must not leave a stale pending edit that a reload keeps."""
        gui = Config(config_path=self.path)
        cli = Config(config_path=self.path)
        cli.set("show_everything", True)
        with mock.patch("clipvault.config.os.replace", side_effect=OSError("busy")):
            gui.set("show_everything", True)
        gui.load()
        cli.set("show_everything", False)
        gui.set("whats_new_seen_version", "9.9.9")
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIs(on_disk["show_everything"], False)

    def test_folder_sync_failure_keeps_baseline_current(self):
        """After the file is replaced, a failed folder sync must not make the
        next save overwrite another writer's newer value."""
        cfg = Config(config_path=self.path)
        with mock.patch("clipvault.config._fsync_dir", side_effect=OSError("EIO")):
            cfg.set("max_history", 5)
        Config(config_path=self.path).set("max_history", 9)
        cfg.set("whats_new_seen_version", "9.9.9")
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["max_history"], 9)

    def test_malformed_file_is_restored_from_last_good_copy(self):
        Config(config_path=self.path).set("max_history", 77)
        os.utime(self.dir / "config.json.last-good", (1796000000, 1796000000))
        self.path.write_text('{"max_history": 5,', encoding="utf-8")
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 77)
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["max_history"], 77)
        notice = on_disk[config_mod.RESTORE_NOTICE_KEY]
        expected = datetime.fromtimestamp(1796000000).astimezone()
        self.assertEqual(datetime.fromisoformat(notice["restored_from"]), expected)
        message = config_mod.restore_notice_message(cfg.get(config_mod.RESTORE_NOTICE_KEY))
        self.assertIn(f"{expected.day} {expected.strftime('%b %Y, %H:%M')}", message)
        self.assertNotIn("json", message.lower())
        self.assertEqual(len(list(self.dir.glob("config.json.corrupt-*"))), 1)

    def test_malformed_file_without_copy_goes_back_to_defaults(self):
        self.dir.mkdir(parents=True)
        self.path.write_text("[1, 2]", encoding="utf-8")
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 1000)
        notice = json.loads(self.path.read_text(encoding="utf-8"))[config_mod.RESTORE_NOTICE_KEY]
        self.assertIsNone(notice["restored_from"])
        self.assertTrue(notice["id"])
        self.assertIn("default settings", config_mod.restore_notice_message(notice))

    def test_damage_while_running_restores_copy_and_keeps_new_edit(self):
        cfg = Config(config_path=self.path)
        cfg.set("max_history", 77)
        self.path.write_text("{bad", encoding="utf-8")
        cfg.set("auto_clear_seconds", 10)
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["max_history"], 77)
        self.assertEqual(on_disk["auto_clear_seconds"], 10)
        self.assertIsNotNone(on_disk[config_mod.RESTORE_NOTICE_KEY]["restored_from"])

    def test_dismissed_notice_is_not_brought_back_by_the_copy(self):
        Config(config_path=self.path).set("max_history", 77)
        self.path.write_text("{bad", encoding="utf-8")
        cfg = Config(config_path=self.path)
        cfg.set(config_mod.RESTORE_NOTICE_KEY, None)
        good = json.loads((self.dir / "config.json.last-good").read_text(encoding="utf-8"))
        self.assertNotIn(config_mod.RESTORE_NOTICE_KEY, good)
        self.assertIsNone(Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY))

    def test_clean_load_creates_missing_copy_dated_by_the_file(self):
        """Upgrades from versions without the copy get one on the first read."""
        self.dir.mkdir(parents=True)
        self.path.write_text('{"max_history": 33}', encoding="utf-8")
        os.utime(self.path, (1795000000, 1795000000))
        Config(config_path=self.path)
        good = self.dir / "config.json.last-good"
        self.assertEqual(json.loads(good.read_text(encoding="utf-8"))["max_history"], 33)
        self.assertEqual(int(good.stat().st_mtime), 1795000000)

    def test_partial_reload_keeps_running_settings_in_the_copy(self):
        """A clean reload of a file that omits a setting must not drop it from
        the copy: if the file is damaged later, the running value comes back,
        not the default."""
        cfg = Config(config_path=self.path)
        cfg.set("skip_password_managers", True)
        self.path.write_text('{"max_history": 50}', encoding="utf-8")
        cfg.load()
        self.assertTrue(cfg.skip_password_managers)
        good = json.loads((self.dir / "config.json.last-good").read_text(encoding="utf-8"))
        self.assertTrue(good["skip_password_managers"])
        self.assertEqual(good["max_history"], 50)
        self.assertNotIn(config_mod.RESTORE_NOTICE_KEY, good)
        self.path.write_text("{bad", encoding="utf-8")
        cfg.load()
        self.assertTrue(cfg.skip_password_managers)
        self.assertEqual(cfg.max_history, 50)

    def test_partial_reload_keeps_unsaved_edit_out_of_the_copy(self):
        """An edit whose save failed never reached config.json, so a later
        clean reload must not put it in the copy as a saved setting."""
        cfg = Config(config_path=self.path)
        cfg.set("skip_password_managers", True)
        with mock.patch("clipvault.config.os.replace", side_effect=OSError("busy")):
            cfg.set("skip_password_managers", False)
        self.assertFalse(cfg.skip_password_managers)
        self.path.write_text('{"max_history": 50}', encoding="utf-8")
        cfg.load()
        good = json.loads((self.dir / "config.json.last-good").read_text(encoding="utf-8"))
        self.assertTrue(good["skip_password_managers"])
        self.assertEqual(good["max_history"], 50)

    def test_recovery_edge_cases(self):
        good = self.dir / "config.json.last-good"
        # Unreadable config.json (a directory): left alone, defaults in memory.
        self.dir.mkdir(parents=True)
        self.path.mkdir()
        self.assertEqual(Config(config_path=self.path).max_history, 1000)
        self.path.rmdir()
        # Last good copy that is JSON but not an object: back to defaults.
        good.write_text("[1]", encoding="utf-8")
        self.path.write_text("{bad", encoding="utf-8")
        notice = Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY)
        self.assertIsNone(notice["restored_from"])
        self.assertTrue(notice["id"])

    def test_file_fixed_or_removed_while_waiting_for_the_lock(self):
        self.dir.mkdir(parents=True)
        self.path.write_text("{bad", encoding="utf-8")
        fixed = {"max_history": 3}
        with mock.patch.object(Config, "_read_disk", side_effect=[config_mod._MALFORMED, fixed]):
            self.assertEqual(Config(config_path=self.path).max_history, 3)
        with mock.patch.object(Config, "_read_disk", side_effect=[config_mod._MALFORMED, None]):
            self.assertEqual(Config(config_path=self.path).max_history, 1000)
        self.assertEqual(list(self.dir.glob("config.json.corrupt-*")), [])

    def test_recovery_lock_failure_keeps_defaults(self):
        self.dir.mkdir(parents=True)
        self.path.write_text("{bad", encoding="utf-8")
        with mock.patch("clipvault.config.fcntl.flock", side_effect=OSError("nolock")):
            cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 1000)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{bad")

    def test_stale_copy_is_refreshed_and_write_failures_are_logged(self):
        cfg = Config(config_path=self.path)
        cfg.set("max_history", 77)
        good = self.dir / "config.json.last-good"
        good.write_text('{"max_history": 1}', encoding="utf-8")
        Config(config_path=self.path)
        self.assertEqual(json.loads(good.read_text(encoding="utf-8"))["max_history"], 77)
        good.write_text('{"max_history": 1}', encoding="utf-8")
        real = Config._write_json

        def fail_copy(self_, path, data):
            if path.name.endswith(".last-good"):
                raise OSError("disk full")
            return real(self_, path, data)

        with (
            mock.patch.object(Config, "_write_json", fail_copy),
            self.assertLogs("clipvault.config", "ERROR") as logs,
        ):
            Config(config_path=self.path)  # refresh on load fails
            cfg.set("max_history", 78)  # copy after save fails; the save still lands
        self.assertEqual(len(logs.records), 2)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["max_history"], 78)

    def test_overflowing_numbers_fall_back_per_key(self):
        """1e309 parses as infinity; int() of it must not stop the config loading."""
        self.dir.mkdir(parents=True)
        self.path.write_text(
            '{"max_history": 1e309, "auto_expire_days": -1e309, '
            '"incognito_duration_minutes": 1e309, "auto_clear_seconds": 1e309, '
            '"keyboard_shortcut": "<Super>v"}',
            encoding="utf-8",
        )
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 1000)
        self.assertIsNone(cfg.auto_expire_days)
        self.assertIsNone(cfg.incognito_duration_minutes)
        self.assertEqual(cfg.auto_clear_seconds, 30)
        self.assertEqual(cfg.keyboard_shortcut, "<Super>v")  # valid keys are kept
        for key in ("max_history", "auto_expire_days", "incognito_duration_minutes"):
            cfg.config[key] = float("inf")
        cfg.config["auto_clear_seconds"] = float("inf")
        self.assertEqual(cfg.max_history, 1000)
        self.assertIsNone(cfg.auto_expire_days)
        self.assertIsNone(cfg.incognito_duration_minutes)
        self.assertEqual(cfg.auto_clear_seconds, 30)

    def test_clean_load_does_not_put_older_settings_in_the_copy(self):
        """A save between load's first read and the copy refresh must win."""
        Config(config_path=self.path).set("max_history", 2)
        real = Config._read_disk
        reads = []

        def stale_first(self_):
            reads.append(1)
            return {"max_history": 1} if len(reads) == 1 else real(self_)

        with mock.patch.object(Config, "_read_disk", stale_first):
            cfg = Config(config_path=self.path)
        good = json.loads((self.dir / "config.json.last-good").read_text(encoding="utf-8"))
        self.assertEqual(good["max_history"], 2)
        self.assertEqual(cfg.max_history, 2)

    def test_clean_load_refresh_skips_damage_and_lock_failure(self):
        Config(config_path=self.path).set("max_history", 4)
        good = self.dir / "config.json.last-good"
        before = good.read_text(encoding="utf-8")
        # Damaged between the two reads: the first read still applies, the copy is untouched.
        with mock.patch.object(
            Config, "_read_disk", side_effect=[{"max_history": 5}, config_mod._MALFORMED]
        ):
            self.assertEqual(Config(config_path=self.path).max_history, 5)
        self.assertEqual(good.read_text(encoding="utf-8"), before)
        with (
            mock.patch("clipvault.config.fcntl.flock", side_effect=OSError("nolock")),
            self.assertLogs("clipvault.config", "ERROR"),
        ):
            self.assertEqual(Config(config_path=self.path).max_history, 4)

    def test_restore_without_copy_resets_a_running_instance(self):
        """Defaults mean every key: a running instance's own values do not survive."""
        cfg = Config(config_path=self.path)
        cfg.set("auto_clear_seconds", 0)
        (self.dir / "config.json.last-good").unlink()
        self.path.write_text("{bad", encoding="utf-8")
        cfg.load()
        self.assertEqual(cfg.auto_clear_seconds, 30)
        self.assertIsNone(cfg.get(config_mod.RESTORE_NOTICE_KEY)["restored_from"])

    def test_too_deeply_nested_json_counts_as_damaged(self):
        """JSON nested too deep to decode raises RecursionError: treat it as damage."""
        deep = '{"max_history": ' + "[" * 100000 + "]" * 100000 + "}"

        # Python <= 3.14 raises RecursionError on this input; 3.15 decodes it.
        # Raise it here so the damage handling is tested on every version.
        def load_or_too_deep(f, *args, **kwargs):
            text = f.read()
            if text.startswith('{"max_history": [[['):
                raise RecursionError("maximum recursion depth exceeded while decoding")
            return json.loads(text, *args, **kwargs)

        with mock.patch.object(config_mod.json, "load", side_effect=load_or_too_deep):
            good = self.dir / "config.json.last-good"
            Config(config_path=self.path).set("max_history", 77)
            # Damaged active file: restored from the copy, like any other damage.
            self.path.write_text(deep, encoding="utf-8")
            cfg = Config(config_path=self.path)
            self.assertEqual(cfg.max_history, 77)
            self.assertIsNotNone(cfg.get(config_mod.RESTORE_NOTICE_KEY)["restored_from"])
            # A clean active file refreshes a copy that is itself too deep.
            good.write_text(deep, encoding="utf-8")
            Config(config_path=self.path)
            self.assertEqual(json.loads(good.read_text(encoding="utf-8"))["max_history"], 77)
            # Both too deep: back to defaults.
            good.write_text(deep, encoding="utf-8")
            self.path.write_text(deep, encoding="utf-8")
            cfg = Config(config_path=self.path)
            self.assertEqual(cfg.max_history, 1000)
        self.assertIsNone(cfg.get(config_mod.RESTORE_NOTICE_KEY)["restored_from"])

    def test_dismissing_a_notice_keeps_a_newer_restore(self):
        """OK clears the notice the user saw, not a later restore by another process."""
        Config(config_path=self.path).set("max_history", 77)
        self.path.write_text("{bad", encoding="utf-8")
        gui = Config(config_path=self.path)
        seen = gui.get(config_mod.RESTORE_NOTICE_KEY)
        newer = {"restored_from": "2026-12-06T10:00:00+05:30", "id": "later-restore"}
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        on_disk[config_mod.RESTORE_NOTICE_KEY] = newer  # another process restored again
        self.path.write_text(json.dumps(on_disk), encoding="utf-8")
        gui.clear_restore_notice(seen)
        self.assertEqual(gui.get(config_mod.RESTORE_NOTICE_KEY), newer)
        self.assertEqual(Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY), newer)
        gui.clear_restore_notice(newer)  # the user saw and dismissed that one too
        self.assertIsNone(Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY))
        # Later saves are not conditional any more.
        gui.set(config_mod.RESTORE_NOTICE_KEY, newer)
        gui.set(config_mod.RESTORE_NOTICE_KEY, None)
        self.assertIsNone(Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY))

    def test_failed_dismissal_still_keeps_a_newer_restore(self):
        """A dismissal whose save failed stays conditional until it is written."""
        Config(config_path=self.path).set("max_history", 77)
        self.path.write_text("{bad", encoding="utf-8")
        gui = Config(config_path=self.path)
        seen = gui.get(config_mod.RESTORE_NOTICE_KEY)
        real = Config._write_json

        def fail_active(self_, path, data):
            if path == self.path:
                raise OSError("disk full")
            return real(self_, path, data)

        with mock.patch.object(Config, "_write_json", fail_active):
            gui.clear_restore_notice(seen)  # save fails; the edit stays pending
        newer = {"restored_from": "2026-12-06T10:00:00+05:30", "id": "later-restore"}
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        on_disk[config_mod.RESTORE_NOTICE_KEY] = newer  # another process restored again
        self.path.write_text(json.dumps(on_disk), encoding="utf-8")
        gui.set("max_history", 5)  # unrelated save retries the pending edit
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk[config_mod.RESTORE_NOTICE_KEY], newer)
        self.assertEqual(on_disk["max_history"], 5)
        # An explicit, unconditional change still applies as before.
        gui.set(config_mod.RESTORE_NOTICE_KEY, None)
        self.assertIsNone(Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY))

    def test_restored_defaults_are_not_reported_as_saved_settings(self):
        """A copy that holds an earlier defaults restore is reported as defaults."""
        self.dir.mkdir(parents=True)
        self.path.write_text("{bad", encoding="utf-8")
        cfg = Config(config_path=self.path)  # no copy: defaults
        cfg.set("whats_new_seen_version", "9.9.9")  # bookkeeping, not a user choice
        Config(config_path=self.path)  # clean load: the copy now holds those defaults
        good = json.loads((self.dir / "config.json.last-good").read_text(encoding="utf-8"))
        self.assertIs(good[config_mod.RESTORED_DEFAULTS_KEY], True)
        self.path.write_text("{bad again", encoding="utf-8")
        notice = Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY)
        self.assertIsNone(notice["restored_from"])
        self.assertTrue(notice["id"])
        self.assertIn("default settings", config_mod.restore_notice_message(notice))
        self.assertNotIn("saved on", config_mod.restore_notice_message(notice))

    def test_choosing_a_setting_after_a_defaults_restore_dates_the_copy(self):
        self.dir.mkdir(parents=True)
        self.path.write_text("{bad", encoding="utf-8")
        cfg = Config(config_path=self.path)
        self.assertIs(cfg.get(config_mod.RESTORED_DEFAULTS_KEY), True)
        cfg.set("max_history", 5)  # the user's own choice
        self.assertIs(
            json.loads(self.path.read_text(encoding="utf-8"))[config_mod.RESTORED_DEFAULTS_KEY],
            False,
        )
        self.path.write_text("{bad again", encoding="utf-8")
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 5)
        self.assertIsNotNone(cfg.get(config_mod.RESTORE_NOTICE_KEY)["restored_from"])

    def test_restored_defaults_flag_is_a_strict_bool(self):
        self.dir.mkdir(parents=True)
        self.path.write_text(f'{{"{config_mod.RESTORED_DEFAULTS_KEY}": "yes"}}', encoding="utf-8")
        self.assertIs(Config(config_path=self.path).get(config_mod.RESTORED_DEFAULTS_KEY), False)

    def test_two_restores_to_defaults_are_different_notices(self):
        """Dismissing the first defaults restore keeps a second one unseen."""
        self.dir.mkdir(parents=True)
        self.path.write_text("{bad", encoding="utf-8")
        gui = Config(config_path=self.path)  # first restore: defaults
        first = gui.get(config_mod.RESTORE_NOTICE_KEY)
        self.path.write_text("{bad again", encoding="utf-8")
        second = Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY)
        self.assertIsNone(second["restored_from"])  # also defaults, same text
        self.assertNotEqual(first, second)
        gui.clear_restore_notice(first)
        self.assertEqual(Config(config_path=self.path).get(config_mod.RESTORE_NOTICE_KEY), second)

    def test_stale_instance_does_not_bring_back_the_defaults_flag(self):
        """B saves a real setting; A's later dismissal must not re-mark defaults."""
        self.dir.mkdir(parents=True)
        self.path.write_text("{bad", encoding="utf-8")
        a = Config(config_path=self.path)  # restores defaults, flag set
        b = Config(config_path=self.path)
        self.assertIs(a.get(config_mod.RESTORED_DEFAULTS_KEY), True)
        b.set("max_history", 5)  # the user's choice, in another process
        a.clear_restore_notice(a.get(config_mod.RESTORE_NOTICE_KEY))  # bookkeeping save
        for path in (self.path, self.dir / "config.json.last-good"):
            on_disk = json.loads(path.read_text(encoding="utf-8"))
            self.assertIs(on_disk[config_mod.RESTORED_DEFAULTS_KEY], False, path.name)
        self.path.write_text("{bad again", encoding="utf-8")
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.max_history, 5)
        self.assertIsNotNone(cfg.get(config_mod.RESTORE_NOTICE_KEY)["restored_from"])

    def test_install_marker_write_failure_is_logged(self):
        with (
            mock.patch("pathlib.Path.write_text", side_effect=OSError("ro")),
            self.assertLogs("clipvault.config", "ERROR"),
        ):
            Config(config_path=self.path)

    def test_notice_message_ignores_bad_values(self):
        self.assertIsNone(config_mod.restore_notice_message(None))
        self.assertIn(
            "default settings", config_mod.restore_notice_message({"restored_from": "nope"})
        )

    def test_headless_first_launch_then_gui_shows_no_notice(self):
        """A fresh install whose first launch never opens the window is not an upgrade."""
        Config(config_path=self.path)  # e.g. `clipvault status` creates the dir
        cfg = Config(config_path=self.path)  # later GUI session
        self.assertTrue(cfg.config_dir_existed_on_load)
        marker = whats_new.install_marker_path(cfg).read_text(encoding="utf-8").strip()
        self.assertEqual(marker, whats_new.__version__)
        self.assertFalse(whats_new.should_show_notice(cfg))

    def test_headless_first_launch_then_upgrade_shows_notice_once(self):
        """Installed (headless) at one version, window first opened after an upgrade."""
        with mock.patch("clipvault.config.__version__", "0.3.8"):
            Config(config_path=self.path)  # daemon/CLI on the installed version
        cfg = Config(config_path=self.path)
        self.assertTrue(whats_new.should_show_notice(cfg, version="0.3.9"))
        whats_new.mark_notice_seen(cfg, version="0.3.9")
        self.assertFalse(whats_new.should_show_notice(cfg, version="0.3.9"))

    def test_legacy_marker_without_version_stays_quiet(self):
        """0.3.8 wrote "1": treat it as installed at the running version."""
        self.dir.mkdir(parents=True)
        (self.dir / whats_new.INSTALL_MARKER_NAME).write_text("1\n", encoding="utf-8")
        cfg = Config(config_path=self.path)
        self.assertFalse(whats_new.should_show_notice(cfg, version="0.3.9"))


if __name__ == "__main__":
    unittest.main()
