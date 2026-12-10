"""Start-at-login helpers (systemd user unit or XDG autostart)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

from . import APP_ID

logger = logging.getLogger(__name__)

AUTOSTART_DESKTOP_NAME = f"{APP_ID}-autostart.desktop"
LEGACY_AUTOSTART_NAMES = ("clipvault.desktop", f"{APP_ID}.desktop")


def _systemd_unit_available() -> bool:
    if not shutil.which("systemctl"):
        return False
    try:
        r = subprocess.run(
            ["systemctl", "--user", "cat", "clipvault.service"],
            capture_output=True,
            timeout=3,
        )
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def _systemd_is_enabled() -> bool:
    try:
        r = subprocess.run(
            ["systemctl", "--user", "is-enabled", "clipvault.service"],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0 and r.stdout.strip() in (
        "enabled",
        "enabled-runtime",
        "static",
        "indirect",
    )


def _xdg_autostart_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "autostart" / AUTOSTART_DESKTOP_NAME


def _xdg_autostart_enabled() -> bool:
    path = _xdg_autostart_path()
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    if "Hidden=true" in text or "X-GNOME-Autostart-enabled=false" in text:
        return False
    return "X-GNOME-Autostart-enabled=true" in text or "Hidden=false" in text


def is_enabled() -> bool:
    """Return whether ClipVault is configured to start at login."""
    if _systemd_unit_available():
        return _systemd_is_enabled()
    return _xdg_autostart_enabled()


def _clipvault_bin() -> str:
    which = shutil.which("clipvault")
    if which:
        return which
    if Path("/usr/bin/clipvault").is_file():
        return "/usr/bin/clipvault"
    return "clipvault"


def _write_xdg_autostart(enabled: bool) -> None:
    path = _xdg_autostart_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Remove legacy visible autostart names that duplicated the launcher
    for legacy in LEGACY_AUTOSTART_NAMES:
        legacy_path = path.parent / legacy
        if legacy_path.is_file() and legacy_path != path:
            try:
                legacy_path.unlink()
                logger.info("Removed legacy autostart entry %s", legacy_path)
            except OSError as e:
                logger.warning("Could not remove %s: %s", legacy_path, e)

    # --autostart starts clipvault.service (idempotent, so no login race).
    exe = f"{_clipvault_bin()} launch --autostart"
    enabled_flag = "true" if enabled else "false"
    # Write a temp file and rename it, so a failed write keeps the old entry.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        "\n".join(
            [
                "[Desktop Entry]",
                "Type=Application",
                "Name=ClipVault (Autostart)",
                "Comment=Start ClipVault clipboard daemon at login",
                f"Exec={exe}",
                "Terminal=false",
                "NoDisplay=true",
                f"Hidden={'false' if enabled else 'true'}",
                f"X-GNOME-Autostart-enabled={enabled_flag}",
                "StartupNotify=false",
                "X-GNOME-Autostart-Phase=Application",
                "",
            ]
        ),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def upgrade_user_autostart() -> bool:
    """Point an older per-user autostart entry at ``launch --autostart``.

    Entries written before CV-17 run plain ``clipvault launch``, which races
    clipvault.service at login (and shadows the packaged entry). Keeps the
    entry's on/off state. Returns True if the file was rewritten.
    """
    path = _xdg_autostart_path()
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    exec_lines = [ln for ln in text.splitlines() if ln.startswith("Exec=")]
    if not exec_lines or not exec_lines[0].rstrip().endswith(" launch"):
        return False
    _write_xdg_autostart(_xdg_autostart_enabled())
    return True


def set_enabled(enabled: bool) -> dict:
    """Enable or disable start-at-login. Returns ``{ok, method, detail}``."""
    if _systemd_unit_available():
        action = "enable" if enabled else "disable"
        cmd = ["systemctl", "--user", action]
        if enabled:
            cmd.append("--now")
        cmd.append("clipvault.service")
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
            return {"ok": False, "method": "systemd", "detail": str(e)}
        if r.returncode != 0:
            return {
                "ok": False,
                "method": "systemd",
                "detail": (r.stderr or r.stdout or "systemctl failed").strip(),
            }
        # Keep XDG file in sync as a NoDisplay fallback mirror
        try:
            _write_xdg_autostart(enabled)
        except OSError as e:
            logger.debug("Could not mirror XDG autostart: %s", e)
        return {"ok": True, "method": "systemd", "detail": action}

    try:
        _write_xdg_autostart(enabled)
    except OSError as e:
        return {"ok": False, "method": "xdg-autostart", "detail": str(e)}
    return {"ok": True, "method": "xdg-autostart", "detail": "written"}
