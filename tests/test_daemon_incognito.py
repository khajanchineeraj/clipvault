"""Daemon incognito / auto-clear helpers without full GTK init."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault.autoclear import AutoClearManager
from clipvault.config import Config
from clipvault.crypto import CryptoManager
from clipvault.daemon import ClipVaultDaemon
from clipvault.incognito import IncognitoTimer
from clipvault.memory_store import MemorySensitiveStore
from clipvault.secrets import SecretDetector
from clipvault.storage import ClipboardStorage


class TestDaemonIncognito(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = Config(config_path=root / "config.json")
        self.config.set("auto_clear_seconds", 30)
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())
        self.storage = ClipboardStorage(
            db_path=root / "h.db", crypto_manager=self.crypto, max_history=20
        )
        self.daemon = ClipVaultDaemon.__new__(ClipVaultDaemon)
        self.daemon.config = self.config
        self.daemon.secret_detector = SecretDetector()
        self.daemon.memory_store = MemorySensitiveStore()
        self.daemon.storage = self.storage
        self.daemon.auto_clear = mock.Mock()
        self.daemon.incognito = IncognitoTimer(
            on_expire=lambda: self.daemon._on_incognito_expired()
        )
        self.daemon.monitor = mock.Mock()
        self.daemon.app = None

    def tearDown(self):
        self.tmp.cleanup()

    def test_schedule_auto_clear_for_sensitive(self):
        secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
        self.daemon.schedule_auto_clear_for_text(secret)
        self.daemon.auto_clear.schedule.assert_called()

    def test_schedule_auto_clear_for_marked_item_without_detected_secret(self):
        """A pasted item marked sensitive is auto-cleared though detection finds nothing."""
        self.daemon.schedule_auto_clear_for_text("plain meeting notes", marked=True)
        self.daemon.auto_clear.schedule.assert_called_once_with(
            AutoClearManager.hash_text("plain meeting notes"), owner=None
        )

    def test_schedule_auto_clear_skips_plain_unmarked_text(self):
        self.daemon.schedule_auto_clear_for_text("plain meeting notes")
        self.daemon.auto_clear.schedule.assert_not_called()

    def test_schedule_auto_clear_skips_when_disabled(self):
        self.config.set("auto_clear_seconds", 0)
        self.daemon.schedule_auto_clear_for_text("ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12")
        self.daemon.auto_clear.schedule.assert_not_called()

    def test_enable_disable_incognito(self):
        with mock.patch("clipvault.daemon.GLib") as glib:
            glib.idle_add.side_effect = lambda fn, *a, **k: fn() if callable(fn) else None
            self.daemon.enable_incognito(5)
            self.assertTrue(self.config.incognito_mode)
            self.daemon.monitor.set_paused.assert_called_with(True)
            self.daemon.disable_incognito()
            self.assertFalse(self.config.incognito_mode)
            self.daemon.monitor.set_paused.assert_called_with(False)

    def test_clear_live_clipboard_x11_path(self):
        with mock.patch("clipvault.daemon.is_wayland", return_value=False):
            self.daemon._clear_live_clipboard()
        self.daemon.monitor.clear_clipboard_blocking.assert_called_once_with()

    def test_clear_live_clipboard_x11_without_main_loop_helper(self):
        self.daemon.monitor = mock.Mock(spec=["set_clipboard_text"])
        with mock.patch("clipvault.daemon.is_wayland", return_value=False):
            self.daemon._clear_live_clipboard()
        self.daemon.monitor.set_clipboard_text.assert_called_with("")

    def test_x11_reads_the_live_clipboard_through_the_monitor(self):
        """CV-28: on X11 the read returned None, so auto-clear never fired."""
        self.daemon.monitor.read_text_blocking.return_value = "secret"
        with mock.patch("clipvault.daemon.is_wayland", return_value=False):
            self.assertEqual(
                self.daemon._get_live_clipboard_hash(), AutoClearManager.hash_text("secret")
            )
        self.daemon.monitor.read_text_blocking.return_value = None
        with mock.patch("clipvault.daemon.is_wayland", return_value=False):
            self.assertIsNone(self.daemon._get_live_clipboard_hash())
        self.daemon.monitor = mock.Mock(spec=[])
        with mock.patch("clipvault.daemon.is_wayland", return_value=False):
            self.assertIsNone(self.daemon._get_live_clipboard_hash())

    def test_wayland_read_failure_does_not_fall_back(self):
        with (
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout=b"")),
        ):
            self.assertIsNone(self.daemon._get_live_clipboard_hash())
        self.daemon.monitor.read_text_blocking.assert_not_called()

    def test_still_owns_routes_to_the_monitor(self):
        self.daemon.monitor.owns.return_value = True
        self.assertTrue(self.daemon._still_owns("token"))
        self.daemon.monitor.owns.assert_called_once_with("token")
        self.daemon.monitor = mock.Mock(spec=[])
        self.assertIsNone(self.daemon._still_owns("token"))

    def test_x11_clear_timeout_is_not_swallowed(self):
        """A main-loop timeout must reach auto-clear so it is not reported as cleared."""
        self.daemon.monitor.clear_clipboard_blocking.side_effect = TimeoutError("stuck")
        with (
            mock.patch("clipvault.daemon.is_wayland", return_value=False),
            self.assertRaises(TimeoutError),
        ):
            self.daemon._clear_live_clipboard()

    def test_clear_if_owned_routes_to_the_monitor(self):
        self.daemon.monitor.clear_if_owned.return_value = "released"
        self.assertEqual(self.daemon._clear_if_owned("token"), "released")
        self.daemon.monitor.clear_if_owned.assert_called_once_with("token")
        self.daemon.monitor = mock.Mock(spec=[])
        self.assertIsNone(self.daemon._clear_if_owned("token"))

    def test_paste_passes_its_owner_to_the_timer(self):
        self.daemon.schedule_auto_clear_for_text("plain", marked=True, owner="token")
        self.daemon.auto_clear.schedule.assert_called_once_with(
            AutoClearManager.hash_text("plain"), owner="token"
        )

    def test_captures_cancel_a_clear_of_older_content(self):
        """CV-28: copying something new cancels the pending clear of the old secret."""
        self.daemon._notify_history_changed = mock.Mock()
        self.daemon._on_text_captured("meeting notes")
        self.daemon.auto_clear.notice_clipboard_change.assert_called_with(
            AutoClearManager.hash_text("meeting notes")
        )
        self.daemon._on_image_captured(b"\x89PNG\r\n\x1a\nimg", "png")
        self.daemon.auto_clear.notice_clipboard_change.assert_called_with(
            AutoClearManager.hash_content(b"\x89PNG\r\n\x1a\nimg")
        )


if __name__ == "__main__":
    unittest.main()
