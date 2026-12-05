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
IMPORT_FAIL_RE = re.compile(
    r"ImportError|ModuleNotFoundError|No module named|ModuleNotFound",
    re.I,
)

# A parent-tree run proves a regression only when a test method itself failed:
# unittest prints "FAIL: test_x (mod.Class.test_x)" or "ERROR: test_x (...)".
# Errors in setUpModule/setUpClass, collection errors and crashes without a
# test-level result are harness errors, not evidence. So is an ERROR whose
# traceback starts in per-test fixture code (setUp/tearDown): unittest hides
# its own frames, so the first frame is the fixture or the test method.
RESULT_HEADER_RE = re.compile(r"^(?P<kind>FAIL|ERROR): test\w* \(", re.M)
FIRST_FRAME_RE = re.compile(r'^\s*File "[^"]*", line \d+, in (?P<func>\w+)', re.M)
FIXTURE_FUNCS = frozenset({"setUp", "tearDown", "asyncSetUp", "asyncTearDown"})
RAN_RE = re.compile(r"^Ran (\d+) tests? in ", re.M)


def _parent_run_is_proof(output: str) -> bool:
    ran = RAN_RE.search(output)
    if not (ran and int(ran.group(1)) > 0):
        return False
    headers = list(RESULT_HEADER_RE.finditer(output))
    for i, h in enumerate(headers):
        if h.group("kind") == "FAIL":
            return True
        end = headers[i + 1].start() if i + 1 < len(headers) else len(output)
        frame = FIRST_FRAME_RE.search(output, h.end(), end)
        if frame is None or frame.group("func") not in FIXTURE_FUNCS:
            return True
    return False


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def _commits(base: str, head: str) -> list[str]:
    out = _git("rev-list", "--reverse", f"{base}..{head}")
    return [c for c in out.splitlines() if c]


def _commit_subject(sha: str) -> str:
    return _git("log", "-1", "--format=%s", sha)


def _commit_body(sha: str) -> str:
    return _git("log", "-1", "--format=%b", sha)


def _opt_out_status(body: str) -> str:
    """Return 'ok' (valid opt-out), 'bare' (missing reason), or 'no'."""
    m = OPT_OUT_RE.search(body)
    if not m:
        return "no"
    same = body[m.end() :].split("\n", 1)[0].strip().lstrip(": -").strip()
    if same:
        return "ok"
    after = body[m.end() :]
    lines = after.splitlines()
    if len(lines) >= 2 and lines[1].strip():
        return "ok"
    return "bare"


def _changed_tests(sha: str) -> list[str]:
    # Added/modified only — deleted tests are not regression candidates.
    out = _git("diff-tree", "--no-commit-id", "--name-only", "-r", "--diff-filter=AM", sha)
    tests = []
    for rel in out.splitlines():
        if rel.startswith("tests/") and rel.endswith(".py"):
            tests.append(rel)
        if rel.startswith("scripts/smoke_") and rel.endswith(".py"):
            # smoke scripts count as regression vehicles for GUI fixes
            tests.append(rel)
    return tests


def _existing_at(rev: str, paths: list[str]) -> list[str]:
    """Keep only paths that still exist at ``rev`` (a later commit may delete a test)."""
    kept = []
    for rel in paths:
        ok = subprocess.run(
            ["git", "cat-file", "-e", f"{rev}:{rel}"], cwd=ROOT, capture_output=True
        )
        if ok.returncode == 0:
            kept.append(rel)
    return kept


