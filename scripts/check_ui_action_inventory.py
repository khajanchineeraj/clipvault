#!/usr/bin/env python3
"""Fail if UI actions lack inventory entries or mapped click tests.

Checks:
1. tests/ui_actions.yaml is valid and every action has id/surface/click_test.
2. Every click_test target exists (script file + ::marker mentioned in that file,
   or unittest id importable).
3. Known GUI handler names in clipvault/gui.py appear in inventory ``source``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INV = ROOT / "tests" / "ui_actions.yaml"

# Handlers that must be inventoried when present in gui.py
REQUIRED_GUI_HANDLERS = {
    "_on_mask_override_clicked",
    "_on_pin_clicked",
    "_on_delete_clicked",
    "_on_reveal_clicked",
    "_on_row_activated",
    "_on_clear_clicked",
    "_on_filter_toggled",
    "_on_incognito_toggled",
    "_on_unlock_activate",
    "_on_preferences",
    "_on_about",
    "_on_key_pressed",
    "_on_paste_recent",
}


def _load_yaml(path: Path) -> dict:
    try:
        import yaml  # type: ignore
    except ImportError:
        # Minimal subset parser for our simple inventory (no nested structures).
        return _parse_simple_inventory(path.read_text(encoding="utf-8"))
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("ui_actions.yaml root must be a mapping")
    return data


def _parse_simple_inventory(text: str) -> dict:
    """Fallback parser when PyYAML is unavailable."""
    actions: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        if line.strip().startswith("- id:"):
            if cur:
                actions.append(cur)
            cur = {"id": line.split(":", 1)[1].strip()}
        elif cur is not None and ":" in line and line.startswith("    "):
            key, _, val = line.strip().partition(":")
            cur[key.strip()] = val.strip()
    if cur:
        actions.append(cur)
    return {"version": 1, "actions": actions}


def _click_test_ok(click_test: str) -> str | None:
    if "::" not in click_test:
        return f"click_test must be path::marker, got {click_test!r}"
    rel, _, marker = click_test.partition("::")
    path = ROOT / rel
    if not path.is_file():
        # Allow forward-declared whats-new smoke until that branch lands
        if "whats_new" in rel:
            return None
        return f"missing click_test file: {rel}"
    body = path.read_text(encoding="utf-8", errors="replace")
    # Marker must appear as a string tag or function/section name
    if marker not in body and f'"{marker}"' not in body and f"'{marker}'" not in body:
        # Also accept ACTION_MARKERS dict style
        if "ACTION_MARKERS" in body and marker in body:
            return None
        return f"{rel} does not mention click marker {marker!r}"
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
    sources = " ".join(str(a.get("source") or "") for a in actions)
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
        err = _click_test_ok(ct)
        if err:
            errors.append(f"{aid}: {err}")

    gui = (ROOT / "clipvault" / "gui.py").read_text(encoding="utf-8")
    for handler in sorted(REQUIRED_GUI_HANDLERS):
        if f"def {handler}" in gui and handler not in sources:
            # what's_new handlers optional until present
            if "whats_new" in handler:
                continue
            errors.append(f"gui handler {handler} not referenced in any inventory source")

    # If what's new handlers exist, require inventory
    for handler in (
        "_on_whats_new",
        "_on_whats_new_banner_dismiss",
        "_on_whats_new_banner_open",
    ):
        if f"def {handler}" in gui and handler not in sources:
            errors.append(f"gui handler {handler} present but not in inventory source")

    if errors:
        print("UI ACTION INVENTORY FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"UI ACTION INVENTORY OK ({len(actions)} actions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
