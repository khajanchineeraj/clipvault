#!/usr/bin/env python3
"""Fail if UI actions lack inventory entries or mapped click tests.

Checks:
1. tests/ui_actions.yaml is valid and every action has id/surface/click_test.
2. Every click_test target exists: ``script.py::marker`` whose ``# marker`` tag
   sits on a statement that performs an activation, or a dotted unittest id
   whose method (inside the named class) has a statement tagged ``# <action id>``
   that activates the control through GTK (emit / activate), not by calling
   the handler.
3. Every handler bound in clipvault/gui.py (``self._on_*`` passed to connect(),
   action tables, controllers, and local callbacks passed to connect(), named
   ``method.local``) is named exactly by some inventory ``source``, unless listed
   in NOT_USER_ACTIONS with a reason.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INV = ROOT / "tests" / "ui_actions.yaml"

# Bound handlers that are not user-facing actions, with the reason.
NOT_USER_ACTIONS = {
    "_on_capture_text": "D-Bus capture action called by the GNOME Shell extension",
    "_on_capture_text_secret": "D-Bus capture action called by the GNOME Shell extension",
    "_on_capture_image": "D-Bus capture action called by the GNOME Shell extension",
    "_on_map": "window map signal; no user control",
    "_on_row_changed": "list selection bookkeeping; no user control",
    "_on_row_state_flags": "row hover/focus styling; no user control",
    "_on_thumb_hover_enter": "thumbnail hover styling; no user control",
    "_on_thumb_hover_leave": "thumbnail hover styling; no user control",
}

# A tagged statement must call one of these (matched on the callee's name, so
# the same text inside a string literal does not count). Unittest click tests
# must go through the control's binding, never a direct handler call.
GTK_CALLEES = frozenset({"emit", "activate", "activate_action", "set_active", "set_text"})
# Smoke scripts may also use their own activation helpers or call ``x._on_*()``.
SMOKE_CALLEES = GTK_CALLEES | {"_activate", "_try_activate"}


def _activates(stmt: str, callees: frozenset[str], handler_calls: bool = False) -> bool:
    """True if the statement source calls a function or method named in ``callees``
    (or, with ``handler_calls``, a ``something._on_*`` method)."""
    try:
        tree = ast.parse(stmt)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        if name in callees:
            return True
        if handler_calls and isinstance(func, ast.Attribute) and name.startswith("_on_"):
            return True
    return False


def bound_gui_handlers(source: str) -> set[str]:
    """``self._on_*`` referenced as a value (bound), not called, in gui.py."""
    tree = ast.parse(source)
    called = {
        id(n.func)
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    }
    return {
        n.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute)
        and isinstance(n.value, ast.Name)
        and n.value.id == "self"
        and n.attr.startswith("_on_")
        and isinstance(n.ctx, ast.Load)
        and id(n) not in called
    }


def local_gui_callbacks(source: str) -> set[str]:
    """Local functions passed to ``connect()`` inside a method, as ``method.name``.

    Covers ``btn.connect("clicked", _cancel)`` and factories such as
    ``btn.connect("clicked", _pick(5))``.
    """
    found: set[str] = set()

    def visit(fn: ast.FunctionDef, owner: str) -> None:
        local = {n.name for n in ast.walk(fn) if isinstance(n, ast.FunctionDef) and n is not fn}
        for call in ast.walk(fn):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "connect"
                and len(call.args) >= 2
            ):
                continue
            cb = call.args[1]
            if isinstance(cb, ast.Call):
                cb = cb.func
            if isinstance(cb, ast.Name) and cb.id in local:
                found.add(f"{owner}.{cb.id}")

    for cls in ast.walk(ast.parse(source)):
        if isinstance(cls, ast.ClassDef):
            for fn in cls.body:
                if isinstance(fn, ast.FunctionDef):
                    visit(fn, fn.name)
    return found


def source_symbols(actions: list[dict]) -> set[str]:
    """Exact handler symbols from ``source: path::symbol`` entries."""
    out: set[str] = set()
    for a in actions:
        src = str(a.get("source") or "")
        if "::" in src:
            out.add(src.partition("::")[2].strip())
    return out


def _load_yaml(path: Path) -> dict:
    try:
        import yaml  # type: ignore
    except ImportError:
        # Minimal subset parser for our simple inventory (no nested structures).
        return _parse_simple_inventory(path.read_text(encoding="utf-8"))
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise SystemExit(f"ui_actions.yaml is not valid YAML: {e}") from None
    if not isinstance(data, dict):
        raise SystemExit("ui_actions.yaml root must be a mapping")
    return data


def _parse_simple_inventory(text: str) -> dict:
    """Fallback parser when PyYAML is unavailable."""
    actions: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        if line.strip().startswith("#"):
            continue
        if line.strip().startswith("- id:"):
            if cur:
                actions.append(cur)
            cur = {"id": _scalar(line.split(":", 1)[1])}
        elif cur is not None and ":" in line and line.startswith("    "):
            key, _, val = line.strip().partition(":")
            cur[key.strip()] = _scalar(val)
    if cur:
        actions.append(cur)
    return {"version": 1, "actions": actions}


def _scalar(val: str) -> str:
    """A plain YAML scalar: strip whitespace and one matching pair of quotes.

    An opening quote without its closing quote is an error, as it is for
    PyYAML, so the inventory means the same with or without PyYAML.
    """
    val = val.strip()
    if val[:1] in ("'", '"'):
        if len(val) < 2 or val[-1] != val[0]:
            raise SystemExit(f"ui_actions.yaml is not valid YAML: unclosed quote in {val!r}")
        return val[1:-1]
    return val


def _unittest_id_ok(test_id: str, action_id: str) -> str | None:
    """Accept a dotted unittest id: tests.test_mod.Class.test_name, whose method
    tags a GTK activation of the control with ``# <action_id>``."""
    parts = test_id.split(".")
    if len(parts) < 4 or parts[0] != "tests" or not parts[-1].startswith("test"):
        return f"click_test must be path::marker or tests.module.Class.test_x, got {test_id!r}"
    module = ROOT.joinpath(*parts[:-2]).with_suffix(".py")
    if not module.is_file():
        return f"missing test module for {test_id}: {module.relative_to(ROOT)}"
    body = module.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(body)
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == parts[-2]), None)
    if cls is None:
        return f"{test_id}: class {parts[-2]} not found"
    method = next(
        (
            n
            for n in cls.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == parts[-1]
        ),
        None,
    )
    if method is None:
        return f"{test_id}: test method {parts[-1]} not found in class {parts[-2]}"
    statements = _tagged_statements(body, action_id, (method.lineno, method.end_lineno))
    if not any(_activates(stmt, GTK_CALLEES) for stmt in statements):
        return (
            f"{test_id} has no GTK activation tagged '# {action_id}' "
            f"(emit/activate the control; calling its handler is not a click)"
        )
    return None


