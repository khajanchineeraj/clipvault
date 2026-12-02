"""Unit tests for scripts/require_repo_access_check.py (mocked GitHub API)."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse
from xml.etree.ElementTree import Element, ElementTree, SubElement

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "require_repo_access_check.py"


def _load():
    spec = importlib.util.spec_from_file_location("require_repo_access_check", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["require_repo_access_check"] = mod
    spec.loader.exec_module(mod)
    return mod


def _run(
    *,
    run_id: int,
    name: str = "repo access (live)",
    status: str = "completed",
    conclusion: str | None = "success",
    completed_at: str = "2026-12-02T07:00:00Z",
    started_at: str = "2026-12-02T06:59:00Z",
    html_url: str = "https://github.com/khajanchineeraj/clipvault/runs/1",
) -> dict:
    return {
        "id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "completed_at": completed_at,
        "started_at": started_at,
        "html_url": html_url,
    }


class TestRequireRepoAccessCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load()

    def test_success_newest_named_run(self):
        runs = [
            _run(run_id=1, completed_at="2026-12-01T00:00:00Z"),
            _run(run_id=2, completed_at="2026-12-02T00:00:00Z", html_url="https://example/2"),
            _run(
                run_id=9,
                name="other",
                completed_at="2026-12-03T00:00:00Z",
            ),
        ]
        info = self.mod.evaluate_check_run(self.mod.select_newest_named(runs))
        self.assertEqual(info["id"], 2)
        self.assertEqual(info["html_url"], "https://example/2")

    def test_missing_named_run_fails(self):
        with self.assertRaises(self.mod.GateError) as ctx:
            self.mod.evaluate_check_run(self.mod.select_newest_named([_run(run_id=1, name="ci")]))
        self.assertIn("No check-run", str(ctx.exception))

    def test_pending_fails(self):
        run = _run(run_id=3, status="in_progress", conclusion=None)
        with self.assertRaises(self.mod.GateError) as ctx:
            self.mod.evaluate_check_run(run)
        self.assertIn("not completed", str(ctx.exception))

    def test_failure_conclusion_fails(self):
        run = _run(run_id=4, conclusion="failure")
        with self.assertRaises(self.mod.GateError) as ctx:
            self.mod.evaluate_check_run(run)
        self.assertIn("failure", str(ctx.exception))

    def test_newest_failure_beats_older_success(self):
        runs = [
            _run(run_id=1, conclusion="success", completed_at="2026-12-01T00:00:00Z"),
            _run(run_id=2, conclusion="failure", completed_at="2026-12-02T00:00:00Z"),
        ]
        newest = self.mod.select_newest_named(runs)
        with self.assertRaises(self.mod.GateError):
            self.mod.evaluate_check_run(newest)

    def test_require_success_uses_fetcher(self):
        def fake_fetch(token, sha, repo="khajanchineeraj/clipvault"):
            self.assertEqual(token, "tok")
            self.assertEqual(sha, "abc")
            return [_run(run_id=42, html_url="https://example/42")]

        info = self.mod.require_success("abc", token="tok", fetch_runs=fake_fetch)
        self.assertEqual(info["id"], 42)

    def test_fetch_all_check_runs_paginates(self):
        page1 = {
            "total_count": 2,
            "check_runs": [_run(run_id=1)],
        }
        page2 = {
            "total_count": 2,
            "check_runs": [_run(run_id=2, completed_at="2026-12-03T00:00:00Z")],
        }

        def fake_api(token, url):
            page = parse_qs(urlparse(url).query).get("page", ["1"])[0]
            if page == "1":
                return page1
            if page == "2":
                return page2
            self.fail(f"unexpected page {page} url={url}")

        with mock.patch.object(self.mod, "api_get_json", side_effect=fake_api):
            runs = self.mod.fetch_all_check_runs("tok", "deadbeef", per_page=1)
        self.assertEqual([r["id"] for r in runs], [1, 2])
        info = self.mod.evaluate_check_run(self.mod.select_newest_named(runs))
        self.assertEqual(info["id"], 2)

    def test_fetch_missing_check_runs_key_fails(self):
        with (
            mock.patch.object(self.mod, "api_get_json", return_value={"total_count": 0}),
            self.assertRaises(self.mod.GateError) as ctx,
        ):
            self.mod.fetch_all_check_runs("tok", "sha")
        self.assertIn("missing check_runs", str(ctx.exception))

    def test_annotate_markdown_and_junit(self):
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "ci-report.md"
            xml = Path(td) / "ci-report.junit.xml"
            md.write_text("# ClipVault local CI report\n", encoding="utf-8")
            suite = Element("testsuite", name="ci_local", tests="1", failures="0", skipped="0")
            SubElement(suite, "testcase", classname="ci_local", name="unit")
            ElementTree(suite).write(xml, encoding="utf-8", xml_declaration=True)

            self.mod.annotate_markdown(str(md), check_id=99, html_url="https://example/99")
            self.mod.annotate_junit(str(xml), check_id=99, html_url="https://example/99")

            text = md.read_text(encoding="utf-8")
            self.assertIn("Check run ID:** `99`", text)
            self.assertIn("https://example/99", text)

            root = ElementTree().parse(xml)
            self.assertEqual(root.get("repo_access_live_check_id"), "99")
            self.assertEqual(root.get("tests"), "2")
            names = [c.get("name") for c in root.findall("testcase")]
            self.assertIn("repo-access-live-gha", names)

    def test_main_success_env_format(self):
        def fake_fetch(token, sha, repo="khajanchineeraj/clipvault"):
            return [_run(run_id=7, html_url="https://example/7")]

        with (
            mock.patch.object(self.mod, "resolve_token", return_value="tok"),
            mock.patch.object(self.mod, "fetch_all_check_runs", side_effect=fake_fetch),
        ):
            rc = self.mod.main(["abc123", "--format", "env"])
        self.assertEqual(rc, 0)

    def test_main_failure_exit_code(self):
        with (
            mock.patch.object(self.mod, "resolve_token", return_value="tok"),
            mock.patch.object(self.mod, "fetch_all_check_runs", return_value=[]),
        ):
            rc = self.mod.main(["abc123"])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
