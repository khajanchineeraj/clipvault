"""Offline What's new bundling and notice gating."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from clipvault import __version__, whats_new
from clipvault.config import Config


class TestWhatsNew(unittest.TestCase):
    def test_load_bundled_mentions_version(self):
        text = whats_new.load_whats_new_markdown(__version__)
        self.assertIn(__version__, text)
        self.assertIn("What's new", text)

    def test_fresh_install_does_not_show_notice(self):
        with tempfile.TemporaryDirectory() as td:
            # Nested path so Config creates a brand-new config directory.
            path = Path(td) / "clipvault" / "config.json"
            self.assertFalse(path.parent.exists())
            cfg = Config(config_path=path)
            self.assertFalse(cfg.config_dir_existed_on_load)
            self.assertFalse(whats_new.should_show_notice(cfg, "0.3.8"))
            self.assertTrue(whats_new.install_marker_path(cfg).is_file())
            # Persisted baseline
            self.assertEqual(cfg.get("whats_new_seen_version"), "0.3.8")
            self.assertEqual(cfg.get("whats_new_last_running_version"), "0.3.8")
            # Restart still quiet
            again = Config(config_path=path)
            self.assertFalse(whats_new.should_show_notice(again, "0.3.8"))

    def test_upgrade_shows_until_seen(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            # Prior install left a config file (upgrade)
            path.write_text(json.dumps({"max_history": 100}))
            cfg = Config(config_path=path)
            self.assertTrue(cfg.config_dir_existed_on_load)
            self.assertTrue(whats_new.should_show_notice(cfg, "0.3.8"))
            self.assertFalse(whats_new.install_marker_path(cfg).is_file())
            whats_new.mark_notice_seen(cfg, "0.3.8")
            self.assertFalse(whats_new.should_show_notice(cfg, "0.3.8"))
            # Next version shows again
            self.assertTrue(whats_new.should_show_notice(cfg, "0.3.9"))

    def test_upgrade_without_config_json_still_shows_once(self):
        """Older ClipVault may never have written config.json — still an upgrade."""
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td)
            # Prior release left lock state but no config.json
            (cfg_dir / "lock.json").write_text("{}")
            path = cfg_dir / "config.json"
            self.assertFalse(path.exists())
            cfg = Config(config_path=path)
            self.assertTrue(cfg.config_dir_existed_on_load)
            self.assertFalse(cfg.config_existed_on_load)
            self.assertTrue(whats_new.should_show_notice(cfg, "0.3.8"))
            # Install marker is only written on true fresh installs.
            self.assertFalse(whats_new.install_marker_path(cfg).is_file())
            whats_new.mark_notice_seen(cfg, "0.3.8")
            self.assertFalse(whats_new.should_show_notice(cfg, "0.3.8"))

    def test_recorded_version_change_shows_once(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "clipvault" / "config.json"
            cfg = Config(config_path=path)
            whats_new.should_show_notice(cfg, "0.3.7")  # fresh baseline
            # Simulate upgrade by only changing version argument with prior keys
            cfg.set("whats_new_last_running_version", "0.3.7")
            cfg.set("whats_new_seen_version", "0.3.7")
            self.assertTrue(whats_new.should_show_notice(cfg, "0.3.8"))
            whats_new.mark_notice_seen(cfg, "0.3.8")
            self.assertFalse(whats_new.should_show_notice(cfg, "0.3.8"))

    def test_markdown_to_pango_escapes(self):
        out = whats_new.markdown_to_pango_markup("# Title\n\n- item <b>\n")
        self.assertIn("Title", out)
        self.assertIn("&lt;b&gt;", out)
        self.assertIn("•", out)


if __name__ == "__main__":
    unittest.main()
