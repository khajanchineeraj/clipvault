"""Configuration management for ClipVault."""

import contextlib
import fcntl
import json
import logging
import os
import shutil
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from . import __version__
from .whats_new import INSTALL_MARKER_NAME

logger = logging.getLogger(__name__)

# _read_disk() results for a config file that exists but could not be read,
# or was read but is not a JSON object.
_UNREADABLE = object()
_MALFORMED = object()

# Set when a damaged config.json was replaced; the window shows it until dismissed.
RESTORE_NOTICE_KEY = "config_restore_notice"
# True while the settings in effect are defaults put in place by a restore
# (no usable copy). Kept in the backup copy, so restoring that copy later is
# reported as defaults, not as settings the user saved. Cleared by the first
# save that changes a real setting.
RESTORED_DEFAULTS_KEY = "restored_defaults"
# Bookkeeping keys: saving them is not the user choosing settings.
_NOT_USER_SETTINGS = frozenset(
    {
        RESTORE_NOTICE_KEY,
        RESTORED_DEFAULTS_KEY,
        "whats_new_seen_version",
        "whats_new_last_running_version",
        "relogin_banner_dismissed",
        # Old key: a dismissal of the pre-CV-8 banner text. Left in config.json
        # but unused, so the corrected banner shows once.
        "extensions_disabled_banner_dismissed",
        "extensions_disabled_banner_dismissed_v2",
    }
)


