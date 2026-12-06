#!/usr/bin/env python3
"""Convert unittest -v log lines into a JUnit XML file for release artifacts.

Class and module fixtures (setUpClass, tearDownModule, ...) that error or skip
get their own testcase, so their errors reach the report. Exits 1 (after
writing the XML) when the number of parsed test methods does not match
unittest's "Ran N tests" summary, so a dropped result cannot go unnoticed;
fixture records are not part of that count, as in unittest's own summary.
"""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path
from xml.etree.ElementTree import Element, ElementTree, SubElement

# A test starts with its identity; the status may follow on the same line or,
# after a docstring and/or diagnostics (e.g. log output), on a later line:
#   test_foo (module.Class.test_foo) ... ok
#   test_foo (module.Class.test_foo) ... ERROR:clipvault.config:Failed ...
#   ok
#   test_foo (module.Class.test_foo)
#   docstring here ... ok
# Python 3.10 prints the class only: test_foo (module.Class) ... ok
# A failing or skipped fixture is reported the same way, without a method:
#   setUpClass (module.Class) ... ERROR
#   tearDownModule (module) ... ERROR
FIXTURES = ("setUpClass", "tearDownClass", "setUpModule", "tearDownModule")
START_RE = re.compile(
    rf"^(?P<label>test\w*|{'|'.join(FIXTURES)}) \((?P<id>[^)\s]+)\)"
    r"(?: \.\.\.(?: (?P<rest>.*))?)?$"
)
STATUS = r"ok|FAIL|ERROR|skipped(?: '.*')?|expected failure|unexpected success"
STATUS_RE = re.compile(rf"^(?P<status>{STATUS})$")
DOC_STATUS_RE = re.compile(rf"^(?P<doc>.*) \.\.\. (?P<status>{STATUS})$")
RAN_RE = re.compile(r"^Ran (\d+) tests? in ", re.M)


def _status_fields(status_raw: str) -> tuple[str, str]:
    note = ""
    if status_raw.startswith("skipped"):
        status = "SKIP"
        if "'" in status_raw:
            note = status_raw.split("'", 1)[-1].rstrip("'")
    elif status_raw in ("FAIL", "unexpected success"):
        status = "FAIL"
    elif status_raw == "ERROR":
        status = "ERROR"
    else:
        status = "PASS"
    return status, note


def _test_id(raw_id: str, label: str) -> str:
    """Full module.Class.method id; Python 3.10 omits the method."""
    raw_id = raw_id.strip()
    if raw_id.rpartition(".")[2] == label:
        return raw_id
    return f"{raw_id}.{label}"


def is_fixture(row: tuple[str, str, str, str]) -> bool:
    """True for a class/module fixture record rather than a test method."""
    return row[0].rpartition(".")[2] in FIXTURES


def parse_log(text: str) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    pending: tuple[str, str] | None = None
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = START_RE.match(s)
        if m:
            if pending is not None:
                rows.append((pending[1], pending[0], "ERROR", "no result recorded"))
            label = m.group("label")
            tid = _test_id(m.group("id"), label)
            rest = (m.group("rest") or "").strip()
            m_status = STATUS_RE.match(rest)
            if m_status:
                pending = None
                status, note = _status_fields(m_status.group("status"))
                rows.append((tid, label, status, note))
            else:
                # Status comes later (docstring or interleaved diagnostics).
                pending = (label, tid)
            continue
        if pending is None:
            continue
        m_status = STATUS_RE.match(s)
        if m_status:
            label, tid = pending
            pending = None
            status, note = _status_fields(m_status.group("status"))
            rows.append((tid, label, status, note))
            continue
        m_doc = DOC_STATUS_RE.match(s)
        if m_doc:
            label, tid = pending
            pending = None
            status, note = _status_fields(m_doc.group("status"))
            rows.append((tid, m_doc.group("doc").strip() or label, status, note))
        # Any other line is a diagnostic; keep waiting for this test's status.
    if pending is not None:
        rows.append((pending[1], pending[0], "ERROR", "no result recorded (interrupted)"))
    return rows


def ran_total(text: str) -> int | None:
    counts = [int(n) for n in RAN_RE.findall(text)]
    return sum(counts) if counts else None


def write_junit(path: Path, *, sha: str, rows: list[tuple[str, str, str, str]]) -> None:
    failures = sum(1 for r in rows if r[2] == "FAIL")
    errors = sum(1 for r in rows if r[2] == "ERROR")
    skipped = sum(1 for r in rows if r[2] == "SKIP")
    suite = Element(
        "testsuite",
        name="unittest",
        tests=str(len(rows)),
        failures=str(failures),
        errors=str(errors),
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
        elif status == "ERROR":
            err = SubElement(case, "error", message=html.escape(note or "error"))
            err.text = note or "error"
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
    text = args.log.read_text(encoding="utf-8", errors="replace")
    rows = parse_log(text)
    write_junit(args.out, sha=args.sha, rows=rows)
    print(f"Wrote {args.out} ({len(rows)} testcases)")
    ran = ran_total(text)
    methods = sum(1 for r in rows if not is_fixture(r))
    if ran is not None and ran != methods:
        print(
            f"ERROR: parsed {methods} test methods but unittest ran {ran}; "
            f"the JUnit report would be incomplete",
            flush=True,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
