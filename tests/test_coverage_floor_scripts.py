"""Unit tests for scripts/check_coverage_floors.py and check_security_coverage.py tiers."""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REAL_FLOORS = ROOT / "tests" / "coverage_floors.toml"

TIERS = """
[tiers.security]
line = 100
branch = 100
modules = ["clipvault/crypto.py"]

[tiers.core]
line = 90
modules = ["clipvault/cli.py"]

[tiers.ui]
line = 85
modules = ["clipvault/gui.py"]
"""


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

    def _run(self, table: dict[str, float], floors: str = TIERS) -> tuple[int, str]:
        self.floors.write_text(floors, encoding="utf-8")
        err = io.StringIO()
        with (
            mock.patch.object(self.mod, "_line_table", return_value=table),
            mock.patch.object(sys, "stderr", err),
            mock.patch.object(sys, "stdout", io.StringIO()),
        ):
            rc = self.mod.main([])
        return rc, err.getvalue()

    def _ok_table(self) -> dict[str, float]:
        return {"clipvault/crypto.py": 100.0, "clipvault/cli.py": 90.0, "clipvault/gui.py": 85.0}

    def test_every_module_at_its_tier_minimum_passes(self):
        rc, err = self._run(self._ok_table())
        self.assertEqual(rc, 0, err)

    def test_module_in_no_tier_fails(self):
        rc, err = self._run({**self._ok_table(), "clipvault/new.py": 100.0})
        self.assertEqual(rc, 1)
        self.assertIn("clipvault/new.py: not in any tier", err)

    def test_module_in_two_tiers_fails(self):
        floors = TIERS.replace('modules = ["clipvault/gui.py"]', 'modules = ["clipvault/cli.py"]')
        rc, err = self._run({"clipvault/crypto.py": 100.0, "clipvault/cli.py": 99.0}, floors)
        self.assertEqual(rc, 1)
        self.assertIn("listed in tiers 'core' and 'ui'", err)

    def test_core_module_below_core_minimum_fails_though_above_ui(self):
        rc, err = self._run({**self._ok_table(), "clipvault/cli.py": 89.9})
        self.assertEqual(rc, 1)
        self.assertIn("clipvault/cli.py: 89.9% < 90% (core tier)", err)

    def test_ui_module_below_ui_minimum_fails(self):
        rc, err = self._run({**self._ok_table(), "clipvault/gui.py": 84.99})
        self.assertEqual(rc, 1)
        self.assertIn("(ui tier)", err)

    def test_security_module_one_line_short_fails(self):
        """Exact percent: 249/250 must not round up to 100."""
        rc, err = self._run({**self._ok_table(), "clipvault/crypto.py": 100.0 * 249 / 250})
        self.assertEqual(rc, 1)
        self.assertIn("(security tier)", err)

    def test_listed_module_missing_from_coverage_data_fails(self):
        table = self._ok_table()
        del table["clipvault/gui.py"]
        rc, err = self._run(table)
        self.assertEqual(rc, 1)
        self.assertIn("clipvault/gui.py: in tier 'ui' but not in coverage data", err)

    def test_malformed_tier_fails(self):
        rc, err = self._run(self._ok_table(), '[tiers.core]\nline = "90"\nmodules = []\n')
        self.assertEqual(rc, 1)
        self.assertIn("cannot parse 'line = \"90\"'", err)

    def test_tier_without_line_minimum_fails(self):
        rc, err = self._run(self._ok_table(), '[tiers.core]\nmodules = ["clipvault/cli.py"]\n')
        self.assertEqual(rc, 1)
        self.assertIn("needs an integer line", err)

    def test_tier_with_no_modules_fails(self):
        rc, err = self._run(self._ok_table(), TIERS + "\n[tiers.empty]\nline = 90\nmodules = []\n")
        self.assertEqual(rc, 1)
        self.assertIn("tier 'empty' has no modules", err)

    def test_no_tiers_fails(self):
        rc, err = self._run(self._ok_table(), "# only a comment\n")
        self.assertEqual(rc, 1)
        self.assertIn("no [tiers.*] tables", err)


