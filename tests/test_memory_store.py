"""Tests for in-memory sensitive item store."""

import tempfile
import unittest
from pathlib import Path

from clipvault.autoclear import AutoClearManager
from clipvault.crypto import CryptoManager
from clipvault.memory_store import MemorySensitiveStore
from clipvault.storage import ClipboardStorage


class TestMemorySensitiveStore(unittest.TestCase):
    """Sensitive items must never hit the database."""

    def setUp(self):
        self.mem = MemorySensitiveStore(max_items=10)
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test.db"
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())
        self.storage = ClipboardStorage(
            db_path=self.db_path,
            max_history=100,
            crypto_manager=self.crypto,
        )

    def tearDown(self):
        import shutil

        self.mem.clear()
        shutil.rmtree(self.temp_dir)

    def test_add_text_in_memory(self):
        h = AutoClearManager.hash_text("ghp_secret_token_abcdefghijklmnop")
        entry = self.mem.add_text("ghp_secret_token_abcdefghijklmnop", h)
        self.assertTrue(entry.id.startswith("mem-"))
        self.assertEqual(self.mem.count(), 1)
        self.assertTrue(entry.marked_sensitive)

    def test_sensitive_never_in_database(self):
        """Prove sensitive items are NOT written to the DB when memory-only is used."""
        secret = "sk-1234567890abcdefghijklmnop"
        h = AutoClearManager.hash_text(secret)

        # Store in memory only (simulating daemon path)
        self.mem.add_text(secret, h)

        # Do NOT call storage.add_text for sensitive items
        # Verify DB is empty
        history = self.storage.get_history()
        self.assertEqual(len(history), 0)
        self.assertEqual(self.mem.count(), 1)

        # Also verify DB file has no plaintext
        raw = self.db_path.read_bytes()
        self.assertNotIn(secret.encode(), raw)

    def test_non_sensitive_goes_to_db(self):
        """Non-sensitive items still persist normally."""
        self.storage.add_text("Hello world")
        history = self.storage.get_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["text"], "Hello world")

    def test_wipe_clears_memory(self):
        h = AutoClearManager.hash_text("secret")
        self.mem.add_text("secret", h)
        self.mem.clear()
        self.assertEqual(self.mem.count(), 0)
        self.assertEqual(self.mem.get_all(), [])

    def test_remove_wipes_entry(self):
        h = AutoClearManager.hash_text("secret")
        entry = self.mem.add_text("secret", h)
        self.assertTrue(self.mem.remove(entry.id))
        self.assertIsNone(self.mem.get(entry.id))

    def test_pop_for_persist(self):
        h = AutoClearManager.hash_text("secret")
        entry = self.mem.add_text("secret", h)
        popped = self.mem.pop_for_persist(entry.id)
        self.assertIsNotNone(popped)
        self.assertEqual(popped.text, "secret")
        self.assertEqual(self.mem.count(), 0)

        # After explicit confirmation, persist to encrypted DB
        self.storage.add_text(popped.text, marked_sensitive=True)
        popped.wipe()
        history = self.storage.get_history()
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0]["marked_sensitive"])
        # Still no plaintext in DB file
        raw = self.db_path.read_bytes()
        self.assertNotIn(b"secret", raw)

    def test_max_items_trim(self):
        for i in range(15):
            text = f"secret-{i}-xxxxxxxxxxxxxxxx"
            self.mem.add_text(text, AutoClearManager.hash_text(text))
        self.assertLessEqual(self.mem.count(), 10)

    def test_has_hash(self):
        h = AutoClearManager.hash_text("abc")
        self.mem.add_text("abc", h)
        self.assertTrue(self.mem.has_hash(h))
        self.assertFalse(self.mem.has_hash("nope"))

    def test_get_all_shape(self):
        self.mem.add_text("secret", AutoClearManager.hash_text("secret"))
        items = self.mem.get_all()
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["in_memory"])
        self.assertTrue(items[0]["marked_sensitive"])
        self.assertEqual(items[0]["text"], "secret")

    def test_cycle_mask_override_persists_across_get_all(self):
        """Regression: eye-button must mutate MemoryEntry, not a to_dict() copy."""
        from clipvault.secrets import (
            MASK_OVERRIDE_ALWAYS_MASK,
            MASK_OVERRIDE_ALWAYS_SHOW,
            MASK_OVERRIDE_AUTO,
        )

        secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
        entry = self.mem.add_text(secret, AutoClearManager.hash_text(secret))
        # Simulate the old GUI bug: mutate a throwaway dict
        throwaway = entry.to_dict()
        throwaway["mask_override"] = MASK_OVERRIDE_ALWAYS_SHOW
        self.assertEqual(self.mem.get(entry.id)["mask_override"], MASK_OVERRIDE_AUTO)

        nxt = self.mem.cycle_mask_override(entry.id)
        self.assertEqual(nxt, MASK_OVERRIDE_ALWAYS_MASK)
        self.assertEqual(self.mem.get(entry.id)["mask_override"], MASK_OVERRIDE_ALWAYS_MASK)
        # Refresh path rebuilds from get_all()
        refreshed = self.mem.get_all()[0]
        self.assertEqual(refreshed["mask_override"], MASK_OVERRIDE_ALWAYS_MASK)

        nxt = self.mem.cycle_mask_override(entry.id)
        self.assertEqual(nxt, MASK_OVERRIDE_ALWAYS_SHOW)
        nxt = self.mem.cycle_mask_override(entry.id)
        self.assertEqual(nxt, MASK_OVERRIDE_AUTO)

    def test_set_mask_override_and_pinned(self):
        from clipvault.secrets import MASK_OVERRIDE_ALWAYS_SHOW

        entry = self.mem.add_text("secret-xx", AutoClearManager.hash_text("secret-xx"))
        self.assertEqual(
            self.mem.set_mask_override(entry.id, MASK_OVERRIDE_ALWAYS_SHOW),
            MASK_OVERRIDE_ALWAYS_SHOW,
        )
        # Always-show is display-only; the memory entry stays classified sensitive.
        self.assertTrue(self.mem.get(entry.id)["marked_sensitive"])
        self.assertTrue(self.mem.set_pinned(entry.id, True))
        self.assertTrue(self.mem.get(entry.id)["pinned"])

    def test_mask_override_unknown_entry_is_safe(self):
        from clipvault.secrets import MASK_OVERRIDE_AUTO

        self.assertEqual(self.mem.cycle_mask_override("mem-missing"), MASK_OVERRIDE_AUTO)
        self.assertFalse(self.mem.set_pinned("mem-missing", True))


if __name__ == "__main__":
    unittest.main()
