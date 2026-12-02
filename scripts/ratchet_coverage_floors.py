#!/usr/bin/env python3
"""Raise tests/coverage_floors.toml to match the current coverage report (never lower)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "tests" / "coverage_floors.toml"


def main() -> int:
    if not (ROOT / ".coverage").is_file():
        print("ERROR: run coverage first", file=sys.stderr)
        return 1
    out = subprocess.check_output(
        [sys.executable, "-m", "coverage", "report", "--precision=0"],
        cwd=ROOT,
        text=True,
    )
    files: dict[str, int] = {}
    total = 0
    for line in out.splitlines():
        m = re.match(r"^(clipvault/\S+\.py)\s+\d+\s+\d+\s+(\d+)%", line)
        if m:
            files[m.group(1)] = int(m.group(2))
        m2 = re.match(r"^TOTAL\s+\d+\s+\d+\s+(\d+)%", line)
        if m2:
            total = int(m2.group(1))

    existing_overall = 0
    existing_files: dict[str, int] = {}
    if FLOORS.is_file():
        section = None
        for line in FLOORS.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("["):
                section = s.strip("[]")
                continue
            if "=" not in s or s.startswith("#"):
                continue
            k, _, v = s.partition("=")
            k, v = k.strip().strip('"'), int(v.strip().split()[0])
            if section == "coverage" and k == "overall":
                existing_overall = v
            elif section == "files":
                existing_files[k] = v

    overall = max(existing_overall, total)
    lines = [
        "# Per-file and overall coverage floors. Ratchet UP only via",
        "# scripts/ratchet_coverage_floors.py after a green coverage run.",
        "",
        "[coverage]",
        f"overall = {overall}",
        "",
        "[files]",
    ]
    all_paths = sorted(set(files) | set(existing_files))
    for path in all_paths:
        floor = max(existing_files.get(path, 0), files.get(path, 0))
        # Skip omitted / empty modules
        if path in files or path in existing_files:
            lines.append(f'"{path}" = {floor}')
    FLOORS.parent.mkdir(parents=True, exist_ok=True)
    FLOORS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {FLOORS} (overall={overall}, files={len(all_paths)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
