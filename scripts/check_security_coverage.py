#!/usr/bin/env python3
"""Fail unless security-critical modules have 100% line AND branch coverage.

The module list is ``[tiers.security]`` in tests/coverage_floors.toml.

Requires an existing ``.coverage`` data file (run unit+Xvfb coverage first).
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "tests" / "coverage_floors.toml"


def _floors_module():
    """Load the sibling check_coverage_floors.py (one parser for the tier file)."""
    spec = importlib.util.spec_from_file_location(
        "_cv_check_coverage_floors", Path(__file__).resolve().with_name("check_coverage_floors.py")
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def security_modules(path: Path | None = None) -> tuple[str, ...]:
    """Security tier module list; tests/coverage_floors.toml is the only source."""
    path = FLOORS if path is None else path
    tiers = _floors_module().parse_tiers_toml(path.read_text(encoding="utf-8"))
    modules = tiers.get("security", {}).get("modules")
    if not modules:
        raise ValueError(f"{path}: [tiers.security] modules is missing or empty")
    return tuple(modules)


def _lookup(files: dict, rel: str):
    if rel in files:
        return files[rel]
    abs_path = str(ROOT / rel)
    if abs_path in files:
        return files[abs_path]
    for k, v in files.items():
        if k.replace("\\", "/").endswith(rel):
            return v
    return None


def main() -> int:
    if not (ROOT / ".coverage").is_file():
        print("ERROR: missing .coverage — run scripts/run_unit_tests.sh first", file=sys.stderr)
        return 1
    try:
        security = security_modules()
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        json_path = Path(tf.name)
    try:
        # Ignore .coveragerc fail_under — this script only checks security files.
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
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if not json_path.is_file() or json_path.stat().st_size == 0:
            raise RuntimeError("coverage json produced no output")
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    finally:
        json_path.unlink(missing_ok=True)

    meta = payload.get("meta") or {}
    # Line-only reports leave branch counters at 0 and would falsely pass
    # "100% line+branch". Require an explicit branch measurement flag.
    if not meta.get("branch_coverage"):
        print(
            "ERROR: coverage report did not measure branches "
            "(meta.branch_coverage is not true) — re-run with branch coverage enabled",
            file=sys.stderr,
        )
        return 1

    files = payload.get("files", {})
    errors: list[str] = []
    for rel in security:
        info = _lookup(files, rel)
        if info is None:
            errors.append(f"{rel}: not present in coverage data")
            continue
        summary = info.get("summary", {})
        covered = summary.get("covered_lines", 0)
        n_stmt = summary.get("num_statements", 0)
        missing = info.get("missing_lines", [])
        covered_branches = summary.get("covered_branches", 0)
        n_branches = summary.get("num_branches", 0)
        missing_branches = info.get("missing_branches", [])
        line_ok = n_stmt == 0 or covered == n_stmt
        branch_ok = n_branches == 0 or covered_branches == n_branches
        if not line_ok or not branch_ok:
            errors.append(
                f"{rel}: line {covered}/{n_stmt} branch {covered_branches}/{n_branches} "
                f"(missing lines={missing} missing_branches={missing_branches})"
            )
        else:
            print(f"OK {rel}: 100% line+branch ({n_stmt} stmts, {n_branches} branches)")

    if errors:
        print("SECURITY COVERAGE FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("SECURITY COVERAGE OK (100% line+branch on all critical modules)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
