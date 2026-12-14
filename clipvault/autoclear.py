"""Auto-clear sensitive clipboard content after a timeout."""

import hashlib
import logging
import threading
from collections.abc import Callable

logger = logging.getLogger(__name__)

# Results of a ``clear_if_owned`` callback (CV-28).
OWNED_CLEARED = "cleared"  # our paste was still on the clipboard and is now gone
OWNED_RELEASED = "released"  # we stopped serving our paste; check the clipboard is clear
OWNED_LOST = "lost"  # another app copied since our paste: leave the clipboard alone


class AutoClearManager:
    """Clears the system clipboard after a timeout if it still holds the same sensitive item."""

    def __init__(
        self,
        timeout_seconds: int = 30,
        get_clipboard_hash: Callable[[], str | None] | None = None,
        clear_clipboard: Callable[[], None] | None = None,
        on_countdown: Callable[[int], None] | None = None,
        on_cleared: Callable[[], None] | None = None,
        clear_if_owned: Callable[[object], str | None] | None = None,
        still_owned: Callable[[object], bool | None] | None = None,
    ):
        """Initialize auto-clear manager.

        Args:
            timeout_seconds: Seconds before clearing (0 = disabled)
            get_clipboard_hash: Callback returning current clipboard content hash
            clear_clipboard: Callback to clear the system clipboard
            on_countdown: Optional callback with remaining seconds (for UI hint)
            on_cleared: Optional callback when clear actually happens
            clear_if_owned: Optional callback for an item ClipVault pasted itself.
                It gets the owner token passed to ``schedule`` and returns
                OWNED_CLEARED, OWNED_RELEASED or OWNED_LOST (None = unknown, use
                the content check). Clearing through ownership cannot wipe a
                newer copy, unlike a read followed by a separate clear.
            still_owned: Optional callback: True while the clipboard still holds
                the paste for this owner token. A capture of other content then
                keeps the clear: the capture is stale (it was read before our paste).
        """
        self.timeout_seconds = timeout_seconds
        self.get_clipboard_hash = get_clipboard_hash
        self.clear_clipboard = clear_clipboard
        self.on_countdown = on_countdown
        self.on_cleared = on_cleared
        self.clear_if_owned = clear_if_owned
        self.still_owned = still_owned

        self._timer: threading.Timer | None = None
        self._countdown_timer: threading.Timer | None = None
        self._target_hash: str | None = None
        self._owner: object | None = None
        self._remaining: int = 0
        # Bumped on every schedule and cancel, so a check that dropped the lock
        # (or a timer that already fired) can tell its clear was replaced.
        self._generation = 0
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

    def schedule(self, content_hash: str, owner: object | None = None):
        """Schedule auto-clear for a sensitive item currently on the clipboard.

        Args:
            content_hash: Hash of the sensitive content now on the clipboard
            owner: Token from the monitor when ClipVault pasted the item itself
                (see ``clear_if_owned``); None for content another app copied

        A capture (``owner`` None) does not replace the clear of our own paste
        while that paste still owns the clipboard: the capture is stale.
        """
        while True:
            with self._lock:
                live_owner = self._owner
                generation = self._generation
            # Ask the backend outside the lock; it may wait on the main loop.
            stale = owner is None and live_owner is not None and self._still_owns(live_owner)
            with self._lock:
                if self._generation != generation:
                    continue  # rescheduled meanwhile: decide again against the newer clear
                if stale:
                    logger.debug("Auto-clear kept for our paste: capture is stale")
                    return
                self._schedule_unlocked(content_hash, owner)
                return

    def _schedule_unlocked(self, content_hash: str, owner: object | None) -> None:
        self._cancel_unlocked()

        if self.timeout_seconds <= 0:
            return

        self._target_hash = content_hash
        self._owner = owner
        self._remaining = self.timeout_seconds
        self._generation += 1

        self._timer = threading.Timer(
            self.timeout_seconds, self._fire, kwargs={"generation": self._generation}
        )
        self._timer.daemon = True
        self._timer.start()

        # Countdown ticks for UI (every second)
        if self.on_countdown:
            self._schedule_countdown_tick()

        logger.info(f"Auto-clear scheduled in {self.timeout_seconds}s")

    def notice_clipboard_change(self, content_hash: str) -> None:
        """Cancel a pending clear when the clipboard now holds other content (CV-28).

        Called for every capture. The same content (our own paste echoed back)
        keeps the timer, and so does other content while our own paste still
        owns the clipboard: that capture was read before the paste. A cancel
        also clears the countdown hint.
        """
        with self._lock:
            if self._target_hash is None or content_hash == self._target_hash:
                return
            owner = self._owner
            generation = self._generation
        if owner is not None and self._still_owns(owner):
            logger.debug("Auto-clear kept: our paste still owns the clipboard")
            return
        with self._lock:
            if self._generation != generation:
                return  # rescheduled or cancelled meanwhile
            self._cancel_unlocked()
            # Under the lock, so a countdown tick cannot show the old time after this.
            if self.on_countdown:
                self.on_countdown(0)
        logger.info("Auto-clear cancelled: clipboard content changed")

    def _still_owns(self, owner: object) -> bool:
        if not self.still_owned:
            return False
        try:
            return self.still_owned(owner) is True
        except Exception as e:
            logger.debug("Ownership check for auto-clear failed: %s", e)
            return False

    def cancel(self):
        """Cancel any pending auto-clear."""
        with self._lock:
            self._cancel_unlocked()

    def _cancel_unlocked(self):
        self._generation += 1
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self._countdown_timer:
            self._countdown_timer.cancel()
            self._countdown_timer = None
        self._target_hash = None
        self._owner = None
        self._remaining = 0

    def _schedule_countdown_tick(self):
        def tick():
            with self._lock:
                if self._target_hash is None:
                    return
                self._remaining = max(0, self._remaining - 1)
                # Under the lock, so it cannot land after a cancel's 0 (CV-28).
                if self.on_countdown:
                    self.on_countdown(self._remaining)
                if self._target_hash is not None and self._remaining > 0:
                    self._countdown_timer = threading.Timer(1.0, tick)
                    self._countdown_timer.daemon = True
                    self._countdown_timer.start()

        self._countdown_timer = threading.Timer(1.0, tick)
        self._countdown_timer.daemon = True
        self._countdown_timer.start()

        if self.on_countdown:
            self.on_countdown(self.timeout_seconds)

    def _fire(self, generation: int | None = None):
        """Called when timeout expires; clear only if clipboard still holds same item.

        ``generation`` is the schedule this timer was started for: a timer that
        fired just as a newer paste was scheduled must not take that paste's clear.
        """
        with self._lock:
            if generation is not None and generation != self._generation:
                return
            target = self._target_hash
            owner = self._owner
            self._timer = None
            self._target_hash = None
            self._owner = None
            self._remaining = 0
            if self._countdown_timer:
                self._countdown_timer.cancel()
                self._countdown_timer = None

        if not target:
            return

        released = False
        if owner is not None and self.clear_if_owned:
            try:
                result = self.clear_if_owned(owner)
            except Exception as e:
                logger.error(f"Failed to release our clipboard paste: {e}")
                result = None
            if result == OWNED_LOST:
                logger.info("Auto-clear skipped: clipboard content changed")
                return
            if result == OWNED_CLEARED:
                self._report_cleared()
                return
            released = result == OWNED_RELEASED

        # Same-item check: only clear if clipboard still has this content
        current = None
        if self.get_clipboard_hash:
            try:
                current = self.get_clipboard_hash()
            except Exception as e:
                logger.error(f"Failed to read clipboard hash for auto-clear: {e}")
                return

        if released and current != target:
            # We stopped serving it and it is no longer readable: it is gone.
            self._report_cleared()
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
                self._report_cleared()
            except Exception as e:
                logger.error(f"Failed to clear clipboard: {e}")

    def _report_cleared(self) -> None:
        logger.info("Sensitive clipboard content auto-cleared")
        if self.on_cleared:
            self.on_cleared()

    def is_active(self) -> bool:
        """Whether an auto-clear timer is currently running."""
        with self._lock:
            return self._target_hash is not None

    def remaining_seconds(self) -> int:
        """Seconds remaining on the countdown (0 if inactive)."""
        with self._lock:
            return self._remaining

    def should_clear_same_item(self, target_hash: str, current_hash: str | None) -> bool:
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
