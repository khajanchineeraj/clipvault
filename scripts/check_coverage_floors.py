#!/usr/bin/env python3
"""Enforce per-file and overall coverage floors from tests/coverage_floors.toml.

Fails if any listed file drops below its floor, or TOTAL below overall.
Use scripts/ratchet_coverage_floors.py to raise floors after improvements.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "tests" / "coverage_floors.toml"


def _parse_floors(text: str) -> tuple[int, dict[str, int]]:
    overall = 0
    files: dict[str, int] = {}
    section = None
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("["):
            section = s.strip("[]")
            continue
        if "=" not in s:
            continue
        key, _, val = s.partition("=")
        key = key.strip()
        val = int(val.strip().split()[0])
        if section in (None, "coverage"):
            if key == "overall":
                overall = val
        elif section == "files":
            files[key.strip('"').strip("'")] = val
    return overall, files


def _coverage_table() -> dict[str, int]:
    out = subprocess.check_output(
        [sys.executable, "-m", "coverage", "report", "--precision=0"],
        cwd=ROOT,
        text=True,
    )
    table: dict[str, int] = {}
    for line in out.splitlines():
        # clipvault/foo.py  100  20  80%
        m = re.match(r"^(clipvault/\S+\.py)\s+\d+\s+\d+\s+(\d+)%", line)
        if m:
            table[m.group(1)] = int(m.group(2))
        m2 = re.match(r"^TOTAL\s+\d+\s+\d+\s+(\d+)%", line)
        if m2:
            table["TOTAL"] = int(m2.group(1))
    return table


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.parse_args(argv)
    if not FLOORS.is_file():
        print(f"ERROR: missing {FLOORS}", file=sys.stderr)
        return 1
    # Need a prior coverage run
    if not (ROOT / ".coverage").is_file():
        print("ERROR: no .coverage data — run unit tests under coverage first", file=sys.stderr)
        return 1
    overall_floor, file_floors = _parse_floors(FLOORS.read_text(encoding="utf-8"))
    table = _coverage_table()
    errors: list[str] = []
    total = table.get("TOTAL")
    if total is None:
        errors.append("could not parse TOTAL from coverage report")
    elif total < overall_floor:
        errors.append(f"TOTAL {total}% < overall floor {overall_floor}%")
    for path, floor in sorted(file_floors.items()):
        pct = table.get(path)
        if pct is None:
            errors.append(f"missing coverage row for {path} (floor {floor}%)")
        elif pct < floor:
            errors.append(f"{path}: {pct}% < floor {floor}%")
    if errors:
        print("COVERAGE FLOORS FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(
        f"COVERAGE FLOORS OK (overall>={overall_floor}%, "
        f"{len(file_floors)} file floors; TOTAL={total}%)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
