"""Daemon capture paths: sensitive → memory, normal → disk, PM skip."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault.config import Config
from clipvault.crypto import CryptoManager
from clipvault.daemon import ClipVaultDaemon
from clipvault.memory_store import MemorySensitiveStore
from clipvault.secrets import SecretDetector
from clipvault.storage import ClipboardStorage


class TestDaemonCapture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = Config(config_path=root / "config.json")
        self.config.set("memory_only_sensitive", True)
        self.config.set("skip_password_managers", False)
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())
        self.storage = ClipboardStorage(
            db_path=root / "h.db", crypto_manager=self.crypto, max_history=50
        )
        self.memory = MemorySensitiveStore()
        self.detector = SecretDetector()
        self.daemon = ClipVaultDaemon.__new__(ClipVaultDaemon)
        self.daemon.config = self.config
        self.daemon.secret_detector = self.detector
        self.daemon.memory_store = self.memory
        self.daemon.storage = self.storage
        self.daemon.auto_clear = mock.Mock()
        self.daemon.app = None
        self.daemon.monitor = mock.Mock()

    def tearDown(self):
        self.memory.clear()
        self.tmp.cleanup()

    def test_sensitive_goes_to_memory_only(self):
        secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
        self.daemon._on_text_captured(secret)
        self.assertEqual(self.memory.count(), 1)
        self.assertEqual(len(self.storage.get_history()), 0)
        self.daemon.auto_clear.schedule.assert_called()

    def test_normal_text_goes_to_disk(self):
        self.daemon._on_text_captured("hello team meeting notes")
        self.assertEqual(self.memory.count(), 0)
        self.assertEqual(len(self.storage.get_history()), 1)

    def test_skip_password_manager_hint(self):
        self.config.set("skip_password_managers", True)
        self.daemon._on_text_captured("pw-from-pm", password_manager_hint=True)
        self.assertEqual(self.memory.count(), 0)
        self.assertEqual(len(self.storage.get_history()), 0)

    def test_binary_looking_text_ignored(self):
        self.daemon._on_text_captured("\x89PNG\r\n" + "x" * 20)
        self.assertEqual(self.memory.count(), 0)
        self.assertEqual(len(self.storage.get_history()), 0)

    def test_image_capture_persists(self):
        # Minimal invalid image may still be stored as bytes by storage
        data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        with mock.patch.object(self.storage, "add_image", return_value=True) as add:
            self.daemon._on_image_captured(data, "png")
            add.assert_called_once()


if __name__ == "__main__":
    unittest.main()
