"""Delete app-lock files left by ClipVault 0.3.x (CV-27).

The app lock (PIN / PAM) was removed (CV-27). Its ``lock.json`` does nothing
now, but it still holds a PIN hash, so the daemon deletes it on start, along
with any temp file an interrupted lock save left behind. Two places are
checked: the XDG config folder, and ``~/.config/clipvault`` where it lived
before 0.3.10.
"""

from __future__ import annotations

import logging
from pathlib import Path

from . import paths

logger = logging.getLogger(__name__)

LOCK_FILE_NAME = "lock.json"


def _lock_dirs(config_dir: Path | None) -> list[Path]:
    dirs = [config_dir if config_dir is not None else paths.config_dir()]
    legacy = Path.home() / ".config" / "clipvault"
    if legacy != dirs[0]:
        dirs.append(legacy)
    return dirs


def leftover_lock_files(config_dir: Path | None = None) -> list[Path]:
    """Every old lock file that exists, the lock file itself before its temp files."""
    found: list[Path] = []
    for folder in _lock_dirs(config_dir):
        lock_file = folder / LOCK_FILE_NAME
        if lock_file.is_file() or lock_file.is_symlink():
            found.append(lock_file)
        found.extend(sorted(folder.glob(f".{LOCK_FILE_NAME}.*.tmp")))
    return found


def remove_leftover_lock_files(config_dir: Path | None = None) -> list[Path]:
    """Delete the old lock files and return the ones removed.

    A file that cannot be deleted is logged and skipped; it no longer locks
    anything, so start-up must not fail because of it.
    """
    removed: list[Path] = []
    for path in leftover_lock_files(config_dir):
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        except OSError as e:
            logger.warning("Could not delete old app-lock file %s: %s", path, e)
            continue
        removed.append(path)
        logger.info("Deleted old app-lock file %s (the app lock was removed)", path)
    return removed
