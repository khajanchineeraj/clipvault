"""scripts/mutmut_coverage.py: every test that runs a line gets its context."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mutmut_coverage.py"


@unittest.skipUnless(
    importlib.util.find_spec("coverage"),
    "EXPLICIT: coverage.py not installed (mutmut tooling only)",
)
class TestPerTestContexts(unittest.TestCase):
    def test_shared_line_is_credited_to_every_test(self):
        """On Python 3.14 the default sys.monitoring core credited only the first test."""
        import coverage

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
            (root / "tests" / "test_a.py").write_text(
                textwrap.dedent(
                    """
                    import unittest
                    import mod

                    class A(unittest.TestCase):
                        def test_one(self):
                            self.assertEqual(mod.f(), 1)

                        def test_two(self):
                            self.assertEqual(mod.f(), 1)
                    """
                ),
                encoding="utf-8",
            )
            env = {k: v for k, v in os.environ.items() if not k.startswith("COVERAGE")}
            # The child must import the same coverage.py as this process (on CI it
            # may live outside the default path); the toy project goes first.
            coverage_home = str(Path(coverage.__file__).resolve().parents[1])
            env["PYTHONPATH"] = os.pathsep.join(
                [str(root), coverage_home, *filter(None, [os.environ.get("PYTHONPATH")])]
            )
            proc = subprocess.run(
                [sys.executable, str(SCRIPT)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            data = coverage.CoverageData(str(root / ".coverage"))
            data.read()
            mod = next(p for p in data.measured_files() if p.endswith("mod.py"))
            self.assertEqual(
                sorted(data.contexts_by_lineno(mod).get(2, [])),
                ["tests.test_a.A.test_one", "tests.test_a.A.test_two"],
            )


if __name__ == "__main__":
    unittest.main()
