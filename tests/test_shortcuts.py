"""Tests for GNOME gsettings shortcut list manipulation."""

import unittest

from clipvault.shortcuts import (
    CUSTOM_PATH_PREFIX,
    DEFAULT_BINDING,
    ShortcutManager,
    allocate_custom_path,
    format_gsettings_list,
    parse_gsettings_list,
)


class FakeGsettings:
    """In-memory fake for gsettings subprocess calls."""

    def __init__(self):
        self.values = {
            ("org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings"): "[]",
            ("org.gnome.shell.keybindings", "toggle-message-tray"): "['<Super>v']",
        }
        self.rel = {}  # (schema, path, key) -> value

    def run(self, args, capture_output=True, text=True, check=True):
        class Result:
            def __init__(self, stdout="", returncode=0):
                self.stdout = stdout
                self.stderr = ""
                self.returncode = returncode

        cmd = args[0]
        if cmd != "gsettings":
            raise AssertionError(f"unexpected: {args}")

        action = args[1]
        if action == "get":
            target = args[2]
            key = args[3]
            if ":" in target:
                schema, path = target.split(":", 1)
                val = self.rel.get((schema, path, key), "''")
                return Result(val)
            else:
                return Result(self.values.get((target, key), "[]"))

        if action == "set":
            target = args[2]
            key = args[3]
            value = args[4]
            if ":" in target:
                schema, path = target.split(":", 1)
                self.rel[(schema, path, key)] = value
            else:
                self.values[(target, key)] = value
            return Result()

        if action == "reset-recursively":
            return Result()

        return Result()


class TestGsettingsListHelpers(unittest.TestCase):
    def test_parse_empty(self):
        self.assertEqual(parse_gsettings_list("[]"), [])
        self.assertEqual(parse_gsettings_list("@as []"), [])

    def test_parse_single(self):
        raw = "['/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom0/']"
        result = parse_gsettings_list(raw)
        self.assertEqual(len(result), 1)
        self.assertIn("custom0", result[0])

    def test_parse_multiple(self):
        raw = "['/a/custom0/', '/a/custom1/']"
        result = parse_gsettings_list(raw)
        self.assertEqual(result, ["/a/custom0/", "/a/custom1/"])

    def test_format_empty(self):
        self.assertEqual(format_gsettings_list([]), "[]")

    def test_format_roundtrip(self):
        paths = [f"{CUSTOM_PATH_PREFIX}custom0/", f"{CUSTOM_PATH_PREFIX}custom2/"]
        formatted = format_gsettings_list(paths)
        self.assertEqual(parse_gsettings_list(formatted), paths)

    def test_allocate_first(self):
        path = allocate_custom_path([])
        self.assertEqual(path, f"{CUSTOM_PATH_PREFIX}custom0/")

    def test_allocate_skips_used(self):
        existing = [
            f"{CUSTOM_PATH_PREFIX}custom0/",
            f"{CUSTOM_PATH_PREFIX}custom1/",
        ]
        path = allocate_custom_path(existing)
        self.assertEqual(path, f"{CUSTOM_PATH_PREFIX}custom2/")

    def test_allocate_fills_gap(self):
        existing = [f"{CUSTOM_PATH_PREFIX}custom1/"]
        path = allocate_custom_path(existing)
        self.assertEqual(path, f"{CUSTOM_PATH_PREFIX}custom0/")


class TestShortcutManager(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGsettings()
        self.mgr = ShortcutManager(run_cmd=self.fake.run)

    def test_install_creates_binding_without_clobber(self):
        # Pre-existing binding
        existing_path = f"{CUSTOM_PATH_PREFIX}custom0/"
        self.fake.values[("org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings")] = (
            format_gsettings_list([existing_path])
        )
        self.fake.rel[
            (
                "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding",
                existing_path,
                "name",
            )
        ] = "'Other App'"

        result = self.mgr.install()
        paths = self.mgr.list_custom_paths()

        # Original preserved
        self.assertIn(existing_path, paths)
        # New ClipVault path added
        self.assertIn(result["path"], paths)
        self.assertNotEqual(result["path"], existing_path)
        # Default avoids Super+V
        self.assertEqual(result["binding"], DEFAULT_BINDING)

    def test_install_updates_existing(self):
        first = self.mgr.install()
        second = self.mgr.install(binding="<Control><Alt>c")
        self.assertEqual(first["path"], second["path"])
        self.assertEqual(len(self.mgr.list_custom_paths()), 1)
        self.assertEqual(second["binding"], "<Control><Alt>c")

    def test_uninstall_removes_only_clipvault(self):
        other = f"{CUSTOM_PATH_PREFIX}custom0/"
        self.fake.values[("org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings")] = (
            format_gsettings_list([other])
        )
        self.fake.rel[
            ("org.gnome.settings-daemon.plugins.media-keys.custom-keybinding", other, "name")
        ] = "'Other'"

        self.mgr.install()
        self.assertEqual(len(self.mgr.list_custom_paths()), 2)

        removed = self.mgr.uninstall()
        self.assertTrue(removed)
        paths = self.mgr.list_custom_paths()
        self.assertEqual(paths, [other])

    def test_uninstall_noop_when_missing(self):
        self.assertFalse(self.mgr.uninstall())

    def test_super_v_conflict_defaults_to_ctrl_alt_v(self):
        result = self.mgr.install(binding="<Super>v", move_super_v=False)
        self.assertEqual(result["binding"], DEFAULT_BINDING)
        self.assertTrue(any("conflict" in n.lower() or "Ctrl+Alt+V" in n for n in result["notes"]))


if __name__ == "__main__":
    unittest.main()
