"""Panic wipe: securely destroy all ClipVault history and encryption keys."""

import contextlib
import logging
import os
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)


class PanicWipe:
    """Securely wipe all ClipVault data and start fresh."""

    def __init__(
        self,
        data_dir: Path | None = None,
        config_dir: Path | None = None,
        crypto_manager=None,
        keyring_manager=None,
        memory_store=None,
        clear_clipboard: Callable[[], None] | None = None,
    ):
        if data_dir is None:
            data_dir = Path.home() / ".local" / "share" / "clipvault"
        if config_dir is None:
            config_dir = Path.home() / ".config" / "clipvault"

        self.data_dir = data_dir
        self.config_dir = config_dir
        self.crypto = crypto_manager
        self.keyring = keyring_manager
        self.memory_store = memory_store
        self.clear_clipboard = clear_clipboard

    def wipe(self) -> dict:
        """Perform full panic wipe.

        Returns:
            dict with status of each wipe step
        """
        results = {
            "memory": False,
            "database": False,
            "wal_shm": False,
            "keyring": False,
            "crypto_memory": False,
            "clipboard": False,
            "caches": False,
            "new_key": False,
        }

        # 1. Wipe in-memory sensitive items
        try:
            if self.memory_store:
                self.memory_store.clear()
            results["memory"] = True
        except Exception as e:
            logger.error(f"Panic wipe memory failed: {e}")

        # 2. Clear live clipboard
        try:
            if self.clear_clipboard:
                self.clear_clipboard()
            results["clipboard"] = True
        except Exception as e:
            logger.error(f"Panic wipe clipboard failed: {e}")

        # 3. Secure-clear encryption key from process memory
        try:
            if self.crypto:
                self.crypto.secure_clear()
            results["crypto_memory"] = True
        except Exception as e:
            logger.error(f"Panic wipe crypto memory failed: {e}")

        # 4. Delete encryption key from keyring (critical: makes old DB undecryptable)
        try:
            if self.keyring:
                self.keyring.delete_key()
            results["keyring"] = True
        except Exception as e:
            logger.error(f"Panic wipe keyring failed: {e}")

        # 5. Overwrite and delete database + WAL/SHM
        try:
            self._wipe_db_files()
            results["database"] = True
            results["wal_shm"] = True
        except Exception as e:
            logger.error(f"Panic wipe database failed: {e}")

        # 6. Clear caches (but keep config preferences unless they contain secrets)
        try:
            self._wipe_caches()
            results["caches"] = True
        except Exception as e:
            logger.error(f"Panic wipe caches failed: {e}")

        # 7. Generate and store a new encryption key
        try:
            if self.crypto and self.keyring:
                new_key = self.crypto.generate_key()
                self.keyring.store_key(new_key)
                self.crypto.set_key(new_key)
                results["new_key"] = True
        except Exception as e:
            logger.error(f"Panic wipe new key generation failed: {e}")

        logger.warning("PANIC WIPE completed: %s", results)
        return results

    def _wipe_db_files(self):
        """Overwrite then delete history.db and SQLite sidecars."""
        patterns = [
            self.data_dir / "history.db",
            self.data_dir / "history.db-wal",
            self.data_dir / "history.db-shm",
            self.data_dir / "history.db-journal",
        ]

        for path in patterns:
            if path.exists() and path.is_file():
                self._overwrite_and_unlink(path)

    def _wipe_caches(self):
        """Remove non-essential cache/temp files under data, config, and runtime."""
        from .paths import legacy_pid_file_path, pid_file_path

        for directory in (self.data_dir, self.config_dir):
            if not directory.exists():
                continue
            for name in ("daemon.log", "daemon.pid", ".keyfile"):
                path = directory / name
                if path.exists() and path.is_file():
                    self._overwrite_and_unlink(path)
        # Runtime / legacy PID files
        for path in (pid_file_path(), legacy_pid_file_path()):
            if path.exists() and path.is_file():
                self._overwrite_and_unlink(path)

    @staticmethod
    def _overwrite_and_unlink(path: Path):
        """Overwrite file with random data then unlink.

        NOTE: On SSDs with wear-levelling, overwrite is NOT a guarantee that
        previous data is unrecoverable. Destroying the encryption key is the
        real protection. Overwrite is defense-in-depth only.
        """
        try:
            size = path.stat().st_size
            # Overwrite with random bytes (best-effort)
            with open(path, "r+b") as f:
                # Write in chunks for large files
                remaining = size
                while remaining > 0:
                    chunk = min(remaining, 1024 * 1024)
                    f.write(os.urandom(chunk))
                    remaining -= chunk
                f.flush()
                os.fsync(f.fileno())
            path.unlink()
            logger.info(f"Overwrote and deleted {path}")
        except Exception as e:
            # Fall back to simple delete
            with contextlib.suppress(Exception):
                path.unlink(missing_ok=True)
            logger.warning(f"Overwrite failed for {path}: {e}; deleted if possible")