def _run_tests_against_parent(parent: str, test_paths: list[str]) -> int:
    """Checkout parent clipvault/ + scripts/ into a temp tree and run listed unit tests.

    Each module is judged on its own: a module that cannot import on the parent
    (e.g. it tests a feature added later in the window) is not evidence either
    way, and must not hide a real failure in another module.

    Returns:
      0 — at least one module failed with a real assertion/error (proves regression)
      1 — every importable module passed on parent (no regression proved)
      2 — no module failed for real and at least one hit a harness/import error
      3 — no unit test files (smoke scripts only), so nothing can be run
    """
    unit = [t for t in test_paths if t.startswith("tests/") and t.endswith(".py")]
    if not unit:
        # Smoke scripts are not run against the parent tree, so they cannot
        # prove a regression; the caller asks for a unit test instead.
        return 3
    with tempfile.TemporaryDirectory(prefix="clipvault-reg-") as td:
        td_path = Path(td)
        # Export the full parent tree (package, scripts, manifests, data) so the
        # regression tests run against the parent's real inputs; the selected
        # tests are overlaid below.
        archive = td_path / "cv.tar"
        with archive.open("wb") as fh:
            subprocess.check_call(
                ["git", "archive", parent],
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
        # Match run_unit_tests.sh: GUI imports need a display; without one,
        # Gtk.init_check() can block forever (0% CPU) on session/D-Bus waits.
        env.setdefault("GDK_BACKEND", "x11")
        env.setdefault("NO_AT_BRIDGE", "1")
        xvfb = shutil.which("xvfb-run")
        # Run each test module; success if ANY fails with a real test failure
        any_failed = False
        any_harness = False
        for rel in unit:
            mod = rel[:-3].replace("/", ".")
            cmd = [sys.executable, "-m", "unittest", mod, "-q"]
            if xvfb:
                cmd = [
                    xvfb,
                    "-a",
                    "-s",
                    "-screen 0 1280x800x24",
                    "--",
                    *cmd,
                ]
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=td_path,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
            except subprocess.TimeoutExpired:
                print(
                    f"  HARNESS ERROR: {mod} timed out on parent {parent[:8]} "
                    f"(not a pass; not regression evidence)",
                    file=sys.stderr,
                )
                return 2
            if proc.returncode != 0:
                err_blob = f"{proc.stderr or ''}{proc.stdout or ''}"
                if IMPORT_FAIL_RE.search(err_blob):
                    print(
                        f"  HARNESS ERROR: {mod} failed due to "
                        f"ImportError/ModuleNotFoundError on parent {parent[:8]} "
                        f"— not a valid regression proof",
                        file=sys.stderr,
                    )
                    tail = err_blob[-2000:] if err_blob else "(no stderr)"
                    print(tail, file=sys.stderr)
                    any_harness = True
                    continue
                if not _parent_run_is_proof(err_blob):
                    print(
                        f"  HARNESS ERROR: {mod} exited {proc.returncode} on parent "
                        f"{parent[:8]} without a failing test method (fixture/module "
                        f"setup error or crash) — not a valid regression proof",
                        file=sys.stderr,
                    )
                    print(err_blob[-2000:] if err_blob else "(no output)", file=sys.stderr)
                    any_harness = True
                    continue
                any_failed = True
                print(f"  OK: {mod} fails on parent {parent[:8]} (rc={proc.returncode})")
        if any_failed:
            return 0
        return 2 if any_harness else 1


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

    try:
        base_sha = _git("rev-parse", base)
        head_sha = _git("rev-parse", args.head)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: could not resolve base/head: {e}", file=sys.stderr)
        return 1

    if base_sha == head_sha:
        print(f"FIX REGRESSION OK (empty range {base_sha[:8]}..{args.head})")
        return 0

    commits = _commits(base_sha, args.head)
    if not commits:
        print(f"FIX REGRESSION OK (empty range {base_sha[:8]}..{args.head})")
        return 0

    fix_commits = [c for c in commits if FIX_RE.match(_commit_subject(c))]
    if not fix_commits:
        print(f"FIX REGRESSION OK (no fix: commits in {base_sha[:8]}..{args.head})")
        return 0

    errors: list[str] = []
    for sha in fix_commits:
        subj = _commit_subject(sha)
        body = _commit_body(sha)
        opt = _opt_out_status(body)
        if opt == "ok":
            print(f"NOTE: {sha[:8]} opted out ({subj})")
            continue
        if opt == "bare":
            errors.append(
                f"{sha[:8]} {subj}: Regression-Test: not-applicable requires a "
                f"nonempty reason on the same or next line"
            )
            continue
        tests = list(_changed_tests(sha))
        # Always collect descendant test candidates until the next fix:
        # commit. A fix that already touches a test can still land its real
        # regression in a follow-up commit in the same push range.
        idx = commits.index(sha)
        for later in commits[idx + 1 :]:
            if FIX_RE.match(_commit_subject(later)):
                break
            tests.extend(_changed_tests(later))
        tests = sorted(set(tests))
        gone = sorted(set(tests) - set(_existing_at(args.head, tests)))
        if gone:
            print(f"NOTE: {sha[:8]} ignoring test files deleted by {args.head}: {gone}")
            tests = [t for t in tests if t not in gone]
        if not tests:
            errors.append(f"{sha[:8]} {subj}: no test/smoke file changes for fix:")
            continue
        parent = _git("rev-parse", f"{sha}^")
        print(f"Checking fix {sha[:8]} against parent {parent[:8]} with {tests}")
        rc = _run_tests_against_parent(parent, tests)
        if rc == 2:
            errors.append(
                f"{sha[:8]} {subj}: parent-tree run failed due to import/harness error "
                f"(cannot prove regression)"
            )
        elif rc == 3:
            errors.append(
                f"{sha[:8]} {subj}: only smoke scripts changed; smokes are not run "
                f"against the parent tree — add a unit test under tests/ that fails "
                f"on the parent (or Regression-Test: not-applicable <reason>)"
            )
        elif rc != 0:
            errors.append(
                f"{sha[:8]} {subj}: new tests did not fail on parent tree "
                f"(need a real regression or Regression-Test: not-applicable <reason>)"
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
