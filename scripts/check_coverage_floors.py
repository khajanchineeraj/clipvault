#!/usr/bin/env python3
"""Enforce per-tier line coverage minimums from tests/coverage_floors.toml.

Every clipvault/ module in the coverage data must belong to exactly one tier,
and every module a tier lists must be present in the coverage data. Each module
must reach its tier's ``line`` minimum (exact, unrounded percent). Branch
coverage of the security tier is gated by scripts/check_security_coverage.py;
the overall line+branch gate is ``fail_under`` in .coveragerc.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "tests" / "coverage_floors.toml"


_HEADER = re.compile(r"\[tiers\.([a-z_]+)\]")
_INT = re.compile(r"([a-z_]+)\s*=\s*(\d+)")
_ARRAY_START = re.compile(r"modules\s*=\s*\[(.*)")
_STRING = re.compile(r'"([^"\\]+)"')


def parse_tiers_toml(text: str) -> dict[str, dict]:
    """Parse the small TOML subset used by tests/coverage_floors.toml.

    No tomllib: it is Python 3.11+ and requires-python is >=3.10. Accepts only
    ``[tiers.NAME]`` headers, ``key = <int>`` and a ``modules = [...]`` array of
    double-quoted strings (inline or one per line). Anything else is an error,
    so a typo cannot silently drop a tier or a module.
    """
    tiers: dict[str, dict] = {}
    current: dict | None = None
    seen: set[str] = set()  # keys already set in the current tier
    in_array = False

    def claim(key: str, lineno: int) -> None:
        # A repeated key would silently override (e.g. line = 90 then line = 85).
        if key in seen:
            raise ValueError(f"line {lineno}: {key!r} set twice in one tier")
        seen.add(key)

    def add_items(chunk: str, lineno: int) -> None:
        for item in (i.strip() for i in chunk.split(",")):
            if not item:
                continue
            m = _STRING.fullmatch(item)
            if not m:
                raise ValueError(f"line {lineno}: expected a quoted module path, got {item!r}")
            current["modules"].append(m.group(1))

    for lineno, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if in_array:
            body, closed = (s[:-1], True) if s.endswith("]") else (s, False)
            add_items(body, lineno)
            in_array = not closed
            continue
        if m := _HEADER.fullmatch(s):
            if m.group(1) in tiers:
                raise ValueError(f"line {lineno}: tier {m.group(1)!r} defined twice")
            current = tiers[m.group(1)] = {"modules": []}
            seen = set()
            continue
        if current is None:
            raise ValueError(f"line {lineno}: {s!r} is outside a [tiers.NAME] table")
        if (m := _INT.fullmatch(s)) and m.group(1) != "modules":
            claim(m.group(1), lineno)
            current[m.group(1)] = int(m.group(2))
            continue
        if m := _ARRAY_START.fullmatch(s):
            claim("modules", lineno)
            rest = m.group(1).strip()
            if rest.endswith("]"):
                add_items(rest[:-1], lineno)
            else:
                add_items(rest, lineno)
                in_array = True
            continue
        raise ValueError(f"line {lineno}: cannot parse {s!r}")
    if in_array:
        raise ValueError("unterminated modules array")
    return tiers


def load_tiers(path: Path) -> dict[str, dict]:
    """Return tier name → {"line": int, "branch": int | None, "modules": list[str]}."""
    try:
        tiers = parse_tiers_toml(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    if not tiers:
        raise ValueError(f"{path}: no [tiers.*] tables")
    out: dict[str, dict] = {}
    for name, spec in tiers.items():
        line = spec.get("line")
        modules = spec["modules"]
        if not isinstance(line, int) or not 0 <= line <= 100:
            raise ValueError(f"{path}: tier {name!r} needs an integer line 0-100")
        if not modules:
            raise ValueError(f"{path}: tier {name!r} has no modules")
        branch = spec.get("branch")
        if branch is not None and (not isinstance(branch, int) or not 0 <= branch <= 100):
            raise ValueError(f"{path}: tier {name!r} branch must be an integer 0-100")
        out[name] = {"line": line, "branch": branch, "modules": modules}
    return out


def _line_table() -> dict[str, float]:
    """Return clipvault/ relative path → exact line coverage percent (unrounded)."""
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
    for key, info in payload.get("files", {}).items():
        rel = key.replace("\\", "/")
        if "/clipvault/" in rel:
            rel = "clipvault/" + rel.split("/clipvault/", 1)[1]
        elif not rel.startswith("clipvault/"):
            continue
        summary = info.get("summary", {})
        n_stmt = int(summary.get("num_statements") or 0)
        covered = int(summary.get("covered_lines") or 0)
        # Exact percent: a 100% minimum must fail when any statement is uncovered.
        table[rel] = 100.0 if n_stmt == 0 else (100.0 * covered / n_stmt)
    return table


def check(tiers: dict[str, dict], table: dict[str, float]) -> list[str]:
    errors: list[str] = []
    tier_of: dict[str, str] = {}
    for name, spec in tiers.items():
        for mod in spec["modules"]:
            if mod in tier_of:
                errors.append(f"{mod}: listed in tiers {tier_of[mod]!r} and {name!r}")
                continue
            tier_of[mod] = name
    for mod, name in sorted(tier_of.items()):
        pct = table.get(mod)
        minimum = tiers[name]["line"]
        if pct is None:
            errors.append(f"{mod}: in tier {name!r} but not in coverage data")
        elif pct < minimum:
            errors.append(f"{mod}: {pct:g}% < {minimum}% ({name} tier)")
    for mod in sorted(set(table) - set(tier_of)):
        errors.append(f"{mod}: not in any tier (add it to {FLOORS.name})")
    return errors


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    if not FLOORS.is_file():
        print(f"ERROR: missing {FLOORS}", file=sys.stderr)
        return 1
    if not (ROOT / ".coverage").is_file():
        print("ERROR: no .coverage data — run unit tests under coverage first", file=sys.stderr)
        return 1
    try:
        tiers = load_tiers(FLOORS)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    errors = check(tiers, _line_table())
    if errors:
        print("COVERAGE FLOORS FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    summary = ", ".join(f"{n}>={t['line']}% x{len(t['modules'])}" for n, t in tiers.items())
    print(f"COVERAGE FLOORS OK ({summary})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
