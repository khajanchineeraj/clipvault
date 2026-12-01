"""Incognito (pause recording) with optional timed auto-off.

Incognito never sticks across logout/session end: duration expiry is held
in process memory only. Enabling for ``None`` minutes means until the user
turns it off (or the daemon exits).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)

# Allowed durations in minutes; None = until manually turned off.
INCOGNITO_DURATION_CHOICES: tuple[int | None, ...] = (5, 15, 30, 60, None)


class IncognitoTimer:
    """Track incognito enabled state and optional expiry."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        on_expire: Callable[[], None] | None = None,
    ):
        self._clock = clock or time.monotonic
        self._on_expire = on_expire
        self.enabled: bool = False
        self.duration_minutes: int | None = None
        self._deadline: float | None = None  # monotonic seconds

    def enable(self, duration_minutes: int | None) -> None:
        """Turn incognito on.

        Args:
            duration_minutes: 5/15/30/60, or None for until manually off
        """
        if duration_minutes is not None and duration_minutes not in (5, 15, 30, 60):
            raise ValueError(f"Unsupported incognito duration: {duration_minutes}")
        self.enabled = True
        self.duration_minutes = duration_minutes
        if duration_minutes is None:
            self._deadline = None
        else:
            self._deadline = self._clock() + duration_minutes * 60
        logger.info(
            "Incognito enabled (%s)",
            "until off" if duration_minutes is None else f"{duration_minutes} min",
        )

    def disable(self) -> None:
        """Turn incognito off and clear any deadline."""
        was = self.enabled
        self.enabled = False
        self.duration_minutes = None
        self._deadline = None
        if was:
            logger.info("Incognito disabled")

    def remaining_seconds(self) -> int | None:
        """Seconds until auto-off, or None if until-off / disabled."""
        if not self.enabled or self._deadline is None:
            return None
        left = int(self._deadline - self._clock())
        return max(0, left)

    def format_remaining(self) -> str:
        """Human label for tray/window."""
        if not self.enabled:
            return ""
        rem = self.remaining_seconds()
        if rem is None:
            return "until off"
        mins, secs = divmod(rem, 60)
        if mins >= 60:
            hrs, mins = divmod(mins, 60)
            return f"{hrs}h {mins:02d}m"
        return f"{mins}:{secs:02d}"

    def tick(self) -> bool:
        """Check expiry. Returns True if this call just expired (caller should apply)."""
        if not self.enabled or self._deadline is None:
            return False
        if self._clock() < self._deadline:
            return False
        self.disable()
        if self._on_expire:
            try:
                self._on_expire()
            except Exception as e:
                logger.warning("Incognito expire callback failed: %s", e)
        return True

    def status_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "duration_minutes": self.duration_minutes,
            "remaining_seconds": self.remaining_seconds(),
            "label": self.format_remaining(),
        }
