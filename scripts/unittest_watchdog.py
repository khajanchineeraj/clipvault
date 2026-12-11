#!/usr/bin/env python3
"""Run ``python -m unittest`` with a hang watchdog.

Takes the same arguments as ``python -m unittest`` (e.g. ``discover -s tests -v``).
If no test starts for CLIPVAULT_TEST_TIMEOUT seconds (default 30), faulthandler
dumps every thread's Python stack to stderr and the process exits with status 1.
The timer is re-armed at the start of each test, so one window holds a test plus
any class/module fixtures run before the next test starts (tearDownClass, the
next setUpClass, ...). A hang in any of them, or in discovery/imports, trips it.

Why: a test stuck in a loop (e.g. a GTK notify echo) used to grow until the CI
runner was killed, with no hint of which test hung. Now it fails fast with a
stack trace. The whole suite runs in ~25 s on CI, so 30 s per test is a wide
margin, and well under the ~90 s it took a looping test to kill the runner.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import unittest

DEFAULT_TIMEOUT = 30.0
NO_TESTS_EXITCODE = 5  # same as python -m unittest (3.12+)


def timeout_from_env() -> float:
    raw = os.environ.get("CLIPVAULT_TEST_TIMEOUT", "").strip()
    if not raw:
        return DEFAULT_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        sys.exit(f"ERROR: CLIPVAULT_TEST_TIMEOUT must be a number of seconds, got {raw!r}")
    if value <= 0:
        sys.exit(f"ERROR: CLIPVAULT_TEST_TIMEOUT must be > 0, got {raw!r}")
    return value


class WatchdogResult(unittest.TextTestResult):
    timeout = DEFAULT_TIMEOUT

    def startTest(self, test):
        faulthandler.dump_traceback_later(self.timeout, exit=True)
        super().startTest(test)
        # Make sure "test_x (...) ..." is out before the test runs, so the
        # streamed log names the test that hangs.
        self.stream.flush()


class WatchdogRunner(unittest.TextTestRunner):
    resultclass = WatchdogResult


def main() -> None:
    timeout = timeout_from_env()
    WatchdogResult.timeout = timeout
    print(f"unittest watchdog: {timeout:g}s per test (CLIPVAULT_TEST_TIMEOUT)", file=sys.stderr)
    # Armed before discovery so a hang while importing test modules is caught too.
    faulthandler.dump_traceback_later(timeout, exit=True)
    sys.argv[0] = "python -m unittest"
    prog = unittest.main(module=None, testRunner=WatchdogRunner, exit=False)
    faulthandler.cancel_dump_traceback_later()
    result = prog.result
    if result.testsRun == 0 and not result.skipped:
        sys.exit(NO_TESTS_EXITCODE)
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
