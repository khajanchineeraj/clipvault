#!/usr/bin/env python3
"""Plan a release: check the requested version and decide whether mutmut runs.

Used by .github/workflows/release.yml (meta job). Fails (exit 1) when:
- the version is not MAJOR.MINOR.PATCH,
- it differs from pyproject.toml,
- its tag ``v<version>`` already exists,
- it is not newer than every existing ``v*`` release tag.

Mutation testing runs for major and minor releases only (patch releases skip
it), decided against the newest existing release tag.

Prints ``key=value`` lines (version, tag, prev_tag, bump, run_mutmut), ready to
append to ``$GITHUB_OUTPUT``.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10; requires-python is >=3.10
    tomllib = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parents[1]
_SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


class PlanError(Exception):
    """The requested release cannot go ahead."""


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = _SEMVER.fullmatch(text.strip().removeprefix("v"))
    if not m:
        return None
    major, minor, patch = (int(g) for g in m.groups())
    return major, minor, patch


def plan(version: str, pyproject_version: str, tags: list[str]) -> dict[str, str]:
    """Return the release plan, or raise PlanError."""
    new = parse_version(version)
    if new is None or version.startswith("v"):
        raise PlanError(f"version {version!r} is not MAJOR.MINOR.PATCH (no 'v' prefix)")
    if version != pyproject_version:
        raise PlanError(
            f"version {version} does not match pyproject.toml ({pyproject_version}); "
            "bump and merge the version first"
        )
    tag = f"v{version}"
    if tag in tags:
        raise PlanError(f"tag {tag} already exists")
    releases = sorted(
        (parsed, t) for t in tags if t.startswith("v") and (parsed := parse_version(t)) is not None
    )
    prev_tag = ""
    bump = "major"
    if releases:
        prev, prev_tag = releases[-1]
        if new <= prev:
            raise PlanError(f"version {version} is not newer than the latest release {prev_tag}")
        if new[0] != prev[0]:
            bump = "major"
        elif new[1] != prev[1]:
            bump = "minor"
        else:
            bump = "patch"
    return {
        "version": version,
        "tag": tag,
        "prev_tag": prev_tag,
        "bump": bump,
        "run_mutmut": "false" if bump == "patch" else "true",
    }


def _pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if tomllib is not None:
        try:
            return str(tomllib.loads(text)["project"]["version"])
        except (tomllib.TOMLDecodeError, KeyError) as e:
            raise PlanError(f"no [project] version in pyproject.toml: {e}") from e
    # Python 3.10 has no TOML parser; CI and releases run 3.11+ and use tomllib.
    project = re.search(r"^\[project\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    m = re.search(r'^version\s*=\s*"([^"]+)"', project.group(1) if project else "", re.M)
    if not m:
        raise PlanError("no [project] version in pyproject.toml")
    return m.group(1)


def _git_tags() -> list[str]:
    out = subprocess.run(
        ["git", "tag", "--list"], cwd=ROOT, check=True, capture_output=True, text=True
    )
    return [t.strip() for t in out.stdout.splitlines() if t.strip()]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("version", help="Release version, e.g. 0.4.0")
    args = p.parse_args(argv)
    try:
        result = plan(args.version, _pyproject_version(), _git_tags())
    except PlanError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    for key, value in result.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
