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

    def test_headless_first_launch_then_gui_shows_no_notice(self):
        """A fresh install whose first launch never opens the window is not an upgrade."""
        Config(config_path=self.path)  # e.g. `clipvault status` creates the dir
        cfg = Config(config_path=self.path)  # later GUI session
        self.assertTrue(cfg.config_dir_existed_on_load)
        self.assertFalse(whats_new.should_show_notice(cfg))


if __name__ == "__main__":
    unittest.main()
