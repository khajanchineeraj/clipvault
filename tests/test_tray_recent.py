"""Tray recent payload builder + show_everything masking."""

from __future__ import annotations

import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from clipvault.config import Config
from clipvault.crypto import CryptoManager
from clipvault.lock import LockManager
from clipvault.memory_store import MemorySensitiveStore
from clipvault.secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    SecretDetector,
)
from clipvault.storage import ClipboardStorage
from clipvault.tray_recent import (
    build_tray_recent_payload,
    dumps_tray_recent,
    paste_allowed,
)


def _png(w=40, h=20):
    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\x11\x22\x33" * w for _ in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class TestTrayRecent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_path = Path(self.tmp.name) / "config.json"
        self.cfg = Config(config_path=self.cfg_path)
        crypto = CryptoManager()
        crypto.set_key(crypto.generate_key())
        self.storage = ClipboardStorage(crypto_manager=crypto, db_path=Path(self.tmp.name) / "h.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_recent_order_and_limit(self):
        for i in range(7):
            self.storage.add_text(f"item{i}plain")
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=None,
            secret_detector=SecretDetector(),
            config=self.cfg,
            limit=5,
        )
        self.assertEqual(len(payload["items"]), 5)
        labels = [i["label"] for i in payload["items"]]
        # Most recent first
        self.assertIn("item6plain", labels[0])

    def test_image_item_and_masking(self):
        self.storage.add_image(_png(), "png")
        self.storage.add_text("ghp_TrayRecentTokenExample000000000001")
        det = SecretDetector()
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=None,
            secret_detector=det,
            config=self.cfg,
        )
        kinds = {i["kind"] for i in payload["items"]}
        self.assertIn("image", kinds)
        self.assertIn("text", kinds)
        token_items = [i for i in payload["items"] if i["kind"] == "text"]
        self.assertTrue(any(i.get("masked") for i in token_items))

        self.cfg.set("show_everything", True)
        payload2 = build_tray_recent_payload(
            storage=self.storage,
            memory_store=None,
            secret_detector=det,
            config=self.cfg,
        )
        self.assertTrue(
            any(
                "ghp_TrayRecentToken" in i["label"]
                for i in payload2["items"]
                if i["kind"] == "text"
            )
        )

    def test_always_mask_ignored_when_show_everything(self):
        self.storage.add_text("secretish")
        hist = self.storage.get_history(limit=1)
        eid = hist[0]["id"]
        self.storage.set_mask_override(eid, MASK_OVERRIDE_ALWAYS_MASK)
        self.cfg.set("show_everything", True)
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=None,
            secret_detector=SecretDetector(),
            config=self.cfg,
        )
        self.assertTrue(any(i["label"] == "secretish" for i in payload["items"]))

    def test_tray_export_never_unmasks_always_show_secrets(self):
        """Always-show must not publish readable secret previews on D-Bus/tray."""
        token = "ghp_TrayAlwaysShowToken00000000000001"
        mem = MemorySensitiveStore()
        entry = mem.add_text(token, "h-token")
        mem.set_mask_override(entry.id, MASK_OVERRIDE_ALWAYS_SHOW)
        live = mem.get(entry.id)
        self.assertEqual(live["mask_override"], MASK_OVERRIDE_ALWAYS_SHOW)
        self.assertTrue(live["marked_sensitive"])

        det = SecretDetector()
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=mem,
            secret_detector=det,
            config=self.cfg,
        )
        text_items = [i for i in payload["items"] if i["kind"] == "text"]
        self.assertTrue(text_items)
        for item in text_items:
            self.assertTrue(item["masked"], item)
            self.assertNotIn("ghp_", item["label"])
            self.assertIn("Hidden", item["label"])
        # Serialize like the Gio action does — still no plaintext token.
        raw = dumps_tray_recent(payload)
        self.assertNotIn(token, raw)
        self.assertNotIn("ghp_TrayAlwaysShow", raw)

    def test_always_show_text_masked_in_tray_with_auto_mask_off(self):
        """Only Show everything may export readable text, even with auto-mask off."""
        self.cfg.set("auto_mask_secrets", False)
        self.storage.add_text("tray-plain-always-show", mask_override=MASK_OVERRIDE_ALWAYS_SHOW)
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=None,
            secret_detector=SecretDetector(),
            config=self.cfg,
        )
        texts = [i for i in payload["items"] if i["kind"] == "text"]
        self.assertEqual(len(texts), 1)
        self.assertTrue(texts[0]["masked"])
        self.assertNotIn("tray-plain-always-show", dumps_tray_recent(payload))

    def test_memory_secret_stays_masked_after_always_show_cycle(self):
        """Always-show then Auto must not leave a memory secret readable on D-Bus."""
        self.cfg.set("auto_mask_secrets", False)
        mem = MemorySensitiveStore()
        entry = mem.add_text("mem-secret-cycle-value", "h-cycle")
        mem.set_mask_override(entry.id, MASK_OVERRIDE_ALWAYS_SHOW)
        mem.set_mask_override(entry.id, MASK_OVERRIDE_AUTO)
        payload = build_tray_recent_payload(
            storage=None,
            memory_store=mem,
            secret_detector=SecretDetector(),
            config=self.cfg,
        )
        self.assertTrue(payload["items"][0]["masked"])
        self.assertNotIn("mem-secret-cycle-value", dumps_tray_recent(payload))

    def test_disk_marker_survives_always_show_cycle(self):
        """A stored sensitive marker is a classification, not a display flag."""
        self.cfg.set("auto_mask_secrets", False)
        self.storage.add_text("disk-secret-cycle-value", marked_sensitive=True)
        eid = self.storage.get_history(limit=1)[0]["id"]
        self.storage.set_mask_override(eid, MASK_OVERRIDE_ALWAYS_SHOW)
        self.storage.set_mask_override(eid, MASK_OVERRIDE_AUTO)
        self.assertTrue(self.storage.get_history(limit=1)[0]["marked_sensitive"])
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=None,
            secret_detector=SecretDetector(),
            config=self.cfg,
        )
        self.assertTrue(payload["items"][0]["masked"])

    def test_tray_export_masks_memory_image_on_always_show(self):
        mem = MemorySensitiveStore()
        img = mem.add_image(_png(), "h-img", fmt="png")
        mem.set_mask_override(img.id, MASK_OVERRIDE_ALWAYS_SHOW)
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=mem,
            secret_detector=SecretDetector(),
            config=self.cfg,
        )
        images = [i for i in payload["items"] if i["kind"] == "image"]
        self.assertTrue(images)
        for item in images:
            self.assertTrue(item["masked"], item)
            self.assertNotIn("thumb_b64", item)

    def test_remask_and_delete_refresh_export_state(self):
        """After remask/delete, a rebuilt payload must drop prior readable state."""
        mem = MemorySensitiveStore()
        det = SecretDetector()
        token = "sk_live_tray_refresh_token_00000001"
        entry = mem.add_text(token, "h-sk")
        # Simulate a buggy prior export that somehow had plaintext (assert rebuild
        # from store never reintroduces it once remasked).
        mem.set_mask_override(entry.id, MASK_OVERRIDE_ALWAYS_SHOW)
        mid = entry.id
        mem.set_mask_override(mid, MASK_OVERRIDE_ALWAYS_MASK)
        payload = build_tray_recent_payload(
            storage=self.storage,
            memory_store=mem,
            secret_detector=det,
            config=self.cfg,
        )
        raw = dumps_tray_recent(payload)
        self.assertNotIn(token, raw)
        self.assertTrue(all(i.get("masked") for i in payload["items"] if i["kind"] == "text"))

        mem.remove(mid)
        payload2 = build_tray_recent_payload(
            storage=self.storage,
            memory_store=mem,
            secret_detector=det,
            config=self.cfg,
        )
        refs = [i["id"] for i in payload2["items"]]
        self.assertNotIn(f"m:{mid}", refs)
        self.assertNotIn(token, dumps_tray_recent(payload2))


