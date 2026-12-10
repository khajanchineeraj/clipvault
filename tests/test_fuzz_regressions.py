"""Regression tests for bugs found / guarded by Atheris fuzz targets."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import types
import unittest
import zlib
from pathlib import Path
from unittest import mock

from clipvault.config import Config
from clipvault.crypto import CryptoManager
from clipvault.image_preview import MAX_DECODE_DIMENSION, load_scaled_texture
from clipvault.secrets import SecretDetector
from clipvault.storage import ClipboardStorage


def _png_ihdr_only(width: int, height: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IEND", b"")
    )


class TestCryptoFuzzGuards(unittest.TestCase):
    def test_decrypt_text_non_utf8_raises_value_error(self):
        c = CryptoManager()
        c.set_key(c.generate_key())
        # Valid GCM blob of non-UTF8 bytes
        blob = c.encrypt(b"\xff\xfe\x00\x01")
        with self.assertRaises(ValueError):
            c.decrypt_text(blob)

    def test_corrupt_history_row_skipped(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        crypto = CryptoManager()
        crypto.set_key(crypto.generate_key())
        db = Path(tmp.name) / "h.db"
        storage = ClipboardStorage(db_path=db, crypto_manager=crypto, max_history=20)
        storage.add_text("good")
        import sqlite3

        conn = sqlite3.connect(str(db))
        conn.execute(
            "INSERT INTO clipboard_history (content_type, encrypted_content, content_hash, timestamp) "
            "VALUES ('text', ?, 'bad', datetime('now'))",
            (b"\x00" * 5,),
        )
        conn.commit()
        conn.close()
        hist = storage.get_history()
        self.assertTrue(any(e.get("text") == "good" for e in hist))
        self.assertFalse(any(e.get("text") is None and e.get("type") == "text" for e in hist))


class TestImageFuzzGuards(unittest.TestCase):
    def test_huge_png_dimensions_rejected(self):
        # Needs Gdk; skip if unavailable
        try:
            import gi

            gi.require_version("Gdk", "4.0")
            gi.require_version("GdkPixbuf", "2.0")
        except Exception:
            self.skipTest("Gdk/GdkPixbuf unavailable")
        data = _png_ihdr_only(MAX_DECODE_DIMENSION + 1, MAX_DECODE_DIMENSION + 1)
        self.assertIsNone(load_scaled_texture(data))

    def test_empty_and_junk(self):
        self.assertIsNone(load_scaled_texture(b""))
        self.assertIsNone(load_scaled_texture(b"\xff\xd8\xff\x00notajpeg"))


class TestConfigFuzzGuards(unittest.TestCase):
    def test_bad_types_coerced(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "config.json"
        path.write_text(
            json.dumps(
                {
                    "max_history": "nope",
                    "ignored_apps": "OnlyOne",
                    "auto_clear_seconds": "30",
                    "auto_mask_secrets": "yes",
                    "incognito_duration_minutes": "x",
                }
            ),
            encoding="utf-8",
        )
        cfg = Config(config_path=path)
        self.assertIsInstance(cfg.max_history, int)
        self.assertGreaterEqual(cfg.max_history, 1)
        self.assertEqual(cfg.ignored_apps, ["OnlyOne"])
        self.assertEqual(cfg.auto_clear_seconds, 30)
        self.assertTrue(cfg.auto_mask_secrets)
        self.assertIsNone(cfg.incognito_duration_minutes)

    def test_non_object_json_uses_defaults(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "config.json"
        path.write_text("[1,2,3]", encoding="utf-8")
        cfg = Config(config_path=path)
        self.assertEqual(cfg.max_history, 1000)


class TestSecretsFuzzGuards(unittest.TestCase):
    def test_show_everything_never_masks(self):
        d = SecretDetector(dictionary_words=frozenset(), path_names=frozenset())
        self.assertFalse(
            d.should_mask_in_ui(
                "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345",
                True,
                True,
                mask_override="always_mask",
                show_everything=True,
            )
        )


class TestImageFormatFuzzGuard(unittest.TestCase):
    # fuzz_image: glycin-jxl spins forever on the JPEG XL header ff0a0800fe.
    def test_unsupported_format_never_reaches_decoder(self):
        """JPEG XL (and unknown bytes) must be refused before GdkPixbuf is touched."""
        # Stand-in decoder: records the call instead of spinning like glycin-jxl.
        loader_cls = mock.Mock(side_effect=RuntimeError("stand-in decoder was called"))
        fake_repo = types.SimpleNamespace(
            Gdk=mock.Mock(), GdkPixbuf=mock.Mock(PixbufLoader=loader_cls)
        )
        fake_gi = types.SimpleNamespace(require_version=mock.Mock(), repository=fake_repo)
        with mock.patch.dict(sys.modules, {"gi": fake_gi, "gi.repository": fake_repo}):
            for data in (bytes.fromhex("ff0a0800fe"), b"\x00\x01\x02\x03 not an image"):
                with self.subTest(data=data[:8]):
                    with self.assertLogs("clipvault.image_preview", "WARNING") as logs:
                        self.assertIsNone(load_scaled_texture(data))
                    self.assertIn("unsupported image format", logs.output[0])
        loader_cls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
