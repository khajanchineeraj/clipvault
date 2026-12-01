"""Storage backend for clipboard history using SQLite with encryption."""

import hashlib
import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .crypto import CryptoManager
from .secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    VALID_MASK_OVERRIDES,
)

logger = logging.getLogger(__name__)


class ClipboardStorage:
    """Manages persistent storage of clipboard history."""

    def __init__(
        self,
        db_path: Path | None = None,
        max_history: int = 1000,
        crypto_manager: CryptoManager | None = None,
        auto_expire_days: int | None = None,
    ):
        """Initialize storage with database path and history limit.

        Args:
            db_path: Path to SQLite database. Defaults to ~/.local/share/clipvault/history.db
            max_history: Maximum number of entries to keep
            crypto_manager: CryptoManager instance for encryption (required)
            auto_expire_days: Automatically delete entries older than this many days (None = no expiry)
        """
        if db_path is None:
            data_dir = Path.home() / ".local" / "share" / "clipvault"
            data_dir.mkdir(parents=True, exist_ok=True)
            db_path = data_dir / "history.db"

        if crypto_manager is None:
            raise ValueError("CryptoManager is required for encrypted storage")

        self.db_path = db_path
        self.max_history = max_history
        self.crypto = crypto_manager
        self.auto_expire_days = auto_expire_days
        self._init_db()

    def _init_db(self):
        """Initialize database schema."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        # All content is stored encrypted in the database
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS clipboard_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content_type TEXT NOT NULL,
                encrypted_content BLOB NOT NULL,
                content_hash TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                pinned INTEGER DEFAULT 0,
                marked_sensitive INTEGER DEFAULT 0,
                mask_override TEXT DEFAULT 'auto',
                UNIQUE(content_hash)
            )
        """)
        # Migrate older DBs that lack mask_override
        cursor.execute("PRAGMA table_info(clipboard_history)")
        cols = {row[1] for row in cursor.fetchall()}
        if "mask_override" not in cols:
            cursor.execute(
                "ALTER TABLE clipboard_history ADD COLUMN mask_override TEXT DEFAULT 'auto'"
            )

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_timestamp ON clipboard_history(timestamp DESC)
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_pinned ON clipboard_history(pinned, timestamp DESC)
        """)

        conn.commit()
        conn.close()

        # Set restrictive file permissions on database
        import os

        os.chmod(self.db_path, 0o600)  # Read/write for owner only

    def _compute_hash(self, content_type: str, content: bytes) -> str:
        """Compute SHA256 hash of content for deduplication."""
        hasher = hashlib.sha256()
        hasher.update(content_type.encode())
        hasher.update(content)
        return hasher.hexdigest()

    def add_text(
        self,
        text: str,
        marked_sensitive: bool = False,
        mask_override: str = MASK_OVERRIDE_AUTO,
    ) -> bool:
        """Add text entry to history (encrypted).

        Args:
            text: Text content to add
            marked_sensitive: Persist as sensitive for memory-only / clear policies
            mask_override: ``auto`` / ``always_mask`` / ``always_show``

        Returns:
            True if added (not duplicate), False if duplicate
        """
        if mask_override not in VALID_MASK_OVERRIDES:
            mask_override = MASK_OVERRIDE_AUTO
        content_hash = self._compute_hash("text", text.encode())
        timestamp = datetime.now().isoformat()

        # Encrypt the text content
        try:
            encrypted_content = self.crypto.encrypt_text(text)
        except Exception as e:
            logger.error(f"Failed to encrypt text: {e}")
            return False

        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO clipboard_history (
                    content_type, encrypted_content, content_hash, timestamp,
                    marked_sensitive, mask_override
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                (
                    "text",
                    encrypted_content,
                    content_hash,
                    timestamp,
                    1 if marked_sensitive else 0,
                    mask_override,
                ),
            )

            self._cleanup_old_entries(cursor)
            self._cleanup_expired_entries(cursor)
            conn.commit()
            return True

        except sqlite3.IntegrityError:
            # Duplicate entry, update timestamp and move to top
            cursor.execute(
                """
                UPDATE clipboard_history 
                SET timestamp = ? 
                WHERE content_hash = ?
            """,
                (timestamp, content_hash),
            )
            conn.commit()
            return False

        finally:
            conn.close()

    def add_image(self, image_data: bytes, format: str = "png") -> bool:
        """Add image entry to history (encrypted).

        Args:
            image_data: Image binary data
            format: Image format (png, jpg, etc.)

        Returns:
            True if added (not duplicate), False if duplicate
        """
        content_hash = self._compute_hash(f"image/{format}", image_data)
        timestamp = datetime.now().isoformat()

        # Encrypt the image data
        try:
            encrypted_content = self.crypto.encrypt(image_data)
        except Exception as e:
            logger.error(f"Failed to encrypt image: {e}")
            return False

        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO clipboard_history (content_type, encrypted_content, content_hash, timestamp)
                VALUES (?, ?, ?, ?)
            """,
                (f"image/{format}", encrypted_content, content_hash, timestamp),
            )

            self._cleanup_old_entries(cursor)
            self._cleanup_expired_entries(cursor)
            conn.commit()
            return True

        except sqlite3.IntegrityError:
            cursor.execute(
                """
                UPDATE clipboard_history 
                SET timestamp = ? 
                WHERE content_hash = ?
            """,
                (timestamp, content_hash),
            )
            conn.commit()
            return False

        finally:
            conn.close()

    def _cleanup_old_entries(self, cursor):
        """Remove old entries beyond max_history, keeping pinned items."""
        # Keep all pinned items plus the most recent N unpinned items
        cursor.execute(
            """
            DELETE FROM clipboard_history
            WHERE pinned = 0
            AND id NOT IN (
                SELECT id FROM clipboard_history
                WHERE pinned = 0
                ORDER BY timestamp DESC
                LIMIT ?
            )
        """,
            (self.max_history,),
        )

    def _cleanup_expired_entries(self, cursor):
        """Remove entries older than auto_expire_days (if configured)."""
        if self.auto_expire_days is None:
            return

        cutoff = datetime.now() - timedelta(days=self.auto_expire_days)
        cutoff_str = cutoff.isoformat()

        cursor.execute(
            """
            DELETE FROM clipboard_history
            WHERE timestamp < ? AND pinned = 0
        """,
            (cutoff_str,),
        )

    def get_history(self, limit: int | None = None, search: str | None = None) -> list[dict]:
        """Get clipboard history (decrypted).

        Args:
            limit: Maximum number of entries to return
            search: Optional search query (case-insensitive, only for text)

        Returns:
            List of history entries as dictionaries
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        query = """
            SELECT id, content_type, encrypted_content, timestamp, pinned,
                   marked_sensitive, COALESCE(mask_override, 'auto')
            FROM clipboard_history
        """
        params = []

        # Note: Search requires decrypting all text entries
        # For large histories, consider indexing or FTS if search performance is critical

        query += " ORDER BY pinned DESC, timestamp DESC"

        if limit and not search:
            query += " LIMIT ?"
            params.append(limit)

        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()

        result = []
        for row in rows:
            (
                entry_id,
                content_type,
                encrypted_content,
                timestamp,
                pinned,
                marked_sensitive,
                mask_override,
            ) = row

            try:
                # Decrypt content
                if content_type == "text":
                    decrypted_text = self.crypto.decrypt_text(encrypted_content)

                    # Apply search filter if specified
                    if search and search.lower() not in decrypted_text.lower():
                        continue

                    entry = {
                        "id": entry_id,
                        "type": content_type,
                        "text": decrypted_text,
                        "timestamp": timestamp,
                        "pinned": bool(pinned),
                        "marked_sensitive": bool(marked_sensitive),
                        "mask_override": mask_override or MASK_OVERRIDE_AUTO,
                    }
                else:
                    decrypted_data = self.crypto.decrypt(encrypted_content)

                    entry = {
                        "id": entry_id,
                        "type": content_type,
                        "data": decrypted_data,
                        "timestamp": timestamp,
                        "pinned": bool(pinned),
                        "marked_sensitive": bool(marked_sensitive),
                        "mask_override": mask_override or MASK_OVERRIDE_AUTO,
                    }

                result.append(entry)

                # Apply limit after search filtering
                if limit and len(result) >= limit:
                    break

            except Exception as e:
                logger.error(f"Failed to decrypt entry {entry_id}: {e}")
                continue

        return result

    def get_entry(self, entry_id: int) -> dict | None:
        """Get a specific entry by ID (decrypted)."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT id, content_type, encrypted_content, timestamp, pinned,
                   marked_sensitive, COALESCE(mask_override, 'auto')
            FROM clipboard_history
            WHERE id = ?
        """,
            (entry_id,),
        )

        row = cursor.fetchone()
        conn.close()

        if not row:
            return None

        (
            entry_id,
            content_type,
            encrypted_content,
            timestamp,
            pinned,
            marked_sensitive,
            mask_override,
        ) = row

        try:
            # Decrypt content
            if content_type == "text":
                decrypted_text = self.crypto.decrypt_text(encrypted_content)
                entry = {
                    "id": entry_id,
                    "type": content_type,
                    "text": decrypted_text,
                    "timestamp": timestamp,
                    "pinned": bool(pinned),
                    "marked_sensitive": bool(marked_sensitive),
                    "mask_override": mask_override or MASK_OVERRIDE_AUTO,
                }
            else:
                decrypted_data = self.crypto.decrypt(encrypted_content)
                entry = {
                    "id": entry_id,
                    "type": content_type,
                    "data": decrypted_data,
                    "timestamp": timestamp,
                    "pinned": bool(pinned),
                    "marked_sensitive": bool(marked_sensitive),
                    "mask_override": mask_override or MASK_OVERRIDE_AUTO,
                }

            return entry

        except Exception as e:
            logger.error(f"Failed to decrypt entry {entry_id}: {e}")
            return None

    def set_mask_override(self, entry_id: int, override: str) -> str:
        """Persist per-item mask override (``auto`` / ``always_mask`` / ``always_show``)."""
        if override not in VALID_MASK_OVERRIDES:
            override = MASK_OVERRIDE_AUTO
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE clipboard_history SET mask_override = ? WHERE id = ?",
            (override, entry_id),
        )
        # Keep marked_sensitive aligned with always_mask for legacy callers
        if override == MASK_OVERRIDE_ALWAYS_MASK:
            cursor.execute(
                "UPDATE clipboard_history SET marked_sensitive = 1 WHERE id = ?",
                (entry_id,),
            )
        elif override == MASK_OVERRIDE_ALWAYS_SHOW:
            cursor.execute(
                "UPDATE clipboard_history SET marked_sensitive = 0 WHERE id = ?",
                (entry_id,),
            )
        conn.commit()
        conn.close()
        return override

    def cycle_mask_override(self, entry_id: int) -> str:
        """Cycle auto → always_mask → always_show → auto."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COALESCE(mask_override, 'auto') FROM clipboard_history WHERE id = ?",
            (entry_id,),
        )
        row = cursor.fetchone()
        conn.close()
        if not row:
            return MASK_OVERRIDE_AUTO
        current = row[0] or MASK_OVERRIDE_AUTO
        order = (MASK_OVERRIDE_AUTO, MASK_OVERRIDE_ALWAYS_MASK, MASK_OVERRIDE_ALWAYS_SHOW)
        try:
            nxt = order[(order.index(current) + 1) % len(order)]
        except ValueError:
            nxt = MASK_OVERRIDE_ALWAYS_MASK
        return self.set_mask_override(entry_id, nxt)

    def toggle_pin(self, entry_id: int) -> bool:
        """Toggle pin status of an entry.

        Returns:
            New pinned status
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        cursor.execute("SELECT pinned FROM clipboard_history WHERE id = ?", (entry_id,))
        row = cursor.fetchone()

        if not row:
            conn.close()
            return False

        new_status = 0 if row[0] else 1
        cursor.execute(
            "UPDATE clipboard_history SET pinned = ? WHERE id = ?", (new_status, entry_id)
        )
        conn.commit()
        conn.close()

        return bool(new_status)

    def toggle_sensitive(self, entry_id: int) -> bool:
        """Toggle marked_sensitive status of an entry.

        Returns:
            New marked_sensitive status
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        cursor.execute("SELECT marked_sensitive FROM clipboard_history WHERE id = ?", (entry_id,))
        row = cursor.fetchone()

        if not row:
            conn.close()
            return False

        new_status = 0 if row[0] else 1
        cursor.execute(
            "UPDATE clipboard_history SET marked_sensitive = ? WHERE id = ?", (new_status, entry_id)
        )
        conn.commit()
        conn.close()

        return bool(new_status)

    def delete_entry(self, entry_id: int):
        """Delete a specific entry."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        cursor.execute("DELETE FROM clipboard_history WHERE id = ?", (entry_id,))
        conn.commit()
        conn.close()

    def clear_history(self, keep_pinned: bool = True):
        """Clear all history entries.

        Args:
            keep_pinned: If True, keep pinned entries
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        if keep_pinned:
            cursor.execute("DELETE FROM clipboard_history WHERE pinned = 0")
        else:
            cursor.execute("DELETE FROM clipboard_history")

        conn.commit()
        conn.close()

    def get_stats(self) -> dict:
        """Get storage statistics."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM clipboard_history")
        total = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM clipboard_history WHERE pinned = 1")
        pinned = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM clipboard_history WHERE content_type = 'text'")
        text_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM clipboard_history WHERE content_type LIKE 'image/%'")
        image_count = cursor.fetchone()[0]

        conn.close()

        return {"total": total, "pinned": pinned, "text": text_count, "images": image_count}
