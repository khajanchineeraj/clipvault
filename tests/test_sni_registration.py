"""Tray icon path helpers + optional SNI registration (gated).

StatusNotifierWatcher integration needs Xvfb + Ayatana. It runs only when
``CLIPVAULT_RUN_SNI=1`` (set by ``scripts/smoke_sni.sh``) so Debian autopkgtest
does not fail without a display.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestTrayIconPaths(unittest.TestCase):
    def test_absolute_icon_path_resolves(self):
        from clipvault.tray_helper import _absolute_icon_path, _icon_theme_path

        abs_icon = _absolute_icon_path()
        theme = _icon_theme_path()
        self.assertTrue(
            abs_icon is not None or theme is not None,
            "expected packaged SVG or icon-theme path",
        )
        if abs_icon:
            self.assertTrue(Path(abs_icon).is_file(), abs_icon)


@unittest.skipUnless(
    os.environ.get("CLIPVAULT_RUN_SNI") == "1",
    "EXPLICIT: SNI registration runs only via scripts/smoke_sni.sh (needs Xvfb)",
)
@unittest.skipUnless(
    shutil.which("dbus-run-session"),
    "EXPLICIT: dbus-run-session required for SNI smoke",
)
class TestSNIRegistration(unittest.TestCase):
    """Mock org.kde.StatusNotifierWatcher and ensure RegisterStatusNotifierItem."""

    def test_helper_registers_sni(self):
        xvfb = shutil.which("xvfb-run")
        if not xvfb and not os.environ.get("DISPLAY"):
            self.skipTest("EXPLICIT: DISPLAY or xvfb-run required for Gtk tray helper")

        probe = ROOT / "scripts" / "sni_mock_watcher_probe.py"
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{env.get('PYTHONPATH', '')}"
        env["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"
        env["NO_AT_BRIDGE"] = "1"
        env["GDK_BACKEND"] = "x11"

        cmd = ["dbus-run-session", "--", sys.executable, str(probe)]
        if xvfb:
            cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24", "--"] + cmd

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            cwd=str(ROOT),
        )
        if result.returncode == 77:
            self.skipTest("EXPLICIT: " + (result.stdout + result.stderr)[:200])
        if result.returncode != 0:
            self.fail(
                f"SNI registration failed rc={result.returncode}\n"
                f"stdout={result.stdout}\nstderr={result.stderr}"
            )
        self.assertIn("SNI OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
