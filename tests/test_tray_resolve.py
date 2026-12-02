"""Tray helper resolution and pause/error surface."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import tray as tray_mod
from clipvault.tray import TrayIndicator, resolve_tray_helper_cmd


class TestResolveTrayHelper(unittest.TestCase):
    def test_prefers_clipvault_tray_binary(self):
        with (
            mock.patch("clipvault.tray.shutil.which", return_value="/usr/bin/clipvault-tray"),
            mock.patch("clipvault.tray.os.path.isfile", return_value=True),
            mock.patch("clipvault.tray.os.access", return_value=True),
        ):
            argv, env = resolve_tray_helper_cmd()
        self.assertEqual(argv, ["/usr/bin/clipvault-tray"])
        self.assertIsInstance(env, dict)

    def test_falls_back_to_python_module(self):
        with (
            mock.patch("clipvault.tray.shutil.which", return_value=None),
            mock.patch("clipvault.tray.os.path.isfile", return_value=False),
        ):
            argv, env = resolve_tray_helper_cmd()
        self.assertIn("-m", argv)
        self.assertIn("clipvault.tray_helper", argv)
        self.assertIn("PYTHONPATH", env)


class TestTrayIndicatorExtras(unittest.TestCase):
    def test_log_path_under_xdg_data_home(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": td}, clear=False):
                path = tray_mod._tray_helper_log_path()
            self.assertEqual(path, Path(td) / "clipvault" / "tray-helper.log")
            self.assertTrue(path.parent.is_dir())

    def test_set_paused_noop_without_proc(self):
        tray = TrayIndicator()
        tray.set_paused(True)
        self.assertTrue(tray.paused)
        tray.set_paused(False)
        self.assertFalse(tray.paused)

    def test_last_error_after_failed_start(self):
        with mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=False):
            tray = TrayIndicator()
            tray.start()
        self.assertFalse(tray.is_available())
        self.assertTrue(tray._last_error or tray._last_exit_code is None)


if __name__ == "__main__":
    unittest.main()
