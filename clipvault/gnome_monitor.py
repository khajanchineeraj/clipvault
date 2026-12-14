"""Clipboard monitor for GNOME Wayland (receives captures from the Shell extension).

Mutter does not support wlr/ext-data-control. The GNOME Shell extension
``clipvault@khajanchineeraj.github.io`` observes Meta.Selection and calls
the daemon's ``capture-text`` / ``capture-image`` GTK actions. This class
tracks pause state and set/clear helpers; capture is push-based.
"""

from __future__ import annotations

import base64
import logging
import subprocess
from collections.abc import Callable

from .wl_copy import WlCopyPaster

logger = logging.getLogger(__name__)

EXTENSION_UUID = "clipvault@khajanchineeraj.github.io"


class GnomeShellClipboardMonitor:
    """Push-based monitor; content arrives via daemon GTK actions."""

    def __init__(
        self,
        on_text: Callable[[str], None] | None = None,
        on_image: Callable[[bytes, str], None] | None = None,
    ):
        self.on_text = on_text
        self.on_image = on_image
        self._paster = WlCopyPaster()
        self.last_text = None
        self.last_image_hash = None
        self.paused = False
        self._monitoring = False

    def start(self):
        self._monitoring = True
        logger.info(
            "GNOME Shell clipboard monitor ready (enable extension %s for capture on Wayland)",
            EXTENSION_UUID,
        )

    def stop(self):
        self._monitoring = False

    def set_paused(self, paused: bool):
        self.paused = paused
        if paused:
            logger.info("GNOME clipboard monitoring paused (incognito)")
        else:
            logger.info("GNOME clipboard monitoring resumed")

    def ingest_text(self, text: str, password_manager_hint: bool = False) -> bool:
        """Called from the capture-text action. Returns True if forwarded."""
        if not self._monitoring or self.paused:
            return False
        if not text or text == self.last_text:
            return False
        self.last_text = text
        if self.on_text:
            if password_manager_hint:
                self.on_text(text, password_manager_hint=True)
            else:
                self.on_text(text)
        return True

    @staticmethod
    def _image_format(data: bytes) -> str:
        """Best-effort format label from magic bytes (defaults to png)."""
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png"
        if data.startswith(b"\xff\xd8\xff"):
            return "jpeg"
        if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
            return "gif"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "webp"
        if data.lstrip().startswith(b"<svg") or data.lstrip().startswith(b"<?xml"):
            return "svg+xml"
        return "png"

    def ingest_image_b64(self, b64: str) -> bool:
        if not self._monitoring or self.paused:
            return False
        try:
            data = base64.b64decode(b64, validate=False)
        except Exception as e:
            logger.warning("Invalid capture-image payload: %s", e)
            return False
        if not data:
            return False
        image_hash = hash(data)
        if image_hash == self.last_image_hash:
            return False
        self.last_image_hash = image_hash
        if self.on_image:
            self.on_image(data, self._image_format(data))
        return True

    def set_clipboard_text(self, text: str):
        """Paste ``text``; return an owner token for auto-clear (None on failure)."""
        self.last_text = text
        return self._paster.paste_text(text)

    def owns(self, owner) -> bool:
        """Whether our paste is still on the clipboard."""
        return self._paster.owns(owner)

    def clear_if_owned(self, owner) -> str:
        """Auto-clear hook: withdraw our paste only if it is still on the clipboard."""
        return self._paster.release(owner)

    def release_all_pastes(self) -> None:
        """Panic Wipe: stop every paste we still serve or are about to publish."""
        self._paster.release_all()

    def set_clipboard_image(self, image_data: bytes):
        self.last_image_hash = hash(image_data)
        try:
            subprocess.run(
                ["wl-copy", "--type", "image/png"],
                input=image_data,
                check=True,
                timeout=5,
            )
        except Exception as e:
            logger.debug("wl-copy image set failed: %s", e)
