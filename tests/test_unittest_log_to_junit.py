"""Unit tests for scripts/unittest_log_to_junit.py."""

from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "unittest_log_to_junit", ROOT / "scripts" / "unittest_log_to_junit.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestParseLog(unittest.TestCase):
    def setUp(self):
        self.mod = _load()

    def test_diagnostic_between_identity_and_status_keeps_the_test(self):
        log = (
            "test_corrupt (tests.test_config.T.test_corrupt) ... "
            "ERROR:clipvault.config:Failed to load config: boom\n"
            "ok\n"
        )
        rows = self.mod.parse_log(log)
        self.assertEqual(rows, [("tests.test_config.T.test_corrupt", "test_corrupt", "PASS", "")])

    def test_python310_class_only_ids_get_the_method(self):
        log = "test_a (pkg.C) ... ok\ntest_b (pkg.C) ... FAIL\n"
        ids = [r[0] for r in self.mod.parse_log(log)]
        self.assertEqual(ids, ["pkg.C.test_a", "pkg.C.test_b"])

    def test_error_is_distinct_from_failure(self):
        log = "test_a (pkg.C.test_a) ... ERROR\ntest_b (pkg.C.test_b) ... FAIL\n"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "j.xml"
            self.mod.write_junit(out, sha="x", rows=self.mod.parse_log(log))
            suite = ElementTree.parse(out).getroot()
        self.assertEqual(suite.get("errors"), "1")
        self.assertEqual(suite.get("failures"), "1")
        self.assertIsNotNone(suite.find("testcase[@name='test_a']/error"))
        self.assertIsNotNone(suite.find("testcase[@name='test_b']/failure"))

    def test_interrupted_test_is_recorded_as_error(self):
        rows = self.mod.parse_log(
            "test_a (pkg.C.test_a) ... \nTraceback (most recent call last):\n"
        )
        self.assertEqual(rows[0][2], "ERROR")

    def test_count_mismatch_with_summary_fails(self):
        log = "test_a (pkg.C.test_a) ... ok\n\nRan 2 tests in 0.1s\n"
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "u.log"
            src.write_text(log, encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                rc = self.mod.main(["--log", str(src), "--out", str(Path(td) / "j.xml")])
        self.assertEqual(rc, 1)

    # Real `python3 -m unittest -v` output for failing / skipped fixtures.
    FIXTURE_LOG = (
        "setUpClass (pkg.A) ... ERROR\n"
        "test_c (pkg.B.test_c) ... ok\n"
        "tearDownClass (pkg.B) ... ERROR\n"
        "setUpClass (pkg.C) ... skipped 'no display'\n"
        "tearDownModule (pkg) ... ERROR\n"
        "\n"
        "Ran 1 test in 0.001s\n"
        "FAILED (errors=3, skipped=1)\n"
    )

    def test_fixture_errors_and_skips_are_reported(self):
        rows = self.mod.parse_log(self.FIXTURE_LOG)
        by_id = {r[0]: r[2] for r in rows}
        self.assertEqual(
            by_id,
            {
                "pkg.A.setUpClass": "ERROR",
                "pkg.B.test_c": "PASS",
                "pkg.B.tearDownClass": "ERROR",
                "pkg.C.setUpClass": "SKIP",
                "pkg.tearDownModule": "ERROR",
            },
        )

    def test_fixture_records_are_not_counted_as_test_methods(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "u.log"
            out = Path(td) / "j.xml"
            src.write_text(self.FIXTURE_LOG, encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                rc = self.mod.main(["--log", str(src), "--out", str(out)])
            suite = ElementTree.parse(out).getroot()
        self.assertEqual(rc, 0)
        self.assertEqual(suite.get("errors"), "3")
        self.assertEqual(suite.get("skipped"), "1")

    def test_fixture_status_after_diagnostics(self):
        rows = self.mod.parse_log("setUpModule (pkg) ... \nWARNING:x:slow\nERROR\n")
        self.assertEqual(rows, [("pkg.setUpModule", "setUpModule", "ERROR", "")])


if __name__ == "__main__":
    unittest.main()
