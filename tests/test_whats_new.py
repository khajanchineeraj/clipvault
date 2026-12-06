"""Offline What's new bundling and notice gating."""

from __future__ import annotations

import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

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
            self.assertFalse(whats_new.should_show_notice(cfg, __version__))
            self.assertTrue(whats_new.install_marker_path(cfg).is_file())
            # Persisted baseline
            self.assertEqual(cfg.get("whats_new_seen_version"), __version__)
            self.assertEqual(cfg.get("whats_new_last_running_version"), __version__)
            # Restart still quiet
            again = Config(config_path=path)
            self.assertFalse(whats_new.should_show_notice(again, __version__))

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


class TestWhatsNewEdges(unittest.TestCase):
    """Fallbacks and the no-marker fresh-install path."""

    def test_missing_bundle_gives_offline_fallback(self):
        with mock.patch.object(whats_new, "DATA", Path("/nonexistent/whats_new.md")):
            text = whats_new.load_whats_new_markdown("9.9.9")
        self.assertIn("9.9.9", text)
        self.assertIn("not bundled", text)
        self.assertEqual(whats_new.bundled_path(), whats_new.DATA)

    def test_bundle_for_other_version_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "whats_new.md"
            data.write_text("# What's new in ClipVault 0.0.1\n\n- old\n", encoding="utf-8")
            with mock.patch.object(whats_new, "DATA", data):
                text = whats_new.load_whats_new_markdown("9.9.9")
        self.assertIn("do not match this version", text)
        self.assertNotIn("- old", text)

    def test_markdown_headings_and_plain_lines(self):
        out = whats_new.markdown_to_pango_markup("# Top\n## Mid\n### Low\nplain & text\n\n")
        self.assertIn("size='x-large' weight='bold'>Top<", out)
        self.assertIn("size='large' weight='bold'>Mid<", out)
        self.assertIn("size='large' weight='bold'>Low<", out)
        self.assertIn("plain &amp; text", out)

    def test_none_config_is_quiet(self):
        self.assertFalse(whats_new.should_show_notice(None))
        whats_new.mark_notice_seen(None)  # no error

    def test_new_dir_without_marker_writes_marker_and_stays_quiet(self):
        """If Config could not write the marker, the notice path still treats a
        brand-new config directory as a fresh install."""
        with tempfile.TemporaryDirectory() as td:
            store: dict = {}
            cfg = types.SimpleNamespace(
                config_path=Path(td) / "cv" / "config.json",
                config_dir_existed_on_load=False,
                get=lambda k, d=None: store.get(k, d),
                set=store.__setitem__,
            )
            self.assertFalse(whats_new.should_show_notice(cfg, "1.2.3"))
            self.assertTrue(whats_new.install_marker_path(cfg).is_file())
            self.assertEqual(store["whats_new_seen_version"], "1.2.3")
            marker = whats_new.install_marker_path(cfg)
            self.assertEqual(marker.read_text(encoding="utf-8"), "1.2.3\n")

    def test_unreadable_marker_counts_as_the_running_version(self):
        with tempfile.TemporaryDirectory() as td:
            marker = Path(td) / whats_new.INSTALL_MARKER_NAME
            marker.write_bytes(b"\xff\xfe")
            self.assertIsNone(whats_new._installed_version(marker))
            self.assertIsNone(whats_new._installed_version(Path(td) / "missing"))
            marker.write_text("0.3.8\n", encoding="utf-8")
            self.assertEqual(whats_new._installed_version(marker), "0.3.8")


if __name__ == "__main__":
    unittest.main()
