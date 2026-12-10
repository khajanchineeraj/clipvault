"""In-memory image thumbnails for the history UI.

Decodes clipboard image bytes with GdkPixbuf (no temp files). Thumbnails are
scaled during decode when possible so large screenshots stay cheap. Nothing
here writes plaintext image bytes to disk or cache.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Row thumbnail max edge (px); popover preview max edge (px)
ROW_THUMB_MAX = 72
POPOVER_PREVIEW_MAX = 360
# Refuse to decode images that claim absurd dimensions (DoS / OOM guard).
MAX_DECODE_DIMENSION = 16384
MAX_DECODE_PIXELS = 4096 * 4096
MAX_INPUT_BYTES = 32 * 1024 * 1024

# Magic-byte prefixes of the formats ClipVault captures (as labelled by
# gnome_monitor._image_format). Anything else never reaches GdkPixbuf: its
# system decoders sniff the content themselves, and some hang on tiny crafted
# input (glycin-jxl spins forever on the 5-byte JPEG XL header ff0a0800fe).
_RASTER_MAGIC = (
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"\xff\xd8\xff",  # JPEG
    b"GIF87a",
    b"GIF89a",
)
_SVG_MAGIC = (b"<svg", b"<?xml", b"<!DOCTYPE", b"<!--")


@dataclass(frozen=True)
class ImageTexture:
    """Decoded texture kept only in process memory."""

    texture: object  # Gdk.Texture
    width: int
    height: int
    full_width: int
    full_height: int


def _scale_to_max(width: int, height: int, max_edge: int) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        return 1, 1
    longest = max(width, height)
    if longest <= max_edge:
        return width, height
    scale = max_edge / float(longest)
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def is_supported_image(data: bytes) -> bool:
    """True if *data* starts like PNG, JPEG, GIF, WebP or SVG."""
    if data.startswith(_RASTER_MAGIC):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    # XML allows a UTF-8 byte-order mark before the first tag.
    return data[:256].removeprefix(b"\xef\xbb\xbf").lstrip().startswith(_SVG_MAGIC)


def load_scaled_texture(image_data: bytes, max_edge: int = ROW_THUMB_MAX) -> ImageTexture | None:
    """Decode *image_data* in memory and return a scaled Gdk.Texture.

    Uses PixbufLoader size-prepared to avoid full-resolution decode when the
    loader supports it. Never writes to the filesystem.
    """
    if not image_data:
        return None
    if len(image_data) > MAX_INPUT_BYTES:
        logger.warning("Image preview skipped: input too large (%d bytes)", len(image_data))
        return None
    if not is_supported_image(image_data):
        logger.warning("Image preview skipped: unsupported image format")
        return None
    try:
        import gi

        gi.require_version("Gdk", "4.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf

        full_w = full_h = 0
        rejected = False

        def _dims_ok(width: int, height: int) -> bool:
            if width <= 0 or height <= 0:
                return False
            if width > MAX_DECODE_DIMENSION or height > MAX_DECODE_DIMENSION:
                return False
            return width * height <= MAX_DECODE_PIXELS

        def on_size_prepared(loader, width, height):
            nonlocal full_w, full_h, rejected
            full_w, full_h = int(width), int(height)
            if not _dims_ok(full_w, full_h):
                rejected = True
                # Scale to 1x1 so the loader does not allocate a giant buffer
                loader.set_size(1, 1)
                return
            tw, th = _scale_to_max(full_w, full_h, max_edge)
            if (tw, th) != (full_w, full_h):
                loader.set_size(tw, th)

        loader = GdkPixbuf.PixbufLoader()
        loader.connect("size-prepared", on_size_prepared)
        try:
            loader.write(image_data)
            loader.close()
        except Exception:
            if rejected:
                return None
            # Some formats dislike incremental size-prepared; retry plain load + scale
            loader = GdkPixbuf.PixbufLoader()

            def on_size_retry(loader2, width, height):
                nonlocal full_w, full_h, rejected
                full_w, full_h = int(width), int(height)
                if not _dims_ok(full_w, full_h):
                    rejected = True
                    loader2.set_size(1, 1)
                    return
                tw, th = _scale_to_max(full_w, full_h, max_edge)
                if (tw, th) != (full_w, full_h):
                    loader2.set_size(tw, th)

            loader.connect("size-prepared", on_size_retry)
            try:
                loader.write(image_data)
                loader.close()
            except Exception:
                return None

        if rejected:
            logger.warning("Image preview skipped: dimensions %sx%s exceed limits", full_w, full_h)
            return None

        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return None
        if full_w <= 0 or full_h <= 0:
            full_w, full_h = pixbuf.get_width(), pixbuf.get_height()
        if not _dims_ok(full_w, full_h):
            logger.warning("Image preview skipped: dimensions %sx%s exceed limits", full_w, full_h)
            return None

        tw, th = pixbuf.get_width(), pixbuf.get_height()
        # If loader ignored set_size, scale explicitly
        want_w, want_h = _scale_to_max(full_w, full_h, max_edge)
        if (tw, th) != (want_w, want_h) and (full_w > max_edge or full_h > max_edge):
            pixbuf = pixbuf.scale_simple(want_w, want_h, GdkPixbuf.InterpType.BILINEAR)
            tw, th = want_w, want_h

        texture = Gdk.Texture.new_for_pixbuf(pixbuf)
        return ImageTexture(
            texture=texture,
            width=tw,
            height=th,
            full_width=full_w,
            full_height=full_h,
        )
    except Exception as e:
        logger.warning("Failed to decode image preview in memory: %s", e)
        return None


def make_picture(texture: object, *, width: int, height: int, css_class: str | None = None):
    """Build a Gtk.Picture showing *texture* at the given pixel size."""
    from gi.repository import Gtk

    picture = Gtk.Picture.new_for_paintable(texture)
    picture.set_can_shrink(True)
    picture.set_content_fit(Gtk.ContentFit.CONTAIN)
    picture.set_size_request(width, height)
    if css_class:
        picture.add_css_class(css_class)
    return picture
