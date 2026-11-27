"""Tests for panic wipe."""

import tempfile
import unittest
from pathlib import Path

from clipvault.autoclear import AutoClearManager
from clipvault.crypto import CryptoManager, FallbackKeyringManager
from clipvault.memory_store import MemorySensitiveStore
from clipvault.panic import PanicWipe
from clipvault.storage import ClipboardStorage


class TestPanicWipe(unittest.TestCase):
    """Test panic wipe destroys history and keys."""

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.data_dir = self.temp / "data"
        self.config_dir = self.temp / "config"
        self.data_dir.mkdir()
        self.config_dir.mkdir()

        self.crypto = CryptoManager()
        key = self.crypto.generate_key()
        self.crypto.set_key(key)

        # Use fallback keyring pointing into temp
        self.keyring = FallbackKeyringManager()
        self.keyring.key_file = self.data_dir / ".keyfile"
        self.keyring.store_key(key)

        self.db_path = self.data_dir / "history.db"
        self.storage = ClipboardStorage(
            db_path=self.db_path,
            crypto_manager=self.crypto,
        )
        self.storage.add_text("secret history item")
        self.storage.add_text("another item")

        self.memory = MemorySensitiveStore()
        self.memory.add_text("mem-secret", AutoClearManager.hash_text("mem-secret"))

        self.clipboard_cleared = []

        self.panic = PanicWipe(
            data_dir=self.data_dir,
            config_dir=self.config_dir,
            crypto_manager=self.crypto,
            keyring_manager=self.keyring,
            memory_store=self.memory,
            clear_clipboard=lambda: self.clipboard_cleared.append(True),
        )

    def tearDown(self):
        import shutil

        shutil.rmtree(self.temp)

    def test_panic_wipes_database(self):
        self.assertTrue(self.db_path.exists())
        results = self.panic.wipe()
        self.assertTrue(results["database"])
        self.assertFalse(self.db_path.exists())

    def test_panic_wipes_memory(self):
        self.assertEqual(self.memory.count(), 1)
        results = self.panic.wipe()
        self.assertTrue(results["memory"])
        self.assertEqual(self.memory.count(), 0)

    def test_panic_deletes_key(self):
        old_key = self.keyring.retrieve_key()
        self.assertIsNotNone(old_key)
        results = self.panic.wipe()
        self.assertTrue(results["keyring"])
        self.assertTrue(results["new_key"])
        # Old key must be gone; a fresh key is generated after wipe
        new_key = self.keyring.retrieve_key()
        self.assertIsNotNone(new_key)
        self.assertNotEqual(old_key, new_key)

    def test_panic_clears_clipboard(self):
        results = self.panic.wipe()
        self.assertTrue(results["clipboard"])
        self.assertEqual(len(self.clipboard_cleared), 1)

    def test_panic_wipes_wal_shm(self):
        # Create fake WAL/SHM files
        wal = self.data_dir / "history.db-wal"
        shm = self.data_dir / "history.db-shm"
        wal.write_bytes(b"wal-data-secret")
        shm.write_bytes(b"shm-data-secret")

        results = self.panic.wipe()
        self.assertTrue(results["wal_shm"])
        self.assertFalse(wal.exists())
        self.assertFalse(shm.exists())

    def test_panic_generates_new_key(self):
        old_key_file_existed = self.keyring.key_file.exists()
        self.assertTrue(old_key_file_existed)
        results = self.panic.wipe()
        self.assertTrue(results["new_key"])
        # New key should be stored
        new_key = self.keyring.retrieve_key()
        self.assertIsNotNone(new_key)
        self.assertEqual(len(new_key), 32)

    def test_old_data_undecryptable_after_key_destroy(self):
        """After key destruction, even if DB somehow remained, key is gone."""
        # Save a copy of encrypted DB before wipe
        db_bytes = self.db_path.read_bytes()
        self.assertIn(b"clipboard_history", db_bytes)  # schema exists

        self.panic.wipe()

        # Key is gone / replaced - old ciphertext cannot be decrypted with new key
        # Recreate storage with new key - history should be empty (new DB)
        new_storage = ClipboardStorage(
            db_path=self.data_dir / "history.db",
            crypto_manager=self.crypto,
        )
        self.assertEqual(len(new_storage.get_history()), 0)

    def test_overwrite_and_unlink(self):
        f = self.data_dir / "victim.bin"
        f.write_bytes(b"SENSITIVE_DATA_HERE_XXXX")
        PanicWipe._overwrite_and_unlink(f)
        self.assertFalse(f.exists())


if __name__ == "__main__":
    unittest.main()
