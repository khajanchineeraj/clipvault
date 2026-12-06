"""Configuration management for ClipVault."""

import contextlib
import fcntl
import json
import logging
import os
import shutil
import tempfile
import time
from pathlib import Path

from .whats_new import INSTALL_MARKER_NAME

logger = logging.getLogger(__name__)

# _read_disk() results for a config file that exists but could not be read,
# or was read but is not a JSON object.
_UNREADABLE = object()
_MALFORMED = object()


def _fsync_dir(path: Path) -> None:
    """Make a rename inside ``path`` durable across a crash."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Config:
    """Manages application configuration."""

    DEFAULT_CONFIG = {
        "max_history": 1000,
        "auto_expire_days": None,
        "auto_mask_secrets": True,
        # Personal/home: when True, nothing is masked anywhere (incl. Always-mask)
        "show_everything": False,
        # Prefer capturing PM copies and masking them (skip is opt-in)
        "skip_password_managers": False,
        # Never sticky across logout — daemon clears True on start
        "incognito_mode": False,
        # Last chosen timer: 5/15/30/60 or None (until off)
        "incognito_duration_minutes": None,
        "ignored_apps": ["KeePassXC", "Bitwarden", "1Password", "LastPass"],
        "keyboard_shortcut": "<Control><Alt>v",
        "enable_tray_icon": True,
        # Privacy
        "memory_only_sensitive": True,  # Sensitive items stay in RAM only (default on)
        "auto_clear_seconds": 30,  # 0=off, 10/30/60/120
        # Security / lock (detailed lock state lives in lock.json)
        "lock_enabled": False,
        # Start daemon at login (systemd user unit / XDG); package enables by default
        "start_at_login": True,
        # One-time GNOME Wayland re-login banner after enabling the Shell extension
        "relogin_banner_dismissed": False,
        "extensions_disabled_banner_dismissed": False,
        # Last ClipVault version for which the What's new notice was dismissed
        "whats_new_seen_version": "",
    }

    def __init__(self, config_path: Path | None = None):
        if config_path is None:
            config_dir = Path.home() / ".config" / "clipvault"
            config_dir_existed = config_dir.exists()
            config_dir.mkdir(parents=True, exist_ok=True)
            config_path = config_dir / "config.json"
        else:
            config_dir_existed = config_path.parent.exists()
            config_path.parent.mkdir(parents=True, exist_ok=True)

        self.config_path = config_path
        if not config_dir_existed:
            # Fresh install: record it now, from whichever entry point created
            # the directory (CLI, daemon or GUI). A later launch then never
            # mistakes this install for an upgrade.
            try:
                (config_path.parent / INSTALL_MARKER_NAME).write_text("1\n", encoding="utf-8")
            except OSError as e:
                logger.error(f"Failed to write install marker: {e}")
        # True if the config directory already existed (prior ClipVault use).
        # What's new uses this with a marker file — not config.json existence —
        # because upgrades may never have written config.json.
        self.config_dir_existed_on_load = config_dir_existed
        # Kept for compatibility; prefer config_dir_existed_on_load / install marker.
        self.config_existed_on_load = config_path.exists()
        self.config = self.DEFAULT_CONFIG.copy()
        self.load()
        # Values as last read from / written to disk; save() writes only keys
        # that differ, so concurrent writers (daemon, CLI) keep each other's keys.
        self._baseline = dict(self.config)
        # Keys passed to set() since the last save: they win over disk even
        # when the requested value equals the baseline.
        self._explicit: set[str] = set()

    def load(self):
        if self.config_path.exists():
            try:
                with open(self.config_path, encoding="utf-8", errors="replace") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    coerced = self._coerce_loaded(loaded)
                    self.config.update(coerced)
                    if hasattr(self, "_baseline"):
                        # A reload is not a local edit: a later save must not
                        # write these values back over a newer disk value.
                        self._baseline.update(coerced)
                        self._explicit.difference_update(coerced)
                else:
                    logger.error("Configuration root must be a JSON object; using defaults")
                logger.info("Configuration loaded")
            except Exception as e:
                logger.error(f"Failed to load config: {e}")
        else:
            logger.info("Using default configuration")

    def _coerce_loaded(self, loaded: dict) -> dict:
        """Keep unknown keys but coerce known ones to safe types."""
        out = dict(loaded)
        defaults = self.DEFAULT_CONFIG

        def as_bool(val, default):
            if isinstance(val, bool):
                return val
            if isinstance(val, (int, float)) and val in (0, 1):
                return bool(val)
            if isinstance(val, str):
                low = val.strip().lower()
                if low in ("1", "true", "yes", "on"):
                    return True
                if low in ("0", "false", "no", "off"):
                    return False
            return default

        def as_int(val, default):
            try:
                return int(val)
            except (TypeError, ValueError):
                return default

        if "max_history" in out:
            mh = as_int(out["max_history"], defaults["max_history"])
            out["max_history"] = max(1, mh) if mh is not None else defaults["max_history"]
        if "auto_expire_days" in out and out["auto_expire_days"] is not None:
            try:
                out["auto_expire_days"] = int(out["auto_expire_days"])
            except (TypeError, ValueError):
                out["auto_expire_days"] = defaults["auto_expire_days"]
        for key in (
            "auto_mask_secrets",
            "show_everything",
            "skip_password_managers",
            "incognito_mode",
            "enable_tray_icon",
            "memory_only_sensitive",
            "lock_enabled",
            "start_at_login",
            "relogin_banner_dismissed",
            "extensions_disabled_banner_dismissed",
        ):
            if key in out:
                out[key] = as_bool(out[key], defaults[key])
        if "whats_new_seen_version" in out and out["whats_new_seen_version"] is not None:
            out["whats_new_seen_version"] = str(out["whats_new_seen_version"])
        if "incognito_duration_minutes" in out and out["incognito_duration_minutes"] is not None:
            try:
                out["incognito_duration_minutes"] = int(out["incognito_duration_minutes"])
            except (TypeError, ValueError):
                out["incognito_duration_minutes"] = None
        if "auto_clear_seconds" in out:
            out["auto_clear_seconds"] = max(0, as_int(out["auto_clear_seconds"], 30))
        if "ignored_apps" in out:
            apps = out["ignored_apps"]
            if isinstance(apps, str):
                out["ignored_apps"] = [apps]
            elif isinstance(apps, list):
                out["ignored_apps"] = [str(a) for a in apps if a is not None]
            else:
                out["ignored_apps"] = list(defaults["ignored_apps"])
        if "keyboard_shortcut" in out:
            out["keyboard_shortcut"] = (
                str(out["keyboard_shortcut"])
                if out["keyboard_shortcut"] is not None
                else defaults["keyboard_shortcut"]
            )
        return out

    def save(self):
        changed = {k: v for k, v in self.config.items() if self._baseline.get(k, object()) != v}
        changed.update({k: self.config[k] for k in self._explicit if k in self.config})
        lock_path = self.config_path.with_name(f".{self.config_path.name}.lock")
        tmp_name = None
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "a", encoding="utf-8") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                merged = dict(self.config)
                on_disk = self._read_disk()
                if on_disk is _UNREADABLE:
                    # The file is there but could not be read: replacing it would
                    # overwrite settings we never saw with this copy's values.
                    logger.error("Failed to save config: existing file is unreadable")
                    return
                if on_disk is _MALFORMED:
                    # Copy (not move) the damaged file, so the active file stays in
                    # place until the replacement is ready; never overwrite a backup.
                    stamp = time.strftime("%Y%m%d-%H%M%S")
                    backup = self.config_path.with_name(f"{self.config_path.name}.corrupt-{stamp}")
                    n = 1
                    while backup.exists():
                        backup = self.config_path.with_name(
                            f"{self.config_path.name}.corrupt-{stamp}-{n}"
                        )
                        n += 1
                    shutil.copy2(self.config_path, backup)
                    logger.error(f"Config file was not valid JSON; kept a copy at {backup}")
                elif on_disk is not None:
                    merged = {**self.config, **on_disk, **changed}
                fd, tmp_name = tempfile.mkstemp(
                    prefix=f".{self.config_path.name}.", suffix=".tmp", dir=self.config_path.parent
                )
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(merged, f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_name, self.config_path)
                tmp_name = None
                # The file now holds merged: record that before the folder sync,
                # so a sync failure cannot leave a stale baseline behind.
                self.config = merged
                self._baseline = dict(merged)
                self._explicit.clear()
                _fsync_dir(self.config_path.parent)
            logger.info("Configuration saved")
        except Exception as e:
            logger.error(f"Failed to save config: {e}")
        finally:
            if tmp_name is not None:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_name)

    def _read_disk(self):
        """Current on-disk settings (coerced); None when absent, _MALFORMED when
        not a JSON object, _UNREADABLE when the file exists but reading it failed."""
        try:
            with open(self.config_path, encoding="utf-8", errors="replace") as f:
                loaded = json.load(f)
        except FileNotFoundError:
            return None
        except OSError:
            return _UNREADABLE
        except ValueError:
            return _MALFORMED
        return self._coerce_loaded(loaded) if isinstance(loaded, dict) else _MALFORMED

    def get(self, key: str, default=None):
        return self.config.get(key, default)

    def set(self, key: str, value):
        self.config[key] = value
        self._explicit.add(key)
        self.save()

    @property
    def max_history(self) -> int:
        try:
            return max(1, int(self.config.get("max_history", 1000)))
        except (TypeError, ValueError):
            return 1000

    @property
    def auto_expire_days(self) -> int | None:
        val = self.config.get("auto_expire_days")
        if val is None:
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    @property
    def auto_mask_secrets(self) -> bool:
        return bool(self.config.get("auto_mask_secrets", True))

    @property
    def show_everything(self) -> bool:
        return bool(self.config.get("show_everything", False))

    @property
    def skip_password_managers(self) -> bool:
        return bool(self.config.get("skip_password_managers", False))

    @property
    def incognito_mode(self) -> bool:
        return bool(self.config.get("incognito_mode", False))

    @property
    def incognito_duration_minutes(self) -> int | None:
        val = self.config.get("incognito_duration_minutes", None)
        if val is None:
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    @property
    def ignored_apps(self) -> list[str]:
        apps = self.config.get("ignored_apps", [])
        if isinstance(apps, str):
            return [apps]
        if isinstance(apps, list):
            return [str(a) for a in apps if a is not None]
        return []

    @property
    def keyboard_shortcut(self) -> str:
        val = self.config.get("keyboard_shortcut", "<Control><Alt>v")
        return str(val) if val is not None else "<Control><Alt>v"

    @property
    def enable_tray_icon(self) -> bool:
        return bool(self.config.get("enable_tray_icon", True))

    @property
    def memory_only_sensitive(self) -> bool:
        return bool(self.config.get("memory_only_sensitive", True))

    @property
    def auto_clear_seconds(self) -> int:
        try:
            return max(0, int(self.config.get("auto_clear_seconds", 30)))
        except (TypeError, ValueError):
            return 30
