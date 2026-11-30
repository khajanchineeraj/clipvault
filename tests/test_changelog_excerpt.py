"""Tests for CHANGELOG excerpt helper used by releases."""

import importlib.util
import unittest
from pathlib import Path


def _excerpt(changelog: str, version: str) -> str:
    path = Path(__file__).resolve().parent.parent / "scripts" / "changelog_excerpt.py"
    spec = importlib.util.spec_from_file_location("changelog_excerpt", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod.excerpt(changelog, version)


class TestChangelogExcerpt(unittest.TestCase):
    def test_extracts_section(self):
        text = "## [0.1.0] — 2026-11-27\n\nHello\n\n## [0.0.1]\n\nOld\n"
        out = _excerpt(text, "0.1.0")
        self.assertIn("Hello", out)
        self.assertNotIn("Old", out)

    def test_missing_version_fallback(self):
        out = _excerpt("# Changelog\n", "9.9.9")
        self.assertIn("9.9.9", out)

    def test_real_changelog(self):
        text = (Path(__file__).resolve().parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
        out = _excerpt(text, "0.1.1")
        self.assertIn("0.1.1", out)
        self.assertIn("trusted releases", out)
        out0 = _excerpt(text, "0.1.0")
        self.assertIn("Initial public release", out0)