def _tagged_statements(
    body: str, marker: str, within: tuple[int, int | None] | None = None
) -> list[str]:
    """Source of each innermost simple statement whose line range holds the tag
    (only tags on lines ``within`` (first, last), when given)."""
    tag = re.compile(rf"#\s*{re.escape(marker)}\s*$")
    lines = body.splitlines()
    tagged = {i + 1 for i, ln in enumerate(lines) if tag.search(ln) and ln.strip()[:1] != "#"}
    if within is not None:
        first, last = within
        tagged = {t for t in tagged if first <= t <= (last or first)}
    if not tagged:
        return []
    out = []
    for node in ast.walk(ast.parse(body)):
        if isinstance(node, ast.stmt) and not hasattr(node, "body"):
            if any(node.lineno <= t <= (node.end_lineno or node.lineno) for t in tagged):
                out.append(ast.get_source_segment(body, node) or "")
    return out


def _click_test_ok(click_test: str, action_id: str) -> str | None:
    if "::" not in click_test:
        return _unittest_id_ok(click_test, action_id)
    rel, _, marker = click_test.partition("::")
    path = ROOT / rel
    if not path.is_file():
        return f"missing click_test file: {rel}"
    body = path.read_text(encoding="utf-8", errors="replace")
    # The marker must tag a statement that performs the activation
    # (``widget.emit("clicked")  # marker``). A mention in ACTION_MARKERS, a
    # docstring, a comment-only line or a non-activating statement such as
    # ``print("ready")  # marker`` is not click coverage.
    statements = _tagged_statements(body, marker)
    if not any(_activates(stmt, SMOKE_CALLEES, handler_calls=True) for stmt in statements):
        return (
            f"{rel} has no activation statement tagged '# {marker}' "
            f"(tag the statement that clicks/activates the control)"
        )
    return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.parse_args(argv)
    if not INV.is_file():
        print(f"ERROR: missing {INV}", file=sys.stderr)
        return 1
    data = _load_yaml(INV)
    actions = data.get("actions") or []
    if not actions:
        print("ERROR: ui_actions.yaml has no actions", file=sys.stderr)
        return 1
    errors: list[str] = []
    ids: set[str] = set()
    for a in actions:
        aid = a.get("id")
        if not aid:
            errors.append("action missing id")
            continue
        if aid in ids:
            errors.append(f"duplicate action id: {aid}")
        ids.add(aid)
        for req in ("surface", "description", "click_test"):
            if not a.get(req):
                errors.append(f"{aid}: missing {req}")
        ct = a.get("click_test") or ""
        err = _click_test_ok(ct, aid)
        if err:
            errors.append(f"{aid}: {err}")

    gui = (ROOT / "clipvault" / "gui.py").read_text(encoding="utf-8")
    symbols = source_symbols(actions)
    for handler in sorted(bound_gui_handlers(gui) | local_gui_callbacks(gui)):
        if handler in NOT_USER_ACTIONS or handler in symbols:
            continue
        errors.append(f"gui handler {handler} is bound but not named by any inventory source")

    if errors:
        print("UI ACTION INVENTORY FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"UI ACTION INVENTORY OK ({len(actions)} actions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
