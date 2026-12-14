"""uninstall.sh: removes the source install, keeps history unless --purge.

Runs the real script against a throwaway HOME, with stub systemctl, gsettings,
gnome-extensions, secret-tool, dpkg-query and python3 on PATH that only log
their calls, so no test touches a real keyring or session.
"""

from __future__ import annotations

import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "uninstall.sh"
APP_ID = "io.github.khajanchineeraj.ClipVault"
EXT_UUID = "clipvault@khajanchineeraj.github.io"
STUBS = (
    "systemctl",
    "gsettings",
    "gnome-extensions",
    "secret-tool",
    "dpkg-query",
    "python3",
    "flatpak",
    "snap",
)


@unittest.skipUnless(shutil.which("bash"), "EXPLICIT: bash is required to run uninstall.sh")
class TestUninstallScript(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.home = self.root / "home"
        self.runtime = self.root / "run"
        self.stub_bin = self.root / "stubs"
        self.log = self.root / "calls.log"
        for d in (self.home, self.runtime, self.stub_bin):
            d.mkdir()
        for name in STUBS:
            self._stub(name, exit_code=1)
        self._make_source_install()

    def _stub(self, name: str, exit_code: int, stdout: str = "") -> None:
        stub = self.stub_bin / name
        out = f"printf '%s' '{stdout}'\n" if stdout else ""
        stub.write_text(
            f'#!/bin/sh\necho "{name} $*" >> "{self.log}"\n{out}exit {exit_code}\n',
            encoding="utf-8",
        )
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)

    def _deb_installed(self) -> None:
        self._stub("dpkg-query", exit_code=0, stdout="install ok installed")

    def tearDown(self):
        self._td.cleanup()

    def _touch(self, rel: str, text: str = "x") -> Path:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    @staticmethod
    def _touch_abs(path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")

    def _make_source_install(self):
        # What install.sh writes
        self._touch(".local/share/clipvault/clipvault/__init__.py")
        self._touch(".local/share/clipvault/clipvault-daemon")
        self._touch(".local/share/clipvault/clipvault-cli")
        self._touch(".local/bin/clipvault")
        self._touch(".local/bin/clipvault-daemon")
        self._touch(".config/systemd/user/clipvault.service")
        self._touch(
            f".config/autostart/{APP_ID}-autostart.desktop",
            f"[Desktop Entry]\nExec={self.home}/.local/bin/clipvault launch --autostart\n",
        )
        self._touch(f".local/share/applications/{APP_ID}.desktop")
        self._touch(f".local/share/metainfo/{APP_ID}.metainfo.xml")
        self._touch(f".local/share/gnome-shell/extensions/{EXT_UUID}/extension.js")
        # What the app writes at run time
        self._touch(".local/share/clipvault/history.db")
        self._touch(".local/share/clipvault/.keyfile")
        self._touch(".config/clipvault/config.json")
        self._touch(".cache/clipvault/tray-helper.log")
        (self.runtime / "clipvault.pid").write_text("not-a-pid\n", encoding="utf-8")
        (self.runtime / "clipvault.pid.lock").write_text("", encoding="utf-8")

    def _run(
        self, *args: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess:
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.stub_bin}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(self.runtime),
            **(extra_env or {}),
        }
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def _calls(self) -> str:
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""

    def _assert_app_removed(self):
        for rel in (
            ".local/share/clipvault/clipvault",
            ".local/share/clipvault/clipvault-daemon",
            ".local/share/clipvault/clipvault-cli",
            ".local/bin/clipvault",
            ".local/bin/clipvault-daemon",
            ".config/systemd/user/clipvault.service",
            f".config/autostart/{APP_ID}-autostart.desktop",
            f".local/share/applications/{APP_ID}.desktop",
            f".local/share/metainfo/{APP_ID}.metainfo.xml",
            f".local/share/gnome-shell/extensions/{EXT_UUID}",
        ):
            self.assertFalse((self.home / rel).exists(), f"{rel} was left behind")
        self.assertFalse((self.runtime / "clipvault.pid").exists())
        # Another process may still hold the lock open: it must stay.
        self.assertTrue((self.runtime / "clipvault.pid.lock").exists())
        self.assertIn(f"gnome-extensions disable {EXT_UUID}", self._calls())

    def test_default_keeps_history_and_settings(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_app_removed()
        # The script says history is kept, so it must still be there.
        self.assertTrue((self.home / ".local/share/clipvault/history.db").is_file())
        self.assertTrue((self.home / ".local/share/clipvault/.keyfile").is_file())
        self.assertTrue((self.home / ".config/clipvault/config.json").is_file())
        self.assertNotIn("secret-tool", self._calls())
        self.assertIn("--purge", result.stdout)

    def _assert_data_removed(self):
        for rel in (".local/share/clipvault", ".config/clipvault", ".cache/clipvault"):
            self.assertFalse((self.home / rel).exists(), f"{rel} was left behind")

    def test_purge_deletes_data_config_cache_and_keyring_key(self):
        # No python3-gi: secret-tool clears the key and finds none left.
        self._stub("secret-tool", exit_code=0)
        result = self._run("--purge")
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_app_removed()
        self._assert_data_removed()
        calls = self._calls()
        self.assertIn("secret-tool clear application clipvault key_id main_encryption_key", calls)
        self.assertIn("secret-tool search --all --unlock application clipvault key_id", calls)
        self.assertIn("all its data were removed", result.stdout)

    def test_purge_reports_a_key_it_could_not_confirm_deleted(self):
        # python3-gi and secret-tool both fail (locked or unreachable keyring)
        result = self._run("--purge")
        self.assertEqual(result.returncode, 1)
        self._assert_data_removed()
        self.assertIn("could not be confirmed deleted", result.stdout)
        self.assertNotIn("all its data were removed", result.stdout)

    def test_purge_reports_a_key_left_locked(self):
        # secret-tool clears nothing it cannot unlock; the search still finds the item
        self._stub("secret-tool", exit_code=0, stdout="[/org/freedesktop/secrets/item]")
        result = self._run("--purge")
        self.assertEqual(result.returncode, 1)
        self.assertIn("could not be confirmed deleted", result.stdout)

    def test_purge_reports_a_key_search_that_failed(self):
        # secret-tool clears, then its search fails with no output: that proves nothing
        stub = self.stub_bin / "secret-tool"
        stub.write_text(
            f'#!/bin/sh\necho "secret-tool $*" >> "{self.log}"\n'
            '[ "$1" = clear ] && exit 0\nexit 1\n',
            encoding="utf-8",
        )
        result = self._run("--purge")
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "secret-tool search --all --unlock application clipvault key_id", self._calls()
        )
        self.assertIn("could not be confirmed deleted", result.stdout)
        self.assertNotIn("all its data were removed", result.stdout)

    def test_purge_confirms_an_absent_key_when_clear_fails(self):
        # No python3-gi; secret-tool clear exits 1 with nothing to clear, search finds none
        stub = self.stub_bin / "secret-tool"
        stub.write_text(
            f'#!/bin/sh\necho "secret-tool $*" >> "{self.log}"\n'
            '[ "$1" = clear ] && exit 1\nexit 0\n',
            encoding="utf-8",
        )
        result = self._run("--purge")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "secret-tool search --all --unlock application clipvault key_id", self._calls()
        )
        self.assertIn("all its data were removed", result.stdout)

    def test_purge_finds_a_key_left_in_a_locked_keyring(self):
        # No python3-gi; the check must pass --unlock, which here is the only search that sees the key
        stub = self.stub_bin / "secret-tool"
        stub.write_text(
            f'#!/bin/sh\necho "secret-tool $*" >> "{self.log}"\n'
            '[ "$1" = clear ] && exit 0\n'
            'case "$*" in *--unlock*) echo "label = ClipVault Encryption Key" ;; esac\n'
            "exit 0\n",
            encoding="utf-8",
        )
        result = self._run("--purge")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("could not be confirmed deleted", result.stdout)

    def test_purge_keeps_the_key_a_flatpak_install_still_uses(self):
        self._stub("flatpak", exit_code=0)
        self._stub("python3", exit_code=0)
        self._stub("secret-tool", exit_code=0)
        result = self._run("--purge")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self._assert_data_removed()
        calls = self._calls()
        self.assertNotIn("python3", calls)
        self.assertNotIn("secret-tool", calls)
        self.assertIn("Flatpak ClipVault still uses it", result.stdout)

    def test_purge_refused_while_deb_installed(self):
        self._deb_installed()
        result = self._run("--purge")
        self.assertEqual(result.returncode, 1)
        self.assertIn("nothing was changed", result.stderr)
        self.assertTrue((self.home / ".local/bin/clipvault").is_file())
        self.assertTrue((self.home / ".local/share/clipvault/history.db").is_file())
        self.assertNotIn("secret-tool", self._calls())
        self.assertNotIn("python3", self._calls())

    def test_purge_refused_while_a_held_deb_is_installed(self):
        self._stub("dpkg-query", exit_code=0, stdout="hold ok installed")
        result = self._run("--purge")
        self.assertEqual(result.returncode, 1)
        self.assertTrue((self.home / ".local/share/clipvault/history.db").is_file())

    def test_deb_installed_keeps_shared_service_extension_and_pid(self):
        self._deb_installed()
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / ".local/bin/clipvault").exists())
        self.assertFalse((self.home / ".config/systemd/user/clipvault.service").exists())
        self.assertTrue((self.home / ".local/share/clipvault/history.db").is_file())
        self.assertTrue((self.runtime / "clipvault.pid").exists())
        calls = self._calls()
        self.assertNotIn("gnome-extensions disable", calls)
        self.assertNotIn("systemctl --user stop", calls)

    def test_installer_autostart_removed_with_custom_xdg_config_home(self):
        xdg = self.root / "xdg-config"
        self._touch_abs(xdg / "autostart" / f"{APP_ID}-autostart.desktop")
        result = self._run(extra_env={"XDG_CONFIG_HOME": str(xdg)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / f".config/autostart/{APP_ID}-autostart.desktop").exists())
        self.assertFalse((xdg / "autostart" / f"{APP_ID}-autostart.desktop").exists())

    def test_deb_installed_keeps_a_user_autostart_override(self):
        # A same-named file in the user's autostart dir that install.sh did not
        # write can be an opt-out masking the package's /etc/xdg/autostart entry.
        self._deb_installed()
        xdg = self.root / "xdg-config"
        override = xdg / "autostart" / f"{APP_ID}-autostart.desktop"
        override.parent.mkdir(parents=True)
        override.write_text("[Desktop Entry]\nHidden=true\n", encoding="utf-8")
        result = self._run(extra_env={"XDG_CONFIG_HOME": str(xdg)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(override.is_file())
        self.assertFalse((self.home / f".config/autostart/{APP_ID}-autostart.desktop").exists())

    def test_deb_installed_keeps_the_installer_entry_once_turned_off(self):
        # Turning the entry off in Startup Applications edits install.sh's file;
        # it then also hides the package's /etc/xdg/autostart entry.
        self._deb_installed()
        entry = self._touch(
            f".config/autostart/{APP_ID}-autostart.desktop",
            f"[Desktop Entry]\nExec={self.home}/.local/bin/clipvault launch --autostart\n"
            "X-GNOME-Autostart-enabled=false\n",
        )
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(entry.is_file())

    def test_deb_installed_keeps_spaced_or_desktop_limited_entries(self):
        # Desktop files allow spaces around "=", and OnlyShowIn/NotShowIn can
        # turn the entry off on this desktop; each still hides the package's.
        self._deb_installed()
        exec_line = f"Exec={self.home}/.local/bin/clipvault launch --autostart\n"
        for i, extra in enumerate(
            ("Hidden = true\n", "X-GNOME-Autostart-enabled = false\n", "OnlyShowIn=KDE;\n")
        ):
            xdg = self.root / f"xdg-config-{i}"
            entry = xdg / "autostart" / f"{APP_ID}-autostart.desktop"
            entry.parent.mkdir(parents=True)
            entry.write_text("[Desktop Entry]\n" + exec_line + extra, encoding="utf-8")
            result = self._run(extra_env={"XDG_CONFIG_HOME": str(xdg)})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(entry.is_file(), extra)

    def test_purge_clears_key_through_libsecret_without_secret_tool(self):
        # Ubuntu ships python3-gi but not secret-tool: the python3 route is enough.
        self._stub("python3", exit_code=0)
        result = self._run("--purge")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self._calls()
        self.assertIn("main_encryption_key", calls)
        self.assertIn("io.github.khajanchineeraj.ClipVault.EncryptionKey", calls)
        self.assertIn("password_search_sync", calls)
        self.assertNotIn("secret-tool", calls)

    def test_unknown_option_changes_nothing(self):
        result = self._run("--purg")
        self.assertEqual(result.returncode, 2)
        self.assertTrue((self.home / ".local/bin/clipvault").is_file())
        self.assertTrue((self.home / ".local/share/clipvault/history.db").is_file())


if __name__ == "__main__":
    unittest.main()
