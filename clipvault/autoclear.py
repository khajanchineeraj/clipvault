"""Auto-clear sensitive clipboard content after a timeout."""

import hashlib
import logging
import threading
import time
from typing import Optional, Callable

logger = logging.getLogger(__name__)


class AutoClearManager:
    """Clears the system clipboard after a timeout if it still holds the same sensitive item."""

    def __init__(
        self,
        timeout_seconds: int = 30,
        get_clipboard_hash: Optional[Callable[[], Optional[str]]] = None,
        clear_clipboard: Optional[Callable[[], None]] = None,
        on_countdown: Optional[Callable[[int], None]] = None,
        on_cleared: Optional[Callable[[], None]] = None,
    ):
        """Initialize auto-clear manager.

        Args:
            timeout_seconds: Seconds before clearing (0 = disabled)
            get_clipboard_hash: Callback returning current clipboard content hash
            clear_clipboard: Callback to clear the system clipboard
            on_countdown: Optional callback with remaining seconds (for UI hint)
            on_cleared: Optional callback when clear actually happens
        """
        self.timeout_seconds = timeout_seconds
        self.get_clipboard_hash = get_clipboard_hash
        self.clear_clipboard = clear_clipboard
        self.on_countdown = on_countdown
        self.on_cleared = on_cleared

        self._timer: Optional[threading.Timer] = None
        self._countdown_timer: Optional[threading.Timer] = None
        self._target_hash: Optional[str] = None
        self._remaining: int = 0
        self._lock = threading.Lock()

    @staticmethod
    def hash_content(content: bytes) -> str:
        """SHA-256 hash of clipboard content for same-item comparison."""
        return hashlib.sha256(content).hexdigest()

    @staticmethod
    def hash_text(text: str) -> str:
        """SHA-256 hash of text content."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def set_timeout(self, seconds: int):
        """Update timeout (0 disables auto-clear)."""
        self.timeout_seconds = max(0, int(seconds))
        if self.timeout_seconds == 0:
            self.cancel()

    def schedule(self, content_hash: str):
        """Schedule auto-clear for a sensitive item currently on the clipboard.

        Args:
            content_hash: Hash of the sensitive content now on the clipboard
        """
        with self._lock:
            self._cancel_unlocked()

            if self.timeout_seconds <= 0:
                return

            self._target_hash = content_hash
            self._remaining = self.timeout_seconds

            self._timer = threading.Timer(self.timeout_seconds, self._fire)
            self._timer.daemon = True
            self._timer.start()

            # Countdown ticks for UI (every second)
            if self.on_countdown:
                self._schedule_countdown_tick()

            logger.info(f"Auto-clear scheduled in {self.timeout_seconds}s")

    def cancel(self):
        """Cancel any pending auto-clear."""
        with self._lock:
            self._cancel_unlocked()

    def _cancel_unlocked(self):
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self._countdown_timer:
            self._countdown_timer.cancel()
            self._countdown_timer = None
        self._target_hash = None
        self._remaining = 0

    def _schedule_countdown_tick(self):
        def tick():
            with self._lock:
                if self._target_hash is None:
                    return
                self._remaining = max(0, self._remaining - 1)
                remaining = self._remaining
                callback = self.on_countdown

            if callback:
                callback(remaining)

            with self._lock:
                if self._target_hash is not None and self._remaining > 0:
                    self._countdown_timer = threading.Timer(1.0, tick)
                    self._countdown_timer.daemon = True
                    self._countdown_timer.start()

        self._countdown_timer = threading.Timer(1.0, tick)
        self._countdown_timer.daemon = True
        self._countdown_timer.start()

        if self.on_countdown:
            self.on_countdown(self.timeout_seconds)

    def _fire(self):
        """Called when timeout expires; clear only if clipboard still holds same item."""
        with self._lock:
            target = self._target_hash
            self._timer = None
            self._target_hash = None
            self._remaining = 0
            if self._countdown_timer:
                self._countdown_timer.cancel()
                self._countdown_timer = None

        if not target:
            return

        # Same-item check: only clear if clipboard still has this content
        current = None
        if self.get_clipboard_hash:
            try:
                current = self.get_clipboard_hash()
            except Exception as e:
                logger.error(f"Failed to read clipboard hash for auto-clear: {e}")
                return

        if current is None:
            logger.info("Auto-clear skipped: could not read current clipboard")
            return

        if current != target:
            logger.info("Auto-clear skipped: clipboard content changed")
            return

        if self.clear_clipboard:
            try:
                self.clear_clipboard()
                logger.info("Sensitive clipboard content auto-cleared")
                if self.on_cleared:
                    self.on_cleared()
            except Exception as e:
                logger.error(f"Failed to clear clipboard: {e}")

    def is_active(self) -> bool:
        """Whether an auto-clear timer is currently running."""
        with self._lock:
            return self._target_hash is not None

    def remaining_seconds(self) -> int:
        """Seconds remaining on the countdown (0 if inactive)."""
        with self._lock:
            return self._remaining

    def should_clear_same_item(self, target_hash: str, current_hash: Optional[str]) -> bool:
        """Pure helper for tests: whether clear should proceed.

        Args:
            target_hash: Hash that was scheduled for clear
            current_hash: Current clipboard hash (None if unreadable)

        Returns:
            True if clear should proceed
        """
        if current_hash is None:
            return False
        return current_hash == target_hash
