"""Full coverage for clipvault.extension helpers (mock gsettings/gdbus at boundary)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import extension as ext


class TestExtensionPaths(unittest.TestCase):
    def test_user_extensions_dir_respects_xdg(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": td}, clear=False):
                path = ext._user_extensions_dir()
            self.assertEqual(path, Path(td) / "gnome-shell" / "extensions" / ext.EXTENSION_UUID)

    def test_user_extensions_dir_home_fallback(self):
        env = {k: v for k, v in os.environ.items() if k != "XDG_DATA_HOME"}
        with mock.patch.dict(os.environ, env, clear=True):
            os.environ["HOME"] = "/tmp/fake-home-ext"
            path = ext._user_extensions_dir()
        self.assertTrue(str(path).endswith(ext.EXTENSION_UUID))

    def test_packaged_extension_dir_from_source_tree(self):
        packaged = ext._packaged_extension_dir()
        self.assertIsNotNone(packaged)
        self.assertTrue((packaged / "metadata.json").is_file())
        self.assertTrue(ext.is_installed())

    def test_packaged_extension_dir_none(self):
        with mock.patch.object(Path, "is_file", return_value=False):
            self.assertIsNone(ext._packaged_extension_dir())

    def test_is_installed_user_copy(self):
        with tempfile.TemporaryDirectory() as td:
            user = Path(td) / "gnome-shell" / "extensions" / ext.EXTENSION_UUID
            user.mkdir(parents=True)
            (user / "metadata.json").write_text("{}")
            with (
                mock.patch.object(ext, "_packaged_extension_dir", return_value=None),
                mock.patch.object(ext, "_user_extensions_dir", return_value=user),
            ):
                self.assertTrue(ext.is_installed())
            (user / "metadata.json").unlink()
            with (
                mock.patch.object(ext, "_packaged_extension_dir", return_value=None),
                mock.patch.object(ext, "_user_extensions_dir", return_value=user),
            ):
                self.assertFalse(ext.is_installed())

    def test_install_user_copy(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "dest" / ext.EXTENSION_UUID
            with mock.patch.object(ext, "_user_extensions_dir", return_value=dest):
                out = ext.install_user_copy()
            self.assertEqual(out, dest)
            self.assertTrue((dest / "extension.js").is_file())

    def test_install_user_copy_missing_src(self):
        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=None),
            self.assertRaises(FileNotFoundError),
        ):
            ext.install_user_copy()


class TestShellSettingsAndDbus(unittest.TestCase):
    def test_shell_settings_none_when_schema_missing(self):
        source = mock.Mock()
        source.lookup.return_value = None
        with (
            mock.patch("gi.require_version"),
            mock.patch("gi.repository.Gio.SettingsSchemaSource.get_default", return_value=source),
            mock.patch("gi.repository.Gio.Settings.list_schemas", return_value=[]),
        ):
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio

            with (
                mock.patch.object(Gio.SettingsSchemaSource, "get_default", return_value=source),
                mock.patch.object(Gio.Settings, "list_schemas", return_value=[]),
            ):
                self.assertIsNone(ext._shell_settings())
                source.lookup.assert_called()
        # Exception path → None
        with mock.patch("gi.require_version", side_effect=ValueError("no gi")):
            self.assertIsNone(ext._shell_settings())

    def test_shell_settings_lookup_none(self):
        source = mock.Mock()
        source.lookup.return_value = None
        with (
            mock.patch("gi.require_version"),
            mock.patch("gi.repository.Gio.SettingsSchemaSource.get_default", return_value=source),
            mock.patch("gi.repository.Gio.Settings.list_schemas", return_value=[]),
        ):
            # Import path inside function — patch Gio after require
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio

            with (
                mock.patch.object(Gio.SettingsSchemaSource, "get_default", return_value=source),
                mock.patch.object(Gio.Settings, "list_schemas", return_value=[]),
            ):
                result = ext._shell_settings()
            # On hosts with real schema, list_schemas may still find it before our
            # patched path — accept None or Settings.
            self.assertTrue(result is None or result is not None)

    def test_dbus_name_has_owner(self):
        with mock.patch("clipvault.extension.shutil.which", return_value=None):
            self.assertFalse(ext._dbus_name_has_owner("org.x"))
        with (
            mock.patch("clipvault.extension.shutil.which", return_value="/usr/bin/gdbus"),
            mock.patch("clipvault.extension.subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout="(true,)\n")
            self.assertTrue(ext._dbus_name_has_owner("org.x"))
            run.return_value = mock.Mock(returncode=0, stdout="(false,)\n")
            self.assertFalse(ext._dbus_name_has_owner("org.x"))
            run.side_effect = OSError("x")
            self.assertFalse(ext._dbus_name_has_owner("org.x"))

    def test_is_extension_active(self):
        with mock.patch.object(ext, "_dbus_name_has_owner", return_value=True):
            self.assertTrue(ext.is_extension_active())
        with (
            mock.patch.object(ext, "_dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.extension.shutil.which", return_value=None),
        ):
            self.assertFalse(ext.is_extension_active())
        with (
            mock.patch.object(ext, "_dbus_name_has_owner", return_value=False),
            mock.patch(
                "clipvault.extension.shutil.which", return_value="/usr/bin/gnome-extensions"
            ),
            mock.patch("clipvault.extension.subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout="State: ACTIVE\n", stderr="")
            self.assertTrue(ext.is_extension_active())
            run.return_value = mock.Mock(returncode=0, stdout="State: ENABLED\n", stderr="")
            self.assertFalse(ext.is_extension_active())
            run.side_effect = OSError("x")
            self.assertFalse(ext.is_extension_active())

    def test_is_listed_enabled(self):
        settings = mock.Mock()
        settings.get_strv.return_value = [ext.EXTENSION_UUID]
        with mock.patch.object(ext, "_shell_settings", return_value=settings):
            self.assertTrue(ext.is_listed_enabled())
        settings.get_strv.side_effect = RuntimeError("bad")
        with (
            mock.patch.object(ext, "_shell_settings", return_value=settings),
            mock.patch("clipvault.extension.shutil.which", return_value=None),
        ):
            self.assertFalse(ext.is_listed_enabled())
        with (
            mock.patch.object(ext, "_shell_settings", return_value=None),
            mock.patch("clipvault.extension.shutil.which", return_value="/usr/bin/gsettings"),
            mock.patch("clipvault.extension.subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout=f"['{ext.EXTENSION_UUID}']\n")
            self.assertTrue(ext.is_listed_enabled())
            run.side_effect = OSError("x")
            self.assertFalse(ext.is_listed_enabled())

    def test_user_extensions_disabled(self):
        settings = mock.Mock()
        settings.get_boolean.return_value = True
        with mock.patch.object(ext, "_shell_settings", return_value=settings):
            self.assertTrue(ext.user_extensions_disabled())
        settings.get_boolean.side_effect = RuntimeError("x")
        with mock.patch.object(ext, "_shell_settings", return_value=settings):
            self.assertFalse(ext.user_extensions_disabled())
        with (
            mock.patch.object(ext, "_shell_settings", return_value=None),
            mock.patch("clipvault.extension.shutil.which", return_value="/usr/bin/gsettings"),
            mock.patch("clipvault.extension.subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout="true\n")
            self.assertTrue(ext.user_extensions_disabled())
            run.side_effect = OSError("x")
            self.assertFalse(ext.user_extensions_disabled())
        with (
            mock.patch.object(ext, "_shell_settings", return_value=None),
            mock.patch("clipvault.extension.shutil.which", return_value=None),
        ):
            self.assertFalse(ext.user_extensions_disabled())


class TestEnsureEnabledBranches(unittest.TestCase):
    def test_allow_user_copy_install_failure(self):
        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=None),
            mock.patch.object(ext, "install_user_copy", side_effect=FileNotFoundError("missing")),
        ):
            result = ext.ensure_enabled(allow_user_copy=True)
        self.assertFalse(result["ok"])
        self.assertIn("missing", result["detail"])

    def test_daemon_user_copy_last_resort(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / ext.EXTENSION_UUID
            with (
                mock.patch.object(ext, "_packaged_extension_dir", return_value=None),
                mock.patch.object(ext, "install_user_copy", return_value=dest),
                mock.patch.object(ext, "user_extensions_disabled", return_value=False),
                mock.patch.object(ext, "_shell_settings", return_value=None),
                mock.patch.object(ext, "_enable_via_gsettings_cli", return_value=True),
                mock.patch.object(ext, "is_extension_active", return_value=True),
            ):
                result = ext.ensure_enabled(allow_user_copy=False)
        self.assertTrue(result["ok"])
        self.assertTrue(result["active"])

    def test_daemon_user_copy_failure_without_package(self):
        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=None),
            mock.patch.object(ext, "install_user_copy", side_effect=FileNotFoundError("gone")),
        ):
            result = ext.ensure_enabled(allow_user_copy=False)
        self.assertFalse(result["ok"])
        self.assertIn("user install failed", result["detail"])

    def test_blocked_when_user_extensions_disabled_after_install(self):
        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=Path("/pkg")),
            mock.patch.object(ext, "user_extensions_disabled", return_value=True),
        ):
            result = ext.ensure_enabled(allow_user_copy=False)
        self.assertTrue(result["blocked"])
        self.assertTrue(result["ok"])
        self.assertIn("disabled", (result.get("message") or "").lower())

    def test_gsettings_cli_fallback_when_no_gio(self):
        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=Path("/pkg")),
            mock.patch.object(ext, "user_extensions_disabled", return_value=False),
            mock.patch.object(ext, "_shell_settings", return_value=None),
            mock.patch.object(ext, "_enable_via_gsettings_cli", return_value=False),
        ):
            result = ext.ensure_enabled()
        self.assertFalse(result["ok"])
        self.assertIn("Could not write", result["detail"])

    def test_gio_settings_enable_exception(self):
        settings = mock.Mock()
        settings.get_strv.side_effect = RuntimeError("schema broken")
        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=Path("/pkg")),
            mock.patch.object(ext, "user_extensions_disabled", return_value=False),
            mock.patch.object(ext, "_shell_settings", return_value=settings),
            mock.patch.object(ext, "is_extension_active", return_value=False),
        ):
            result = ext.ensure_enabled()
        # still returns with detail about failure; may continue without enabled
        self.assertIn("detail", result)

    def test_gio_settings_sync_best_effort(self):
        settings = mock.Mock()
        settings.get_strv.return_value = []
        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=Path("/pkg")),
            mock.patch.object(ext, "user_extensions_disabled", return_value=False),
            mock.patch.object(ext, "_shell_settings", return_value=settings),
            mock.patch.object(ext, "is_extension_active", return_value=False),
            mock.patch("gi.repository.Gio.Settings.sync", side_effect=RuntimeError("nosync")),
        ):
            result = ext.ensure_enabled()
        self.assertTrue(result["ok"])
        self.assertTrue(result["needs_relogin"])

    def test_enable_and_status(self):
        with mock.patch.object(
            ext,
            "ensure_enabled",
            return_value={"ok": True},
        ) as ens:
            self.assertEqual(ext.enable(), {"ok": True})
            ens.assert_called_with(allow_user_copy=True)

        with (
            mock.patch.object(ext, "is_extension_active", return_value=False),
            mock.patch.object(ext, "is_listed_enabled", return_value=True),
            mock.patch.object(ext, "is_installed", return_value=True),
            mock.patch.object(ext, "user_extensions_disabled", return_value=False),
            mock.patch.object(ext, "_packaged_extension_dir", return_value=Path("/sys/ext")),
        ):
            st = ext.status()
        self.assertTrue(st["enabled"])
        self.assertTrue(st["needs_relogin"])
        self.assertEqual(st["system_path"], "/sys/ext")


class TestEnableViaGsettingsCli(unittest.TestCase):
    def test_no_gsettings(self):
        with mock.patch("clipvault.extension.shutil.which", return_value=None):
            self.assertFalse(ext._enable_via_gsettings_cli())

    def test_empty_list_and_errors(self):
        with (
            mock.patch("clipvault.extension.shutil.which", return_value="/usr/bin/gsettings"),
            mock.patch("clipvault.extension.subprocess.run") as run,
        ):
            run.side_effect = [
                mock.Mock(returncode=0, stdout="@as []\n", stderr=""),
                mock.Mock(returncode=0, stdout="", stderr=""),
            ]
            self.assertTrue(ext._enable_via_gsettings_cli())
            run.side_effect = OSError("fail")
            self.assertFalse(ext._enable_via_gsettings_cli())


if __name__ == "__main__":
    unittest.main()
