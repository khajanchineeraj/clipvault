#!/usr/bin/env python3
"""Convert unittest -v log lines into a JUnit XML file for release artifacts."""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path
from xml.etree.ElementTree import Element, ElementTree, SubElement

# Undocumented / single-line verbose:
#   test_foo (module.Class.test_foo) ... ok|FAIL|ERROR|skipped 'reason'
LINE_RE = re.compile(
    r"^(?P<label>.+?) \((?P<id>[^)]+)\) \.\.\. (?P<status>ok|FAIL|ERROR|skipped(?: '.*')?)$"
)
# Documented tests (Python 3.10+): identity on one line, docstring + status next:
#   test_foo (module.Class.test_foo)
#   docstring here ... ok
IDENTITY_RE = re.compile(r"^(?P<label>.+?) \((?P<id>[^)]+)\)$")
DOC_STATUS_RE = re.compile(
    r"^(?P<doc>.*) \.\.\. (?P<status>ok|FAIL|ERROR|skipped(?: '.*')?)$"
)


def _status_fields(status_raw: str) -> tuple[str, str]:
    note = ""
    if status_raw.startswith("skipped"):
        status = "SKIP"
        if "'" in status_raw:
            note = status_raw.split("'", 1)[-1].rstrip("'")
    elif status_raw in ("FAIL", "ERROR"):
        status = "FAIL"
    else:
        status = "PASS"
    return status, note


def parse_log(text: str) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    pending: tuple[str, str] | None = None
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = LINE_RE.match(s)
        if m:
            pending = None
            status, note = _status_fields(m.group("status"))
            rows.append((m.group("id").strip(), m.group("label").strip(), status, note))
            continue
        if pending is not None:
            m_doc = DOC_STATUS_RE.match(s)
            if m_doc:
                label, tid = pending
                pending = None
                status, note = _status_fields(m_doc.group("status"))
                doc = m_doc.group("doc").strip()
                rows.append((tid, doc or label, status, note))
                continue
        m_id = IDENTITY_RE.match(s)
        if m_id:
            pending = (m_id.group("label").strip(), m_id.group("id").strip())
            continue
        # Unrecognized line — drop any stale pending identity.
        pending = None
    return rows


def write_junit(path: Path, *, sha: str, rows: list[tuple[str, str, str, str]]) -> None:
    failures = sum(1 for r in rows if r[2] == "FAIL")
    skipped = sum(1 for r in rows if r[2] == "SKIP")
    suite = Element(
        "testsuite",
        name="unittest",
        tests=str(len(rows)),
        failures=str(failures),
        skipped=str(skipped),
    )
    suite.set("commit", sha)
    for tid, label, status, note in rows:
        classname, _, name = tid.rpartition(".")
        case = SubElement(
            suite,
            "testcase",
            classname=classname or "tests",
            name=name or label,
        )
        case.set("description", label)
        if status == "FAIL":
            fail = SubElement(case, "failure", message=html.escape(note or "failed"))
            fail.text = note or "failed"
        elif status == "SKIP":
            SubElement(case, "skipped", message=html.escape(note or "skipped"))
    path.parent.mkdir(parents=True, exist_ok=True)
    ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--log", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--sha", default="unknown")
    args = p.parse_args(argv)
    rows = parse_log(args.log.read_text(encoding="utf-8", errors="replace"))
    write_junit(args.out, sha=args.sha, rows=rows)
    print(f"Wrote {args.out} ({len(rows)} testcases)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
