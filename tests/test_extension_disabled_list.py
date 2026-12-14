"""A UUID in disabled-extensions keeps the Shell extension off (no capture).

GNOME Shell skips any extension listed in ``org.gnome.shell
disabled-extensions``, even one also in ``enabled-extensions``.
``gnome-extensions disable`` (README uninstall step 1) and the Extensions
app's switch put ClipVault's UUID there. After a reinstall the daemon only
re-added it to enabled-extensions, so the extension stayed off, nothing was
captured on GNOME Wayland, and the app kept asking for a log out that did not
help.
"""

from __future__ import annotations

import unittest
from unittest import mock

from clipvault import extension as ext

UUID = ext.EXTENSION_UUID


class FakeShellSettings:
    def __init__(self, enabled, disabled):
        self.values = {"enabled-extensions": list(enabled), "disabled-extensions": list(disabled)}
        self.writes = []

    def get_strv(self, key):
        return list(self.values[key])

    def set_strv(self, key, value):
        self.writes.append(key)
        self.values[key] = list(value)
        return True


def _ensure(settings):
    with (
        mock.patch.object(ext, "_shell_settings", return_value=settings),
        mock.patch.object(ext, "_packaged_extension_dir", return_value=mock.Mock()),
        mock.patch.object(ext, "is_extension_active", return_value=False),
        mock.patch.object(ext, "user_extensions_disabled", return_value=False),
    ):
        return ext.ensure_enabled(allow_user_copy=False)


class TestEnsureEnabledClearsDisabledList(unittest.TestCase):
    def test_removes_uuid_from_disabled_extensions(self):
        settings = FakeShellSettings(enabled=[], disabled=["other@x", UUID])
        result = _ensure(settings)
        self.assertTrue(result["enabled"])
        self.assertEqual(settings.values["disabled-extensions"], ["other@x"])
        self.assertEqual(settings.values["enabled-extensions"], [UUID])

    def test_removes_it_when_already_in_enabled_list(self):
        # The reinstall case: enabled-extensions already lists it, so the old
        # code changed nothing and the extension stayed off.
        settings = FakeShellSettings(enabled=[UUID], disabled=[UUID])
        _ensure(settings)
        self.assertNotIn(UUID, settings.values["disabled-extensions"])
        self.assertEqual(settings.values["enabled-extensions"], [UUID])

    def test_leaves_other_disabled_extensions(self):
        settings = FakeShellSettings(enabled=[UUID], disabled=["other@x"])
        _ensure(settings)
        self.assertEqual(settings.writes, [])
        self.assertEqual(settings.values["disabled-extensions"], ["other@x"])


class TestIsListedEnabled(unittest.TestCase):
    def test_disabled_list_wins(self):
        settings = FakeShellSettings(enabled=[UUID], disabled=[UUID])
        with mock.patch.object(ext, "_shell_settings", return_value=settings):
            self.assertFalse(ext.is_listed_enabled())

    def test_cli_disabled_list_wins(self):
        def run(cmd, **_kw):
            return mock.Mock(returncode=0, stdout=f"['{UUID}']\n")

        with (
            mock.patch.object(ext, "_shell_settings", return_value=None),
            mock.patch("clipvault.extension.shutil.which", return_value="/usr/bin/gsettings"),
            mock.patch("clipvault.extension.subprocess.run", side_effect=run),
        ):
            self.assertFalse(ext.is_listed_enabled())


class TestGsettingsCliFallback(unittest.TestCase):
    def _run(self, values, fail_get=()):
        calls = []

        def run(cmd, **_kw):
            calls.append(list(cmd))
            op, key = cmd[1], cmd[3]
            if op == "get":
                if key in fail_get:
                    return mock.Mock(returncode=1, stdout="")
                return mock.Mock(returncode=0, stdout=values[key])
            values[key] = cmd[4]
            return mock.Mock(returncode=0, stdout="")

        with (
            mock.patch("clipvault.extension.shutil.which", return_value="/usr/bin/gsettings"),
            mock.patch("clipvault.extension.subprocess.run", side_effect=run),
        ):
            ok = ext._enable_via_gsettings_cli()
        return ok, calls

    def test_removes_uuid_from_disabled_extensions(self):
        values = {
            "enabled-extensions": f"['{UUID}']",
            "disabled-extensions": f"['other@x', '{UUID}']",
        }
        ok, _calls = self._run(values)
        self.assertTrue(ok)
        self.assertEqual(values["disabled-extensions"], "['other@x']")
        self.assertIn(UUID, values["enabled-extensions"])

    def test_unreadable_enabled_list_is_not_overwritten(self):
        values = {"enabled-extensions": "['other@x']", "disabled-extensions": "@as []"}
        ok, calls = self._run(values, fail_get=("enabled-extensions",))
        self.assertFalse(ok)
        self.assertFalse([c for c in calls if c[1] == "set"])
        self.assertEqual(values["enabled-extensions"], "['other@x']")

    def test_entry_with_a_comma_is_kept_whole(self):
        odd = "odd,name@x"
        values = {
            "enabled-extensions": f"['{UUID}']",
            "disabled-extensions": f"['{odd}', '{UUID}']",
        }
        ok, _calls = self._run(values)
        self.assertTrue(ok)
        self.assertEqual(values["disabled-extensions"], f"['{odd}']")

    def test_entry_with_a_quote_round_trips(self):
        raw = "['it\\'s@x', \"dq@x\"]"
        items = ext._parse_strv(raw)
        self.assertEqual(items, ["it's@x", "dq@x"])
        self.assertEqual(ext._parse_strv(ext._encode_strv(items)), items)


if __name__ == "__main__":
    unittest.main()
