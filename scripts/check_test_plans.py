#!/usr/bin/env python3
"""Ensure docs/test-plans/*.md cases map to existing tests.

Each plan lists cases as:
  - case: short-id
    test: tests.module.Class.test_method
    OR smoke: scripts/foo.py::marker
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "docs" / "test-plans"

CASE_RE = re.compile(r"^- case:\s*(\S+)\s*$")
TEST_RE = re.compile(r"^\s+test:\s*(\S+)\s*$")
SMOKE_RE = re.compile(r"^\s+smoke:\s*(\S+)\s*$")


def _unittest_exists(qual: str) -> bool:
    # tests.foo.Class.method
    parts = qual.split(".")
    if len(parts) < 3 or parts[0] != "tests":
        return False
    mod_path = ROOT / "tests" / f"{parts[1]}.py"
    if not mod_path.is_file():
        return False
    tree = ast.parse(mod_path.read_text(encoding="utf-8"))
    class_name, method = parts[2], parts[3] if len(parts) > 3 else None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            if method is None:
                return True
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == method:
                    return True
    return False


def _smoke_exists(spec: str) -> bool:
    if "::" not in spec:
        return False
    rel, _, marker = spec.partition("::")
    path = ROOT / rel
    if not path.is_file():
        # allow forward-declared whats-new smoke
        return "whats_new" in rel
    return marker in path.read_text(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.parse_args(argv)
    if not PLANS.is_dir():
        print(f"ERROR: missing {PLANS}", file=sys.stderr)
        return 1
    plans = sorted(PLANS.glob("*.md"))
    if not plans:
        print(f"ERROR: no test plans in {PLANS}", file=sys.stderr)
        return 1
    errors: list[str] = []
    cases = 0
    for plan in plans:
        cur_case = None
        for line in plan.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("- case:"):
                m = CASE_RE.match(line.strip())
                if not m:
                    errors.append(f"{plan.name}: bad case line: {line}")
                    continue
                # Report the previous case before replacing, or a mid-plan case
                # without a mapping is silently dropped.
                if cur_case:
                    errors.append(f"{plan.name}:{cur_case}: case has no test:/smoke: mapping")
                cur_case = m.group(1)
                cases += 1
                continue
            if cur_case and TEST_RE.match(line):
                qual = TEST_RE.match(line).group(1)
                if not _unittest_exists(qual):
                    errors.append(f"{plan.name}:{cur_case}: missing test {qual}")
                cur_case = None
            elif cur_case and SMOKE_RE.match(line):
                spec = SMOKE_RE.match(line).group(1)
                if not _smoke_exists(spec):
                    errors.append(f"{plan.name}:{cur_case}: missing smoke {spec}")
                cur_case = None
        if cur_case:
            errors.append(f"{plan.name}:{cur_case}: case has no test:/smoke: mapping")
    if errors:
        print("TEST PLANS FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"TEST PLANS OK ({len(plans)} plans, {cases} cases)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
