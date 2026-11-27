"""Configuration management for ClipboardX."""

import json
from pathlib import Path
from typing import Optional, List
import logging

logger = logging.getLogger(__name__)


class Config:
    """Manages application configuration."""
    
    DEFAULT_CONFIG = {
        "max_history": 1000,
        "auto_expire_days": None,
        "auto_mask_secrets": True,
        "skip_password_managers": True,
        "incognito_mode": False,
        "ignored_apps": ["KeePassXC", "Bitwarden", "1Password", "LastPass"],
        "keyboard_shortcut": "Super+V",
        "enable_tray_icon": True,
    }
    
    def __init__(self, config_path: Optional[Path] = None):
        """Initialize configuration.
        
        Args:
            config_path: Path to config file. Defaults to ~/.config/clipboardx/config.json
        """
        if config_path is None:
            config_dir = Path.home() / ".config" / "clipboardx"
            config_dir.mkdir(parents=True, exist_ok=True)
            config_path = config_dir / "config.json"
        
        self.config_path = config_path
        self.config = self.DEFAULT_CONFIG.copy()
        self.load()
    
    def load(self):
        """Load configuration from file."""
        if self.config_path.exists():
            try:
                with open(self.config_path, 'r') as f:
                    loaded = json.load(f)
                    self.config.update(loaded)
                logger.info("Configuration loaded")
            except Exception as e:
                logger.error(f"Failed to load config: {e}")
        else:
            logger.info("Using default configuration")
    
    def save(self):
        """Save configuration to file."""
        try:
            with open(self.config_path, 'w') as f:
                json.dump(self.config, f, indent=2)
            logger.info("Configuration saved")
        except Exception as e:
            logger.error(f"Failed to save config: {e}")
    
    def get(self, key: str, default=None):
        """Get configuration value."""
        return self.config.get(key, default)
    
    def set(self, key: str, value):
        """Set configuration value."""
        self.config[key] = value
        self.save()
    
    @property
    def max_history(self) -> int:
        """Maximum history entries."""
        return self.config["max_history"]
    
    @property
    def auto_expire_days(self) -> Optional[int]:
        """Auto-expire days."""
        return self.config["auto_expire_days"]
    
    @property
    def auto_mask_secrets(self) -> bool:
        """Auto-mask secrets in UI."""
        return self.config["auto_mask_secrets"]
    
    @property
    def skip_password_managers(self) -> bool:
        """Skip password manager content."""
        return self.config["skip_password_managers"]
    
    @property
    def incognito_mode(self) -> bool:
        """Incognito mode enabled."""
        return self.config["incognito_mode"]
    
    @property
    def ignored_apps(self) -> List[str]:
        """List of ignored application names."""
        return self.config["ignored_apps"]
    
    @property
    def keyboard_shortcut(self) -> str:
        """Configured keyboard shortcut."""
        return self.config["keyboard_shortcut"]
    
    @property
    def enable_tray_icon(self) -> bool:
        """Enable tray icon."""
        return self.config["enable_tray_icon"]
