"""Unit tests for scripts/check_ui_action_inventory.py click_test validation."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_ui_action_inventory.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_ui_action_inventory", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_ui_action_inventory"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestClickTestOk(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "scripts").mkdir()
        (self.root / "tests").mkdir()
        patcher = mock.patch.object(self.mod, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _smoke(self, body: str) -> None:
        (self.root / "scripts" / "smoke_x.py").write_text(body, encoding="utf-8")

    def test_marker_only_in_action_markers_is_rejected(self):
        self._smoke('ACTION_MARKERS = ("panic",)\n"""panic is covered"""\n# panic\n')
        self.assertIsNotNone(self.mod._click_test_ok("scripts/smoke_x.py::panic", "a.id"))

    def test_tagged_activation_line_is_accepted(self):
        self._smoke('btn.emit("clicked")  # panic\n')
        self.assertIsNone(self.mod._click_test_ok("scripts/smoke_x.py::panic", "a.id"))

    def test_tag_must_match_whole_marker(self):
        self._smoke('btn.emit("clicked")  # panic_menu\n')
        self.assertIsNotNone(self.mod._click_test_ok("scripts/smoke_x.py::panic", "a.id"))

    def test_dotted_unittest_id_is_accepted(self):
        (self.root / "tests" / "test_y.py").write_text(
            "class TestY:\n    def test_click(self):\n        btn.activate()  # row.pin\n",
            encoding="utf-8",
        )
        self.assertIsNone(self.mod._click_test_ok("tests.test_y.TestY.test_click", "row.pin"))

    def test_dotted_unittest_id_needs_tagged_gtk_activation(self):
        for body in (
            "        pass\n",  # nothing tagged
            "        btn.activate()  # row.delete\n",  # another action's tag
            "        row._on_pin_clicked(None)  # row.pin\n",  # handler call, not a click
            '        self.assertEqual(v, "btn.activate(")  # row.pin\n',  # text, not a call
            "        x = 'btn.emit(\"clicked\")'  # row.pin\n",  # no call at all
        ):
            (self.root / "tests" / "test_y.py").write_text(
                f"class TestY:\n    def test_click(self):\n{body}", encoding="utf-8"
            )
            with self.subTest(body=body):
                self.assertIsNotNone(
                    self.mod._click_test_ok("tests.test_y.TestY.test_click", "row.pin")
                )

    def test_tag_outside_the_named_method_does_not_count(self):
        (self.root / "tests" / "test_y.py").write_text(
            "class TestY:\n    def test_click(self):\n        pass\n\n"
            "    def test_other(self):\n        btn.activate()  # row.pin\n",
            encoding="utf-8",
        )
        self.assertIsNotNone(self.mod._click_test_ok("tests.test_y.TestY.test_click", "row.pin"))

    def test_dotted_unittest_id_missing_method_is_rejected(self):
        (self.root / "tests" / "test_y.py").write_text(
            "class TestY:\n    def test_other(self):\n        pass\n", encoding="utf-8"
        )
        self.assertIsNotNone(self.mod._click_test_ok("tests.test_y.TestY.test_click", "a.id"))

    def test_method_in_another_class_is_rejected(self):
        (self.root / "tests" / "test_y.py").write_text(
            "class TestY:\n    def test_other(self):\n        pass\n\n"
            "class TestZ:\n    def test_click(self):\n        pass\n",
            encoding="utf-8",
        )
        self.assertIsNotNone(self.mod._click_test_ok("tests.test_y.TestY.test_click", "a.id"))

    def test_tagged_non_activation_is_rejected(self):
        self._smoke('print("ready")  # panic\n')
        self.assertIsNotNone(self.mod._click_test_ok("scripts/smoke_x.py::panic", "a.id"))

    def test_smoke_activation_must_be_a_call_not_text(self):
        for body in ('print("btn.emit(")  # panic\n', "s = 'x._on_go()'  # panic\n"):
            self._smoke(body)
            with self.subTest(body=body):
                self.assertIsNotNone(self.mod._click_test_ok("scripts/smoke_x.py::panic", "a.id"))
        for body in ("_try_activate(app, 'panic')  # panic\n", "win._on_go(None)  # panic\n"):
            self._smoke(body)
            with self.subTest(body=body):
                self.assertIsNone(self.mod._click_test_ok("scripts/smoke_x.py::panic", "a.id"))

    def test_unittest_activation_only_in_a_string_is_rejected(self):
        """A tagged statement whose only 'activation' is text in a string literal
        is not a click, whatever the quoting."""
        bodies = (
            '        print("btn.activate()")  # row.pin\n',
            "        log = f\"{btn}.emit('clicked')\"  # row.pin\n",
            '        """btn.activate_action(\'pin\')"""  # row.pin\n',
        )
        for body in bodies:
            (self.root / "tests" / "test_y.py").write_text(
                f"class TestY:\n    def test_click(self):\n{body}", encoding="utf-8"
            )
            with self.subTest(body=body):
                self.assertIsNotNone(
                    self.mod._click_test_ok("tests.test_y.TestY.test_click", "row.pin")
                )
        for stmt in ('print("btn.activate()")', "s = 'x.emit(\"clicked\")'"):
            with self.subTest(stmt=stmt):
                self.assertFalse(self.mod._activates(stmt, self.mod.GTK_CALLEES))

    def test_unparsable_tagged_segment_is_not_an_activation(self):
        self.assertFalse(self.mod._activates("btn.emit(", self.mod.GTK_CALLEES))

    def test_tag_on_closing_line_of_multiline_call_is_accepted(self):
        self._smoke("win._on_key_pressed(\n    None, 1, 0, 0\n)  # panic\n")
        self.assertIsNone(self.mod._click_test_ok("scripts/smoke_x.py::panic", "a.id"))


