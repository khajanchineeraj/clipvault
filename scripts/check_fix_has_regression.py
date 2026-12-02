#!/usr/bin/env python3
"""Require fix: commits to include a regression test that fails on the base tree.

For each conventional ``fix:`` / ``fix(scope):`` commit in BASE..HEAD:
  - Collect test files added or modified in that commit (and descendants until next).
  - Run those tests against *production* code from the parent of the fix commit.
  - At least one test must FAIL or ERROR on the parent tree.

Opt-out: commit body contains ``Regression-Test: not-applicable`` with a reason
on the same or next line (for docs/chore-only fixes mislabeled as fix: — prefer
``docs:`` / ``chore:`` instead). Or env CLIPVAULT_SKIP_FIX_REGRESSION=1.

On GitHub PRs, BASE defaults to the PR base SHA; locally use merge-base with main.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX_RE = re.compile(r"^fix(\([^)]+\))?:", re.I)
OPT_OUT_RE = re.compile(r"Regression-Test:\s*not-applicable\b", re.I)


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def _commits(base: str, head: str) -> list[str]:
    out = _git("rev-list", "--reverse", f"{base}..{head}")
    return [c for c in out.splitlines() if c]


def _commit_subject(sha: str) -> str:
    return _git("log", "-1", "--format=%s", sha)


def _commit_body(sha: str) -> str:
    return _git("log", "-1", "--format=%b", sha)


def _changed_tests(sha: str) -> list[str]:
    out = _git("diff-tree", "--no-commit-id", "--name-only", "-r", sha)
    tests = []
    for rel in out.splitlines():
        if rel.startswith("tests/") and rel.endswith(".py"):
            tests.append(rel)
        if rel.startswith("scripts/smoke_") and rel.endswith(".py"):
            # smoke scripts count as regression vehicles for GUI fixes
            tests.append(rel)
    return tests


def _run_tests_against_parent(parent: str, test_paths: list[str]) -> int:
    """Checkout parent clipvault/ into a temp tree overlay and run listed unit tests."""
    unit = [t for t in test_paths if t.startswith("tests/") and t.endswith(".py")]
    if not unit:
        # Only smoke scripts — treat as opt-in documented; require unit when possible
        return 1  # force fail so author adds a unit regression
    with tempfile.TemporaryDirectory(prefix="clipvault-reg-") as td:
        td_path = Path(td)
        # Export parent clipvault package
        archive = td_path / "cv.tar"
        with archive.open("wb") as fh:
            subprocess.check_call(
                ["git", "archive", parent, "clipvault"],
                cwd=ROOT,
                stdout=fh,
            )
        subprocess.check_call(["tar", "-xf", str(archive), "-C", str(td_path)])
        # Copy current tests into temp (the new regressions)
        for rel in unit:
            src = ROOT / rel
            dst = td_path / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        # Minimal package init for tests
        (td_path / "tests").mkdir(exist_ok=True)
        init = td_path / "tests" / "__init__.py"
        if not init.exists():
            init.write_text("", encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(td_path)
        # Run each test module; success if ANY fails
        any_failed = False
        for rel in unit:
            mod = rel[:-3].replace("/", ".")
            rc = subprocess.call(
                [sys.executable, "-m", "unittest", mod, "-q"],
                cwd=td_path,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if rc != 0:
                any_failed = True
                print(f"  OK: {mod} fails on parent {parent[:8]} (rc={rc})")
        return 0 if any_failed else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", default=os.environ.get("CLIPVAULT_REGRESSION_BASE", ""))
    p.add_argument("--head", default="HEAD")
    args = p.parse_args(argv)

    if os.environ.get("CLIPVAULT_SKIP_FIX_REGRESSION") == "1":
        print("SKIP: CLIPVAULT_SKIP_FIX_REGRESSION=1")
        return 0

    base = args.base
    if not base:
        # Prefer PR base, else merge-base with main/master
        base = os.environ.get("GITHUB_BASE_SHA") or os.environ.get("CLIPVAULT_PR_BASE") or ""
        if not base:
            for ref in ("github/main", "origin/main", "main"):
                try:
                    base = _git("merge-base", ref, args.head)
                    break
                except subprocess.CalledProcessError:
                    continue
    if not base:
        print("ERROR: could not resolve base commit for regression check", file=sys.stderr)
        return 1

    commits = _commits(base, args.head)
    fix_commits = [c for c in commits if FIX_RE.match(_commit_subject(c))]
    if not fix_commits:
        print(f"FIX REGRESSION OK (no fix: commits in {base[:8]}..{args.head})")
        return 0

    errors: list[str] = []
    for sha in fix_commits:
        subj = _commit_subject(sha)
        body = _commit_body(sha)
        if OPT_OUT_RE.search(body):
            print(f"NOTE: {sha[:8]} opted out ({subj})")
            continue
        tests = _changed_tests(sha)
        # Also include tests changed in the same push range after the fix
        # (batched fix+test commits): look at sha..HEAD test files touching same area — keep simple: same commit only, else scan remaining
        if not tests:
            # allow following commit that only adds tests
            idx = commits.index(sha)
            for later in commits[idx + 1 :]:
                if FIX_RE.match(_commit_subject(later)):
                    break
                tests.extend(_changed_tests(later))
                if tests:
                    break
        tests = sorted(set(tests))
        if not tests:
            errors.append(f"{sha[:8]} {subj}: no test/smoke file changes for fix:")
            continue
        parent = _git("rev-parse", f"{sha}^")
        print(f"Checking fix {sha[:8]} against parent {parent[:8]} with {tests}")
        rc = _run_tests_against_parent(parent, tests)
        if rc != 0:
            errors.append(
                f"{sha[:8]} {subj}: new tests did not fail on parent tree "
                f"(need a real regression or Regression-Test: not-applicable)"
            )

    if errors:
        print("FIX REGRESSION CHECK FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"FIX REGRESSION OK ({len(fix_commits)} fix: commit(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
