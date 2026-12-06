#!/usr/bin/env python3
"""Write ci_local summary artifacts (markdown + JUnit XML).

Reads a simple TSV of step results from stdin or ``--results`` file:
  name<TAB>STATUS<TAB>note
Also accepts ``--coverage``, ``--sha``, ``--ubuntu`` for metadata.
"""

from __future__ import annotations

import argparse
import html
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from xml.etree.ElementTree import Element, ElementTree, SubElement


def parse_results(text: str) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        name = parts[0]
        status = parts[1] if len(parts) > 1 else "UNKNOWN"
        note = parts[2] if len(parts) > 2 else ""
        rows.append((name, status, note))
    return rows


def write_markdown(
    path: Path,
    *,
    sha: str,
    coverage: str,
    ubuntu: str,
    rows: list[tuple[str, str, str]],
    run_id: str,
    tree: str = "",
) -> None:
    passed = sum(1 for _, s, _ in rows if s == "PASS")
    failed = sum(1 for _, s, _ in rows if s == "FAIL")
    skipped = sum(1 for _, s, _ in rows if s == "SKIP")
    result = "PASS" if failed == 0 else "FAIL"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "# ClipVault local CI report",
        "",
        f"- **Commit:** `{sha}`",
        f"- **Tree:** `{tree or 'n/a'}`",
        f"- **Run ID:** `{run_id}`",
        f"- **Result:** `{result}`",
        f"- **Generated:** {now}",
        f"- **Coverage:** {coverage}",
        f"- **Ubuntu images tested:** {ubuntu}",
        f"- **Totals:** {passed} passed, {failed} failed, {skipped} skipped ({len(rows)} steps)",
        "",
        "| Step | Status | Note |",
        "|------|--------|------|",
    ]
    for name, status, note in rows:
        note_esc = note.replace("|", "\\|")
        lines.append(f"| `{name}` | {status} | {note_esc} |")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_junit(
    path: Path,
    *,
    sha: str,
    rows: list[tuple[str, str, str]],
    run_id: str,
    tree: str = "",
) -> None:
    failures = sum(1 for _, s, _ in rows if s == "FAIL")
    suite = Element(
        "testsuite",
        name="ci_local",
        tests=str(len(rows)),
        failures=str(failures),
        skipped=str(sum(1 for _, s, _ in rows if s == "SKIP")),
    )
    suite.set("commit", sha)
    suite.set("tree", tree or "")
    suite.set("run_id", run_id)
    suite.set("result", "PASS" if failures == 0 else "FAIL")
    for name, status, note in rows:
        case = SubElement(suite, "testcase", classname="ci_local", name=name)
        if status == "FAIL":
            fail = SubElement(case, "failure", message=html.escape(note or "failed"))
            fail.text = note or "failed"
        elif status == "SKIP":
            SubElement(case, "skipped", message=html.escape(note or "skipped"))
    path.parent.mkdir(parents=True, exist_ok=True)
    ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--results", type=Path, help="TSV file (default: stdin)")
    p.add_argument("--md", type=Path, required=True)
    p.add_argument("--junit", type=Path, required=True)
    p.add_argument("--sha", required=True)
    p.add_argument(
        "--tree",
        default="",
        help="git write-tree hash of the tested index (binds report to tree contents)",
    )
    p.add_argument("--coverage", default="n/a")
    p.add_argument("--ubuntu", default="n/a")
    args = p.parse_args(argv)
    text = args.results.read_text(encoding="utf-8") if args.results else sys.stdin.read()
    rows = parse_results(text)
    run_id = uuid.uuid4().hex
    write_markdown(
        args.md,
        sha=args.sha,
        coverage=args.coverage,
        ubuntu=args.ubuntu,
        rows=rows,
        run_id=run_id,
        tree=args.tree,
    )
    write_junit(
        args.junit,
        sha=args.sha,
        rows=rows,
        run_id=run_id,
        tree=args.tree,
    )
    print(f"Wrote {args.md} and {args.junit} (run_id={run_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
