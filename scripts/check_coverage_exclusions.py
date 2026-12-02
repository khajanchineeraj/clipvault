#!/usr/bin/env python3
"""Fail if clipvault has unlisted ``pragma: no cover`` or stale exclusion entries.

Security-critical modules may only skip lines that appear in
``tests/coverage_exclusions.toml`` with a written reason.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCL = ROOT / "tests" / "coverage_exclusions.toml"
CLIP = ROOT / "clipvault"

PRAGMA_RE = re.compile(r"pragma:\s*no cover", re.I)
# Optional trailing reason after pragma
REASON_RE = re.compile(r"pragma:\s*no cover\s*(?:#\s*)?(.*)$", re.I)


def _parse_exclusions(text: str) -> list[dict]:
    entries: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[[exclusion]]"):
            if cur:
                entries.append(cur)
            cur = {}
            continue
        if cur is not None and "=" in s and not s.startswith("#"):
            k, _, v = s.partition("=")
            cur[k.strip()] = v.strip().strip('"').strip("'")
    if cur:
        entries.append(cur)
    return entries


def _pragma_sites() -> list[tuple[str, int, str]]:
    sites = []
    for path in sorted(CLIP.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if PRAGMA_RE.search(line):
                m = REASON_RE.search(line)
                reason = (m.group(1).strip() if m else "") or ""
                sites.append((rel, i, reason))
    return sites


def _covers(entry: dict, file: str, line: int) -> bool:
    if entry.get("file") != file:
        return False
    spec = entry.get("line_or_range") or entry.get("lines") or ""
    if not spec:
        return False
    if "-" in spec:
        a, _, b = spec.partition("-")
        try:
            return int(a) <= line <= int(b)
        except ValueError:
            return False
    try:
        return int(spec) == line
    except ValueError:
        return False


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    if not EXCL.is_file():
        print(f"ERROR: missing {EXCL}", file=sys.stderr)
        return 1
    entries = _parse_exclusions(EXCL.read_text(encoding="utf-8"))
    for e in entries:
        if not e.get("reason"):
            print(f"ERROR: exclusion missing reason: {e}", file=sys.stderr)
            return 1
        if not e.get("file") or not (e.get("line_or_range") or e.get("lines")):
            print(f"ERROR: exclusion missing file/line: {e}", file=sys.stderr)
            return 1

    sites = _pragma_sites()
    errors: list[str] = []
    matched_entries: set[int] = set()
    for file, line, inline_reason in sites:
        if not inline_reason:
            errors.append(f"{file}:{line}: pragma lacks inline reason comment")
        hit = False
        for idx, e in enumerate(entries):
            if _covers(e, file, line):
                matched_entries.add(idx)
                hit = True
                break
        if not hit:
            errors.append(f"{file}:{line}: pragma not listed in coverage_exclusions.toml")

    for idx, e in enumerate(entries):
        if idx not in matched_entries:
            errors.append(
                f"stale exclusion (no matching pragma): {e.get('file')}:{e.get('line_or_range')}"
            )

    if errors:
        print("COVERAGE EXCLUSIONS FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"COVERAGE EXCLUSIONS OK ({len(sites)} pragmas, {len(entries)} listed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
