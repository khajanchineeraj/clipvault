"""Tests for clipvault launch (start daemon if needed, then show)."""

from __future__ import annotations

import io
import unittest
from unittest import mock

from clipvault import cli


class TestLaunchApp(unittest.TestCase):
    def setUp(self):
        # Default: no user unit, so tests never touch the real systemd.
        for name, value in (
            ("_systemd_unit_available", False),
            ("_systemd_reset_failed", None),
            ("_upgrade_user_autostart", None),
        ):
            # create=True: these helpers are absent on older commits (regression gate).
            patcher = mock.patch(f"clipvault.cli.{name}", return_value=value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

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

    def test_unit_start_waits_passively(self):
        with (
            mock.patch("clipvault.cli._systemd_unit_available", return_value=True),
            mock.patch("clipvault.cli._systemd_start", return_value=True),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True) as wait,
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
        ):
            self.assertTrue(cli._start_daemon())
        wait.assert_called_once_with(10.0, activate=False)
        spawn.assert_not_called()

    def test_launch_spawns_then_shows(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._systemd_start", return_value=False),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True) as act,
        ):
            self.assertEqual(cli.launch_app(), 0)
            spawn.assert_called_once()
            self.assertTrue(act.called)

    def test_launch_falls_back_to_systemd_on_spawn_error(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background", side_effect=OSError("fail")),
            mock.patch("clipvault.cli._systemd_start", return_value=False),
        ):
            self.assertEqual(cli.launch_app(), 1)

    def test_launch_fails_when_daemon_never_ready(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background"),
            mock.patch("clipvault.cli._systemd_start", return_value=True),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=False),
        ):
            self.assertEqual(cli.launch_app(), 1)

    def test_launch_without_unit_spawns_only(self):
        """No unit: spawn directly and never race a parallel systemctl start."""
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._systemd_start", return_value=True) as start,
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)
        spawn.assert_called_once()
        start.assert_not_called()

    def test_launch_with_unit_starts_unit_not_spawn(self):
        """Unit present: the daemon must start inside clipvault.service."""
        order: list[str] = []
        with (
            mock.patch("clipvault.cli._systemd_unit_available", return_value=True),
            mock.patch(
                "clipvault.cli._systemd_reset_failed",
                side_effect=lambda: order.append("reset"),
            ),
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch(
                "clipvault.cli._systemd_start",
                side_effect=lambda: order.append("start") or True,
            ),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)
        spawn.assert_not_called()
        self.assertEqual(order, ["reset", "start"])

    def test_launch_without_unit_warns_on_host_only(self):
        for on_host, warned in ((True, True), (False, False)):
            with (
                mock.patch("clipvault.cli._on_host", return_value=on_host, create=True),
                mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
                mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
                mock.patch("clipvault.cli._spawn_daemon_background"),
                mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
                mock.patch("clipvault.cli._dbus_activate", return_value=True),
                mock.patch("sys.stderr", new_callable=io.StringIO) as err,
            ):
                self.assertEqual(cli.launch_app(), 0)
            self.assertEqual("no network sandbox" in err.getvalue(), warned)

    def test_launch_unit_fails_falls_back_to_spawn_with_warning(self):
        with (
            mock.patch("clipvault.cli._systemd_unit_available", return_value=True),
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._systemd_start", return_value=False),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
            mock.patch("sys.stderr", new_callable=io.StringIO) as err,
        ):
            self.assertEqual(cli.launch_app(), 0)
        spawn.assert_called_once()
        self.assertIn("no network sandbox", err.getvalue())

    def test_launch_unit_late_owner_skips_spawn(self):
        with (
            mock.patch("clipvault.cli._systemd_unit_available", return_value=True),
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=[False, False, True]),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._systemd_start", return_value=True),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=False),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)
        spawn.assert_not_called()

    def test_launch_pid_alive_but_never_ready(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=42),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=False),
            mock.patch("clipvault.cli._start_daemon") as start,
        ):
            self.assertEqual(cli.launch_app(), 1)
        start.assert_not_called()

    def test_launch_restarts_when_existing_daemon_exits_during_wait(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", side_effect=[42, 42, None]),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=False),
            mock.patch("clipvault.cli._start_daemon", return_value=True) as start,
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)
        start.assert_called_once()

    def test_main_launch_subcommand(self):
        with mock.patch("clipvault.cli.launch_app", return_value=0) as launch:
            with mock.patch("sys.argv", ["clipvault", "launch"]):
                self.assertEqual(cli.main(), 0)
            launch.assert_called_once()


