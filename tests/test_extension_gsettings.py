"""GNOME extension enable helpers (CLI path, no live Shell required)."""

from __future__ import annotations

import unittest
from unittest import mock

from clipvault import extension


class TestExtensionGsettings(unittest.TestCase):
    def test_enable_via_gsettings_cli_appends_uuid(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))

            class R:
                returncode = 0
                stdout = "['other@ext']"
                stderr = ""

            return R()

        with (
            mock.patch("clipvault.extension.shutil.which", return_value="/usr/bin/gsettings"),
            mock.patch("clipvault.extension.subprocess.run", side_effect=fake_run),
        ):
            ok = extension._enable_via_gsettings_cli()
        self.assertTrue(ok)
        set_cmds = [c for c in calls if len(c) >= 2 and c[1] == "set"]
        self.assertTrue(set_cmds, f"no set calls in {calls}")
        joined = " ".join(set_cmds[0])
        self.assertIn(extension.EXTENSION_UUID, joined)

    def test_user_extensions_disabled_without_settings_or_cli(self):
        with (
            mock.patch("clipvault.extension._shell_settings", return_value=None),
            mock.patch("clipvault.extension.shutil.which", return_value=None),
        ):
            # Without Gio settings or gsettings CLI, treat as not disabled
            self.assertFalse(extension.user_extensions_disabled())

    def test_user_extensions_disabled_reads_schema(self):
        settings = mock.Mock()
        settings.get_boolean.return_value = True
        with mock.patch("clipvault.extension._shell_settings", return_value=settings):
            self.assertTrue(extension.user_extensions_disabled())
        settings.get_boolean.assert_called_with("disable-user-extensions")
        settings.get_boolean.return_value = False
        with mock.patch("clipvault.extension._shell_settings", return_value=settings):
            self.assertFalse(extension.user_extensions_disabled())


if __name__ == "__main__":
    unittest.main()
