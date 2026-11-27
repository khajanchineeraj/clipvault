#!/usr/bin/env python3
"""Print the CHANGELOG.md section for a given version (e.g. 0.1.0)."""

from __future__ import annotations

import re
import sys
from pathlib import Path


def excerpt(changelog: str, version: str) -> str:
    pat = re.compile(rf"^##\s*\[?{re.escape(version)}\]?.*$", re.MULTILINE)
    m = pat.search(changelog)
    if not m:
        return f"## ClipVault {version}\n\nSee CHANGELOG.md for details.\n"
    rest = changelog[m.start() :]
    nxt = re.search(r"^##\s+", rest[1:], re.MULTILINE)
    body = rest[: nxt.start() + 1] if nxt else rest
    return body.strip() + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"Usage: {argv[0]} <version>", file=sys.stderr)
        return 2
    version = argv[1].lstrip("v")
    root = Path(__file__).resolve().parent.parent
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    sys.stdout.write(excerpt(text, version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
