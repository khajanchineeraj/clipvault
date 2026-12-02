"""Offline What's new bundling and notice gating."""

from __future__ import annotations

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

    def test_notice_seen_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(config_path=Path(td) / "config.json")
            self.assertTrue(whats_new.should_show_notice(cfg, "0.3.8"))
            whats_new.mark_notice_seen(cfg, "0.3.8")
            self.assertFalse(whats_new.should_show_notice(cfg, "0.3.8"))
            self.assertTrue(whats_new.should_show_notice(cfg, "0.3.9"))

    def test_markdown_to_pango_escapes(self):
        out = whats_new.markdown_to_pango_markup("# Title\n\n- item <b>\n")
        self.assertIn("Title", out)
        self.assertIn("&lt;b&gt;", out)
        self.assertIn("•", out)


if __name__ == "__main__":
    unittest.main()
