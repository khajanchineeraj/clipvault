"""Autostart toggle round-trip (XDG path; systemd mocked)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import APP_ID
from clipvault import autostart as autostart_mod


class TestXdgAutostartRoundTrip(unittest.TestCase):
    def test_enable_disable_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            config_home = Path(td) / "config"
            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=False),
                mock.patch.object(
                    autostart_mod, "_clipvault_bin", return_value="/usr/bin/clipvault"
                ),
            ):
                self.assertFalse(autostart_mod.is_enabled())
                result = autostart_mod.set_enabled(True)
                self.assertTrue(result["ok"])
                self.assertEqual(result["method"], "xdg-autostart")
                self.assertTrue(autostart_mod.is_enabled())
                path = config_home / "autostart" / f"{APP_ID}-autostart.desktop"
                self.assertTrue(path.is_file())
                text = path.read_text(encoding="utf-8")
                self.assertIn("NoDisplay=true", text)
                self.assertIn("X-GNOME-Autostart-enabled=true", text)
                # Only autostart method here: GNOME must not skip it.
                self.assertNotIn("X-GNOME-HiddenUnderSystemd", text)
                self.assertIn("clipvault launch", text)

                result = autostart_mod.set_enabled(False)
                self.assertTrue(result["ok"])
                self.assertFalse(autostart_mod.is_enabled())
                text = path.read_text(encoding="utf-8")
                self.assertIn("X-GNOME-Autostart-enabled=false", text)

    def test_removes_legacy_autostart_names(self):
        with tempfile.TemporaryDirectory() as td:
            config_home = Path(td) / "config"
            auto = config_home / "autostart"
            auto.mkdir(parents=True)
            (auto / "clipvault.desktop").write_text(
                "[Desktop Entry]\nName=ClipVault\nExec=clipvault-daemon\n"
            )
            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=False),
                mock.patch.object(autostart_mod, "_clipvault_bin", return_value="clipvault"),
            ):
                autostart_mod.set_enabled(True)
            self.assertFalse((auto / "clipvault.desktop").exists())
            self.assertTrue((auto / f"{APP_ID}-autostart.desktop").is_file())


class TestSystemdAutostart(unittest.TestCase):
    def test_systemd_mirror_is_hidden_under_systemd(self):
        with tempfile.TemporaryDirectory() as td:
            config_home = Path(td) / "config"
            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=True),
                mock.patch.object(autostart_mod, "_clipvault_bin", return_value="clipvault"),
                mock.patch("clipvault.autostart.subprocess.run") as run,
            ):
                run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
                self.assertTrue(autostart_mod.set_enabled(True)["ok"])
            path = config_home / "autostart" / f"{APP_ID}-autostart.desktop"
            self.assertIn("X-GNOME-HiddenUnderSystemd=true", path.read_text(encoding="utf-8"))

    def test_systemd_enable_path(self):
        with (
            mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=True),
            mock.patch("clipvault.autostart.subprocess.run") as run,
            mock.patch.object(autostart_mod, "_write_xdg_autostart"),
        ):
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            result = autostart_mod.set_enabled(True)
            self.assertTrue(result["ok"])
            self.assertEqual(result["method"], "systemd")
            cmd = run.call_args[0][0]
            self.assertEqual(cmd[:3], ["systemctl", "--user", "enable"])
            self.assertIn("--now", cmd)

    def test_cli_autostart_on_off(self):
        from clipvault import cli

        with mock.patch(
            "clipvault.autostart.set_enabled",
            return_value={"ok": True, "method": "xdg-autostart", "detail": "written"},
        ):
            self.assertEqual(cli.autostart_cmd("on"), 0)
            self.assertEqual(cli.autostart_cmd("off"), 0)
        with mock.patch("clipvault.autostart.is_enabled", return_value=True):
            self.assertEqual(cli.autostart_cmd("status"), 0)


if __name__ == "__main__":
    unittest.main()
