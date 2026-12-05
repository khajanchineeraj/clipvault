"""Unit tests for scripts/bundle_whats_new.py."""

from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "bundle_whats_new", ROOT / "scripts" / "bundle_whats_new.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCurrentVersion(unittest.TestCase):
    def test_works_without_tomllib(self):
        """Python 3.10 has no tomllib; the bundler must still read the version."""
        mod = _load()
        with mock.patch.dict(sys.modules, {"tomllib": None}):
            try:
                version = mod.current_version()
            except ImportError:
                # Plain assertion (no chained traceback): this is a behaviour
                # failure, not a broken test environment.
                raise self.failureException(
                    "current_version() needs a TOML parser missing on Python 3.10"
                ) from None
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(f'version = "{version}"', text)
        self.assertRegex(version, re.compile(r"^\d+\.\d+\.\d+"))


if __name__ == "__main__":
    unittest.main()
