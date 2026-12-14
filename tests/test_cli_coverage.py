"""Raise coverage for clipvault.cli (mocked subprocess / D-Bus)."""

from __future__ import annotations

import contextlib
import fcntl
import io
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from clipvault import cli


class TestCliSystemdAndDbus(unittest.TestCase):
    def test_systemd_stop_success(self):
        with mock.patch("clipvault.cli.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            self.assertTrue(cli._systemd_stop())

    def test_dbus_name_has_owner_true(self):
        with mock.patch("clipvault.cli.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="(true,)\n")
            self.assertTrue(cli._dbus_name_has_owner())

    def test_dbus_name_has_owner_false_and_errors(self):
        with mock.patch("clipvault.cli.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="(false,)\n")
            self.assertFalse(cli._dbus_name_has_owner())
        with mock.patch("clipvault.cli.subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(cli._dbus_name_has_owner())
        with mock.patch(
            "clipvault.cli.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="gdbus", timeout=3),
        ):
            self.assertFalse(cli._dbus_name_has_owner())

    def test_systemd_start_ok_and_errors(self):
        with mock.patch("clipvault.cli.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0)
            self.assertTrue(cli._systemd_start())
            run.return_value = mock.Mock(returncode=1)
            self.assertFalse(cli._systemd_start())
        with mock.patch("clipvault.cli.subprocess.run", side_effect=OSError("x")):
            self.assertFalse(cli._systemd_start())

    def test_wait_for_daemon_via_name(self):
        with mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=[False, True]):
            with mock.patch("clipvault.cli.time.sleep"):
                self.assertTrue(cli._wait_for_daemon(timeout=1.0))

    def test_wait_for_daemon_via_pid_then_activate(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=[False, False, True]),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=42),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
            mock.patch("clipvault.cli.time.sleep"),
            mock.patch("clipvault.cli.time.monotonic", side_effect=[0.0, 0.1, 0.2, 10.0]),
        ):
            self.assertTrue(cli._wait_for_daemon(timeout=1.0))

    def test_wait_for_daemon_timeout(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli.time.sleep"),
            mock.patch("clipvault.cli.time.monotonic", side_effect=[0.0, 0.5, 9.0]),
        ):
            self.assertFalse(cli._wait_for_daemon(timeout=1.0))

    def test_spawn_daemon_background_uses_which(self):
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / "clipvault-daemon"
            fake.write_text("#!/bin/sh\n")
            fake.chmod(0o755)
            with (
                mock.patch("shutil.which", return_value=str(fake)),
                mock.patch("clipvault.cli.subprocess.Popen") as popen,
            ):
                cli._spawn_daemon_background()
                popen.assert_called_once()
                self.assertEqual(popen.call_args[0][0][0], str(fake))

    def test_spawn_daemon_background_falls_back_to_module(self):
        with (
            mock.patch("shutil.which", return_value=None),
            mock.patch("os.path.isfile", return_value=False),
            mock.patch("clipvault.cli.subprocess.Popen") as popen,
            mock.patch(
                "clipvault.paths.python_module_argv",
                return_value=["python", "-m", "clipvault.daemon"],
            ),
            mock.patch("clipvault.paths.python_module_env", return_value={"PYTHONPATH": "."}),
        ):
            cli._spawn_daemon_background()
            popen.assert_called_once()
            self.assertEqual(popen.call_args[0][0][1:], ["-m", "clipvault.daemon"])


class TestCliLaunchAndStop(unittest.TestCase):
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

    def test_launch_already_running(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)

    def test_launch_spawn_and_show(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=[False, False, True]),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background"),
            mock.patch("clipvault.cli._systemd_start", return_value=True),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)

    def test_launch_spawn_oserror_falls_back_systemd(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch(
                "clipvault.cli._spawn_daemon_background",
                side_effect=OSError("fail"),
            ),
            mock.patch("clipvault.cli._systemd_start", return_value=False),
        ):
            self.assertEqual(cli.launch_app(), 1)

    def test_launch_wait_fails(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background"),
            mock.patch("clipvault.cli._systemd_start", return_value=True),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=False),
            mock.patch("clipvault.cli._dbus_activate", return_value=False),
        ):
            self.assertEqual(cli.launch_app(), 1)

    def test_launch_running_but_show_fails(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._spawn_daemon_background"),
            mock.patch("clipvault.cli._systemd_start", return_value=True),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=False),
        ):
            self.assertEqual(cli.launch_app(), 1)

    def test_launch_with_existing_pid_waits(self):
        with (
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=[False, True]),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=99),
            mock.patch("clipvault.cli._wait_for_daemon", return_value=True),
            mock.patch("clipvault.cli._dbus_activate", return_value=True),
        ):
            self.assertEqual(cli.launch_app(), 0)

    def test_stop_via_systemd(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=True),
            mock.patch("clipvault.cli._systemd_stop", return_value=True),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._remove_stale_pid_files"),
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=False),
        ):
            self.assertEqual(cli.stop_daemon(), 0)

    def test_stop_systemd_fails(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=True),
            mock.patch("clipvault.cli._systemd_stop", return_value=False),
        ):
            self.assertEqual(cli.stop_daemon(), 1)

    def test_stop_via_pid_kill(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=4242),
            mock.patch("clipvault.cli.subprocess.run") as run,
            mock.patch("clipvault.cli.pid_is_alive", side_effect=[True, False, False]),
            mock.patch("clipvault.cli.time.sleep"),
            mock.patch("clipvault.cli._remove_stale_pid_files"),
            mock.patch("clipvault.cli.signal.signal"),
        ):
            run.return_value = mock.Mock(returncode=0)
            self.assertEqual(cli.stop_daemon(), 0)

    def test_stop_fails_when_daemon_does_not_exit(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=4242),
            mock.patch("clipvault.cli.subprocess.run", return_value=mock.Mock(returncode=0)),
            mock.patch("clipvault.cli.pid_is_alive", return_value=True),
            mock.patch("clipvault.cli.time.sleep"),
            mock.patch("clipvault.cli._remove_stale_pid_files") as remove,
            mock.patch("clipvault.cli.signal.signal"),
        ):
            self.assertEqual(cli.stop_daemon(), 1)
        remove.assert_not_called()

    def test_stale_cleanup_keeps_a_live_replacements_pid_file(self):
        """stop must not unlink a PID file a new daemon claimed meanwhile."""
        with tempfile.TemporaryDirectory() as td:
            live = Path(td) / "clipvault.pid"
            live.write_text("5151")
            stale = Path(td) / "legacy.pid"
            stale.write_text("4242")
            with (
                mock.patch("clipvault.cli.pid_file_path", return_value=live),
                mock.patch("clipvault.cli.legacy_pid_file_path", return_value=stale),
                mock.patch("clipvault.cli.pid_is_alive", side_effect=lambda pid: pid == 5151),
            ):
                cli._remove_stale_pid_files()
            self.assertTrue(live.exists())
            self.assertFalse(stale.exists())

    def test_stop_pid_kill_fails(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=7),
            mock.patch("clipvault.cli.subprocess.run", side_effect=OSError("nope")),
            mock.patch("clipvault.cli.pid_is_alive", return_value=True),  # still running
            mock.patch("clipvault.cli.signal.signal"),
        ):
            self.assertEqual(cli.stop_daemon(), 1)


