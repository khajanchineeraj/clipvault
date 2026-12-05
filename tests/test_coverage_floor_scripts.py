"""Unit tests for scripts/check_coverage_floors.py and ratchet_coverage_floors.py."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestCheckCoverageFloors(unittest.TestCase):
    def setUp(self):
        self.mod = _load("check_coverage_floors")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".coverage").write_text("", encoding="utf-8")
        self.floors = self.root / "floors.toml"
        for name, value in (("ROOT", self.root), ("FLOORS", self.floors)):
            p = mock.patch.object(self.mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def _run(self, floors: str, table: dict[str, float]) -> tuple[int, str]:
        self.floors.write_text(floors, encoding="utf-8")
        err = io.StringIO()
        with (
            mock.patch.object(self.mod, "_line_table", return_value=table),
            mock.patch.object(sys, "stderr", err),
            mock.patch.object(sys, "stdout", io.StringIO()),
        ):
            rc = self.mod.main([])
        return rc, err.getvalue()

    def test_unlisted_module_below_tier_minimum_fails(self):
        rc, err = self._run(
            '[coverage]\noverall = 90\n[files]\n"clipvault/a.py" = 90\n',
            {"TOTAL": 95.0, "clipvault/a.py": 95.0, "clipvault/new.py": 60.0},
        )
        self.assertEqual(rc, 1)
        self.assertIn("clipvault/new.py", err)

    def test_listed_floor_below_tier_minimum_fails(self):
        rc, err = self._run(
            '[coverage]\noverall = 90\n[files]\n"clipvault/a.py" = 70\n',
            {"TOTAL": 95.0, "clipvault/a.py": 99.0},
        )
        self.assertEqual(rc, 1)
        self.assertIn("tier minimum", err)

    def test_all_modules_at_or_above_minimum_pass(self):
        rc, _err = self._run(
            '[coverage]\noverall = 90\n[files]\n"clipvault/a.py" = 90\n',
            {"TOTAL": 95.0, "clipvault/a.py": 95.0, "clipvault/b.py": 85.0},
        )
        self.assertEqual(rc, 0)


class TestRatchetTruncates(unittest.TestCase):
    def test_floor_never_exceeds_measurement(self):
        """96.6% measured must give a 96 floor, not 97 (which would fail the gate)."""
        mod = _load("ratchet_coverage_floors")
        payload = {
            "totals": {"num_statements": 1000, "covered_lines": 966},
            "files": {
                "clipvault/a.py": {"summary": {"num_statements": 1000, "covered_lines": 966}}
            },
        }

        def fake_run(cmd, **_kw):
            Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps(payload), encoding="utf-8")

        with mock.patch.object(mod.subprocess, "run", side_effect=fake_run):
            total, files = mod._line_table()
        self.assertEqual(total, 96)
        self.assertEqual(files["clipvault/a.py"], 96)


if __name__ == "__main__":
    unittest.main()
