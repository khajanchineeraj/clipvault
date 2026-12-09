#!/usr/bin/env python3
"""Run the whole unit suite under coverage with one context per test.

Used by scripts/run_mutmut.sh before mutmut runs. mutmut --use-coverage skips
lines no test executes (as before); mutmut_config.py uses the per-test
contexts to run only the tests that execute a mutated line. Code that runs
outside a test (imports, class and module fixtures) keeps the empty context.

Exits non-zero if any test fails, like `coverage run -m unittest discover`.
"""

from __future__ import annotations

import sys
import unittest

import coverage


def main() -> int:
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