class TestCliStatusTrayAutostart(unittest.TestCase):
    def _status_output(self, *, in_unit, unit_available=True, on_host=True):
        with (
            mock.patch("clipvault.cli._on_host", return_value=on_host, create=True),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=55),
            mock.patch("clipvault.cli._pid_in_unit", return_value=in_unit),
            mock.patch("clipvault.cli._systemd_unit_available", return_value=unit_available),
            mock.patch("clipvault.cli._print_tray_status"),
            mock.patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            self.assertEqual(cli.status(), 0)
        return out.getvalue()

    def test_status_says_when_daemon_runs_outside_unit(self):
        out = self._status_output(in_unit=False)
        self.assertIn("outside clipvault.service", out)
        self.assertIn("no network sandbox", out)

    def test_status_managed_daemon(self):
        out = self._status_output(in_unit=True)
        self.assertIn("(systemd, PID 55)", out)
        self.assertNotIn("outside", out)

    def test_status_reports_outside_daemon_when_unit_missing(self):
        out = self._status_output(in_unit=False, unit_available=False)
        self.assertIn("outside clipvault.service", out)
        self.assertIn("not installed", out)
        self.assertNotIn("clipvault stop && clipvault launch", out)

    def test_status_unknown_cgroup_or_app_sandbox_is_plain(self):
        for kwargs in ({"in_unit": None}, {"in_unit": False, "on_host": False}):
            out = self._status_output(**kwargs)
            self.assertIn("running (PID 55)", out)
            self.assertNotIn("outside", out)

    def test_status_says_containment_is_unknown_when_the_cgroup_cannot_be_read(self):
        out = self._status_output(in_unit=None)
        self.assertIn("whether it runs inside clipvault.service is unknown", out)
        out = self._status_output(in_unit=None, on_host=False)  # app sandbox: no unit there
        self.assertNotIn("unknown", out)

    def test_on_host_uses_sandbox_detection(self):
        for kind, expected in (("host", True), ("flatpak", False), ("snap", False)):
            with mock.patch("clipvault.sandbox.detect_sandbox", return_value=mock.Mock(kind=kind)):
                self.assertIs(cli._on_host(), expected)

    def test_pid_in_unit_reads_cgroup(self):
        cases = (
            (
                "0::/user.slice/user-1000.slice/user@1000.service/app.slice/clipvault.service\n",
                True,
            ),
            ("0::/user.slice/user-1000.slice/session-2.scope\n", False),
        )
        for text, expected in cases:
            with mock.patch("clipvault.cli.Path.read_text", return_value=text):
                self.assertIs(cli._pid_in_unit(1), expected)
        with mock.patch("clipvault.cli.Path.read_text", side_effect=OSError):
            self.assertIsNone(cli._pid_in_unit(1))

    def test_status_systemd_with_pid(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=True),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=55),
            mock.patch("clipvault.cli._pid_in_unit", return_value=True),
            mock.patch("clipvault.cli._print_tray_status"),
        ):
            self.assertEqual(cli.status(), 0)

    def test_status_systemd_without_pid(self):
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=True),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._print_tray_status"),
        ):
            self.assertEqual(cli.status(), 0)

    def test_print_tray_status_running(self):
        with mock.patch("clipvault.cli.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="111\n222\n")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli._print_tray_status()
            self.assertIn("running", buf.getvalue())

    def test_print_tray_status_log_errors(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "tray-helper.log"
            log.write_text("Traceback (most recent call last):\nERROR: boom\n")
            with (
                mock.patch("clipvault.cli.subprocess.run") as run,
                mock.patch("clipvault.paths.data_dir", return_value=Path(td)),
            ):
                run.return_value = mock.Mock(returncode=1, stdout="")
                buf = io.StringIO()
                with mock.patch("sys.stdout", buf):
                    cli._print_tray_status()
                out = buf.getvalue()
                self.assertIn("not running", out)
                self.assertIn("Tray helper log", out)

    def test_print_tray_status_pgrep_missing(self):
        with mock.patch(
            "clipvault.cli.subprocess.run",
            side_effect=FileNotFoundError,
        ):
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli._print_tray_status()
            self.assertIn("Tray helper: not running", buf.getvalue())

    def test_autostart_failures_and_unknown(self):
        with mock.patch(
            "clipvault.autostart.set_enabled",
            return_value={"ok": False, "method": "xdg", "detail": "denied"},
        ):
            self.assertEqual(cli.autostart_cmd("on"), 1)
            self.assertEqual(cli.autostart_cmd("off"), 1)
        self.assertEqual(cli.autostart_cmd("weird"), 1)
        with mock.patch("clipvault.autostart.is_enabled", return_value=False):
            self.assertEqual(cli.autostart_cmd("status"), 1)


class TestCliHistoryStatsPanicShortcut(unittest.TestCase):
    def test_clear_history_no_key(self):
        keyring = mock.Mock()
        keyring.retrieve_key.return_value = None
        with (
            mock.patch("clipvault.crypto.get_keyring_manager", return_value=keyring),
            mock.patch("clipvault.crypto.CryptoManager"),
        ):
            self.assertEqual(cli.clear_history(), 1)

    def test_clear_history_ok(self):
        keyring = mock.Mock()
        keyring.retrieve_key.return_value = b"k" * 32
        storage = mock.Mock()
        with (
            mock.patch("clipvault.crypto.get_keyring_manager", return_value=keyring),
            mock.patch("clipvault.crypto.CryptoManager"),
            mock.patch("clipvault.storage.ClipboardStorage", return_value=storage),
        ):
            self.assertEqual(cli.clear_history(), 0)
            storage.clear_history.assert_called_once_with(keep_pinned=True)

    def test_stats_no_key_and_ok(self):
        keyring = mock.Mock()
        keyring.retrieve_key.return_value = None
        with (
            mock.patch("clipvault.crypto.get_keyring_manager", return_value=keyring),
            mock.patch("clipvault.crypto.CryptoManager"),
        ):
            self.assertEqual(cli.stats(), 1)

        keyring.retrieve_key.return_value = b"k" * 32
        storage = mock.Mock()
        storage.get_stats.return_value = {
            "total": 3,
            "pinned": 1,
            "text": 2,
            "images": 1,
        }
        with (
            mock.patch("clipvault.crypto.get_keyring_manager", return_value=keyring),
            mock.patch("clipvault.crypto.CryptoManager"),
            mock.patch("clipvault.storage.ClipboardStorage", return_value=storage),
        ):
            self.assertEqual(cli.stats(), 0)

    def test_panic_standalone_wipe(self):
        keyring = mock.Mock()
        keyring.retrieve_key.return_value = b"k" * 32
        wipe = mock.Mock()
        wipe.wipe.return_value = {"memory": True, "database": False}
        with (
            mock.patch("clipvault.cli._dbus_activate", return_value=False),
            mock.patch("clipvault.crypto.get_keyring_manager", return_value=keyring),
            mock.patch("clipvault.crypto.CryptoManager"),
            mock.patch("clipvault.memory_store.MemorySensitiveStore"),
            mock.patch("clipvault.panic.PanicWipe", return_value=wipe),
        ):
            self.assertEqual(cli.panic_cmd(yes=True), 0)

    def test_shortcut_install_remove_show_unknown(self):
        mgr = mock.Mock()
        mgr.install.return_value = {"binding": "<Control><Alt>v", "notes": ["n1"]}
        mgr.uninstall.return_value = True
        mgr.find_clipvault_binding.return_value = ("/path", "<Super>v")
        cfg = mock.Mock()
        cfg.keyboard_shortcut = None
        with (
            mock.patch("clipvault.shortcuts.ShortcutManager", return_value=mgr),
            mock.patch("clipvault.config.Config", return_value=cfg),
        ):
            self.assertEqual(cli.shortcut_cmd("install"), 0)
            self.assertEqual(cli.shortcut_cmd("remove"), 0)
            self.assertEqual(cli.shortcut_cmd("show"), 0)
            self.assertEqual(cli.shortcut_cmd("nope"), 1)

        mgr.uninstall.return_value = False
        mgr.find_clipvault_binding.return_value = None
        with (
            mock.patch("clipvault.shortcuts.ShortcutManager", return_value=mgr),
            mock.patch("clipvault.config.Config", return_value=cfg),
        ):
            self.assertEqual(cli.shortcut_cmd("remove"), 0)
            self.assertEqual(cli.shortcut_cmd("show"), 0)


class TestCliMainBranches(unittest.TestCase):
    def test_main_launch_stop_clear_stats_panic(self):
        patches = {
            "launch": mock.patch("clipvault.cli.launch_app", return_value=0),
            "stop": mock.patch("clipvault.cli.stop_daemon", return_value=0),
            "clear": mock.patch("clipvault.cli.clear_history", return_value=0),
            "stats": mock.patch("clipvault.cli.stats", return_value=0),
            "panic": mock.patch("clipvault.cli.panic_cmd", return_value=0),
        }
        for cmd, p in patches.items():
            with (
                p as m,
                mock.patch("sys.argv", ["clipvault", cmd] + (["--yes"] if cmd == "panic" else [])),
            ):
                self.assertEqual(cli.main(), 0)
                m.assert_called_once()

    def test_main_autostart_and_shortcut(self):
        with (
            mock.patch("clipvault.cli.autostart_cmd", return_value=0) as a,
            mock.patch("sys.argv", ["clipvault", "autostart", "on"]),
        ):
            self.assertEqual(cli.main(), 0)
            a.assert_called_once_with("on")
        with (
            mock.patch("clipvault.cli.shortcut_cmd", return_value=0) as s,
            mock.patch("sys.argv", ["clipvault", "shortcut", "show"]),
        ):
            self.assertEqual(cli.main(), 0)
            s.assert_called_once()

    def test_main_extension_install_and_status(self):
        import clipvault.extension as ext_mod

        with (
            mock.patch.object(
                ext_mod,
                "enable",
                return_value={"ok": True, "detail": "d", "message": "m"},
            ),
            mock.patch("sys.argv", ["clipvault", "extension", "install"]),
        ):
            self.assertEqual(cli.main(), 0)

        with (
            mock.patch.object(
                ext_mod,
                "enable",
                return_value={"ok": False, "detail": "no", "needs_relogin": True},
            ),
            mock.patch.object(ext_mod, "RELOGIN_MESSAGE", "please relogin"),
            mock.patch("sys.argv", ["clipvault", "extension", "install"]),
        ):
            self.assertEqual(cli.main(), 1)

        with (
            mock.patch.object(
                ext_mod,
                "status",
                return_value={
                    "uuid": "u",
                    "installed": False,
                    "enabled": False,
                    "active": False,
                    "needs_relogin": True,
                    "path": "/p",
                },
            ),
            mock.patch("sys.argv", ["clipvault", "extension", "status"]),
        ):
            self.assertEqual(cli.main(), 1)

    def test_main_start_invokes_daemon(self):
        # Do NOT mock.patch("clipvault.daemon.main"): resolving that target imports
        # clipvault.daemon → gui → Gtk, and Gtk.init_check() can block forever
        # without a display (fix-regression parent overlays have no Xvfb).
        fake = types.ModuleType("clipvault.daemon")
        fake.main = mock.Mock(return_value=0)
        with (
            mock.patch.dict(sys.modules, {"clipvault.daemon": fake}),
            mock.patch("sys.argv", ["clipvault", "start"]),
        ):
            self.assertEqual(cli.main(), 0)
            fake.main.assert_called_once()


class TestPidFileRaceAndDbusFallback(unittest.TestCase):
    """CV-18: stop/status vs a daemon claiming its PID file; daemon with no PID file."""

    def _race_claim_after_first_read(self, run_cli_step):
        """Run *run_cli_step* while a daemon claims the PID file mid-step.

        The claim starts right after the CLI reads the stale PID. The CLI step
        goes on only once the claim has either finished (no lock) or reached
        the PID-file lock (it then has to wait), so the result never depends
        on timing. Returns the PID left in the file.
        """
        from clipvault import paths

        real_flock = fcntl.flock
        with tempfile.TemporaryDirectory() as td:
            pidfile = Path(td) / "clipvault.pid"
            legacy = Path(td) / "legacy.pid"
            pidfile.write_text("999999\n", encoding="utf-8")  # stale
            reached = threading.Event()

            def claim_then_signal():
                try:
                    paths.claim_pid_file(pidfile)
                finally:
                    reached.set()

            claim = threading.Thread(target=claim_then_signal)

            def flock(fd, op):
                if threading.current_thread() is claim:
                    try:
                        return real_flock(fd, op | fcntl.LOCK_NB)
                    except BlockingIOError:
                        reached.set()  # the CLI holds the lock: the claim must wait
                return real_flock(fd, op)

            def alive(pid):
                if not claim.is_alive() and not reached.is_set():
                    claim.start()
                    self.assertTrue(reached.wait(5), "claim neither finished nor locked")
                return False

            with (
                mock.patch("clipvault.cli.pid_file_path", return_value=pidfile),
                mock.patch("clipvault.cli.legacy_pid_file_path", return_value=legacy),
                mock.patch("clipvault.paths.legacy_pid_file_path", return_value=legacy),
                mock.patch("clipvault.cli.pid_is_alive", side_effect=alive),
                mock.patch("clipvault.paths.pid_is_alive", return_value=False),
                mock.patch("fcntl.flock", side_effect=flock),
            ):
                run_cli_step()
                claim.join(5)
            self.assertFalse(claim.is_alive())
            return paths.read_pid_file(pidfile)

    def test_stale_cleanup_never_deletes_a_pid_file_claimed_meanwhile(self):
        """A daemon that claims the PID file during stop's cleanup keeps it."""
        pid = self._race_claim_after_first_read(cli._remove_stale_pid_files)
        self.assertEqual(pid, os.getpid())

    @staticmethod
    def _run(pid_stdout="(uint32 4242,)\n", calls=None):
        def run(argv, **kwargs):
            if calls is not None:
                calls.append(list(argv))
            if "org.freedesktop.DBus.GetConnectionUnixProcessID" in argv:
                return mock.Mock(returncode=0, stdout=pid_stdout)
            return mock.Mock(returncode=0, stdout="")

        return run

    def _spawn(self, name="clipvault-daemon", ignore_term=False, args=()):
        """Start a real stand-in process; *name* is the script it runs."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        script = Path(tmp.name) / name
        body = "import signal, time\n"
        if ignore_term:
            body += "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        body += "print('ready', flush=True)\ntime.sleep(30)\n"
        script.write_text(body, encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(script), *args], stdout=subprocess.PIPE, text=True
        )
        self.addCleanup(proc.wait)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        proc.stdout.close()
        return proc

    def _stop_bus_owner_only(self, pid, *extra):
        """Run stop_daemon with no PID file and *pid* owning the bus name."""
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            for p in (
                mock.patch("clipvault.cli._systemd_is_active", return_value=False),
                mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
                mock.patch("clipvault.cli._dbus_name_has_owner", return_value=True),
                mock.patch("clipvault.cli._dbus_daemon_pid", return_value=pid),
                mock.patch("clipvault.cli._remove_stale_pid_files"),
                mock.patch("sys.stdout", out),
                *extra,
            ):
                stack.enter_context(p)
            rc = cli.stop_daemon()
        return rc, out.getvalue()

    def test_stop_finds_the_daemon_through_dbus_when_the_pid_file_is_gone(self):
        proc = self._spawn()
        rc, out = self._stop_bus_owner_only(proc.pid)
        self.assertEqual(rc, 0)
        self.assertEqual(proc.wait(5), -15)
        self.assertIn(f"Stopped ClipVault daemon (PID {proc.pid})", out)
        self.assertNotIn("not running", out)

    def test_stop_leaves_a_bus_owner_that_is_not_a_clipvault_daemon(self):
        proc = self._spawn(name="some-other-program")
        rc, out = self._stop_bus_owner_only(proc.pid)
        self.assertEqual(rc, 1)
        self.assertIsNone(proc.poll(), "another program must not be signalled")
        self.assertIn("not a ClipVault daemon", out)

    def test_stop_leaves_a_program_that_only_names_clipvault_daemon_in_its_arguments(self):
        proc = self._spawn(name="some-other-program", args=("/usr/bin/clipvault-daemon",))
        rc, out = self._stop_bus_owner_only(proc.pid)
        self.assertEqual(rc, 1)
        self.assertIsNone(proc.poll(), "another program must not be signalled")

    def test_stop_signals_nothing_if_the_bus_owner_changes_during_the_stop(self):
        """The PID from D-Bus may be reused before the pidfd opens."""
        proc = self._spawn()
        rc, out = self._stop_bus_owner_only(
            proc.pid,
            mock.patch("clipvault.cli._dbus_daemon_pid", side_effect=[proc.pid, proc.pid + 1]),
        )
        self.assertEqual(rc, 1)
        self.assertIsNone(proc.poll(), "the old PID must not be signalled")
        self.assertIn("changed owner", out)
        # The name went away instead: nothing is left to stop.
        rc, out = self._stop_bus_owner_only(
            proc.pid,
            mock.patch("clipvault.cli._dbus_daemon_pid", side_effect=[proc.pid, None]),
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=[True, False]),
        )
        self.assertEqual(rc, 0, out)
        self.assertIsNone(proc.poll())

    def test_stop_succeeds_when_the_bus_owner_exits_before_the_signal(self):
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait(5)  # gone, and reaped
        rc, out = self._stop_bus_owner_only(proc.pid)
        self.assertEqual(rc, 0)
        self.assertIn("not running", out)

    def test_stop_reports_a_bus_owner_that_ignores_sigterm(self):
        proc = self._spawn(ignore_term=True)
        rc, out = self._stop_bus_owner_only(
            proc.pid, mock.patch("clipvault.cli._pidfd_exited", return_value=False)
        )
        self.assertEqual(rc, 1)
        self.assertIn("did not exit within 5 s", out)

    def test_stop_bus_owner_edge_cases(self):
        proc = self._spawn()
        cases = [
            (mock.patch("clipvault.cli.os.pidfd_open", side_effect=OSError("no pidfd")), 1),
            (
                mock.patch(
                    "clipvault.cli.signal.pidfd_send_signal", side_effect=ProcessLookupError
                ),
                0,
            ),
        ]
        for patcher, expected in cases:
            rc, out = self._stop_bus_owner_only(proc.pid, patcher)
            self.assertEqual(rc, expected, out)
        # The owner is not ours, but it is already gone: nothing left to stop.
        rc, out = self._stop_bus_owner_only(
            proc.pid,
            mock.patch("clipvault.cli._is_clipvault_daemon", return_value=False),
            mock.patch("clipvault.cli._pidfd_exited", return_value=True),
        )
        self.assertEqual(rc, 0, out)
        self.assertIsNone(proc.poll())

    def test_stop_treats_a_pid_file_daemon_that_exited_before_kill_as_stopped(self):
        out = io.StringIO()
        kill_failed = subprocess.CalledProcessError(1, ["kill", "4242"])
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=4242),
            mock.patch("clipvault.cli.subprocess.run", side_effect=kill_failed),
            mock.patch("clipvault.cli.pid_is_alive", return_value=False),
            mock.patch("clipvault.cli._remove_stale_pid_files"),
            mock.patch("clipvault.cli.signal.signal"),
            mock.patch("sys.stdout", out),
        ):
            self.assertEqual(cli.stop_daemon(), 0)
        self.assertIn("Stopped ClipVault daemon (PID 4242)", out.getvalue())

    def test_resolve_never_deletes_a_pid_file_claimed_meanwhile(self):
        """A daemon that claims the PID file while stop/status reads it keeps it."""
        found = []
        pid = self._race_claim_after_first_read(lambda: found.append(cli._resolve_daemon_pid()))
        self.assertEqual(found, [None])
        self.assertEqual(pid, os.getpid())

    def test_is_clipvault_daemon(self):
        me = os.getpid()
        cmdlines = [
            (b"python3\0/usr/bin/clipvault-daemon\0", True),
            (b"/usr/bin/python3\0-u\0/usr/bin/clipvault-daemon\0", True),
            (b"/app/bin/clipvault-daemon\0", True),
            (b"python3\0-m\0clipvault.daemon\0", True),
            (b"python3.12\0/src/clipvault/daemon.py\0", True),
            (b"python3\0-m\0", False),
            (b"python3\0-m\0clipvault.cli\0", False),
            (b"python3\0/tmp/other.py\0clipvault-daemon\0", False),
            (b"vim\0/usr/bin/clipvault-daemon\0", False),
            (b"sh\0-c\0python3 -m clipvault.daemon\0", False),
            (b"python3\0-X\0dev\0/usr/bin/clipvault-daemon\0", True),
            (b"python3\0-Wignore\0-I\0-m\0clipvault.daemon\0", True),
            (b"python3\0-X\0clipvault-daemon\0-c\0pass\0", False),
            (b"python3\0-W\0clipvault-daemon\0-\0", False),
            (b"python3\0-c\0pass\0clipvault-daemon\0", False),
            (b"python3\0--unknown\0/usr/bin/clipvault-daemon\0", False),
            (b"python3\0-Es\0-m\0clipvault.daemon\0", True),
            (b"python3\0--\0/usr/bin/clipvault-daemon\0", True),
            (b"python3\0/usr/bin/clipvault\0start\0", True),
            (b"/usr/bin/clipvault\0start\0", True),
            (b"python3\0-m\0clipvault.cli\0start\0", True),
            (b"python3\0-m\0clipvault\0start\0", True),
            (b"python3\0/usr/bin/clipvault\0stop\0", False),
            (b"python3\0/usr/bin/clipvault\0start\0--extra\0", False),
            (b"python3\0-m\0clipvault.cli\0status\0", False),
            (b"python3\0-Ec\0pass\0", False),
            (b"python3\0--\0-\0", False),
            (b"python3\0--\0", False),
            (b"python3\0", False),
            (b"", False),
            (b"sleep\030\0", False),
        ]
        for raw, expected in cmdlines:
            with mock.patch.object(Path, "read_bytes", return_value=raw):
                self.assertEqual(cli._is_clipvault_daemon(me), expected, raw)
        other_uid = mock.Mock(st_uid=os.getuid() + 1)
        with (
            mock.patch("clipvault.cli.os.stat", return_value=other_uid),
            mock.patch.object(Path, "read_bytes", return_value=b"clipvault-daemon\0"),
        ):
            self.assertFalse(cli._is_clipvault_daemon(me))
        with mock.patch("clipvault.cli.os.stat", side_effect=FileNotFoundError):
            self.assertFalse(cli._is_clipvault_daemon(me))

    def test_stop_fails_when_the_dbus_owner_pid_is_unknown(self):
        out = io.StringIO()
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=False),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._dbus_name_has_owner", return_value=True),
            mock.patch("clipvault.cli.subprocess.run", side_effect=self._run(pid_stdout="")),
            mock.patch("sys.stdout", out),
        ):
            self.assertEqual(cli.stop_daemon(), 1)
        self.assertIn("was not stopped", out.getvalue())

    def test_stop_succeeds_when_the_bus_name_goes_away_during_the_lookup(self):
        out = io.StringIO()
        with (
            mock.patch("clipvault.cli._systemd_is_active", return_value=True),
            mock.patch("clipvault.cli._systemd_stop", return_value=True),
            mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._dbus_name_has_owner", side_effect=[True, False]),
            mock.patch("clipvault.cli._dbus_daemon_pid", return_value=None),
            mock.patch("clipvault.cli._remove_stale_pid_files"),
            mock.patch("sys.stdout", out),
        ):
            self.assertEqual(cli.stop_daemon(), 0)
        self.assertIn("Stopped ClipVault (systemd)", out.getvalue())

    def _status_with_bus_owner(self, pid, *extra):
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            for p in (
                mock.patch("clipvault.cli._resolve_daemon_pid", return_value=None),
                mock.patch("clipvault.cli._systemd_is_active", return_value=False),
                mock.patch("clipvault.cli._remove_stale_pid_files"),
                mock.patch("clipvault.cli._dbus_name_has_owner", return_value=True),
                mock.patch("clipvault.cli._dbus_daemon_pid", return_value=pid),
                mock.patch("clipvault.cli._print_tray_status"),
                mock.patch("sys.stdout", out),
                *extra,
            ):
                stack.enter_context(p)
            self.assertEqual(cli.status(), 0)
        return out.getvalue()

    def test_status_reports_a_daemon_whose_pid_file_is_gone(self):
        proc = self._spawn()
        out = self._status_with_bus_owner(proc.pid)
        self.assertIn(f"running (PID {proc.pid}; its PID file is missing)", out)

    def test_status_warns_when_a_daemon_without_pid_file_is_outside_the_unit(self):
        proc = self._spawn()
        out = self._status_with_bus_owner(
            proc.pid,
            mock.patch("clipvault.cli._pid_in_unit", return_value=False),
            mock.patch("clipvault.cli._on_host", return_value=True),
            mock.patch("clipvault.cli._systemd_unit_available", return_value=True),
        )
        self.assertIn("its PID file is missing) outside clipvault.service", out)
        self.assertIn("no network sandbox", out)
        self.assertIn("clipvault stop && clipvault launch", out)

    def test_status_says_containment_is_unknown_for_an_unidentified_bus_owner(self):
        other = self._spawn(name="some-other-program")
        for pid in (other.pid, None):
            out = self._status_with_bus_owner(pid)
            self.assertIn("could not be identified", out)
            self.assertIn("clipvault.service is unknown", out)

    def test_dbus_daemon_pid_parsing_and_errors(self):
        cases = [
            (mock.Mock(returncode=0, stdout="(uint32 4242,)\n"), 4242),
            (mock.Mock(returncode=0, stdout="(uint32 0,)\n"), None),
            (mock.Mock(returncode=0, stdout="garbage"), None),
            (mock.Mock(returncode=0, stdout=None), None),
            (mock.Mock(returncode=1, stdout="(uint32 4242,)\n"), None),
        ]
        for result, expected in cases:
            with mock.patch("clipvault.cli.subprocess.run", return_value=result):
                self.assertEqual(cli._dbus_daemon_pid(), expected)
        for exc in (FileNotFoundError(), subprocess.TimeoutExpired("gdbus", 3), OSError()):
            with mock.patch("clipvault.cli.subprocess.run", side_effect=exc):
                self.assertIsNone(cli._dbus_daemon_pid())


if __name__ == "__main__":
    unittest.main()
