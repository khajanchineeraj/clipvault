"""Tests for clipboard storage."""

import unittest
import tempfile
from pathlib import Path
from clipboardx.storage import ClipboardStorage
from clipboardx.crypto import CryptoManager


class TestClipboardStorage(unittest.TestCase):
    """Test ClipboardStorage functionality."""
    
    def setUp(self):
        """Set up test database."""
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test.db"
        
        # Initialize encryption
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())
        
        self.storage = ClipboardStorage(
            db_path=self.db_path,
            max_history=10,
            crypto_manager=self.crypto
        )
    
    def tearDown(self):
        """Clean up test database."""
        import shutil
        shutil.rmtree(self.temp_dir)
    
    def test_add_text(self):
        """Test adding text entries."""
        # Add first entry
        result = self.storage.add_text("Hello, World!")
        self.assertTrue(result)
        
        # Verify entry exists
        history = self.storage.get_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["text"], "Hello, World!")
        self.assertEqual(history[0]["type"], "text")
    
    def test_duplicate_text(self):
        """Test that duplicate text entries are not added."""
        # Add same text twice
        self.storage.add_text("Duplicate")
        result = self.storage.add_text("Duplicate")
        
        # Should only have one entry
        self.assertFalse(result)
        history = self.storage.get_history()
        self.assertEqual(len(history), 1)
    
    def test_add_image(self):
        """Test adding image entries."""
        image_data = b"fake_png_data"
        result = self.storage.add_image(image_data, "png")
        self.assertTrue(result)
        
        history = self.storage.get_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["type"], "image/png")
        self.assertEqual(history[0]["data"], image_data)
    
    def test_max_history_limit(self):
        """Test that old entries are removed when limit is reached."""
        # Add more than max_history entries
        for i in range(15):
            self.storage.add_text(f"Text {i}")
        
        history = self.storage.get_history()
        self.assertLessEqual(len(history), 10)
    
    def test_pin_entry(self):
        """Test pinning entries."""
        self.storage.add_text("Pin me")
        history = self.storage.get_history()
        entry_id = history[0]["id"]
        
        # Pin entry
        result = self.storage.toggle_pin(entry_id)
        self.assertTrue(result)
        
        # Verify pinned
        history = self.storage.get_history()
        self.assertTrue(history[0]["pinned"])
        
        # Unpin
        result = self.storage.toggle_pin(entry_id)
        self.assertFalse(result)
    
    def test_pinned_entries_kept_beyond_limit(self):
        """Test that pinned entries are kept even when limit is exceeded."""
        # Add and pin first entry
        self.storage.add_text("Pinned")
        history = self.storage.get_history()
        self.storage.toggle_pin(history[0]["id"])
        
        # Add more than max_history entries
        for i in range(15):
            self.storage.add_text(f"Text {i}")
        
        # Pinned entry should still exist
        history = self.storage.get_history()
        pinned_entries = [e for e in history if e["pinned"]]
        self.assertEqual(len(pinned_entries), 1)
        self.assertEqual(pinned_entries[0]["text"], "Pinned")
    
    def test_delete_entry(self):
        """Test deleting entries."""
        self.storage.add_text("Delete me")
        history = self.storage.get_history()
        entry_id = history[0]["id"]
        
        self.storage.delete_entry(entry_id)
        
        history = self.storage.get_history()
        self.assertEqual(len(history), 0)
    
    def test_clear_history(self):
        """Test clearing history."""
        # Add multiple entries
        self.storage.add_text("Text 1")
        self.storage.add_text("Text 2")
        self.storage.add_text("Text 3")
        
        # Pin one
        history = self.storage.get_history()
        self.storage.toggle_pin(history[0]["id"])
        
        # Clear history (keep pinned)
        self.storage.clear_history(keep_pinned=True)
        
        history = self.storage.get_history()
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0]["pinned"])
    
    def test_search(self):
        """Test searching entries."""
        self.storage.add_text("Hello World")
        self.storage.add_text("Goodbye World")
        self.storage.add_text("Python Programming")
        
        # Search for "World"
        results = self.storage.get_history(search="World")
        self.assertEqual(len(results), 2)
        
        # Search for "Python"
        results = self.storage.get_history(search="Python")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["text"], "Python Programming")
    
    def test_get_stats(self):
        """Test statistics."""
        self.storage.add_text("Text 1")
        self.storage.add_text("Text 2")
        self.storage.add_image(b"image_data", "png")
        
        # Pin one
        history = self.storage.get_history()
        self.storage.toggle_pin(history[0]["id"])
        
        stats = self.storage.get_stats()
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["text"], 2)
        self.assertEqual(stats["images"], 1)
        self.assertEqual(stats["pinned"], 1)
    
    def test_history_ordering(self):
        """Test that history is ordered by timestamp (pinned first)."""
        # Add entries
        self.storage.add_text("First")
        self.storage.add_text("Second")
        self.storage.add_text("Third")
        
        # Pin middle one
        history = self.storage.get_history()
        self.storage.toggle_pin(history[1]["id"])
        
        # Get fresh history
        history = self.storage.get_history()
        
        # Pinned should be first
        self.assertTrue(history[0]["pinned"])
        self.assertEqual(history[0]["text"], "Second")
        
        # Rest should be in reverse chronological order
        self.assertEqual(history[1]["text"], "Third")
        self.assertEqual(history[2]["text"], "First")
    
    def test_get_entry(self):
        """Test retrieving specific entry."""
        self.storage.add_text("Test Entry")
        history = self.storage.get_history()
        entry_id = history[0]["id"]
        
        entry = self.storage.get_entry(entry_id)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["text"], "Test Entry")
        
        # Non-existent entry
        entry = self.storage.get_entry(99999)
        self.assertIsNone(entry)


if __name__ == "__main__":
    unittest.main()
