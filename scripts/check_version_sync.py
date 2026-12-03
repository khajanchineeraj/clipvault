#!/usr/bin/env python3
"""Fail if user-facing docs/metadata reference a stale ClipVault version.

Compares against ``pyproject.toml`` project.version (or ``--version``).
Historical changelog / AppStream release lists may keep older versions.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]
VER_RE = re.compile(r"\b0\.\d+\.\d+\b")

# Every version token in these files must equal *current* (install/support examples).
MUST_MATCH_CURRENT = [
    "README.md",
    "SECURITY.md",
    "docs/DEBIAN.md",
    "debian/man/clipvault.1",
    "debian/man/clipvault-daemon.1",
    "debian/man/clipvault-tray.1",
    "clipvault/__init__.py",
]

# Must mention the current version (may also mention older history elsewhere).
MUST_CONTAIN_CURRENT = [
    "README.md",
    "SECURITY.md",
    "docs/DEBIAN.md",
    "docs/RELEASING.md",
    "docs/TESTING.md",
    "debian/changelog",
    "data/io.github.khajanchineeraj.ClipVault.metainfo.xml",
    "CHANGELOG.md",
    "clipvault/__init__.py",
    "pyproject.toml",
    "snap/snapcraft.yaml",
    "clipvault/data/whats_new.md",
]


def current_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version",
        default=None,
        help="Expected version (default: pyproject.toml)",
    )
    args = parser.parse_args(argv)
    expected = args.version or current_version()
    errors: list[str] = []

    for rel in MUST_CONTAIN_CURRENT:
        path = ROOT / rel
        if not path.is_file():
            errors.append(f"missing required file: {rel}")
            continue
        text = path.read_text(encoding="utf-8")
        if expected not in text:
            errors.append(f"{rel}: does not mention current version {expected}")

    for rel in MUST_MATCH_CURRENT:
        path = ROOT / rel
        if not path.is_file():
            errors.append(f"missing required file: {rel}")
            continue
        text = path.read_text(encoding="utf-8")
        for m in VER_RE.finditer(text):
            ver = m.group(0)
            if ver != expected:
                line_start = text.rfind("\n", 0, m.start()) + 1
                line_end = text.find("\n", m.end())
                line = text[line_start : line_end if line_end != -1 else None].strip()
                errors.append(f"{rel}: stale version {ver} (expected {expected}) in: {line[:120]}")

    cl = (ROOT / "debian/changelog").read_text(encoding="utf-8").splitlines()[0]
    if f"({expected}-" not in cl:
        errors.append(f"debian/changelog: top entry must be ({expected}-…), got: {cl}")

    meta = (ROOT / "data/io.github.khajanchineeraj.ClipVault.metainfo.xml").read_text(
        encoding="utf-8"
    )
    first = re.search(r'<release\s+version="([^"]+)"', meta)
    if not first or first.group(1) != expected:
        errors.append(
            f"metainfo: first <release> must be {expected}, got {first.group(1) if first else None}"
        )

    ch = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", ch, flags=re.M)
    if not headings or headings[0] != expected:
        errors.append(
            f"CHANGELOG.md: latest version heading must be [{expected}], got {headings[:3]}"
        )

    snap = ROOT / "snap/snapcraft.yaml"
    if snap.is_file():
        sm = re.search(r'(?m)^version:\s*"([^"]+)"', snap.read_text(encoding="utf-8"))
        if not sm or sm.group(1) != expected:
            errors.append(
                f"snap/snapcraft.yaml: version must be \"{expected}\", "
                f"got {sm.group(1) if sm else None}"
            )

    if errors:
        print("VERSION SYNC FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"VERSION SYNC OK ({expected})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
