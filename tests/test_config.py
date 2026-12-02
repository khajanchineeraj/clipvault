"""Tests for clipvault.config.Config."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
