"""Tests for tray helper spawn / degrade path."""

import unittest
from unittest import mock

from clipvault.tray import TrayIndicator


class TestTrayIndicator(unittest.TestCase):
    def test_degrades_when_libs_missing(self):
        with mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=False):
            tray = TrayIndicator()
            tray.start()
        self.assertFalse(tray.is_available())
        self.assertIsNone(tray._proc)

    def test_degrades_when_gdbus_missing(self):
        with (
            mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=True),
            mock.patch("clipvault.tray.shutil.which", return_value=None),
        ):
            tray = TrayIndicator()
            tray.start()
        self.assertFalse(tray.is_available())

    def test_does_not_spawn_until_start(self):
        with mock.patch("clipvault.tray.subprocess.Popen") as popen:
            tray = TrayIndicator()
            popen.assert_not_called()
            self.assertFalse(tray._started)

    def test_spawns_helper_when_available(self):
        fake_proc = mock.Mock()
        fake_proc.pid = 12345
        fake_proc.poll.return_value = None
        fake_proc.wait.return_value = 0
        fake_proc.stderr = mock.Mock()
        fake_proc.stderr.readline.side_effect = iter([])
        with (
            mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=True),
            mock.patch(
                "clipvault.tray.shutil.which",
                side_effect=lambda c: "/usr/bin/gdbus" if c == "gdbus" else None,
            ),
            mock.patch("clipvault.tray.os.path.isfile", return_value=False),
            mock.patch("clipvault.tray.subprocess.Popen", return_value=fake_proc) as popen,
            mock.patch("clipvault.tray.time.sleep"),
        ):
            tray = TrayIndicator()
            popen.assert_not_called()
            tray.start()
        self.assertTrue(tray.is_available())
        popen.assert_called_once()
        argv = popen.call_args[0][0]
        self.assertIn("-m", argv)
        self.assertIn("clipvault.tray_helper", argv)
        env = popen.call_args.kwargs.get("env") or {}
        self.assertIn("PYTHONPATH", env)
        tray.stop()
        fake_proc.terminate.assert_called()
