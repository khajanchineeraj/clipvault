"""Unit tests for scripts/check_fix_has_regression.py (mocked subprocess runs)."""

from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_fix_has_regression.py"

IMPORT_ERR = "ImportError: cannot import name 'whats_new' from 'clipvault'"
ASSERT_ERR = (
    "FAIL: test_paste (tests.test_a.T.test_paste)\n"
    "AssertionError: False is not true\n\nRan 3 tests in 0.1s\n\nFAILED (failures=1)\n"
)
SETUP_ERR = (
    "ERROR: setUpClass (tests.test_a.T)\nRuntimeError: no display\n\n"
    "Ran 0 tests in 0.0s\n\nFAILED (errors=1)\n"
)
CRASH = "Fatal Python error: Segmentation fault\n"
PER_TEST_SETUP_ERR = (
    "ERROR: test_paste (tests.test_a.T.test_paste)\n"
    "-------\nTraceback (most recent call last):\n"
    '  File "/t/tests/test_a.py", line 9, in setUp\n    self.win = make()\n'
    "RuntimeError: no display\n\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n"
)
BODY_ERR = (
    "ERROR: test_paste (tests.test_a.T.test_paste)\n"
    "-------\nTraceback (most recent call last):\n"
    '  File "/t/tests/test_a.py", line 14, in test_paste\n    win.paste()\n'
    "AttributeError: no paste\n\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n"
)


def _load():
    spec = importlib.util.spec_from_file_location("check_fix_has_regression", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_fix_has_regression"] = mod
    spec.loader.exec_module(mod)
    return mod


def _proc(rc: int, stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout="", stderr=stderr)


class TestRunTestsAgainstParent(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        # Silence the gate's own HARNESS ERROR prints: the gate classifies a
        # parent-tree run by scanning its output for import-error text.
        patches = [
            mock.patch.object(self.mod.subprocess, "check_call"),
            mock.patch.object(self.mod.shutil, "copy2"),
            mock.patch.object(self.mod.shutil, "which", return_value=None),
            mock.patch.object(self.mod.sys, "stderr", io.StringIO()),
            mock.patch.object(self.mod.sys, "stdout", io.StringIO()),
        ]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.check_call = self.mocks[0]

    def _run(self, results):
        with mock.patch.object(self.mod.subprocess, "run", side_effect=results):
            return self.mod._run_tests_against_parent(
                "a" * 40, ["tests/test_a.py", "tests/test_b.py"]
            )

    def test_import_error_in_one_module_does_not_hide_real_failure(self):
        """A later-feature test that cannot import must not void a real failure."""
        rc = self._run([_proc(1, IMPORT_ERR), _proc(1, ASSERT_ERR)])
        self.assertEqual(rc, 0)

    def test_import_errors_only_is_harness_error(self):
        """Import failures alone are never regression proof."""
        rc = self._run([_proc(1, IMPORT_ERR), _proc(0)])
        self.assertEqual(rc, 2)

    def test_all_pass_on_parent_proves_nothing(self):
        rc = self._run([_proc(0), _proc(0)])
        self.assertEqual(rc, 1)

    def test_timeout_is_harness_error(self):
        """A hang is a harness error even if another module would fail."""
        timeout = subprocess.TimeoutExpired(cmd="unittest", timeout=120)
        rc = self._run([timeout, _proc(1, ASSERT_ERR)])
        self.assertEqual(rc, 2)

    def test_fixture_setup_error_is_harness_error(self):
        """setUpClass errors run no test, so they are not regression proof."""
        rc = self._run([_proc(1, SETUP_ERR), _proc(0)])
        self.assertEqual(rc, 2)

    def test_crash_without_test_result_is_harness_error(self):
        rc = self._run([_proc(-11, CRASH), _proc(0)])
        self.assertEqual(rc, 2)

    def test_smoke_only_returns_distinct_code(self):
        rc = self.mod._run_tests_against_parent("a" * 40, ["scripts/smoke_ui.py"])
        self.assertEqual(rc, 3)

    def test_parent_export_includes_scripts(self):
        """Tests of CI scripts must load the parent's script, not a missing file."""
        self._run([_proc(0), _proc(0)])
        archive_cmd = self.check_call.call_args_list[0].args[0]
        # Whole parent tree: no pathspec that could leave manifests or data out.
        self.assertEqual(archive_cmd, ["git", "archive", "a" * 40])

    def test_per_test_setup_error_is_harness_error(self):
        """An ERROR raised in setUp is a fixture problem, not regression proof."""
        rc = self._run([_proc(1, PER_TEST_SETUP_ERR), _proc(0)])
        self.assertEqual(rc, 2)

    def test_error_in_test_body_is_proof(self):
        rc = self._run([_proc(1, BODY_ERR), _proc(0)])
        self.assertEqual(rc, 0)


class TestMainSkipsDeletedTests(unittest.TestCase):
    """A test file added with a fix and deleted later must not crash the gate."""

    def setUp(self):
        self.mod = _load()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)

    def _git(self, *args: str) -> str:
        return subprocess.check_output(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=self.repo,
            text=True,
        ).strip()

    def test_deleted_test_file_is_not_collected(self):
        self._git("init", "-q")
        (self.repo / "tests").mkdir()
        (self.repo / "README").write_text("x\n", encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-qm", "chore: base")
        base = self._git("rev-parse", "HEAD")
        (self.repo / "tests" / "test_old.py").write_text("", encoding="utf-8")
        (self.repo / "tests" / "test_new.py").write_text("", encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-qm", "fix: something")
        self._git("rm", "-q", "tests/test_old.py")
        self._git("commit", "-qm", "test: drop duplicate suite")

        with (
            mock.patch.object(self.mod, "ROOT", self.repo),
            mock.patch.object(self.mod, "_run_tests_against_parent", return_value=0) as run,
            mock.patch.object(self.mod.sys, "stdout", io.StringIO()),
        ):
            rc = self.mod.main(["--base", base])
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_args.args[1], ["tests/test_new.py"])


if __name__ == "__main__":
    unittest.main()
