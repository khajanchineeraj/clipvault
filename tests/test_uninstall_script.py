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
STUBS = ("systemctl", "gsettings", "gnome-extensions", "secret-tool", "dpkg-query", "python3")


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

    def _stub(self, name: str, exit_code: int) -> None:
        stub = self.stub_bin / name
        stub.write_text(
            f'#!/bin/sh\necho "{name} $*" >> "{self.log}"\nexit {exit_code}\n', encoding="utf-8"
        )
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)

    def tearDown(self):
        self._td.cleanup()

    def _touch(self, rel: str, text: str = "x") -> Path:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _make_source_install(self):
        # What install.sh writes
        self._touch(".local/share/clipvault/clipvault/__init__.py")
        self._touch(".local/share/clipvault/clipvault-daemon")
        self._touch(".local/share/clipvault/clipvault-cli")
        self._touch(".local/bin/clipvault")
        self._touch(".local/bin/clipvault-daemon")
        self._touch(".config/systemd/user/clipvault.service")
        self._touch(f".config/autostart/{APP_ID}-autostart.desktop")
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

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.stub_bin}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(self.runtime),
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
        self.assertFalse((self.runtime / "clipvault.pid.lock").exists())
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

    def test_purge_deletes_data_config_cache_and_keyring_key(self):
        result = self._run("--purge")
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_app_removed()
        for rel in (".local/share/clipvault", ".config/clipvault", ".cache/clipvault"):
            self.assertFalse((self.home / rel).exists(), f"{rel} was left behind")
        self.assertIn(
            "secret-tool clear application clipvault key_id main_encryption_key", self._calls()
        )

    def test_purge_clears_key_through_libsecret_without_secret_tool(self):
        # Ubuntu ships python3-gi but not secret-tool: the python3 route is enough.
        self._stub("python3", exit_code=0)
        result = self._run("--purge")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self._calls()
        self.assertIn("main_encryption_key", calls)
        self.assertIn("io.github.khajanchineeraj.ClipVault.EncryptionKey", calls)
        self.assertNotIn("secret-tool", calls)

    def test_unknown_option_changes_nothing(self):
        result = self._run("--purg")
        self.assertEqual(result.returncode, 2)
        self.assertTrue((self.home / ".local/bin/clipvault").is_file())
        self.assertTrue((self.home / ".local/share/clipvault/history.db").is_file())


if __name__ == "__main__":
    unittest.main()
