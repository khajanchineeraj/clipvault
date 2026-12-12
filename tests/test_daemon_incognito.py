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
            AutoClearManager.hash_text("plain meeting notes")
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
        self.daemon.monitor.set_clipboard_text.assert_called_with("")


if __name__ == "__main__":
    unittest.main()
