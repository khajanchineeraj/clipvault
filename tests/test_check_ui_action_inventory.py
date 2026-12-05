"""Unit tests for scripts/check_ui_action_inventory.py click_test validation."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_ui_action_inventory.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_ui_action_inventory", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_ui_action_inventory"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestClickTestOk(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "scripts").mkdir()
        (self.root / "tests").mkdir()
        patcher = mock.patch.object(self.mod, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _smoke(self, body: str) -> None:
        (self.root / "scripts" / "smoke_x.py").write_text(body, encoding="utf-8")

    def test_marker_only_in_action_markers_is_rejected(self):
        self._smoke('ACTION_MARKERS = ("panic",)\n"""panic is covered"""\n# panic\n')
        self.assertIsNotNone(self.mod._click_test_ok("scripts/smoke_x.py::panic"))

    def test_tagged_activation_line_is_accepted(self):
        self._smoke('btn.emit("clicked")  # panic\n')
        self.assertIsNone(self.mod._click_test_ok("scripts/smoke_x.py::panic"))

    def test_tag_must_match_whole_marker(self):
        self._smoke('btn.emit("clicked")  # panic_menu\n')
        self.assertIsNotNone(self.mod._click_test_ok("scripts/smoke_x.py::panic"))

    def test_dotted_unittest_id_is_accepted(self):
        (self.root / "tests" / "test_y.py").write_text(
            "class TestY:\n    def test_click(self):\n        pass\n", encoding="utf-8"
        )
        self.assertIsNone(self.mod._click_test_ok("tests.test_y.TestY.test_click"))

    def test_dotted_unittest_id_missing_method_is_rejected(self):
        (self.root / "tests" / "test_y.py").write_text(
            "class TestY:\n    def test_other(self):\n        pass\n", encoding="utf-8"
        )
        self.assertIsNotNone(self.mod._click_test_ok("tests.test_y.TestY.test_click"))


if __name__ == "__main__":
    unittest.main()
