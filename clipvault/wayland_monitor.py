"""Wayland clipboard monitoring using wl-clipboard."""

import contextlib
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable

from .wl_copy import WlCopyPaster

logger = logging.getLogger(__name__)

# Sentinel printed by the --watch helper so we know to re-fetch full content.
_WATCH_MARK = b"CLIPVAULT_CLIPBOARD_CHANGED\n"


class WaylandClipboardMonitor:
    """Monitors clipboard on Wayland using wl-paste --watch."""

    def __init__(
        self,
        on_text: Callable[[str], None] | None = None,
        on_image: Callable[[bytes, str], None] | None = None,
    ):
        """Initialize Wayland clipboard monitor.

        Args:
            on_text: Callback for text content changes
            on_image: Callback for image content changes (data, format)
        """
        self.on_text = on_text
        self.on_image = on_image
        self.last_text = None
        self.last_image_hash = None
        self._paster = WlCopyPaster()
        self._monitoring = False
        self._text_process = None
        self._image_process = None
        self._text_thread = None
        self._image_thread = None
        self.paused = False
        self.skip_password_managers = False

    def start(self):
        """Start monitoring clipboard."""
        if self._monitoring:
            return

        # Check if wl-paste is available
        if not self._check_wl_paste():
            raise RuntimeError("wl-paste not found. Install wl-clipboard package.")

        self._monitoring = True

        # Start text monitoring thread
        self._text_thread = threading.Thread(target=self._monitor_text, daemon=True)
        self._text_thread.start()

        # Start image monitoring thread
        self._image_thread = threading.Thread(target=self._monitor_image, daemon=True)
        self._image_thread.start()

        logger.info("Wayland clipboard monitoring started")

    def stop(self):
        """Stop monitoring clipboard."""
        self._monitoring = False

        # Stop processes
        for proc_attr in ("_text_process", "_image_process"):
            proc = getattr(self, proc_attr)
            if proc:
                with contextlib.suppress(Exception):
                    proc.terminate()
                    proc.wait(timeout=2)

        logger.info("Wayland clipboard monitoring stopped")

    def _check_wl_paste(self) -> bool:
        """Check if wl-paste is available."""
        try:
            subprocess.run(["wl-paste", "--version"], capture_output=True, check=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False

    def _spawn_watch(self, extra_args: list[str]) -> subprocess.Popen:
        """Spawn ``wl-paste --watch`` that prints a mark on each change.

        Fetching content in a separate ``wl-paste`` call preserves multiline
        text and avoids treating PNG bytes as line-oriented data.
        """
        # printf is more portable than echo for a fixed marker.
        cmd = [
            "wl-paste",
            *extra_args,
            "--watch",
            "printf",
            "CLIPVAULT_CLIPBOARD_CHANGED\n",
        ]
        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def _monitor_text(self):
        """Monitor text clipboard changes using wl-paste --watch."""
        while self._monitoring:
            try:
                self._text_process = self._spawn_watch([])
                assert self._text_process.stdout is not None
                for line in self._text_process.stdout:
                    if not self._monitoring:
                        break
                    if self.paused:
                        continue
                    if line != _WATCH_MARK:
                        continue
                    self._fetch_text()
            except Exception as e:
                logger.error(f"Text monitoring error: {e}")
                if self._monitoring:
                    time.sleep(1)

    def _clipboard_has_pm_hint(self) -> bool:
        """True if wl-paste --list-types includes a password-manager MIME."""
        try:
            from .secrets import mime_is_password_manager_hint

            r = subprocess.run(
                ["wl-paste", "--list-types"],
                capture_output=True,
                timeout=2,
            )
            if r.returncode != 0 or not r.stdout:
                return False
            for line in r.stdout.decode("utf-8", errors="ignore").splitlines():
                if mime_is_password_manager_hint(line.strip()):
                    return True
        except Exception as e:
            logger.debug("list-types failed: %s", e)
        return False

    def _fetch_text(self):
        try:
            pm_hint = self._clipboard_has_pm_hint()
            if pm_hint and getattr(self, "skip_password_managers", False):
                logger.info("Skipping password manager content (user preference)")
                return
            r = subprocess.run(
                ["wl-paste", "--no-newline"],
                capture_output=True,
                timeout=2,
            )
            if r.returncode != 0 or not r.stdout:
                return
            text = r.stdout.decode("utf-8", errors="ignore")
            if text and text != self.last_text:
                self.last_text = text
                if self.on_text:
                    if pm_hint:
                        logger.info("Captured password-manager clipboard offer (Wayland)")
                        self.on_text(text, password_manager_hint=True)
                    else:
                        self.on_text(text)
                logger.debug("Text clipboard change detected")
        except Exception as e:
            logger.debug(f"Error processing text: {e}")

    def _monitor_image(self):
        """Monitor image clipboard changes using wl-paste --watch."""
        while self._monitoring:
            try:
                self._image_process = self._spawn_watch(["--type", "image/png"])
                assert self._image_process.stdout is not None
                for line in self._image_process.stdout:
                    if not self._monitoring:
                        break
                    if self.paused:
                        continue
                    if line != _WATCH_MARK:
                        continue
                    self._fetch_image()
            except Exception as e:
                logger.debug(f"Image monitoring error: {e}")
                if self._monitoring:
                    time.sleep(1)

    def _fetch_image(self):
        try:
            r = subprocess.run(
                ["wl-paste", "--type", "image/png"],
                capture_output=True,
                timeout=5,
            )
            if r.returncode != 0 or not r.stdout:
                return
            image_data = r.stdout
            image_hash = hash(image_data)
            if image_hash != self.last_image_hash:
                self.last_image_hash = image_hash
                if self.on_image:
                    self.on_image(image_data, "png")
                logger.debug(f"Image captured: {len(image_data)} bytes")
        except Exception as e:
            logger.debug(f"Error processing image: {e}")

    def set_paused(self, paused: bool):
        """Set pause/incognito mode."""
        self.paused = paused
        if paused:
            logger.info("Wayland clipboard monitoring paused (incognito mode)")
        else:
            logger.info("Wayland clipboard monitoring resumed")

    def set_clipboard_text(self, text: str):
        """Paste ``text``; return an owner token for auto-clear (None on failure)."""
        self.last_text = text
        proc = self._paster.paste_text(text)
        if proc is not None:
            logger.debug("Clipboard text set (%d chars)", len(text))
        return proc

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
        """Set clipboard to image content."""
        try:
            self.last_image_hash = hash(image_data)
            subprocess.run(["wl-copy", "--type", "image/png"], input=image_data, check=True)
            logger.debug(f"Set clipboard to image: {len(image_data)} bytes")
        except Exception as e:
            logger.error(f"Failed to set clipboard image: {e}")


def is_wayland() -> bool:
    """Detect if running on Wayland."""
    wayland_display = os.environ.get("WAYLAND_DISPLAY")
    xdg_session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    return bool(wayland_display) or xdg_session_type == "wayland"
