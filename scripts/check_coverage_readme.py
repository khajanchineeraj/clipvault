#!/usr/bin/env python3
"""Fail if README.md coverage figure is stale vs measured coverage.py total.

Looks for ``<!-- COVERAGE_PCT:NN -->`` (integer percent) in README.md and
compares it to ``coverage report`` total for the configured ``.coveragerc``.
Must run after ``coverage run`` (ci_local runs unit tests first).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
MARKER_RE = re.compile(r"<!--\s*COVERAGE_PCT:(\d+)\s*-->")


def measured_percent() -> int:
    out = subprocess.check_output(
        [sys.executable, "-m", "coverage", "report", "--format=total"],
        cwd=ROOT,
        text=True,
    ).strip()
    # coverage 7 may print "61" or "61%"
    m = re.search(r"(\d+)", out)
    if not m:
        raise SystemExit(f"Could not parse coverage total from: {out!r}")
    return int(m.group(1))


def readme_percent() -> int:
    text = README.read_text(encoding="utf-8")
    m = MARKER_RE.search(text)
    if not m:
        raise SystemExit("README.md missing coverage marker <!-- COVERAGE_PCT:NN -->")
    return int(m.group(1))


def main() -> int:
    expected = readme_percent()
    actual = measured_percent()
    if actual != expected:
        print(
            f"COVERAGE README STALE: README claims {expected}% but "
            f"coverage report is {actual}% — update the README figure "
            f"and <!-- COVERAGE_PCT:{actual} --> marker",
            file=sys.stderr,
        )
        return 1
    print(f"COVERAGE README OK ({actual}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