class TestBoundHandlers(unittest.TestCase):
    def setUp(self):
        self.mod = _load()

    def test_bound_handlers_are_found_and_calls_ignored(self):
        gui = (
            "class W:\n"
            "    def build(self):\n"
            "        btn.connect('clicked', self._on_image_reveal_clicked)\n"
            "        for name, cb in [('show', self._on_show)]:\n"
            "            pass\n"
            "        self._on_helper()\n"
        )
        self.assertEqual(self.mod.bound_gui_handlers(gui), {"_on_image_reveal_clicked", "_on_show"})

    def test_source_match_is_exact(self):
        """A similarly named handler must not satisfy the inventory for another."""
        symbols = self.mod.source_symbols(
            [{"source": "clipvault/gui.py::_on_whats_new_banner_dismiss"}]
        )
        self.assertIn("_on_whats_new_banner_dismiss", symbols)
        self.assertNotIn("_on_whats_new", symbols)

    def test_local_callbacks_passed_to_connect_are_found(self):
        gui = (
            "class W:\n"
            "    def popover(self):\n"
            "        def _pick(m):\n"
            "            def _h(*a):\n"
            "                pass\n"
            "            return _h\n"
            "        def _cancel(*a):\n"
            "            pass\n"
            "        def _unused(*a):\n"
            "            pass\n"
            "        btn.connect('clicked', _pick(5))\n"
            "        cancel.connect('clicked', _cancel)\n"
            "        entry.connect('changed', lambda *_: None)\n"
        )
        self.assertEqual(self.mod.local_gui_callbacks(gui), {"popover._pick", "popover._cancel"})

    def test_real_gui_bindings_are_all_inventoried(self):
        gui = (ROOT / "clipvault" / "gui.py").read_text(encoding="utf-8")
        inv = self.mod._load_yaml(ROOT / "tests" / "ui_actions.yaml")
        symbols = self.mod.source_symbols(inv["actions"])
        bound = self.mod.bound_gui_handlers(gui) | self.mod.local_gui_callbacks(gui)
        self.assertIn("_choose_incognito_duration._pick", bound)
        missing = bound - symbols - set(self.mod.NOT_USER_ACTIONS)
        self.assertEqual(missing, set())


class TestLoadYaml(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.inv = Path(tmp.name) / "ui_actions.yaml"

    def test_missing_pyyaml_fails_with_install_hint(self):
        """No fallback parser: without PyYAML the check fails instead of reading
        the inventory a different way."""
        self.inv.write_text("actions:\n  - id: row.pin\n", encoding="utf-8")
        with mock.patch.dict(sys.modules, {"yaml": None}):  # import yaml -> ImportError
            with self.assertRaises(SystemExit) as cm:
                self.mod._load_yaml(self.inv)
        self.assertIn("PyYAML is required", str(cm.exception.code))
        self.assertFalse(hasattr(self.mod, "_parse_simple_inventory"))

    def test_malformed_values_are_rejected(self):
        for text in (
            "actions:\n  - id: row.pin\n    surface: 'unbalanced\n",
            'actions:\n  - id: "row.pin\n',
            "actions: [\n",
        ):
            self.inv.write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaises(SystemExit) as cm:
                self.mod._load_yaml(self.inv)
            self.assertIn("not valid YAML", str(cm.exception.code))

    def test_quotes_are_stripped_and_comments_skipped(self):
        self.inv.write_text(
            "actions:\n"
            '  - id: "row.pin"\n'
            "    # a comment: with a colon\n"
            "    source: 'clipvault/gui.py::_on_pin_clicked'\n"
            "    description: \"'quoted' inside\"\n",
            encoding="utf-8",
        )
        (action,) = self.mod._load_yaml(self.inv)["actions"]
        self.assertEqual(action["id"], "row.pin")
        self.assertEqual(action["source"], "clipvault/gui.py::_on_pin_clicked")
        self.assertEqual(action["description"], "'quoted' inside")

    def test_root_must_be_a_mapping(self):
        self.inv.write_text("- id: row.pin\n", encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            self.mod._load_yaml(self.inv)
        self.assertIn("root must be a mapping", str(cm.exception.code))


if __name__ == "__main__":
    unittest.main()
