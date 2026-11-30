"""Tests for clipvault launch (start daemon if needed, then show)."""

from __future__ import annotations

import unittest
from unittest import mock

from clipvault import cli


class TestLaunchApp(unittest.TestCase):
    def test_launch_when_already_running(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=True),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=123),
            mock.patch("clipvault.cli._dbus_activate", side_effect=[True]) as act,
            mock.patch("clipvault.cli._systemd_start") as start,
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
        ):
            self.assertEqual(cli.launch_app(), 0)
            act.assert_called_with("toggle")
            start.assert_not_called()
            spawn.assert_not_called()

    def test_launch_starts_via_systemd_then_shows(self):
        owner_calls = {"n": 0}

        def name_has_owner():
            # False until after start+wait
            owner_calls["n"] += 1
            return owner_calls["n"] >= 3

        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=name_has_owner),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._systemd_start", return_value=True) as start,
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True) as act,
        ):
            self.assertEqual(cli.launch_app(), 0)
            start.assert_called_once()
            spawn.assert_not_called()
            self.assertTrue(act.called)

    def test_launch_falls_back_to_spawn(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._systemd_start", return_value=False),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)
            spawn.assert_called_once()

    def test_launch_fails_when_daemon_never_ready(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._systemd_start", return_value=True),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=False),
        ):
            self.assertEqual(cli.launch_app(), 1)

    def test_main_launch_subcommand(self):
        with mock.patch("clipvault.cli.launch_app", return_value=0) as launch:
            with mock.patch("sys.argv", ["clipvault", "launch"]):
                self.assertEqual(cli.main(), 0)
            launch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
