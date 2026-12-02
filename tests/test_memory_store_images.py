"""Memory-only image + edge paths."""

from __future__ import annotations

import unittest

from clipvault.autoclear import AutoClearManager
from clipvault.memory_store import MemorySensitiveStore
from clipvault.secrets import MASK_OVERRIDE_ALWAYS_SHOW, MASK_OVERRIDE_AUTO


class TestMemoryStoreImages(unittest.TestCase):
    def setUp(self):
        self.store = MemorySensitiveStore(max_items=3)

    def tearDown(self):
        self.store.clear()

    def test_add_image_and_trim(self):
        for i in range(5):
            data = bytes([i]) * 16
            self.store.add_image(data, AutoClearManager.hash_content(data), fmt="png")
        self.assertEqual(self.store.count(), 3)

    def test_invalid_override_falls_back_to_auto(self):
        e = self.store.add_text("ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12", "h1")
        out = self.store.set_mask_override(e.id, "bogus")
        self.assertEqual(out, MASK_OVERRIDE_AUTO)

    def test_set_pinned_missing_id(self):
        self.assertFalse(self.store.set_pinned("nope", True))

    def test_cycle_unknown_current_resets(self):
        e = self.store.add_text("x", "h2")
        live = self.store._find(e.id)
        live.mask_override = "weird"
        nxt = self.store.cycle_mask_override(e.id)
        self.assertIn(nxt, (MASK_OVERRIDE_AUTO, "always_mask", MASK_OVERRIDE_ALWAYS_SHOW))


if __name__ == "__main__":
    unittest.main()
