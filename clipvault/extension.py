"""GNOME Shell extension: system package + per-user enablement.

The .deb ships the extension at
``/usr/share/gnome-shell/extensions/clipvault@…/``. On daemon start we
append the UUID to ``org.gnome.shell enabled-extensions`` via Gio.Settings
(without clobbering other extensions), and again whenever the user turns
"Use Extensions" on. Shell can then load it in the running session; a log
out/in is needed only when Shell has not picked it up.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

EXTENSION_UUID = "clipvault@khajanchineeraj.github.io"
EXTENSION_BUS_NAME = "org.gnome.Shell.Extensions.clipvault"
EXTENSION_FILES = ("metadata.json", "extension.js")
ENABLED_KEY = "enabled-extensions"
DISABLED_KEY = "disabled-extensions"

RELOGIN_MESSAGE = "Log out and back in once to enable clipboard capture"
EXTENSIONS_DISABLED_MESSAGE = (
    "GNOME user extensions are turned off — open the Extensions app and switch on "
    '"Use Extensions" at the top (the ClipVault switch alone has no effect), or run: '
    "gsettings set org.gnome.shell disable-user-extensions false. ClipVault starts "
    "capturing as soon as it is on."
)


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
    """True when the extension files are available (system or user copy)."""
    packaged = _packaged_extension_dir()
    if packaged is not None:
        return True
    user = _user_extensions_dir()
    return (user / "metadata.json").is_file()


def install_user_copy() -> Path:
    """Fallback: copy into ``~/.local/share/gnome-shell/extensions/``.

    Prefer the system package path from the .deb; this is only for
    ``clipvault extension install`` when the package files are missing.
    """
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


def _shell_settings():
    """Return Gio.Settings for org.gnome.shell, or None."""
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        if not Gio.Settings.list_schemas() and hasattr(Gio.Settings, "list_relocatable_schemas"):
            pass
        # Schema may be missing in minimal CI images
        source = Gio.SettingsSchemaSource.get_default()
        if source is None or source.lookup("org.gnome.shell", True) is None:
            return None
        return Gio.Settings.new("org.gnome.shell")
    except Exception as e:
        logger.debug("Gio.Settings unavailable: %s", e)
        return None


def _dbus_name_has_owner(name: str) -> bool:
    if not shutil.which("gdbus"):
        return False
    try:
        r = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.freedesktop.DBus",
                "--object-path",
                "/org/freedesktop/DBus",
                "--method",
                "org.freedesktop.DBus.NameHasOwner",
                name,
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0 and "true" in (r.stdout or "").lower()


def is_extension_active() -> bool:
    """True when the running Shell has loaded our extension (D-Bus name up)."""
    if _dbus_name_has_owner(EXTENSION_BUS_NAME):
        return True
    gnome_ext = shutil.which("gnome-extensions")
    if not gnome_ext:
        return False
    try:
        r = subprocess.run(
            [gnome_ext, "info", EXTENSION_UUID],
            capture_output=True,
            text=True,
            timeout=5,
        )
        out = (r.stdout or "") + (r.stderr or "")
        # ACTIVE = loaded in this session; ENABLED = listed but may need re-login
        return "State: ACTIVE" in out
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def is_listed_enabled() -> bool:
    """True when UUID is in org.gnome.shell enabled-extensions."""
    settings = _shell_settings()
    if settings is not None:
        try:
            return EXTENSION_UUID in list(
                settings.get_strv(ENABLED_KEY)
            ) and EXTENSION_UUID not in list(settings.get_strv(DISABLED_KEY))
        except Exception:
            pass
    enabled = _gsettings_get_strv(ENABLED_KEY)
    if enabled is None or EXTENSION_UUID not in enabled:
        return False
    # disabled-extensions wins over enabled-extensions in Shell.
    return EXTENSION_UUID not in (_gsettings_get_strv(DISABLED_KEY) or [])


def user_extensions_disabled() -> bool:
    settings = _shell_settings()
    if settings is not None:
        try:
            return bool(settings.get_boolean("disable-user-extensions"))
        except Exception:
            return False
    gsettings = shutil.which("gsettings")
    if not gsettings:
        return False
    try:
        r = subprocess.run(
            [gsettings, "get", "org.gnome.shell", "disable-user-extensions"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return "true" in (r.stdout or "").lower()
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def ensure_enabled(*, allow_user_copy: bool = False) -> dict:
    """Ensure the extension is listed in enabled-extensions (auto path).

    Does not clobber other UUIDs. If ``disable-user-extensions`` is true,
    leaves settings alone and returns ``blocked=True`` so the UI can notify.

    Returns keys: ok, enabled, active, needs_relogin, blocked, detail, installed.
    """
    result: dict = {
        "ok": False,
        "enabled": False,
        "active": False,
        "needs_relogin": False,
        "blocked": False,
        "detail": "",
        "installed": None,
        "message": None,
    }

    packaged = _packaged_extension_dir()
    if packaged is not None:
        result["installed"] = str(packaged)
    elif allow_user_copy:
        try:
            result["installed"] = str(install_user_copy())
        except Exception as e:
            result["detail"] = str(e)
            return result
    else:
        # System package missing — try user copy as last resort for daemon
        try:
            result["installed"] = str(install_user_copy())
        except Exception as e:
            result["detail"] = f"Extension not packaged and user install failed: {e}"
            return result

    if user_extensions_disabled():
        result["blocked"] = True
        result["ok"] = True  # files are present; policy blocks enable
        result["detail"] = "disable-user-extensions=true"
        result["message"] = EXTENSIONS_DISABLED_MESSAGE
        return result

    settings = _shell_settings()
    if settings is not None:
        try:
            changed = False
            # Shell skips a UUID in disabled-extensions even when it is also in
            # enabled-extensions; `gnome-extensions disable` (README uninstall
            # step 1) and the Extensions app's switch put it there.
            disabled = list(settings.get_strv(DISABLED_KEY))
            if EXTENSION_UUID in disabled:
                settings.set_strv(DISABLED_KEY, [u for u in disabled if u != EXTENSION_UUID])
                changed = True
                logger.info("Removed %s from org.gnome.shell %s", EXTENSION_UUID, DISABLED_KEY)
            current = list(settings.get_strv(ENABLED_KEY))
            if EXTENSION_UUID not in current:
                current.append(EXTENSION_UUID)
                settings.set_strv(ENABLED_KEY, current)
                changed = True
                logger.info("Added %s to org.gnome.shell %s", EXTENSION_UUID, ENABLED_KEY)
            if changed:
                try:
                    from gi.repository import Gio as _Gio

                    _Gio.Settings.sync()
                except Exception:
                    pass
            result["enabled"] = True
        except Exception as e:
            result["detail"] = f"Gio.Settings enable failed: {e}"
            logger.warning(result["detail"])
    else:
        # Subprocess fallback (headless / no typelib schema)
        if _enable_via_gsettings_cli():
            result["enabled"] = True
        else:
            result["detail"] = "Could not write enabled-extensions"
            return result

    result["active"] = is_extension_active()
    result["needs_relogin"] = bool(result["enabled"] and not result["active"])
    if result["needs_relogin"]:
        result["message"] = RELOGIN_MESSAGE
        result["detail"] = result["detail"] or "enabled; waiting for Shell reload"
    else:
        result["detail"] = result["detail"] or ("active" if result["active"] else "enabled")
    result["ok"] = True
    return result


def watch_user_extensions(on_change):
    """Call ``on_change()`` whenever ``disable-user-extensions`` changes.

    Returns the Gio.Settings object (the caller must keep a reference, or the
    signal stops firing), or None when the org.gnome.shell schema is missing.
    """
    settings = _shell_settings()
    if settings is None:
        return None
    try:
        settings.connect("changed::disable-user-extensions", lambda *_args: on_change())
        # GIO emits changed::<key> only once this object has read the key while a
        # handler is connected; the value itself is not needed here.
        settings.get_boolean("disable-user-extensions")
    except Exception as e:
        logger.debug("Cannot watch disable-user-extensions: %s", e)
        return None
    return settings


def watch_extension_loaded(on_loaded) -> int:
    """Call ``on_loaded()`` when Shell loads the extension (its D-Bus name appears).

    Returns the Gio watch id (pass it to ``unwatch_extension_loaded``), or 0.
    """
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        return int(
            Gio.bus_watch_name(
                Gio.BusType.SESSION,
                EXTENSION_BUS_NAME,
                Gio.BusNameWatcherFlags.NONE,
                lambda *_args: on_loaded(),
                None,
            )
        )
    except Exception as e:
        logger.debug("Cannot watch %s: %s", EXTENSION_BUS_NAME, e)
        return 0


def unwatch_extension_loaded(watch_id: int) -> None:
    if not watch_id:
        return
    try:
        from gi.repository import Gio

        Gio.bus_unwatch_name(watch_id)
    except Exception as e:
        logger.debug("Cannot unwatch %s: %s", EXTENSION_BUS_NAME, e)


def _parse_strv(raw: str) -> list[str]:
    """Parse ``gsettings get`` output such as ``['a', 'b']`` or ``@as []``.

    Quote-aware, so an entry that holds a comma or a quote stays one entry
    and is written back unchanged by ``_encode_strv``.
    """
    raw = (raw or "").strip()
    if "[" not in raw or "]" not in raw:
        return []
    inner = raw[raw.index("[") + 1 : raw.rindex("]")]
    items: list[str] = []
    i = 0
    while i < len(inner):
        quote = inner[i]
        if quote not in ("'", '"'):
            i += 1
            continue
        i += 1
        buf: list[str] = []
        while i < len(inner) and inner[i] != quote:
            if inner[i] == "\\" and i + 1 < len(inner):
                i += 1
            buf.append(inner[i])
            i += 1
        i += 1  # closing quote
        items.append("".join(buf))
    return items


def _encode_strv(items: list[str]) -> str:
    """GVariant text for a string list, escaping backslashes and quotes."""
    quoted = []
    for item in items:
        escaped = item.replace("\\", "\\\\").replace("'", "\\'")
        quoted.append(f"'{escaped}'")
    return "[" + ", ".join(quoted) + "]"


def _gsettings_get_strv(key: str) -> list[str] | None:
    """Read a string-list key of org.gnome.shell with the gsettings CLI (None on failure)."""
    gsettings = shutil.which("gsettings")
    if not gsettings:
        return None
    try:
        r = subprocess.run(
            [gsettings, "get", "org.gnome.shell", key],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
        logger.debug("gsettings get %s failed: %s", key, e)
        return None
    if r.returncode != 0:
        return None
    return _parse_strv(r.stdout or "")


def _gsettings_set_strv(gsettings: str, key: str, items: list[str]) -> bool:
    r = subprocess.run(
        [gsettings, "set", "org.gnome.shell", key, _encode_strv(items)],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    return r.returncode == 0


def _enable_via_gsettings_cli() -> bool:
    """Append UUID via gsettings CLI without clearing other entries.

    Also drops it from disabled-extensions, which Shell lets win over
    enabled-extensions.
    """
    gsettings = shutil.which("gsettings")
    if not gsettings:
        return False
    try:
        disabled = _gsettings_get_strv(DISABLED_KEY) or []
        if EXTENSION_UUID in disabled and not _gsettings_set_strv(
            gsettings, DISABLED_KEY, [u for u in disabled if u != EXTENSION_UUID]
        ):
            return False
        existing = _gsettings_get_strv(ENABLED_KEY)
        if existing is None:
            return False  # an unread list must not be overwritten with ours alone
        if EXTENSION_UUID not in existing:
            existing.append(EXTENSION_UUID)
        return _gsettings_set_strv(gsettings, ENABLED_KEY, existing)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
        logger.debug("gsettings enable failed: %s", e)
        return False


def enable() -> dict:
    """CLI / fallback: ensure files exist (user copy if needed) and enable."""
    return ensure_enabled(allow_user_copy=True)


def status() -> dict:
    active = is_extension_active()
    listed = is_listed_enabled()
    packaged = _packaged_extension_dir()
    return {
        "uuid": EXTENSION_UUID,
        "installed": is_installed(),
        "enabled": listed or active,
        "active": active,
        "needs_relogin": listed and not active,
        "blocked": user_extensions_disabled(),
        "path": str(packaged or _user_extensions_dir()),
        "system_path": str(packaged) if packaged else None,
    }
