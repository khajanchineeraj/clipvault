"""Tray/daemon subprocess spawns must put the package on PYTHONPATH."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock


class TestTraySpawnPath(unittest.TestCase):
    def test_package_parent_dir_is_import_root(self):
        from clipvault.paths import package_parent_dir

        parent = package_parent_dir()
        self.assertTrue((parent / "clipvault" / "__init__.py").is_file(), parent)

    def test_python_module_env_prepends_package_parent(self):
        from clipvault.paths import package_parent_dir, python_module_env

        env = python_module_env()
        parent = str(package_parent_dir())
        self.assertTrue(
            env["PYTHONPATH"] == parent
            or env["PYTHONPATH"].startswith(parent + os.pathsep),
            env["PYTHONPATH"],
        )

    def test_resolve_prefers_clipvault_tray_binary(self):
        from clipvault import tray

        with mock.patch("clipvault.tray.shutil.which", return_value="/usr/bin/clipvault-tray"):
            with mock.patch("clipvault.tray.os.path.isfile", return_value=True):
                with mock.patch("clipvault.tray.os.access", return_value=True):
                    argv, env = tray.resolve_tray_helper_cmd()
        self.assertEqual(argv, ["/usr/bin/clipvault-tray"])

    def test_resolve_falls_back_to_module_with_pythonpath(self):
        from clipvault import tray
        from clipvault.paths import package_parent_dir

        with mock.patch("clipvault.tray.shutil.which", return_value=None):
            with mock.patch("clipvault.tray.os.path.isfile", return_value=False):
                argv, env = tray.resolve_tray_helper_cmd()
        self.assertEqual(argv[:2], [sys.executable, "-m"])
        self.assertEqual(argv[2], "clipvault.tray_helper")
        parent = str(package_parent_dir())
        self.assertIn(parent, env.get("PYTHONPATH", "").split(os.pathsep))

    def test_start_helper_uses_resolve_and_watches_exit(self):
        from clipvault.tray import TrayIndicator

        fake = mock.Mock()
        fake.pid = 4242
        fake.poll.return_value = None
        fake.wait.return_value = 0
        fake.stderr = mock.Mock()
        fake.stderr.readline.side_effect = iter([])

        with (
            mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=True),
            mock.patch("clipvault.tray.shutil.which", return_value="/usr/bin/gdbus"),
            mock.patch(
                "clipvault.tray.resolve_tray_helper_cmd",
                return_value=(["/usr/bin/clipvault-tray"], os.environ.copy()),
            ),
            mock.patch("clipvault.tray.subprocess.Popen", return_value=fake) as popen,
            mock.patch("clipvault.tray.time.sleep"),
        ):
            ind = TrayIndicator()
            ind.start()

        popen.assert_called_once()
        self.assertEqual(popen.call_args[0][0], ["/usr/bin/clipvault-tray"])
        self.assertTrue(ind.is_available())
        ind.stop()


if __name__ == "__main__":
    unittest.main()
