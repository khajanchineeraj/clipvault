#!/usr/bin/env python3
"""Bundle the current CHANGELOG section into clipvault/data/whats_new.md.

Offline only — the app reads this file; it never fetches release notes.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"
OUT = ROOT / "clipvault" / "data" / "whats_new.md"


def current_version() -> str:
    # No TOML parser: tomllib is Python 3.11+, and requires-python is >=3.10.
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    project = re.search(r"^\[project\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    m = re.search(r'^version\s*=\s*"([^"]+)"', project.group(1) if project else "", re.M)
    if not m:
        raise SystemExit("ERROR: no [project] version in pyproject.toml")
    return m.group(1)


def extract_section(text: str, version: str) -> str:
    # ## [0.3.8] — date
    pat = re.compile(rf"^## \[{re.escape(version)}\][^\n]*\n", re.M)
    m = pat.search(text)
    if not m:
        raise SystemExit(f"ERROR: no CHANGELOG section for {version}")
    start = m.end()
    nxt = re.search(r"^## \[", text[start:], re.M)
    body = text[start : start + nxt.start() if nxt else len(text)].strip()
    header = f"# What's new in ClipVault {version}\n\n"
    return header + body + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    p.add_argument("--version", default=None)
    args = p.parse_args(argv)
    ver = args.version or current_version()
    text = extract_section(CHANGELOG.read_text(encoding="utf-8"), ver)
    if args.check:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
            print(f"ERROR: {OUT} stale — run scripts/bundle_whats_new.py", file=sys.stderr)
            return 1
        print(f"OK: {OUT} matches CHANGELOG {ver}")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"Wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
