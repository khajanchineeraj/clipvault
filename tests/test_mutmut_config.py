"""mutmut_config.py: per-mutant test selection from coverage contexts (CV-14)."""

import importlib.util
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

# Load by path: mutmut_config.py sits at the repo root, which is not on
# sys.path in every runner (autopkgtest runs with PYTHONSAFEPATH).
_SPEC = importlib.util.spec_from_file_location(
    "mutmut_config", Path(__file__).resolve().parents[1] / "mutmut_config.py"
)
mutmut_config = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mutmut_config)

MODULES = ["tests.test_kill", "tests.test_lock", "tests.test_storage"]


class TestSelectTests(unittest.TestCase):
    def test_only_tests_that_ran_the_line_in_set_order(self):
        contexts = [
            "tests.test_storage.TestS.test_b",
            "tests.test_kill.TestK.test_a",
            "tests.test_storage.TestS.test_a",
        ]
        self.assertEqual(
            mutmut_config.select_tests(contexts, MODULES),
            [
                "tests.test_kill.TestK.test_a",
                "tests.test_storage.TestS.test_a",
                "tests.test_storage.TestS.test_b",
            ],
        )

    def test_line_run_outside_a_test_uses_whole_set(self):
        contexts = ["", "tests.test_lock.TestL.test_a"]
        self.assertIsNone(mutmut_config.select_tests(contexts, MODULES))

    def test_line_not_run_by_any_test_uses_whole_set(self):
        self.assertIsNone(mutmut_config.select_tests(None, MODULES))
        self.assertIsNone(mutmut_config.select_tests([], MODULES))

    def test_tests_outside_the_set_are_dropped(self):
        contexts = ["tests.test_gui.TestG.test_a", "tests.test_lock.TestL.test_a"]
        self.assertEqual(
            mutmut_config.select_tests(contexts, MODULES), ["tests.test_lock.TestL.test_a"]
        )

    def test_only_tests_outside_the_set_uses_whole_set(self):
        contexts = ["tests.test_gui.TestG.test_a"]
        self.assertIsNone(mutmut_config.select_tests(contexts, MODULES))

    def test_duplicate_contexts_run_once(self):
        contexts = ["tests.test_lock.TestL.test_a", "tests.test_lock.TestL.test_a"]
        self.assertEqual(
            mutmut_config.select_tests(contexts, MODULES), ["tests.test_lock.TestL.test_a"]
        )


class TestPreMutation(unittest.TestCase):
    def _context(self, coverage_data, line_index=9):
        config = SimpleNamespace(coverage_data=coverage_data, test_command="DEFAULT")
        return SimpleNamespace(
            config=config, filename="clipvault/lock.py", current_line_index=line_index
        )

    def _env(self, **extra):
        env = {
            "CLIPVAULT_MUTMUT_RUNNER": "/w/runner.sh",
            "CLIPVAULT_MUTMUT_TEST_MODULES": " ".join(MODULES),
        }
        env.update(extra)
        return mock.patch.dict(os.environ, env)

    def test_narrows_command_to_tests_of_the_mutated_line(self):
        path = os.path.abspath("clipvault/lock.py")
        # mutmut's line index is 0-based; coverage line numbers are 1-based.
        data = {path: {10: ["tests.test_lock.TestL.test_a"], 11: ["tests.test_kill.K.t"]}}
        ctx = self._context(data, line_index=9)
        with self._env():
            mutmut_config.pre_mutation(ctx)
        self.assertEqual(ctx.config.test_command, "/w/runner.sh tests.test_lock.TestL.test_a")

    def test_keeps_default_command_when_line_needs_whole_set(self):
        path = os.path.abspath("clipvault/lock.py")
        ctx = self._context({path: {10: [""]}}, line_index=9)
        with self._env():
            mutmut_config.pre_mutation(ctx)
        self.assertEqual(ctx.config.test_command, "DEFAULT")

    def test_keeps_default_command_for_unknown_file(self):
        ctx = self._context({"/elsewhere.py": {10: ["tests.test_lock.T.t"]}})
        with self._env():
            mutmut_config.pre_mutation(ctx)
        self.assertEqual(ctx.config.test_command, "DEFAULT")

    def test_does_nothing_without_run_mutmut_environment(self):
        path = os.path.abspath("clipvault/lock.py")
        ctx = self._context({path: {10: ["tests.test_lock.TestL.test_a"]}})
        with mock.patch.dict(os.environ, {}, clear=True):
            mutmut_config.pre_mutation(ctx)
        self.assertEqual(ctx.config.test_command, "DEFAULT")

    def test_does_nothing_without_coverage_data(self):
        ctx = self._context(None)
        with self._env():
            mutmut_config.pre_mutation(ctx)
        self.assertEqual(ctx.config.test_command, "DEFAULT")


if __name__ == "__main__":
    unittest.main()
