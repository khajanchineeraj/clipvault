"""Tests for clipvault.config.Config."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
                side_effect=lambda *a: (calls.append("replace"), real_replace(*a)),
            ),
            mock.patch(
                "clipvault.config._fsync_dir", side_effect=lambda d: calls.append(("fsync", d))
            ),
        ):
            cfg.set("max_history", 5)
        self.assertEqual(calls, ["replace", ("fsync", self.dir)])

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
        cfg = Config(config_path=self.path)
        with mock.patch("clipvault.config.os.replace", side_effect=OSError("busy")):
            cfg.set("whats_new_seen_version", "9.9.9")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{bad")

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

    def test_headless_first_launch_then_gui_shows_no_notice(self):
        """A fresh install whose first launch never opens the window is not an upgrade."""
        Config(config_path=self.path)  # e.g. `clipvault status` creates the dir
        cfg = Config(config_path=self.path)  # later GUI session
        self.assertTrue(cfg.config_dir_existed_on_load)
        self.assertFalse(whats_new.should_show_notice(cfg))


if __name__ == "__main__":
    unittest.main()
