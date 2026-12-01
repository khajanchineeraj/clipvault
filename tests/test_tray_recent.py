"""Tray recent payload builder + show_everything masking."""

from __future__ import annotations

import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from clipvault.config import Config
from clipvault.crypto import CryptoManager
from clipvault.secrets import MASK_OVERRIDE_ALWAYS_MASK, SecretDetector
from clipvault.storage import ClipboardStorage
from clipvault.tray_recent import build_tray_recent_payload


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


if __name__ == "__main__":
    unittest.main()
