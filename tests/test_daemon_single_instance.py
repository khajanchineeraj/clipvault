"""Single-instance lock must run before daemon side effects."""

from __future__ import annotations

import unittest
from unittest import mock


class TestDaemonSingleInstance(unittest.TestCase):
    def test_main_claims_pid_before_constructing_daemon(self):
        order: list[str] = []

        def fake_claim(*_a, **_k):
            order.append("claim")
            return False, "ClipVault daemon already running (PID 999)"

        class BoomDaemon:
            def __init__(self, *a, **k):
                order.append("construct")
                raise AssertionError("daemon must not be constructed when claim fails")

            def start(self, *a, **k):
                order.append("start")

        with (
            mock.patch("clipvault.daemon.claim_pid_file", side_effect=fake_claim),
            mock.patch("clipvault.daemon.ClipVaultDaemon", BoomDaemon),
            mock.patch("clipvault.daemon.logging.basicConfig"),
            mock.patch("clipvault.daemon.logging.FileHandler"),
            mock.patch("clipvault.daemon.Path.mkdir"),
            self.assertRaises(SystemExit) as cm,
        ):
            from clipvault.daemon import main

            main()

        self.assertEqual(cm.exception.code, 3)
        self.assertEqual(order, ["claim"])

    def test_start_kills_tray_on_pid_conflict(self):
        from clipvault.daemon import ClipVaultDaemon

        tray = mock.Mock()
        daemon = ClipVaultDaemon.__new__(ClipVaultDaemon)
        daemon.pid_file = mock.Mock()
        daemon.tray = tray
        daemon._stopped = False
        daemon._pid_claimed = False
        daemon._holding_app = False
        daemon.app = mock.Mock()
        daemon.monitor = mock.Mock()

        with (
            mock.patch(
                "clipvault.daemon.claim_pid_file",
                return_value=(False, "ClipVault daemon already running (PID 1)"),
            ),
            self.assertRaises(SystemExit) as cm,
        ):
            daemon.start(pid_already_claimed=False)

        self.assertEqual(cm.exception.code, 3)
        tray.stop.assert_called_once()
        daemon.monitor.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
