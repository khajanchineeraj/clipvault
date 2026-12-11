"""Unit tests for scripts/unittest_watchdog.py (per-test hang watchdog)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "unittest_watchdog.py"

SAMPLE = """
import unittest

class Sample(unittest.TestCase):
    def test_quick(self):
        pass
{extra}
"""

HANGING = """
    def test_spins_forever(self):
        while True:
            pass
"""

FIXTURE_HANG = """

class Stuck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        while True:
            pass

    def test_never_reached(self):
        pass
"""


def _run(extra: str, timeout: str) -> tuple[subprocess.CompletedProcess, float]:
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "test_sample.py").write_text(SAMPLE.format(extra=extra))
        env = dict(os.environ, CLIPVAULT_TEST_TIMEOUT=timeout)
        env.pop("COVERAGE_PROCESS_START", None)
        start = time.monotonic()
        proc = subprocess.run(
            [sys.executable, str(RUNNER), "discover", "-s", tmp, "-v"],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
            check=False,
        )
        return proc, time.monotonic() - start


class TestUnittestWatchdog(unittest.TestCase):
    def test_hanging_test_dumps_stack_and_fails_fast(self):
        proc, elapsed = _run(HANGING, "1")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertLess(elapsed, 30)
        self.assertIn("Timeout (0:00:01)!", proc.stderr)
        # The streamed log names the test, and the dump points into it.
        self.assertIn("test_spins_forever (test_sample.Sample", proc.stderr)
        self.assertRegex(proc.stderr, r"test_sample\.py\", line \d+ in test_spins_forever")
        self.assertIn("test_quick (test_sample.Sample", proc.stderr)

    def test_hang_in_class_fixture_is_caught(self):
        proc, elapsed = _run(FIXTURE_HANG, "1")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertLess(elapsed, 30)
        self.assertIn("Timeout (0:00:01)!", proc.stderr)
        self.assertRegex(proc.stderr, r"test_sample\.py\", line \d+ in setUpClass")

    def test_passing_suite_exits_zero(self):
        proc, _ = _run("", "1")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Ran 1 test", proc.stderr)
        self.assertNotIn("Timeout", proc.stderr)

    def test_bad_timeout_value_fails(self):
        for bad in ("abc", "0", "-5"):
            with self.subTest(bad=bad):
                proc, _ = _run("", bad)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("CLIPVAULT_TEST_TIMEOUT", proc.stderr)


if __name__ == "__main__":
    unittest.main()
