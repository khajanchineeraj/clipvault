#!/usr/bin/env python3
"""Raise tests/coverage_floors.toml to match current **line** coverage (never lower)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "tests" / "coverage_floors.toml"


def _line_table() -> tuple[int, dict[str, int]]:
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

    totals = payload.get("totals", {})
    n = int(totals.get("num_statements") or 0)
    c = int(totals.get("covered_lines") or 0)
    # Truncate, never round: a floor must not exceed what was measured.
    total = 100 if n == 0 else int(100.0 * c / n)
    files: dict[str, int] = {}
    for key, info in payload.get("files", {}).items():
        rel = key.replace("\\", "/")
        if "/clipvault/" in rel:
            rel = "clipvault/" + rel.split("/clipvault/", 1)[1]
        elif not rel.startswith("clipvault/"):
            continue
        summary = info.get("summary", {})
        n_stmt = int(summary.get("num_statements") or 0)
        covered = int(summary.get("covered_lines") or 0)
        files[rel] = 100 if n_stmt == 0 else int(100.0 * covered / n_stmt)
    return total, files


def main() -> int:
    if not (ROOT / ".coverage").is_file():
        print("ERROR: run coverage first", file=sys.stderr)
        return 1
    total, files = _line_table()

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
        "# Per-file and overall coverage floors (line %). Ratchet UP only via",
        "# scripts/ratchet_coverage_floors.py after a green coverage run.",
        "# Security modules: also require 100% branch via check_security_coverage.py.",
        "",
        "[coverage]",
        f"overall = {overall}",
        "",
        "[files]",
    ]
    all_paths = sorted(set(files) | set(existing_files))
    for path in all_paths:
        floor = max(existing_files.get(path, 0), files.get(path, 0))
        lines.append(f'"{path}" = {floor}')
    FLOORS.parent.mkdir(parents=True, exist_ok=True)
    FLOORS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {FLOORS} (overall={overall}, files={len(all_paths)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
