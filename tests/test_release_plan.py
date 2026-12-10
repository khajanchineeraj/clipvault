"""scripts/release_plan.py: release version checks and the mutmut decision."""

from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("release_plan", ROOT / "scripts/release_plan.py")
assert _spec and _spec.loader
release_plan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_plan)

TAGS = ["v0.3.4", "v0.3.7", "v0.3.9", "not-a-release", "v1.0-rc"]


class TestPlan(unittest.TestCase):
    def test_patch_skips_mutmut(self):
        out = release_plan.plan("0.3.10", "0.3.10", TAGS, "v0.3.9")
        self.assertEqual(
            out,
            {
                "version": "0.3.10",
                "tag": "v0.3.10",
                "prev_tag": "v0.3.9",
                "bump": "patch",
                "run_mutmut": "false",
            },
        )

    def test_minor_runs_mutmut(self):
        out = release_plan.plan("0.4.0", "0.4.0", TAGS, "v0.3.9")
        self.assertEqual(
            (out["bump"], out["run_mutmut"], out["prev_tag"]), ("minor", "true", "v0.3.9")
        )

    def test_major_runs_mutmut(self):
        out = release_plan.plan("1.0.0", "1.0.0", TAGS, "v0.3.9")
        self.assertEqual((out["bump"], out["run_mutmut"]), ("major", "true"))

    def test_first_release_counts_as_major(self):
        out = release_plan.plan("0.1.0", "0.1.0", [], "")
        self.assertEqual((out["bump"], out["run_mutmut"], out["prev_tag"]), ("major", "true", ""))

    def test_numeric_not_lexical_ordering(self):
        # v0.3.10 is newer than v0.3.9; a lexical sort would pick v0.3.9.
        out = release_plan.plan("0.3.11", "0.3.11", [*TAGS, "v0.3.10"], "v0.3.10")
        self.assertEqual(out["prev_tag"], "v0.3.10")

    def test_stray_tag_does_not_make_a_minor_release_a_patch(self):
        # v0.4.0 was tagged but never released; 0.4.1 is a minor bump over the
        # published v0.3.9, so mutmut must run.
        out = release_plan.plan("0.4.1", "0.4.1", [*TAGS, "v0.4.0"], "v0.3.9")
        self.assertEqual(
            (out["bump"], out["run_mutmut"], out["prev_tag"]), ("minor", "true", "v0.3.9")
        )

    def test_no_release_yet_counts_as_major_even_with_tags(self):
        out = release_plan.plan("0.3.10", "0.3.10", TAGS, "")
        self.assertEqual((out["bump"], out["run_mutmut"], out["prev_tag"]), ("major", "true", ""))

    def test_refusals(self):
        cases = {
            "bad format": ("0.4", "0.4", TAGS, "not MAJOR.MINOR.PATCH"),
            "v prefix": ("v0.4.0", "v0.4.0", TAGS, "not MAJOR.MINOR.PATCH"),
            "pyproject mismatch": ("0.4.0", "0.3.9", TAGS, "does not match pyproject"),
            "tag exists": ("0.3.9", "0.3.9", TAGS, "already exists"),
            "older than a stray tag": (
                "0.4.0",
                "0.4.0",
                [*TAGS, "v0.4.1"],
                "not newer than the latest tag v0.4.1",
            ),
            "older than latest": (
                "0.3.8",
                "0.3.8",
                TAGS,
                "not newer than the latest tag v0.3.9",
            ),
        }
        for name, (version, pyproject, tags, msg) in cases.items():
            with self.subTest(name), self.assertRaises(release_plan.PlanError) as ctx:
                release_plan.plan(version, pyproject, tags, "v0.3.9")
            self.assertIn(msg, str(ctx.exception))

    def test_latest_release_must_be_an_existing_v_tag(self):
        for bad in ("0.3.9", "v0.3.8", "v1.0-rc"):
            with self.subTest(bad), self.assertRaises(release_plan.PlanError) as ctx:
                release_plan.plan("0.4.0", "0.4.0", TAGS, bad)
            self.assertIn("is not an existing v* tag", str(ctx.exception))


class TestMain(unittest.TestCase):
    def test_prints_github_output_lines(self):
        with (
            mock.patch.object(release_plan, "_pyproject_version", return_value="0.4.0"),
            mock.patch.object(release_plan, "_git_tags", return_value=TAGS),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(release_plan.main(["0.4.0", "--latest-release", "v0.3.9"]), 0)
        self.assertEqual(
            out.getvalue().splitlines(),
            ["version=0.4.0", "tag=v0.4.0", "prev_tag=v0.3.9", "bump=minor", "run_mutmut=true"],
        )

    def test_error_exits_1(self):
        with (
            mock.patch.object(release_plan, "_pyproject_version", return_value="0.3.9"),
            mock.patch.object(release_plan, "_git_tags", return_value=TAGS),
            redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(release_plan.main(["0.3.9", "--latest-release", "v0.3.9"]), 1)
        self.assertIn("ERROR: tag v0.3.9 already exists", err.getvalue())

    @unittest.skipIf(
        release_plan.tomllib is None, "EXPLICIT: Python 3.10 has no tomllib (CI runs 3.11+)"
    )
    def test_pyproject_version_is_the_toml_value(self):
        text = (
            "[project]\n"
            'description = """\nversion = "9.9.9"\n"""\n'
            "version = '0.4.0'\n"
            '[tool.x]\nversion = "1.0.0"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "pyproject.toml").write_text(text, encoding="utf-8")
            with mock.patch.object(release_plan, "ROOT", Path(tmp)):
                self.assertEqual(release_plan._pyproject_version(), "0.4.0")

    def test_reads_pyproject_version(self):
        self.assertIsNotNone(release_plan.parse_version(release_plan._pyproject_version()))

    def test_git_tags_parses_tag_list(self):
        # Mocked: the Debian package build runs the tests without a .git directory.
        done = mock.Mock(stdout="v0.3.9\n\n  v0.4.0 \n")
        with mock.patch.object(release_plan.subprocess, "run", return_value=done) as run:
            self.assertEqual(release_plan._git_tags(), ["v0.3.9", "v0.4.0"])
        self.assertEqual(run.call_args.args[0], ["git", "tag", "--list"])


if __name__ == "__main__":
    unittest.main()
