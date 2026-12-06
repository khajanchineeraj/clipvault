"""Unit tests for scripts/check_test_plans.py smoke mapping."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "check_test_plans", ROOT / "scripts" / "check_test_plans.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSmokeExists(unittest.TestCase):
    def test_missing_smoke_file_is_rejected_whatever_its_name(self):
        mod = _load()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(mod, "ROOT", Path(td)):
            self.assertFalse(mod._smoke_exists("scripts/smoke_whats_new_clicks.py::dismiss"))

    def test_existing_smoke_with_marker_is_accepted(self):
        mod = _load()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(mod, "ROOT", Path(td)):
            (Path(td) / "scripts").mkdir()
            (Path(td) / "scripts" / "smoke_a.py").write_text("x()  # dismiss\n", encoding="utf-8")
            self.assertTrue(mod._smoke_exists("scripts/smoke_a.py::dismiss"))


if __name__ == "__main__":
    unittest.main()
