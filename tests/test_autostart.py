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
                self.assertNotIn("X-GNOME-HiddenUnderSystemd", text)
                self.assertIn("Exec=/usr/bin/clipvault launch --autostart\n", text)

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
    def test_systemd_mirror_runs_autostart_mode(self):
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
            text = (config_home / "autostart" / f"{APP_ID}-autostart.desktop").read_text(
                encoding="utf-8"
            )
            self.assertIn("Exec=clipvault launch --autostart\n", text)
            self.assertNotIn("HiddenUnderSystemd", text)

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


class TestUpgradeUserAutostart(unittest.TestCase):
    def _run(self, content: str | None) -> tuple[bool, str | None]:
        with tempfile.TemporaryDirectory() as td:
            config_home = Path(td) / "config"
            path = config_home / "autostart" / f"{APP_ID}-autostart.desktop"
            if content is not None:
                path.parent.mkdir(parents=True)
                path.write_text(content, encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                mock.patch.object(
                    autostart_mod, "_clipvault_bin", return_value="/usr/bin/clipvault"
                ),
            ):
                changed = autostart_mod.upgrade_user_autostart()
            return changed, path.read_text(encoding="utf-8") if path.exists() else None

    def test_old_entry_is_upgraded_and_keeps_its_state(self):
        for enabled in ("true", "false"):
            old = (
                "[Desktop Entry]\nType=Application\nExec=/usr/bin/clipvault launch\n"
                f"Hidden={'false' if enabled == 'true' else 'true'}\n"
                f"X-GNOME-Autostart-enabled={enabled}\n"
            )
            changed, text = self._run(old)
            self.assertTrue(changed)
            self.assertIn("Exec=/usr/bin/clipvault launch --autostart\n", text)
            self.assertIn(f"X-GNOME-Autostart-enabled={enabled}", text)

    def test_upgrade_keeps_other_keys(self):
        old = (
            "[Desktop Entry]\nExec=/usr/bin/clipvault launch\nOnlyShowIn=GNOME;\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        changed, text = self._run(old)
        self.assertTrue(changed)
        self.assertEqual(text, old.replace("launch\n", "launch --autostart\n"))

    def test_current_or_foreign_entries_are_left_alone(self):
        for content in (
            None,
            "[Desktop Entry]\nExec=/usr/bin/clipvault launch --autostart\n",
            "[Desktop Entry]\nExec=something-else\n",
            "[Desktop Entry]\nName=no exec\n",
        ):
            changed, text = self._run(content)
            self.assertFalse(changed)
            self.assertEqual(text, content)


class TestAtomicWrite(unittest.TestCase):
    def test_failed_write_keeps_the_old_entry(self):
        with tempfile.TemporaryDirectory() as td:
            config_home = Path(td) / "config"
            path = config_home / "autostart" / f"{APP_ID}-autostart.desktop"
            path.parent.mkdir(parents=True)
            path.write_text("old", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                mock.patch.object(autostart_mod, "_clipvault_bin", return_value="clipvault"),
                mock.patch("clipvault.autostart.os.replace", side_effect=OSError("disk")),
                self.assertRaises(OSError),
            ):
                autostart_mod._write_xdg_autostart(True)
            self.assertEqual(path.read_text(encoding="utf-8"), "old")


class TestUniqueTempFile(unittest.TestCase):
    def test_interleaved_writers_each_commit_their_own_entry(self):
        """Writer A's rename must not publish writer B's bytes (or fail)."""
        with tempfile.TemporaryDirectory() as td:
            config_home = Path(td) / "config"
            path = config_home / "autostart" / f"{APP_ID}-autostart.desktop"
            real_replace = os.replace
            seen: list[str] = []

            def interleave(src, dst):
                if not seen:
                    seen.append(Path(src).read_text(encoding="utf-8"))
                    autostart_mod._write_xdg_autostart(False)  # B runs inside A
                    self.assertIn("X-GNOME-Autostart-enabled=false", path.read_text())
                real_replace(src, dst)

            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                mock.patch.object(autostart_mod, "_clipvault_bin", return_value="clipvault"),
                mock.patch("clipvault.autostart.os.replace", side_effect=interleave),
            ):
                autostart_mod._write_xdg_autostart(True)  # A
            self.assertIn("X-GNOME-Autostart-enabled=true", path.read_text())
            self.assertEqual(sorted(p.name for p in path.parent.iterdir()), [path.name])
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
