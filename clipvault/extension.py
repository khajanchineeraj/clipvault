"""Install / enable the ClipVault GNOME Shell extension."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

EXTENSION_UUID = "clipvault@khajanchineeraj.github.io"
EXTENSION_FILES = ("metadata.json", "extension.js")


def _user_extensions_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "gnome-shell" / "extensions" / EXTENSION_UUID


def _packaged_extension_dir() -> Path | None:
    """System package path, or the source-tree gnome-shell-extension/ dir."""
    candidates = [
        Path("/usr/share/gnome-shell/extensions") / EXTENSION_UUID,
        Path(__file__).resolve().parents[1] / "gnome-shell-extension" / EXTENSION_UUID,
    ]
    for path in candidates:
        if (path / "metadata.json").is_file() and (path / "extension.js").is_file():
            return path
    return None


def is_installed() -> bool:
    user = _user_extensions_dir()
    if (user / "metadata.json").is_file():
        return True
    packaged = _packaged_extension_dir()
    return packaged is not None and packaged.as_posix().startswith("/usr/")


def install_user_copy() -> Path:
    """Copy the extension into ~/.local/share/gnome-shell/extensions/."""
    src = _packaged_extension_dir()
    if src is None:
        raise FileNotFoundError(f"ClipVault Shell extension sources not found ({EXTENSION_UUID})")
    dest = _user_extensions_dir()
    dest.mkdir(parents=True, exist_ok=True)
    for name in EXTENSION_FILES:
        data = (src / name).read_bytes()
        (dest / name).write_bytes(data)
    logger.info("Installed GNOME Shell extension to %s", dest)
    return dest


def enable() -> dict:
    """Install (user copy) and enable via gnome-extensions when available."""
    result: dict = {"ok": False, "installed": None, "enabled": False, "detail": ""}
    try:
        path = install_user_copy()
        result["installed"] = str(path)
    except Exception as e:
        result["detail"] = str(e)
        return result

    # Prefer gnome-extensions (talks to Shell); fall back to gsettings so
    # enable works even when org.gnome.Shell.Extensions / gjs is unavailable.
    gnome_ext = shutil.which("gnome-extensions")
    if gnome_ext:
        try:
            r = subprocess.run(
                [gnome_ext, "enable", EXTENSION_UUID],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if r.returncode == 0:
                result["enabled"] = True
                result["detail"] = (r.stderr or r.stdout or "enabled").strip()
                result["ok"] = True
                return result
            result["detail"] = (r.stderr or r.stdout or "enable failed").strip()
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
            result["detail"] = str(e)

    if _enable_via_gsettings():
        result["enabled"] = True
        result["detail"] = (
            result.get("detail") or "enabled via gsettings"
        ) + "; log out/in if Shell was already running"
        result["ok"] = True
        return result

    result["detail"] = (
        (result.get("detail") + "; " if result.get("detail") else "")
        + f"Extension files installed; enable with: "
        f"gnome-extensions enable {EXTENSION_UUID} "
        "(or Extensions app), then log out/in"
    )
    result["ok"] = True
    return result


def _enable_via_gsettings() -> bool:
    """Append UUID to org.gnome.shell enabled-extensions (dconf)."""
    gsettings = shutil.which("gsettings")
    if not gsettings:
        return False
    try:
        subprocess.run(
            [gsettings, "set", "org.gnome.shell", "disable-user-extensions", "false"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        cur = subprocess.run(
            [gsettings, "get", "org.gnome.shell", "enabled-extensions"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        raw = (cur.stdout or "").strip()
        # gsettings prints @as [] or ['uuid', ...]
        existing: list[str] = []
        if "[" in raw and "]" in raw:
            inner = raw[raw.index("[") + 1 : raw.rindex("]")]
            for part in inner.split(","):
                part = part.strip().strip("'\"")
                if part:
                    existing.append(part)
        if EXTENSION_UUID not in existing:
            existing.append(EXTENSION_UUID)
        encoded = "[" + ", ".join(f"'{u}'" for u in existing) + "]"
        r = subprocess.run(
            [gsettings, "set", "org.gnome.shell", "enabled-extensions", encoded],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
        logger.debug("gsettings enable failed: %s", e)
        return False


def status() -> dict:
    enabled = False
    gnome_ext = shutil.which("gnome-extensions")
    if gnome_ext:
        try:
            r = subprocess.run(
                [gnome_ext, "info", EXTENSION_UUID],
                capture_output=True,
                text=True,
                timeout=5,
            )
            out = (r.stdout or "") + (r.stderr or "")
            enabled = "State: ENABLED" in out or (
                "ENABLED" in out.upper() and "DISABLED" not in out.upper()
            )
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            pass
    if not enabled:
        gsettings = shutil.which("gsettings")
        if gsettings:
            try:
                r = subprocess.run(
                    [gsettings, "get", "org.gnome.shell", "enabled-extensions"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                enabled = EXTENSION_UUID in (r.stdout or "")
            except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
                pass
    return {
        "uuid": EXTENSION_UUID,
        "installed": is_installed() or _user_extensions_dir().is_dir(),
        "enabled": enabled,
        "path": str(_user_extensions_dir()),
    }