class TestAutostartLaunch(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("clipvault.cli._upgrade_user_autostart")
        self.upgrade = patcher.start()
        self.addCleanup(patcher.stop)
        pref = mock.patch("clipvault.cli._start_at_login_preferred", return_value=True, create=True)
        pref.start()
        self.addCleanup(pref.stop)

    def test_start_at_login_off_does_nothing(self):
        with (
            mock.patch("clipvault.cli._start_at_login_preferred", return_value=False),
            mock.patch("clipvault.cli._systemd_start") as start,
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
        ):
            self.assertEqual(cli.autostart_launch(), 0)
        start.assert_not_called()
        spawn.assert_not_called()

    def test_with_unit_starts_the_unit_only(self):
        """Idempotent unit start: no race with the unit, works without the target."""
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._systemd_unit_available", return_value=True),
            mock.patch("clipvault.cli._systemd_start", return_value=True) as start,
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._dbus_activate") as act,
        ):
            self.assertEqual(cli.autostart_launch(), 0)
        start.assert_called_once()
        spawn.assert_not_called()
        act.assert_not_called()
        self.upgrade.assert_called_once()

    def test_with_unit_start_failure_does_not_spawn(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._systemd_unit_available", return_value=True),
            mock.patch("clipvault.cli._systemd_start", return_value=False),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
        ):
            self.assertEqual(cli.autostart_launch(), 1)
        spawn.assert_not_called()

    def test_without_unit_spawns_and_never_shows_popup(self):
        """Real readiness wait: a live PID without the bus name must not send `show`."""
        owner = iter([False, False, False, False, True])
        with (
            mock.patch("clipvault.cli._systemd_unit_available", return_value=False),
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=lambda: next(owner)),
            mock.patch("clipvault.cli._resolve_daemon_pid", side_effect=[None, 42, 42]),
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
            mock.patch("clipvault.cli._dbus_activate", return_value=True) as act,
            mock.patch("clipvault.cli.time.sleep"),
        ):
            self.assertEqual(cli.autostart_launch(), 0)
        spawn.assert_called_once()
        act.assert_not_called()

    def test_without_unit_spawn_errors(self):
        with (
            mock.patch("clipvault.cli._systemd_unit_available", return_value=False),
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background", side_effect=OSError("x")),
        ):
            self.assertEqual(cli.autostart_launch(), 1)

    def test_already_running_does_nothing(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=True),
            mock.patch("clipvault.cli._systemd_start") as start,
            mock.patch("clipvault.cli._spawn_daemon_background") as spawn,
        ):
            self.assertEqual(cli.autostart_launch(), 0)
        start.assert_not_called()
        spawn.assert_not_called()

    def test_main_launch_autostart_flag(self):
        with (
            mock.patch("clipvault.cli.autostart_launch", return_value=0) as auto,
            mock.patch("clipvault.cli.launch_app") as launch,
            mock.patch("sys.argv", ["clipvault", "launch", "--autostart"]),
        ):
            self.assertEqual(cli.main(), 0)
        auto.assert_called_once()
        launch.assert_not_called()


class TestStartAtLoginPreference(unittest.TestCase):
    def test_cli_on_after_preferences_off_starts_at_login(self):
        from clipvault.config import Config

        Config().set("start_at_login", False)
        ok = {"ok": True, "method": "xdg-autostart", "detail": "written"}
        with mock.patch("clipvault.autostart.set_enabled", return_value=ok):
            self.assertEqual(cli.autostart_cmd("on"), 0)
        self.assertTrue(cli._start_at_login_preferred())
        with mock.patch("clipvault.autostart.set_enabled", return_value=ok):
            self.assertEqual(cli.autostart_cmd("off"), 0)
        self.assertFalse(cli._start_at_login_preferred())

    def test_save_failure_only_warns(self):
        err = io.StringIO()
        with (
            mock.patch("clipvault.config.Config", side_effect=OSError("ro")),
            mock.patch("sys.stderr", err),
        ):
            cli._save_start_at_login(True)
        self.assertIn("could not save", err.getvalue())

    def test_preference_read_from_config(self):
        for stored, expected in ((False, False), (True, True)):
            fake = mock.Mock()
            fake.get.return_value = stored
            with mock.patch("clipvault.config.Config", return_value=fake):
                self.assertIs(cli._start_at_login_preferred(), expected)
        with mock.patch("clipvault.config.Config", side_effect=OSError):
            self.assertTrue(cli._start_at_login_preferred())


class TestUpgradeFromCli(unittest.TestCase):
    def test_launch_migrates_the_user_entry_outside_the_unit(self):
        """The unit's ProtectHome blocks ~/.config/autostart; the CLI must migrate."""
        with (
            mock.patch("clipvault.autostart.upgrade_user_autostart") as up,
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)
        up.assert_called_once()

    def test_migration_errors_are_ignored(self):
        with mock.patch("clipvault.autostart.upgrade_user_autostart", side_effect=OSError):
            cli._upgrade_user_autostart()


class TestSystemdHelpers(unittest.TestCase):
    def test_reset_failed_only_when_failed(self):
        failed = mock.Mock(returncode=0)
        with mock.patch("clipvault.cli.subprocess.run", return_value=failed) as run:
            cli._systemd_reset_failed()
        self.assertEqual(run.call_args_list[1].args[0][2], "reset-failed")

    def test_reset_failed_skips_healthy_unit(self):
        with mock.patch(
            "clipvault.cli.subprocess.run", return_value=mock.Mock(returncode=1)
        ) as run:
            cli._systemd_reset_failed()
        run.assert_called_once()

    def test_reset_failed_without_systemctl(self):
        with mock.patch("clipvault.cli.subprocess.run", side_effect=FileNotFoundError):
            cli._systemd_reset_failed()

    def test_unit_available_delegates_to_autostart(self):
        with mock.patch("clipvault.autostart._systemd_unit_available", return_value=True):
            self.assertTrue(cli._systemd_unit_available())


if __name__ == "__main__":
    unittest.main()
