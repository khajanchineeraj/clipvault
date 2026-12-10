"""In-memory image thumbnail helpers (no disk writes)."""

from __future__ import annotations

import struct
import unittest
import zlib
from pathlib import Path

from clipvault.image_preview import (
    ROW_THUMB_MAX,
    _scale_to_max,
    is_supported_image,
    load_scaled_texture,
)

# Fuzz-found input: the system JPEG XL decoder (glycin-jxl) spins forever on it.
JXL_HANG = bytes.fromhex("ff0a0800fe")


def _png(width: int, height: int, rgb=(0x20, 0xA0, 0xE0)) -> bytes:
    """Minimal RGB PNG."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b""
    for _y in range(height):
        raw += b"\x00" + bytes(rgb) * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


class TestImagePreview(unittest.TestCase):
    def test_scale_to_max_keeps_aspect(self):
        self.assertEqual(_scale_to_max(200, 100, 50), (50, 25))
        self.assertEqual(_scale_to_max(40, 30, 100), (40, 30))

    def test_load_scaled_texture_in_memory(self):
        try:
            import gi

            gi.require_version("Gdk", "4.0")
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gdk, Gtk
        except Exception as e:
            self.skipTest(f"EXPLICIT: GTK/Gdk unavailable: {e}")

        init = Gtk.init_check()
        ok = init[0] if isinstance(init, tuple) else bool(init)
        # init_check() is True without a display on GTK >= 4.14; require both.
        if not ok or Gdk.Display.get_default() is None:
            self.skipTest("EXPLICIT: no Gdk display for Texture")

        png = _png(320, 160)
        before_tmp = (
            {p.name for p in Path("/tmp").glob("clipvault*")} if Path("/tmp").exists() else set()
        )
        loaded = load_scaled_texture(png, max_edge=ROW_THUMB_MAX)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertLessEqual(max(loaded.width, loaded.height), ROW_THUMB_MAX)
        self.assertEqual(loaded.full_width, 320)
        self.assertEqual(loaded.full_height, 160)
        self.assertAlmostEqual(loaded.width / loaded.height, 2.0, places=1)
        self.assertTrue(isinstance(loaded.texture, Gdk.Texture))
        after_tmp = (
            {p.name for p in Path("/tmp").glob("clipvault*")} if Path("/tmp").exists() else set()
        )
        self.assertEqual(before_tmp, after_tmp)

    def test_load_rejects_empty(self):
        self.assertIsNone(load_scaled_texture(b""))

    def test_is_supported_image_magic(self):
        supported = {
            "png": _png(1, 1),
            "jpeg": b"\xff\xd8\xff\xe0" + b"\x00" * 8,
            "gif87a": b"GIF87a" + b"\x00" * 8,
            "gif89a": b"GIF89a" + b"\x00" * 8,
            "webp": b"RIFF\x00\x00\x00\x00WEBPVP8 ",
            "svg": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
            "svg-leading-space": b"\n  <?xml version='1.0'?><svg/>",
            "svg-utf8-bom": b"\xef\xbb\xbf<?xml version='1.0'?><svg/>",
            "svg-doctype": b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "x"><svg/>',
            "svg-comment": b"<!-- Inkscape --><svg/>",
        }
        for name, data in supported.items():
            with self.subTest(name):
                self.assertTrue(is_supported_image(data))
        unsupported = {
            "jxl-codestream": JXL_HANG,
            "jxl-container": b"\x00\x00\x00\x0cJXL \r\n\x87\n",
            "riff-not-webp": b"RIFF\x00\x00\x00\x00WAVEfmt ",
            "riff-short": b"RIFF\x00\x00\x00\x00WEB",
            "svg-after-256-bytes": b" " * 256 + b"<svg/>",
            "bmp": b"BM" + b"\x00" * 12,
            "empty": b"",
        }
        for name, data in unsupported.items():
            with self.subTest(name):
                self.assertFalse(is_supported_image(data))


if __name__ == "__main__":
    unittest.main()
