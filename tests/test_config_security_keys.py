"""Config keys for lock, autostart, and privacy toggles."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from clipvault.config import Config


class TestConfigSecurityKeys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_lock_enabled_roundtrip(self):
        cfg = Config(config_path=self.path)
        cfg.set("lock_enabled", True)
        self.assertTrue(Config(config_path=self.path).get("lock_enabled"))

    def test_start_at_login_default_true(self):
        cfg = Config(config_path=self.path)
        self.assertTrue(cfg.get("start_at_login"))
        cfg.set("start_at_login", False)
        self.assertFalse(Config(config_path=self.path).get("start_at_login"))

    def test_auto_clear_seconds_coercion(self):
        self.path.write_text(json.dumps({"auto_clear_seconds": "60"}))
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.auto_clear_seconds, 60)

    def test_banner_dismiss_flags(self):
        cfg = Config(config_path=self.path)
        cfg.set("relogin_banner_dismissed", True)
        cfg.set("extensions_disabled_banner_dismissed_v2", True)
        again = Config(config_path=self.path)
        self.assertTrue(again.get("relogin_banner_dismissed"))
        self.assertTrue(again.get("extensions_disabled_banner_dismissed_v2"))

    def test_unknown_key_preserved(self):
        self.path.write_text(json.dumps({"custom_future_flag": 7}))
        cfg = Config(config_path=self.path)
        self.assertEqual(cfg.get("custom_future_flag"), 7)


if __name__ == "__main__":
    unittest.main()
