"""Remove legacy duplicate launcher .desktop files ClipVault once created.

<=0.2.7 ``install.sh`` / ``build_deb.sh`` also installed ``clipvault.desktop``
(symlink or copy) next to ``io.github.khajanchineeraj.ClipVault.desktop``,
so GNOME's app grid showed two ClipVault icons.

The package no longer ships the short name. On upgrade, ``postinst`` removes
``/usr/share/applications/clipvault.desktop``. This module cleans the
user-local copy under ``~/.local/share/applications`` on first daemon start,
only when the file looks like one we created (never delete a third-party
override).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from . import APP_ID

logger = logging.getLogger(__name__)

LEGACY_DESKTOP_NAME = "clipvault.desktop"
CANONICAL_DESKTOP_NAME = f"{APP_ID}.desktop"

# Markers that identify a ClipVault-authored legacy desktop file
_OUR_MARKERS = (
    "Name=ClipVault",
    "clipvault",
)


def _applications_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "applications"


def _looks_like_ours(path: Path) -> bool:
    """True if *path* is a ClipVault-authored legacy launcher entry."""
    try:
        if path.is_symlink():
            target = os.readlink(path)
            # install.sh used: ln -sfn "${APP_ID}.desktop" clipvault.desktop
            return (
                target == CANONICAL_DESKTOP_NAME
                or target.endswith(f"/{CANONICAL_DESKTOP_NAME}")
                or APP_ID in target
                or "clipvault" in target.lower()
            )
        if not path.is_file():
            return False
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False

    if "Name=ClipVault" not in text:
        return False
    # Must reference our binary / app id (not an unrelated "ClipVault" fork)
    lowered = text.lower()
    if "clipvault" not in lowered and APP_ID.lower() not in lowered:
        return False
    return "[Desktop Entry]" in text


def cleanup_legacy_desktop_files() -> list[str]:
    """Remove stale ``clipvault.desktop`` under XDG applications if ours.

    Returns a list of removed paths (as strings) for logging/tests.
    """
    removed: list[str] = []
    apps = _applications_dir()
    legacy = apps / LEGACY_DESKTOP_NAME
    if not legacy.exists() and not legacy.is_symlink():
        return removed

    if not _looks_like_ours(legacy):
        logger.info(
            "Leaving %s in place (does not match ClipVault legacy content)",
            legacy,
        )
        return removed

    try:
        legacy.unlink()
        removed.append(str(legacy))
        logger.info("Removed legacy duplicate launcher entry %s", legacy)
    except OSError as e:
        logger.warning("Could not remove legacy desktop file %s: %s", legacy, e)

    # Also drop a user-local autostart named clipvault.desktop if it is ours
    # (old install.sh wrote Name=ClipVault without NoDisplay).
    config_home = os.environ.get("XDG_CONFIG_HOME")
    autostart_root = (Path(config_home) if config_home else Path.home() / ".config") / "autostart"
    for name in (LEGACY_DESKTOP_NAME, CANONICAL_DESKTOP_NAME):
        # Keep the -autostart.desktop helper; only remove short/canonical
        # names that were visible duplicates (Name=ClipVault, no NoDisplay).
        if name.endswith("-autostart.desktop"):
            continue
        path = autostart_root / name
        if not path.exists() and not path.is_symlink():
            continue
        if not _looks_like_ours(path):
            continue
        # Autostart with NoDisplay=true is fine to leave; only remove if visible
        try:
            text = "" if path.is_symlink() else path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if path.is_symlink() or "NoDisplay=true" not in text:
            try:
                path.unlink()
                removed.append(str(path))
                logger.info("Removed legacy autostart entry %s", path)
            except OSError as e:
                logger.warning("Could not remove %s: %s", path, e)

    return removed