def restore_notice_message(notice) -> str | None:
    """Plain-language banner text for a config restore notice, or None."""
    if not isinstance(notice, dict):
        return None
    restored_from = notice.get("restored_from")
    if restored_from:
        try:
            when = datetime.fromisoformat(str(restored_from)).astimezone()
        except ValueError:
            when = None
        if when is not None:
            stamp = f"{when.day} {when.strftime('%b %Y, %H:%M')}"
            return (
                "Your settings could not be read, so ClipVault restored "
                f"the settings saved on {stamp}."
            )
    return "Your settings could not be read, so ClipVault went back to the default settings."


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
        "extensions_disabled_banner_dismissed_v2": False,
        # Last ClipVault version for which the What's new notice was dismissed
        "whats_new_seen_version": "",
        # {"restored_from": ISO time or None} after a damaged config.json was replaced
        RESTORE_NOTICE_KEY: None,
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
                # The version that created the directory: What's new compares it
                # with the running version when the window first opens.
                (config_path.parent / INSTALL_MARKER_NAME).write_text(
                    f"{__version__}\n", encoding="utf-8"
                )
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
        # Set by clear_restore_notice(): the notice the user dismissed. Kept
        # until that clearing is saved (or dropped by a reload), so a retry
        # after a failed save still keeps a newer restore notice.
        self._dismissed_notice = None

    @property
    def last_good_path(self) -> Path:
        """Copy of the last config.json that was read or written successfully."""
        return self.config_path.with_name(f"{self.config_path.name}.last-good")

    @property
    def _lock_path(self) -> Path:
        return self.config_path.with_name(f".{self.config_path.name}.lock")

    def load(self):
        on_disk = self._read_disk()
        if on_disk is None:
            logger.info("Using default configuration")
            return
        if on_disk is _UNREADABLE:
            logger.error("Failed to load config: file is unreadable")
            return
        if on_disk is _MALFORMED:
            on_disk = self._recover_malformed()
            if on_disk is None:
                return
        else:
            on_disk = self._refresh_last_good_locked(on_disk)
        self.config.update(on_disk)
        if hasattr(self, "_baseline"):
            # A reload is not a local edit: a later save must not
            # write these values back over a newer disk value.
            self._baseline.update(on_disk)
            self._explicit.difference_update(on_disk)
            if RESTORE_NOTICE_KEY in on_disk:
                # A pending dismissal was dropped in favour of the file.
                self._dismissed_notice = None
        logger.info("Configuration loaded")

    def _recover_malformed(self) -> dict | None:
        """Replace a damaged config.json with the last good copy (or defaults).

        Returns the settings now in effect, or None if the file was fixed or
        removed meanwhile and there is nothing to apply.
        """
        try:
            with open(self._lock_path, "a", encoding="utf-8") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                on_disk = self._read_disk()
                if on_disk is not _MALFORMED:
                    # Another writer fixed or removed it while we waited.
                    return on_disk if isinstance(on_disk, dict) else None
                self._backup_malformed()
                restored = self._restore_data()
                try:
                    self._write_json(self.config_path, restored)
                except OSError as e:
                    logger.error(f"Failed to replace damaged config: {e}")
                return self._coerce_loaded(restored)
        except OSError as e:
            logger.error(f"Failed to recover config: {e}")
            return None

    def _backup_malformed(self) -> None:
        # Copy (not move) the damaged file, so the active file stays in
        # place until the replacement is ready; never overwrite a backup.
        damaged = self.config_path.read_bytes()
        for existing in self.config_path.parent.glob(f"{self.config_path.name}.corrupt-*"):
            # A failed replace is retried on every load: keep one copy, not one per try.
            with contextlib.suppress(OSError):
                if existing.read_bytes() == damaged:
                    return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = self.config_path.with_name(f"{self.config_path.name}.corrupt-{stamp}")
        n = 1
        while backup.exists():
            backup = self.config_path.with_name(f"{self.config_path.name}.corrupt-{stamp}-{n}")
            n += 1
        shutil.copy2(self.config_path, backup)
        logger.error(f"Config file was not valid JSON; kept a copy at {backup}")

    def _restore_data(self) -> dict:
        """Settings to put in place of a damaged file, with the user notice.

        A full snapshot (defaults, then the copy): a running instance applies
        every key, so none of its own values outlive the restore.
        """
        restored, restored_from = self.DEFAULT_CONFIG.copy(), None
        try:
            with open(self.last_good_path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                restored.update(loaded)
                if loaded.get(RESTORED_DEFAULTS_KEY) is not True:
                    mtime = os.stat(self.last_good_path).st_mtime
                    restored_from = datetime.fromtimestamp(mtime).astimezone().isoformat()
        except (OSError, ValueError, RecursionError):
            pass
        if restored_from:
            logger.warning("Restored config from the last good copy")
        else:
            # No copy, or the copy is itself an earlier defaults restore.
            restored[RESTORED_DEFAULTS_KEY] = True
            logger.warning("No saved settings to restore; restored defaults")
        # A fresh id per restore: two restores with the same date (or both to
        # defaults) are still different notices, so dismissing one keeps the other.
        restored[RESTORE_NOTICE_KEY] = {"restored_from": restored_from, "id": uuid.uuid4().hex}
        return restored

    def _refresh_last_good_locked(self, settings: dict) -> dict:
        """Refresh the copy under the config lock from a fresh read, so a save
        that lands after our first read is never replaced by older settings.

        Returns the settings to apply: the fresh read, or ``settings`` when the
        file changed shape meanwhile or the lock is unavailable.
        """
        try:
            with open(self._lock_path, "a", encoding="utf-8") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                fresh = self._read_disk()
                if isinstance(fresh, dict):
                    # A full snapshot of the saved settings this instance runs
                    # with: a file that omits a setting leaves the running value
                    # in place, so the copy keeps it too. Built from the
                    # baseline, not self.config, so an edit whose save failed
                    # never lands in the copy.
                    saved = getattr(self, "_baseline", self.config)
                    self._refresh_last_good({**saved, **fresh})
                    return fresh
        except OSError as e:
            logger.error(f"Failed to update the config backup copy: {e}")
        return settings

    def _refresh_last_good(self, settings: dict) -> None:
        """Keep the last good copy in step with a config.json that read cleanly."""
        current = {k: v for k, v in settings.items() if k != RESTORE_NOTICE_KEY}
        try:
            with open(self.last_good_path, encoding="utf-8") as f:
                if self._coerce_loaded(json.load(f)) == current:
                    return
        except (OSError, ValueError, RecursionError, TypeError, AttributeError):
            pass
        try:
            self._write_json(self.last_good_path, current)
            # Date the copy by when those settings were saved, not by now.
            st = os.stat(self.config_path)
            os.utime(self.last_good_path, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError as e:
            logger.error(f"Failed to update the config backup copy: {e}")

    def _write_json(self, path: Path, data: dict) -> None:
        """Atomically replace ``path`` with ``data``; the folder sync is the caller's job."""
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, path)
            tmp_name = None
        finally:
            if tmp_name is not None:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_name)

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
            except (TypeError, ValueError, OverflowError):
                return default

        if "max_history" in out:
            mh = as_int(out["max_history"], defaults["max_history"])
            out["max_history"] = max(1, mh) if mh is not None else defaults["max_history"]
        if "auto_expire_days" in out and out["auto_expire_days"] is not None:
            try:
                out["auto_expire_days"] = int(out["auto_expire_days"])
            except (TypeError, ValueError, OverflowError):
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
            "extensions_disabled_banner_dismissed_v2",
        ):
            if key in out:
                out[key] = as_bool(out[key], defaults[key])
        if "whats_new_seen_version" in out and out["whats_new_seen_version"] is not None:
            out["whats_new_seen_version"] = str(out["whats_new_seen_version"])
        if "incognito_duration_minutes" in out and out["incognito_duration_minutes"] is not None:
            try:
                out["incognito_duration_minutes"] = int(out["incognito_duration_minutes"])
            except (TypeError, ValueError, OverflowError):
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
        # Always a stored bool (absent means False), so a value read from disk
        # replaces a stale True held by another running instance.
        out[RESTORED_DEFAULTS_KEY] = out.get(RESTORED_DEFAULTS_KEY) is True
        if RESTORE_NOTICE_KEY in out:
            notice = out[RESTORE_NOTICE_KEY]
            if isinstance(notice, dict):
                src, nid = notice.get("restored_from"), notice.get("id")
                out[RESTORE_NOTICE_KEY] = {
                    "restored_from": str(src) if src else None,
                    "id": str(nid) if nid else None,
                }
            else:
                out[RESTORE_NOTICE_KEY] = None
        return out

    def save(self):
        changed = {k: v for k, v in self.config.items() if self._baseline.get(k, object()) != v}
        changed.update({k: self.config[k] for k in self._explicit if k in self.config})
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._lock_path, "a", encoding="utf-8") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                merged = dict(self.config)
                on_disk = self._read_disk()
                if on_disk is _UNREADABLE:
                    # The file is there but could not be read: replacing it would
                    # overwrite settings we never saw with this copy's values.
                    logger.error("Failed to save config: existing file is unreadable")
                    return
                if on_disk is _MALFORMED:
                    # Damaged since we last read it: start from the last good copy,
                    # then apply this copy's own edits on top.
                    self._backup_malformed()
                    restored = self._coerce_loaded(self._restore_data())
                    merged = {**self.config, **restored, **changed}
                    merged[RESTORE_NOTICE_KEY] = restored[RESTORE_NOTICE_KEY]
                elif on_disk is not None:
                    newer = on_disk.get(RESTORE_NOTICE_KEY)
                    if self._dismissed_notice is not None and newer not in (
                        None,
                        self._dismissed_notice,
                    ):
                        # Another process restored again after the user saw the
                        # banner: keep that notice for the user to see.
                        changed.pop(RESTORE_NOTICE_KEY, None)
                    merged = {**self.config, **on_disk, **changed}
                if any(k not in _NOT_USER_SETTINGS for k in changed):
                    # The user chose settings: these are no longer bare defaults.
                    # Written as False (not removed): other instances then read it.
                    merged[RESTORED_DEFAULTS_KEY] = False
                self._write_json(self.config_path, merged)
                # The file now holds merged: record that before the folder sync,
                # so a sync failure cannot leave a stale baseline behind.
                self.config = merged
                self._baseline = dict(merged)
                self._explicit.clear()
                self._dismissed_notice = None
                _fsync_dir(self.config_path.parent)
                try:
                    good = {k: v for k, v in merged.items() if k != RESTORE_NOTICE_KEY}
                    self._write_json(self.last_good_path, good)
                except OSError as e:
                    logger.error(f"Failed to update the config backup copy: {e}")
            logger.info("Configuration saved")
        except Exception as e:
            logger.error(f"Failed to save config: {e}")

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
        except (ValueError, RecursionError):  # bad JSON, or nested too deep to decode
            return _MALFORMED
        return self._coerce_loaded(loaded) if isinstance(loaded, dict) else _MALFORMED

    def get(self, key: str, default=None):
        return self.config.get(key, default)

    def set(self, key: str, value):
        if key == RESTORE_NOTICE_KEY:
            self._dismissed_notice = None  # an explicit change is unconditional
        self.config[key] = value
        self._explicit.add(key)
        self.save()

    def clear_restore_notice(self, seen) -> None:
        """Clear the settings-restored notice the user dismissed (``seen``).

        A different notice already on disk (a later restore by another process)
        is kept and loaded instead, so that restore is not hidden unseen.
        """
        self.config[RESTORE_NOTICE_KEY] = None
        self._explicit.add(RESTORE_NOTICE_KEY)
        self._dismissed_notice = seen
        self.save()

    @property
    def max_history(self) -> int:
        try:
            return max(1, int(self.config.get("max_history", 1000)))
        except (TypeError, ValueError, OverflowError):
            return 1000

    @property
    def auto_expire_days(self) -> int | None:
        val = self.config.get("auto_expire_days")
        if val is None:
            return None
        try:
            return int(val)
        except (TypeError, ValueError, OverflowError):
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
        except (TypeError, ValueError, OverflowError):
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
        except (TypeError, ValueError, OverflowError):
            return 30
