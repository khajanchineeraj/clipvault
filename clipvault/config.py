"""Configuration management for ClipVault."""

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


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
    }

    def __init__(self, config_path: Path | None = None):
        if config_path is None:
            config_dir = Path.home() / ".config" / "clipvault"
            config_dir.mkdir(parents=True, exist_ok=True)
            config_path = config_dir / "config.json"

        self.config_path = config_path
        self.config = self.DEFAULT_CONFIG.copy()
        self.load()

    def load(self):
        if self.config_path.exists():
            try:
                with open(self.config_path) as f:
                    loaded = json.load(f)
                    self.config.update(loaded)
                logger.info("Configuration loaded")
            except Exception as e:
                logger.error(f"Failed to load config: {e}")
        else:
            logger.info("Using default configuration")

    def save(self):
        try:
            with open(self.config_path, "w") as f:
                json.dump(self.config, f, indent=2)
            logger.info("Configuration saved")
        except Exception as e:
            logger.error(f"Failed to save config: {e}")

    def get(self, key: str, default=None):
        return self.config.get(key, default)

    def set(self, key: str, value):
        self.config[key] = value
        self.save()

    @property
    def max_history(self) -> int:
        return self.config["max_history"]

    @property
    def auto_expire_days(self) -> int | None:
        return self.config["auto_expire_days"]

    @property
    def auto_mask_secrets(self) -> bool:
        return self.config["auto_mask_secrets"]

    @property
    def show_everything(self) -> bool:
        return bool(self.config.get("show_everything", False))

    @property
    def skip_password_managers(self) -> bool:
        return self.config["skip_password_managers"]

    @property
    def incognito_mode(self) -> bool:
        return self.config["incognito_mode"]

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
        return self.config["ignored_apps"]

    @property
    def keyboard_shortcut(self) -> str:
        return self.config["keyboard_shortcut"]

    @property
    def enable_tray_icon(self) -> bool:
        return self.config["enable_tray_icon"]

    @property
    def memory_only_sensitive(self) -> bool:
        return self.config.get("memory_only_sensitive", True)

    @property
    def auto_clear_seconds(self) -> int:
        return int(self.config.get("auto_clear_seconds", 30))
