#!/usr/bin/env python3
"""Enforce per-file and overall coverage floors from tests/coverage_floors.toml.

Floors are **line** coverage percent (branch is gated separately for
security-critical modules). Fails if any listed file drops below its floor,
TOTAL drops below overall, a listed floor is below the tier minimum, or a
clipvault/ module without an entry is below the tier minimum. Use
scripts/ratchet_coverage_floors.py to raise floors.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "tests" / "coverage_floors.toml"
# Non-security modules must reach at least this line coverage (docs/TESTING.md).
TIER_MIN = 85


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


def _line_table() -> dict[str, float]:
    """Return relative path → exact line coverage percent (0–100, unrounded)."""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        json_path = Path(tf.name)
    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "coverage",
                "json",
                "-o",
                str(json_path),
                "--pretty-print",
                "--fail-under=0",
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    finally:
        json_path.unlink(missing_ok=True)

    table: dict[str, float] = {}
    totals = payload.get("totals", {})
    n = int(totals.get("num_statements") or 0)
    c = int(totals.get("covered_lines") or 0)
    # Keep exact percentages so a 100% floor fails when any statement is uncovered
    # (int(round(249/250*100)) == 100 would falsely pass).
    table["TOTAL"] = 100.0 if n == 0 else (100.0 * c / n)

    for key, info in payload.get("files", {}).items():
        rel = key.replace("\\", "/")
        if "/clipvault/" in rel:
            rel = "clipvault/" + rel.split("/clipvault/", 1)[1]
        elif not rel.startswith("clipvault/"):
            continue
        summary = info.get("summary", {})
        n_stmt = int(summary.get("num_statements") or 0)
        covered = int(summary.get("covered_lines") or 0)
        pct = 100.0 if n_stmt == 0 else (100.0 * covered / n_stmt)
        table[rel] = pct
    return table


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    if not FLOORS.is_file():
        print(f"ERROR: missing {FLOORS}", file=sys.stderr)
        return 1
    if not (ROOT / ".coverage").is_file():
        print("ERROR: no .coverage data — run unit tests under coverage first", file=sys.stderr)
        return 1
    overall_floor, file_floors = _parse_floors(FLOORS.read_text(encoding="utf-8"))
    table = _line_table()
    errors: list[str] = []
    total = table.get("TOTAL")
    if total is None:
        errors.append("could not parse TOTAL from coverage data")
    elif total < overall_floor:
        errors.append(f"TOTAL {total:g}% < overall floor {overall_floor}%")
    for path, floor in sorted(file_floors.items()):
        pct = table.get(path)
        if pct is None:
            errors.append(f"missing coverage row for {path} (floor {floor}%)")
        elif pct < floor:
            errors.append(f"{path}: {pct:g}% < floor {floor}%")
        if floor < TIER_MIN:
            errors.append(f"{path}: floor {floor}% is below the {TIER_MIN}% tier minimum")
    for path, pct in sorted(table.items()):
        if path == "TOTAL" or path in file_floors:
            continue
        if pct < TIER_MIN:
            errors.append(f"{path}: {pct:g}% < {TIER_MIN}% tier minimum (no floor entry)")
    if errors:
        print("COVERAGE FLOORS FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(
        f"COVERAGE FLOORS OK (overall>={overall_floor}%, "
        f"{len(file_floors)} file floors; TOTAL={total:g}%)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
