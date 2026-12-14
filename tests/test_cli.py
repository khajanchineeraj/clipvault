"""Unit tests for clipvault.cli helpers (subprocess/D-Bus mocked)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import cli


class TestCliHelpers(unittest.TestCase):
    def test_dbus_activate_success(self):
        with mock.patch("clipvault.cli.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0)
            self.assertTrue(cli._dbus_activate("toggle"))
            run.assert_called_once()

    def test_dbus_activate_failure(self):
        with mock.patch("clipvault.cli.subprocess.run", side_effect=OSError("no bus")):
            self.assertFalse(cli._dbus_activate("show"))

    def test_systemd_is_active(self):
        with mock.patch("clipvault.cli.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="active\n")
            self.assertTrue(cli._systemd_is_active())
            run.return_value = mock.Mock(returncode=3, stdout="inactive\n")
            self.assertFalse(cli._systemd_is_active())

    def test_systemd_missing_binary(self):
        with mock.patch("clipvault.cli.subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(cli._systemd_is_active())
            self.assertFalse(cli._systemd_stop())

    def test_show_window_prefers_toggle(self):
        with mock.patch("clipvault.cli._dbus_activate", side_effect=[True]) as act:
            self.assertEqual(cli.show_window(), 0)
            act.assert_called_once_with("toggle")

    def test_show_window_falls_back_to_show(self):
        with mock.patch("clipvault.cli._dbus_activate", side_effect=[False, True]) as act:
            self.assertEqual(cli.show_window(), 0)
            self.assertEqual(act.call_args_list[0].args[0], "toggle")
            self.assertEqual(act.call_args_list[1].args[0], "show")

    def test_show_window_daemon_down(self):
        with mock.patch("clipvault.cli._dbus_activate", return_value=False):
            self.assertEqual(cli.show_window(), 1)

    def test_resolve_daemon_pid_alive(self):
        with tempfile.TemporaryDirectory() as td:
            runtime = Path(td)
            pidfile = runtime / "clipvault.pid"
            pid = os.getpid()
            pidfile.write_text(str(pid))
            with (
                mock.patch("clipvault.cli.pid_file_path", return_value=pidfile),
                mock.patch("clipvault.cli.legacy_pid_file_path", return_value=runtime / "legacy"),
                mock.patch("clipvault.cli.pid_is_alive", return_value=True),
            ):
                self.assertEqual(cli._resolve_daemon_pid(), pid)

    def test_resolve_daemon_pid_stale_cleared(self):
        with tempfile.TemporaryDirectory() as td:
            runtime = Path(td)
            pidfile = runtime / "clipvault.pid"
            pidfile.write_text("999999")
            with (
                mock.patch("clipvault.cli.pid_file_path", return_value=pidfile),
                mock.patch("clipvault.cli.legacy_pid_file_path", return_value=runtime / "legacy"),
                mock.patch("clipvault.cli.pid_is_alive", return_value=False),
            ):
                self.assertIsNone(cli._resolve_daemon_pid())
                self.assertFalse(pidfile.exists())

    def test_status_running_pid(self):
        with (
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=12345),
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._pid_in_unit", return_value=None),
        ):
            self.assertEqual(cli.status(), 0)

    def test_status_not_running(self):
        with (
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._remove_stale_pid_files"),
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
        ):
            self.assertEqual(cli.status(), 1)

    def test_stop_daemon_not_running(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._remove_stale_pid_files"),
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
        ):
            self.assertEqual(cli.stop_daemon(), 0)

    def test_panic_requires_confirmation(self):
        with mock.patch("builtins.input", return_value="no"):
            self.assertEqual(cli.panic_cmd(yes=False), 1)

    def test_panic_via_dbus(self):
        with mock.patch("clipvault.cli._dbus_activate", return_value=True):
            self.assertEqual(cli.panic_cmd(yes=True), 0)


class TestCliMain(unittest.TestCase):
    def test_main_status(self):
        with mock.patch("clipvault.cli.status", return_value=0) as st:
            with mock.patch("sys.argv", ["clipvault", "status"]):
                self.assertEqual(cli.main(), 0)
            st.assert_called_once()

    def test_main_show(self):
        with mock.patch("clipvault.cli.show_window", return_value=0) as sh:
            with mock.patch("sys.argv", ["clipvault", "show"]):
                self.assertEqual(cli.main(), 0)
            sh.assert_called_once()

    def test_main_no_command_toggles(self):
        with mock.patch("clipvault.cli.show_window", return_value=0) as sh:
            with mock.patch("sys.argv", ["clipvault"]):
                self.assertEqual(cli.main(), 0)
            sh.assert_called_once()


if __name__ == "__main__":
    unittest.main()
