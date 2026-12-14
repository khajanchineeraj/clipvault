"""Clipboard monitoring service."""

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
import logging
import threading
from collections.abc import Callable

from gi.repository import Gdk, GdkPixbuf, GLib

from .autoclear import OWNED_CLEARED, OWNED_LOST

logger = logging.getLogger(__name__)


# How long the auto-clear timer thread waits for the GTK main loop (CV-28).
MAIN_LOOP_WAIT_SECONDS = 2.0


class MainLoopTimeout(TimeoutError):
    """The GTK main loop did not start a queued clipboard call in time."""


class _QueuedCall:
    """A main-loop call that is cancelled for good if it has not started by the deadline.

    Without this, a clear queued by auto-clear could run later, after the
    caller gave up, and wipe a copy made in the meantime.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._started = False
        self._expired = False

    def start(self) -> bool:
        """Main loop: True if the call may run (it has not expired)."""
        with self._lock:
            if self._expired:
                return False
            self._started = True
            return True

    def expire(self) -> bool:
        """Caller: cancel the call; False if it already started."""
        with self._lock:
            if self._started:
                return False
            self._expired = True
            return True


def call_on_main_loop(fn: Callable, timeout: float = MAIN_LOOP_WAIT_SECONDS):
    """Run ``fn`` on the GLib main loop and return its result.

    GTK clipboard calls must run on the main thread, but auto-clear fires on a
    timer thread. Raises MainLoopTimeout if the main loop does not start ``fn``
    in time; ``fn`` then never runs. On the main thread itself ``fn`` runs directly.
    """
    if threading.current_thread() is threading.main_thread():
        return fn()
    done = threading.Event()
    box: dict = {}
    call = _QueuedCall()

    def run():
        if not call.start():
            return False
        try:
            box["value"] = fn()
        except Exception as e:
            box["error"] = e
        finally:
            done.set()
        return False

    GLib.idle_add(run)
    if not done.wait(timeout):
        if call.expire():
            logger.warning("Clipboard call timed out waiting for the main loop")
            raise MainLoopTimeout("the main loop did not run the clipboard call in time")
        done.wait()  # it is running on the main loop now; a GTK call is short
    if "error" in box:
        raise box["error"]
    return box.get("value")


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
        # Bumped on local paste-back so in-flight async reads from a previous
        # clipboard owner are ignored (avoids races with xclip/wl-copy).
        self._clipboard_gen = 0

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
        gen = self._clipboard_gen
        # Prefer image MIME when present so PNG is not ingested as text
        # (GDK/X11 can sometimes synthesize a text offer for image/png).
        if self._has_image_offer(clipboard) and not pm_hint:
            clipboard.read_texture_async(None, lambda c, r: self._on_texture_read(c, r, gen))
            return

        # Password-manager offers are captured (masked), not skipped, unless
        # the caller sets skip_password_managers on the monitor.
        if pm_hint and getattr(self, "skip_password_managers", False):
            logger.info("Skipping password manager content (user preference)")
            return

        self._pending_pm_hint = pm_hint
        clipboard.read_text_async(None, lambda c, r: self._on_text_read(c, r, gen))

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

    def _on_text_read(self, clipboard, result, gen: int | None = None):
        """Handle text read result."""
        if gen is not None and gen != self._clipboard_gen:
            return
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
        clipboard.read_texture_async(
            None, lambda c, r: self._on_texture_read(c, r, self._clipboard_gen)
        )

    def _on_texture_read(self, clipboard, result, gen: int | None = None):
        """Handle texture/image read result."""
        if gen is not None and gen != self._clipboard_gen:
            return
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

        # Invalidate in-flight reads from the previous owner before we paste back.
        self._clipboard_gen += 1
        self.last_text = text
        provider = Gdk.ContentProvider.new_for_value(text)
        self.clipboard.set_content(provider)
        logger.debug("Clipboard text set (%d chars)", len(text))
        # Owner token for auto-clear: the clipboard holds our paste while
        # get_content() still returns this provider (CV-28).
        return provider

    def clear_if_owned(self, owner) -> str | None:
        """Auto-clear hook: clear only while the clipboard still holds our paste."""

        def check_and_clear():
            if not self.clipboard or self.clipboard.get_content() is not owner:
                return OWNED_LOST
            self.set_clipboard_text("")
            return OWNED_CLEARED

        return call_on_main_loop(check_and_clear)

    def read_text_blocking(self, timeout: float = MAIN_LOOP_WAIT_SECONDS) -> str | None:
        """Read the clipboard text from a non-main thread (None if unreadable).

        Used by auto-clear on X11, where no ``wl-paste`` exists (CV-28). Returns
        None on the main thread, which must never block on its own loop.
        """
        if not self.clipboard or threading.current_thread() is threading.main_thread():
            return None
        done = threading.Event()
        box: dict = {}

        def on_read(clipboard, result):
            try:
                box["text"] = clipboard.read_text_finish(result)
            except Exception as e:
                logger.debug("Clipboard read for auto-clear failed: %s", e)
            finally:
                done.set()

        def start():
            try:
                self.clipboard.read_text_async(None, on_read)
            except Exception as e:
                logger.debug("Clipboard read for auto-clear failed: %s", e)
                done.set()
            return False

        call = _QueuedCall()

        def start_once():
            return start() if call.start() else False

        GLib.idle_add(start_once)
        if not done.wait(timeout):
            # Not started yet: it never will. Started: the reply is late; give up.
            call.expire()
            return None
        return box.get("text")

    def clear_clipboard_blocking(self, timeout: float = MAIN_LOOP_WAIT_SECONDS) -> None:
        """Clear the clipboard from a non-main thread via the main loop.

        Raises MainLoopTimeout if the main loop does not run the clear in time,
        so auto-clear does not report a clear that never happened.
        """
        call_on_main_loop(lambda: self.set_clipboard_text(""), timeout=timeout)

    def owns(self, owner) -> bool:
        """Whether the clipboard still holds our paste (main loop only)."""
        return bool(self.clipboard) and self.clipboard.get_content() is owner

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
                texture = Gdk.Texture.new_for_pixbuf(pixbuf)
                # Hash the same PNG encoding the capture path uses so paste-back
                # echo is suppressed; hashing the input file bytes can mismatch
                # save_to_png_bytes() output and either re-ingest or race.
                gbytes = texture.save_to_png_bytes()
                encoded = bytes(gbytes.get_data()) if gbytes is not None else b""
                self.last_image_hash = hash(encoded) if encoded else hash(image_data)
                # Invalidate in-flight async reads (e.g. from a concurrent xclip
                # owner-change) before replacing clipboard content.
                self._clipboard_gen += 1
                self.clipboard.set_content(Gdk.ContentProvider.new_for_value(texture))
                logger.debug(f"Set clipboard to image: {len(image_data)} bytes")

        except Exception as e:
            logger.error(f"Failed to set clipboard image: {e}")
