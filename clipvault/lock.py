"""App lock management for ClipVault."""

import hashlib
import os
import time
import logging
from typing import Optional, Tuple
from pathlib import Path
import json

logger = logging.getLogger(__name__)

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError, InvalidHash
    ARGON2_AVAILABLE = True
except ImportError:
    logger.warning("argon2-cffi not available, falling back to scrypt")
    ARGON2_AVAILABLE = False


class LockManager:
    """Manages app lock state and authentication."""
    
    # Rate limiting
    MAX_ATTEMPTS = 5
    LOCKOUT_DURATION = 300  # 5 minutes
    
    def __init__(self, config_dir: Optional[Path] = None):
        """Initialize lock manager.
        
        Args:
            config_dir: Configuration directory (defaults to ~/.config/clipvault)
        """
        if config_dir is None:
            config_dir = Path.home() / ".config" / "clipvault"
            config_dir.mkdir(parents=True, exist_ok=True)
        
        self.config_dir = config_dir
        self.lock_file = config_dir / "lock.json"
        self.is_locked = False
        self.lock_enabled = False
        self.use_system_auth = False
        self.pin_hash = None
        self.auto_lock_minutes = 5
        self.last_unlock_time = time.time()
        
        # Rate limiting
        self.failed_attempts = 0
        self.lockout_until = 0
        
        self._load_config()
        
        if ARGON2_AVAILABLE:
            self.ph = PasswordHasher(
                time_cost=2,
                memory_cost=65536,  # 64 MB
                parallelism=1,
                hash_len=32,
                salt_len=16
            )
        else:
            self.ph = None
    
    def _load_config(self):
        """Load lock configuration from file."""
        if not self.lock_file.exists():
            return
        
        try:
            with open(self.lock_file, 'r') as f:
                config = json.load(f)
            
            self.lock_enabled = config.get('enabled', False)
            self.use_system_auth = config.get('use_system_auth', False)
            self.pin_hash = config.get('pin_hash')
            self.auto_lock_minutes = config.get('auto_lock_minutes', 5)
            
            # Start locked if enabled
            self.is_locked = self.lock_enabled
            
            logger.info(f"Lock config loaded: enabled={self.lock_enabled}, system_auth={self.use_system_auth}")
        
        except Exception as e:
            logger.error(f"Failed to load lock config: {e}")
    
    def _save_config(self):
        """Save lock configuration to file."""
        try:
            config = {
                'enabled': self.lock_enabled,
                'use_system_auth': self.use_system_auth,
                'pin_hash': self.pin_hash,
                'auto_lock_minutes': self.auto_lock_minutes
            }
            
            with open(self.lock_file, 'w') as f:
                json.dump(config, f, indent=2)
            
            # Restrict permissions
            os.chmod(self.lock_file, 0o600)
            
        except Exception as e:
            logger.error(f"Failed to save lock config: {e}")
    
    def enable_lock(self, use_system_auth: bool = False, pin: Optional[str] = None):
        """Enable app lock.
        
        Args:
            use_system_auth: Use system password via PAM
            pin: App-specific PIN (required if not using system auth)
        """
        if use_system_auth:
            # Check if PAM is available
            if not self._check_pam_available():
                raise RuntimeError("PAM authentication not available")
            
            self.use_system_auth = True
            self.pin_hash = None
        
        elif pin:
            if len(pin) < 4:
                raise ValueError("PIN must be at least 4 characters")
            
            self.use_system_auth = False
            self.pin_hash = self._hash_pin(pin)
        
        else:
            raise ValueError("Must provide either system_auth or PIN")
        
        self.lock_enabled = True
        self.is_locked = True
        self._save_config()
        
        logger.info(f"App lock enabled (system_auth={use_system_auth})")
    
    def disable_lock(self):
        """Disable app lock."""
        self.lock_enabled = False
        self.is_locked = False
        self.pin_hash = None
        self._save_config()
        
        logger.info("App lock disabled")
    
    def lock(self):
        """Lock the application."""
        if self.lock_enabled:
            self.is_locked = True
            self.last_unlock_time = 0
            logger.info("App locked")
    
    def unlock(self, credential: str) -> Tuple[bool, str]:
        """Attempt to unlock the application.
        
        Args:
            credential: PIN or password
            
        Returns:
            Tuple of (success, error_message)
        """
        if not self.lock_enabled:
            return True, ""
        
        # Check rate limiting
        if self._is_locked_out():
            remaining = int(self.lockout_until - time.time())
            return False, f"Too many failed attempts. Try again in {remaining} seconds."
        
        # Verify credential
        if self.use_system_auth:
            success = self._verify_system_auth(credential)
        else:
            success = self._verify_pin(credential)
        
        if success:
            self.is_locked = False
            self.last_unlock_time = time.time()
            self.failed_attempts = 0
            self.lockout_until = 0
            logger.info("App unlocked")
            return True, ""
        else:
            self.failed_attempts += 1
            
            if self.failed_attempts >= self.MAX_ATTEMPTS:
                self.lockout_until = time.time() + self.LOCKOUT_DURATION
                logger.warning(f"Max attempts reached, locked out until {self.lockout_until}")
                return False, f"Too many failed attempts. Locked out for {self.LOCKOUT_DURATION // 60} minutes."
            
            remaining_attempts = self.MAX_ATTEMPTS - self.failed_attempts
            logger.warning(f"Failed unlock attempt {self.failed_attempts}/{self.MAX_ATTEMPTS}")
            return False, f"Incorrect credential. {remaining_attempts} attempts remaining."
    
    def check_auto_lock(self):
        """Check if app should auto-lock based on idle time."""
        if not self.lock_enabled or self.is_locked:
            return
        
        if self.auto_lock_minutes <= 0:
            return  # Auto-lock disabled
        
        idle_seconds = time.time() - self.last_unlock_time
        idle_minutes = idle_seconds / 60
        
        if idle_minutes >= self.auto_lock_minutes:
            logger.info(f"Auto-locking after {idle_minutes:.1f} minutes idle")
            self.lock()
    
    def update_activity(self):
        """Update last activity time (resets auto-lock timer)."""
        if not self.is_locked:
            self.last_unlock_time = time.time()
    
    def _hash_pin(self, pin: str) -> str:
        """Hash PIN using Argon2id or scrypt.
        
        Args:
            pin: PIN to hash
            
        Returns:
            Hash string
        """
        if ARGON2_AVAILABLE:
            # Argon2id (preferred)
            return self.ph.hash(pin)
        else:
            # Fallback to scrypt
            salt = os.urandom(16)
            # scrypt parameters: N=2^14, r=8, p=1 (OWASP recommended minimum)
            hash_bytes = hashlib.scrypt(
                pin.encode(),
                salt=salt,
                n=2**14,
                r=8,
                p=1,
                dklen=32
            )
            # Store as base64: salt + hash
            import base64
            combined = salt + hash_bytes
            return base64.b64encode(combined).decode('ascii')
    
    def _verify_pin(self, pin: str) -> bool:
        """Verify PIN against stored hash.
        
        Args:
            pin: PIN to verify
            
        Returns:
            True if PIN matches
        """
        if not self.pin_hash:
            return False
        
        try:
            if ARGON2_AVAILABLE:
                # Argon2 verification
                self.ph.verify(self.pin_hash, pin)
                
                # Rehash if parameters changed
                if self.ph.check_needs_rehash(self.pin_hash):
                    self.pin_hash = self.ph.hash(pin)
                    self._save_config()
                
                return True
            
            else:
                # scrypt verification
                import base64
                combined = base64.b64decode(self.pin_hash)
                salt = combined[:16]
                stored_hash = combined[16:]
                
                computed_hash = hashlib.scrypt(
                    pin.encode(),
                    salt=salt,
                    n=2**14,
                    r=8,
                    p=1,
                    dklen=32
                )
                
                # Constant-time comparison
                return hashlib.compare_digest(stored_hash, computed_hash)
        
        except (VerifyMismatchError, InvalidHash, ValueError):
            return False
        except Exception as e:
            logger.error(f"PIN verification error: {e}")
            return False
    
    def _check_pam_available(self) -> bool:
        """Check if PAM authentication is available.
        
        Returns:
            True if PAM is available
        """
        try:
            import pam
            return True
        except ImportError:
            logger.warning("python-pam not available")
            return False
    
    def _verify_system_auth(self, password: str) -> bool:
        """Verify system password via PAM.
        
        Args:
            password: System password
            
        Returns:
            True if password is correct
        """
        try:
            import pam
            import getpass
            
            # Get current username
            username = getpass.getuser()
            
            # Authenticate via PAM
            p = pam.pam()
            result = p.authenticate(username, password)
            
            if not result:
                logger.warning(f"PAM authentication failed: {p.reason}")
            
            return result
        
        except ImportError:
            logger.error("python-pam not available for system authentication")
            return False
        except Exception as e:
            logger.error(f"System authentication error: {e}")
            return False
    
    def _is_locked_out(self) -> bool:
        """Check if currently locked out due to failed attempts.
        
        Returns:
            True if locked out
        """
        if self.lockout_until == 0:
            return False
        
        if time.time() < self.lockout_until:
            return True
        
        # Lockout expired
        self.lockout_until = 0
        self.failed_attempts = 0
        return False
    
    def set_auto_lock_minutes(self, minutes: int):
        """Set auto-lock timeout in minutes.
        
        Args:
            minutes: Minutes of idle time before auto-lock (0 = disabled)
        """
        self.auto_lock_minutes = max(0, minutes)
        self._save_config()
        logger.info(f"Auto-lock set to {minutes} minutes")
    
    def get_lock_status(self) -> dict:
        """Get current lock status.
        
        Returns:
            Dictionary with lock status information
        """
        return {
            'enabled': self.lock_enabled,
            'locked': self.is_locked,
            'use_system_auth': self.use_system_auth,
            'auto_lock_minutes': self.auto_lock_minutes,
            'failed_attempts': self.failed_attempts,
            'locked_out': self._is_locked_out()
        }
