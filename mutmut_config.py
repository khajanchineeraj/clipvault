"""mutmut 2 hook: test each mutant with only the tests that execute its line.

scripts/run_mutmut.sh records coverage with one context per test (the test id),
then sets CLIPVAULT_MUTMUT_RUNNER (a command that runs the unittest ids given
as arguments, or the whole mutmut test set when given none) and
CLIPVAULT_MUTMUT_TEST_MODULES (that test set). For each mutant this hook
narrows the test command to the tests in the set that executed the mutated
line. A test that never executes a line cannot detect a change to it, so the
result is the same as running the whole set, only faster.

The whole set still runs when the line was executed outside any test (import
time, setUpClass / setUpModule fixtures), or when no test in the set executed
it. Without the environment variables (a plain `mutmut run`) this hook does
nothing.
"""

from __future__ import annotations

import os


def test_module(test_id: str) -> str:
    """Return the module part of a unittest id (``tests.test_x.Class.test_y``)."""
    parts = test_id.split(".")
    return ".".join(parts[:2])


def select_tests(contexts, modules: list[str]) -> list[str] | None:
    """Return the test ids to run for a line, or None for the whole test set.

    ``contexts`` are the coverage contexts that executed the line; the empty
    context means code that ran outside any test. ``modules`` is the mutmut
    test set in run order; selected ids keep that order.
    """
    if not contexts or "" in contexts:
        return None
    order = {name: i for i, name in enumerate(modules)}
    chosen = [c for c in set(contexts) if test_module(c) in order]
    if not chosen:
        return None
    return sorted(chosen, key=lambda c: (order[test_module(c)], c))


def pre_mutation(context) -> None:
    runner = os.environ.get("CLIPVAULT_MUTMUT_RUNNER", "")
    modules = os.environ.get("CLIPVAULT_MUTMUT_TEST_MODULES", "").split()
    data = context.config.coverage_data
    if not runner or not modules or not data:
        return
    lines = data.get(os.path.abspath(context.filename)) or {}
    tests = select_tests(lines.get(context.current_line_index + 1), modules)
    if tests:
        context.config.test_command = " ".join([runner, *tests])