class TestParseTiersToml(unittest.TestCase):
    """The tier file is parsed without tomllib (Python 3.11+; we support 3.10)."""

    def setUp(self):
        self.parse = _load("check_coverage_floors").parse_tiers_toml

    def test_multiline_and_inline_arrays(self):
        text = (
            "# comment\n[tiers.a]\nline = 90\nmodules = [\n"
            '  "clipvault/x.py",\n  "clipvault/y.py"\n]\n'
            '[tiers.b]\nline = 85\nbranch = 80\nmodules = ["clipvault/z.py"]\n'
        )
        self.assertEqual(
            self.parse(text),
            {
                "a": {"line": 90, "modules": ["clipvault/x.py", "clipvault/y.py"]},
                "b": {"line": 85, "branch": 80, "modules": ["clipvault/z.py"]},
            },
        )

    def test_unknown_syntax_is_rejected_not_ignored(self):
        for text in (
            "[coverage]\noverall = 95\n",
            "[tiers.a]\nline = 90 # inline comment\n",
            "[tiers.a]\nmodules = [clipvault/x.py]\n",
            '[tiers.a]\nmodules = [\n"clipvault/x.py"\n',
            "[tiers.a]\n[tiers.a]\n",
            "line = 90\n",
            "[tiers.a]\nmodules = 5\n",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.parse(text)

    def test_repeated_key_in_a_tier_is_rejected(self):
        """A second `line` must not silently lower the minimum (CodeRabbit, PR #40)."""
        base = '[tiers.core]\nline = 90\nmodules = ["clipvault/cli.py"]\n'
        for extra, key in (
            ("line = 85\n", "'line'"),
            ('modules = ["clipvault/gui.py"]\n', "'modules'"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError) as cm:
                self.parse(base + extra)
            self.assertIn(f"{key} set twice in one tier", str(cm.exception))

    def test_same_key_in_different_tiers_is_fine(self):
        tiers = self.parse(TIERS)
        self.assertEqual([t["line"] for t in tiers.values()], [100, 90, 85])

    def test_tests_do_not_need_tomllib(self):
        with mock.patch.dict(sys.modules, {"tomllib": None}):
            floors = _load("check_coverage_floors")
            security = _load("check_security_coverage")
            self.assertIn("security", floors.load_tiers(REAL_FLOORS))
            self.assertIn("clipvault/crypto.py", security.security_modules())


class TestRealTierFile(unittest.TestCase):
    def test_every_clipvault_module_is_in_exactly_one_tier(self):
        tiers = _load("check_coverage_floors").load_tiers(REAL_FLOORS)
        listed = [m for t in tiers.values() for m in t["modules"]]
        on_disk = sorted(f"clipvault/{p.name}" for p in (ROOT / "clipvault").glob("*.py"))
        self.assertEqual(len(listed), len(set(listed)), "module listed twice")
        self.assertEqual(sorted(listed), on_disk)

    def test_security_tier_is_full_line_and_branch(self):
        tiers = _load("check_coverage_floors").load_tiers(REAL_FLOORS)
        self.assertEqual(tiers["security"]["line"], 100)
        self.assertEqual(tiers["security"]["branch"], 100)


class TestSecurityGateReadsTiers(unittest.TestCase):
    def setUp(self):
        self.mod = _load("check_security_coverage")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "floors.toml"

    def test_security_list_comes_from_toml(self):
        self.path.write_text(TIERS, encoding="utf-8")
        self.assertEqual(self.mod.security_modules(self.path), ("clipvault/crypto.py",))

    def test_real_file_lists_the_security_modules(self):
        self.assertEqual(
            set(self.mod.security_modules()),
            {
                "clipvault/crypto.py",
                "clipvault/lock.py",
                "clipvault/memory_store.py",
                "clipvault/sandbox.py",
                "clipvault/secrets.py",
                "clipvault/storage.py",
            },
        )

    def test_missing_security_tier_fails_the_gate(self):
        self.path.write_text('[tiers.core]\nline = 90\nmodules = ["clipvault/cli.py"]\n')
        tmp_root = self.path.parent
        (tmp_root / ".coverage").write_text("", encoding="utf-8")
        err = io.StringIO()
        with (
            mock.patch.object(self.mod, "ROOT", tmp_root),
            mock.patch.object(self.mod, "FLOORS", self.path),
            mock.patch.object(sys, "stderr", err),
        ):
            rc = self.mod.main()
        self.assertEqual(rc, 1)
        self.assertIn("[tiers.security] modules is missing or empty", err.getvalue())


if __name__ == "__main__":
    unittest.main()
