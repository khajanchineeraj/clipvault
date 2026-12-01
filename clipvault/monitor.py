"""Clipboard monitoring service."""

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
import logging
from collections.abc import Callable

from gi.repository import Gdk, GdkPixbuf

logger = logging.getLogger(__name__)


class ClipboardMonitor:
    """Monitors system clipboard for changes."""

    def __init__(
        self,
        on_text: Callable[[str], None] | None = None,
        on_image: Callable[[bytes, str], None] | None = None,
        paused: bool = False,
    ):
        """Initialize clipboard monitor.

        Args:
            on_text: Callback for text content changes
            on_image: Callback for image content changes (data, format)
            paused: Start in paused/incognito mode
        """
        self.on_text = on_text
        self.on_image = on_image
        self.last_text = None
        self.last_image_hash = None
        self.clipboard = None
        self.display = None
        self._monitoring = False
        self.paused = paused
        self.skip_password_managers = False
        self._pending_pm_hint = False

        # MIME types that indicate sensitive content (password managers)
        self.sensitive_mime_types = {
            "x-kde-passwordManagerHint",
            "x-kde-password",
            "chromium/x-password",
            "application/x-kde-passwordManagerHint",
        }

    def start(self):
        """Start monitoring clipboard."""
        if self._monitoring:
            return

        try:
            self.display = Gdk.Display.get_default()
            if not self.display:
                logger.error("No default display found")
                return

            self.clipboard = self.display.get_clipboard()
            if not self.clipboard:
                logger.error("No clipboard found")
                return

            self._monitoring = True
            self.clipboard.connect("changed", self._on_clipboard_changed)
            logger.info("Clipboard monitoring started")

        except Exception as e:
            logger.error(f"Failed to start clipboard monitoring: {e}")

    def stop(self):
        """Stop monitoring clipboard."""
        self._monitoring = False
        logger.info("Clipboard monitoring stopped")

    def _on_clipboard_changed(self, clipboard):
        """Handle clipboard change event."""
        if not self._monitoring or self.paused:
            return

        pm_hint = self._has_password_hint(clipboard)
        # Prefer image MIME when present so PNG is not ingested as text
        # (GDK/X11 can sometimes synthesize a text offer for image/png).
        if self._has_image_offer(clipboard) and not pm_hint:
            clipboard.read_texture_async(None, self._on_texture_read)
            return

        # Password-manager offers are captured (masked), not skipped, unless
        # the caller sets skip_password_managers on the monitor.
        if pm_hint and getattr(self, "skip_password_managers", False):
            logger.info("Skipping password manager content (user preference)")
            return

        self._pending_pm_hint = pm_hint
        clipboard.read_text_async(None, self._on_text_read)

    def _has_image_offer(self, clipboard) -> bool:
        """True if the clipboard advertises an image MIME type."""
        try:
            formats = clipboard.get_formats()
            if not formats:
                return False
            mime_types = formats.get_mime_types() or []
            return any(m.startswith("image/") or m in ("pixbuf", "texture") for m in mime_types)
        except Exception as e:
            logger.debug(f"Could not check image MIME types: {e}")
            return False

    def _has_password_hint(self, clipboard) -> bool:
        """Check if clipboard has password manager hints.

        Returns:
            True if sensitive MIME types are present
        """
        try:
            formats = clipboard.get_formats()
            if formats:
                mime_types = formats.get_mime_types()
                if mime_types:
                    for mime in mime_types:
                        if any(hint in mime for hint in self.sensitive_mime_types):
                            return True
        except Exception as e:
            logger.debug(f"Could not check MIME types: {e}")

        return False

    def set_paused(self, paused: bool):
        """Set pause/incognito mode.

        Args:
            paused: True to pause monitoring, False to resume
        """
        self.paused = paused
        if paused:
            logger.info("Clipboard monitoring paused (incognito mode)")
        else:
            logger.info("Clipboard monitoring resumed")

    @staticmethod
    def _looks_like_binary_text(text: str) -> bool:
        """Reject PNG/NUL-heavy payloads that should be image captures."""
        if not text:
            return False
        if text.startswith("\x89PNG") or text.startswith("PNG\r\n"):
            return True
        sample = text[:256]
        if "\x00" in sample:
            return True
        # High ratio of non-text bytes after latin-1 round-trip heuristics
        non_text = sum(1 for ch in sample if ord(ch) < 9 or (13 < ord(ch) < 32))
        return non_text > max(8, len(sample) // 8)

    def _on_text_read(self, clipboard, result):
        """Handle text read result."""
        try:
            text = clipboard.read_text_finish(result)

            if text and text != self.last_text:
                if self._looks_like_binary_text(text):
                    logger.debug("Ignoring binary-looking clipboard text; trying image")
                else:
                    self.last_text = text
                    if self.on_text:
                        hint = bool(getattr(self, "_pending_pm_hint", False))
                        self._pending_pm_hint = False
                        if hint:
                            logger.info("Captured password-manager clipboard offer")
                            self.on_text(text, password_manager_hint=True)
                        else:
                            self.on_text(text)
                    logger.debug("Text clipboard change detected")
                    return

        except Exception as e:
            logger.debug(f"No text content or error: {e}")

        # If no usable text, check for image
        clipboard.read_texture_async(None, self._on_texture_read)

    def _on_texture_read(self, clipboard, result):
        """Handle texture/image read result."""
        try:
            texture = clipboard.read_texture_finish(result)

            if texture:
                # Gdk.Texture.download() needs a writable buffer + stride; prefer
                # save_to_png_bytes() which is the supported GTK4 path.
                gbytes = texture.save_to_png_bytes()
                buffer = bytes(gbytes.get_data()) if gbytes is not None else b""

                if buffer:
                    image_hash = hash(buffer)
                    if image_hash != self.last_image_hash:
                        self.last_image_hash = image_hash
                        if self.on_image:
                            self.on_image(buffer, "png")
                        logger.debug(f"Image captured: {len(buffer)} bytes")

        except Exception as e:
            logger.debug(f"No image content or error: {e}")

    def set_clipboard_text(self, text: str):
        """Set clipboard to text content.

        Args:
            text: Text to set
        """
        if not self.clipboard:
            return

        self.last_text = text
        self.clipboard.set_content(Gdk.ContentProvider.new_for_value(text))
        logger.debug("Clipboard text set (%d chars)", len(text))

    def set_clipboard_image(self, image_data: bytes):
        """Set clipboard to image content.

        Args:
            image_data: PNG image bytes
        """
        if not self.clipboard:
            return

        try:
            # Load image from bytes
            loader = GdkPixbuf.PixbufLoader.new_with_type("png")
            loader.write(image_data)
            loader.close()
            pixbuf = loader.get_pixbuf()

            if pixbuf:
                # Create texture from pixbuf
                from gi.repository import Gdk

                texture = Gdk.Texture.new_for_pixbuf(pixbuf)

                self.last_image_hash = hash(image_data)
                self.clipboard.set_content(Gdk.ContentProvider.new_for_value(texture))
                logger.debug(f"Set clipboard to image: {len(image_data)} bytes")

        except Exception as e:
            logger.error(f"Failed to set clipboard image: {e}")