class TestTrayAfterLock(unittest.TestCase):
    """CV-25: a locked app exports no clips to the tray and refuses tray pastes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cfg = Config(config_path=self.dir / "config.json")
        crypto = CryptoManager()
        crypto.set_key(crypto.generate_key())
        self.storage = ClipboardStorage(crypto_manager=crypto, db_path=self.dir / "h.db")
        self.storage.add_text("visible-before-lock")
        self.lm = LockManager(config_dir=self.dir)
        self.lm.enable_lock(use_system_auth=False, pin="1234")
        self.lm.unlock("1234")
        self.snapshots = []
        self.lm.add_listener(lambda: self.snapshots.append(self._payload()))

    def tearDown(self):
        self.tmp.cleanup()

    def _payload(self):
        return build_tray_recent_payload(
            storage=self.storage,
            memory_store=None,
            secret_detector=SecretDetector(),
            config=self.cfg,
            lock_mgr=self.lm,
        )

    def test_snapshot_is_empty_after_lock_and_refilled_after_unlock(self):
        self.lm.lock()
        self.lm.unlock("1234")
        locked, unlocked = self.snapshots
        self.assertTrue(locked["locked"])
        self.assertEqual(locked["items"], [])
        self.assertFalse(unlocked["locked"])
        self.assertEqual([i["label"] for i in unlocked["items"]], ["visible-before-lock"])

    def test_idle_auto_lock_empties_the_snapshot(self):
        self.lm.auto_lock_minutes = 1
        self.lm.last_unlock_time = time.time() - 61
        self.lm.check_auto_lock()
        self.assertEqual(len(self.snapshots), 1)
        self.assertEqual(self.snapshots[0]["items"], [])

    def test_paste_allowed_while_unlocked(self):
        self.assertTrue(paste_allowed(self.lm))

    def test_paste_refused_while_locked(self):
        self.lm.lock()
        self.assertFalse(paste_allowed(self.lm))

    def test_paste_applies_a_due_auto_lock_first(self):
        self.lm.auto_lock_minutes = 1
        self.lm.last_unlock_time = time.time() - 61
        self.assertFalse(paste_allowed(self.lm))
        self.assertTrue(self.lm.is_locked)

    def test_paste_allowed_with_the_lock_off_or_no_lock_manager(self):
        self.assertTrue(paste_allowed(None))
        self.lm.disable_lock("1234")
        self.lm.is_locked = True  # stale flag; the lock is off, so it does not count
        self.assertTrue(paste_allowed(self.lm))


if __name__ == "__main__":
    unittest.main()
