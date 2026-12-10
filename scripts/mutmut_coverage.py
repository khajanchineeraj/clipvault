#!/usr/bin/env python3
"""Run the whole unit suite under coverage with one context per test.

Used by scripts/run_mutmut.sh before mutmut runs. mutmut --use-coverage skips
lines no test executes (as before); mutmut_config.py uses the per-test
contexts to run only the tests that execute a mutated line. Code that runs
outside a test (imports, class and module fixtures) keeps the empty context.

Exits non-zero if any test fails, like `coverage run -m unittest discover`.

Coverage runs with its classic C tracer (COVERAGE_CORE=ctrace). On Python 3.14
its default core is sys.monitoring, which stops watching a line after its first
hit: a line run by several tests was then credited only to the first, so
mutmut ran each mutant against one test and ~90 killable mutants "survived".
"""

from __future__ import annotations

import os
import sys
import unittest

import coverage

# Per-test contexts need every test that runs a line; see the module docstring.
CORE = "ctrace"


def main() -> int:
    os.environ["COVERAGE_CORE"] = CORE
    cov = coverage.Coverage(data_file=".coverage")
    cov.erase()
    cov.start()

    class ContextResult(unittest.TextTestResult):
        def startTest(self, test):
            cov.switch_context(test.id())
            super().startTest(test)

        def stopTest(self, test):
            super().stopTest(test)
            cov.switch_context("")

    try:
        suite = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
        runner = unittest.TextTestRunner(resultclass=ContextResult, verbosity=0)
        result = runner.run(suite)
    finally:
        cov.stop()
        cov.save()
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
