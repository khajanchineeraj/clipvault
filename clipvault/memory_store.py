"""In-memory store for sensitive clipboard items (never written to disk)."""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from .secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    VALID_MASK_OVERRIDES,
)

logger = logging.getLogger(__name__)

# Try to lock memory pages to reduce swap risk (best-effort on Linux)
_HAS_MLOCK = False
try:
    import ctypes
    import ctypes.util

    _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    _HAS_MLOCK = hasattr(_libc, "mlock")
except Exception:  # pragma: no cover  # ctypes/libC always present on Linux CI hosts
    _libc = None
    _HAS_MLOCK = False


def _secure_zero(buf: bytearray):
    """Best-effort zero a mutable buffer."""
    for i in range(len(buf)):
        buf[i] = 0


@dataclass
class MemoryEntry:
    """A sensitive clipboard entry held only in process memory."""

    id: str  # "mem-<n>"
    content_type: str  # "text" or "image/png"
    text: str | None = None
    data: bytearray | None = None  # mutable so we can zero it
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    pinned: bool = False
    marked_sensitive: bool = True
    content_hash: str = ""
    mask_override: str = "auto"
    password_manager_hint: bool = False

    def to_dict(self) -> dict:
        """Convert to dict matching storage entry shape."""
        d = {
            "id": self.id,
            "type": self.content_type,
            "timestamp": self.timestamp,
            "pinned": self.pinned,
            "marked_sensitive": bool(self.marked_sensitive),
            "mask_override": self.mask_override,
            "password_manager_hint": self.password_manager_hint,
            "in_memory": True,
        }
        if self.content_type == "text":
            d["text"] = self.text or ""
        else:
            d["data"] = bytes(self.data) if self.data else b""
        return d

    def wipe(self):
        """Zero sensitive buffers."""
        if self.data is not None:
            _secure_zero(self.data)
            self.data = None
        if self.text is not None:
            # Python strings are immutable; replace reference and hope GC collects
            self.text = None


class MemorySensitiveStore:
    """Holds sensitive clipboard items in RAM only.

    Items vanish on daemon restart/logout/reboot. Pinning requires explicit
    confirmation before persistence (handled by caller).
    """

    def __init__(self, max_items: int = 50):
        self.max_items = max_items
        self._entries: list[MemoryEntry] = []
        self._next_id = 1
        self._mlock_attempted = False

    def add_text(
        self,
        text: str,
        content_hash: str,
        *,
        password_manager_hint: bool = False,
        mask_override: str = "auto",
    ) -> MemoryEntry:
        """Add a sensitive text item to memory only."""
        entry = MemoryEntry(
            id=f"mem-{self._next_id}",
            content_type="text",
            text=text,
            content_hash=content_hash,
            password_manager_hint=password_manager_hint,
            mask_override=mask_override,
        )
        self._next_id += 1
        self._entries.insert(0, entry)
        self._trim()
        self._try_mlock()
        logger.info(f"Sensitive text kept in memory only ({entry.id})")
        return entry

    def add_image(self, image_data: bytes, content_hash: str, fmt: str = "png") -> MemoryEntry:
        """Add a sensitive image item to memory only."""
        buf = bytearray(image_data)
        entry = MemoryEntry(
            id=f"mem-{self._next_id}",
            content_type=f"image/{fmt}",
            data=buf,
            content_hash=content_hash,
        )
        self._next_id += 1
        self._entries.insert(0, entry)
        self._trim()
        self._try_mlock()
        logger.info(f"Sensitive image kept in memory only ({entry.id})")
        return entry

    def get_all(self) -> list[dict]:
        """Return all in-memory entries as dicts (newest first)."""
        return [e.to_dict() for e in self._entries]

    def get(self, entry_id: str) -> dict | None:
        """Get a single entry by id."""
        for e in self._entries:
            if e.id == entry_id:
                return e.to_dict()
        return None

    def _find(self, entry_id: str) -> MemoryEntry | None:
        for e in self._entries:
            if e.id == entry_id:
                return e
        return None

    def set_mask_override(self, entry_id: str, override: str) -> str:
        """Persist per-item mask override on the live MemoryEntry (not a to_dict copy)."""
        if override not in VALID_MASK_OVERRIDES:
            override = MASK_OVERRIDE_AUTO
        entry = self._find(entry_id)
        if entry is None:
            return MASK_OVERRIDE_AUTO
        entry.mask_override = override
        # Keep marked_sensitive aligned with always_mask for legacy callers
        if override == MASK_OVERRIDE_ALWAYS_MASK:
            entry.marked_sensitive = True
        elif override == MASK_OVERRIDE_ALWAYS_SHOW:
            entry.marked_sensitive = False
        else:
            entry.marked_sensitive = True
        return override

    def cycle_mask_override(self, entry_id: str) -> str:
        """Cycle auto → always_mask → always_show → auto on the live entry."""
        entry = self._find(entry_id)
        if entry is None:
            return MASK_OVERRIDE_AUTO
        current = entry.mask_override or MASK_OVERRIDE_AUTO
        order = (MASK_OVERRIDE_AUTO, MASK_OVERRIDE_ALWAYS_MASK, MASK_OVERRIDE_ALWAYS_SHOW)
        try:
            nxt = order[(order.index(current) + 1) % len(order)]
        except ValueError:
            nxt = MASK_OVERRIDE_ALWAYS_MASK
        return self.set_mask_override(entry_id, nxt)

    def set_pinned(self, entry_id: str, pinned: bool) -> bool:
        """Update pinned flag on the live MemoryEntry. Returns new state."""
        entry = self._find(entry_id)
        if entry is None:
            return False
        entry.pinned = bool(pinned)
        return entry.pinned

    def remove(self, entry_id: str) -> bool:
        """Remove and wipe an entry."""
        for i, e in enumerate(self._entries):
            if e.id == entry_id:
                e.wipe()
                del self._entries[i]
                return True
        return False

    def pop_for_persist(self, entry_id: str) -> MemoryEntry | None:
        """Remove entry from memory so caller can persist it (after confirmation).

        Returns the MemoryEntry (caller owns wipe responsibility after encrypt).
        """
        for i, e in enumerate(self._entries):
            if e.id == entry_id:
                del self._entries[i]
                return e
        return None

    def clear(self):
        """Wipe and remove all in-memory entries."""
        for e in self._entries:
            e.wipe()
        self._entries.clear()
        logger.info("All in-memory sensitive items wiped")

    def count(self) -> int:
        return len(self._entries)

    def has_hash(self, content_hash: str) -> bool:
        return any(e.content_hash == content_hash for e in self._entries)

    def _trim(self):
        while len(self._entries) > self.max_items:
            old = self._entries.pop()
            old.wipe()

    def _try_mlock(self):
        """Best-effort mlock to reduce swap risk. Not guaranteed on all systems."""
        if not _HAS_MLOCK or self._mlock_attempted:
            return
        self._mlock_attempted = True
        # We cannot reliably mlock Python heap objects; log the limitation.
        logger.info(
            "mlock available but Python heap cannot be fully locked; "
            "sensitive items are memory-only but may still be swapped"
        )
