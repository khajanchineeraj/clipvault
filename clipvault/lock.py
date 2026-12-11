"""App lock management for ClipVault."""

import hashlib
import hmac
import json
import logging
import math
import os
import tempfile
import time
from pathlib import Path

from . import paths
from .config import _fsync_dir

logger = logging.getLogger(__name__)

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHash, VerifyMismatchError

    ARGON2_AVAILABLE = True
except ImportError:  # pragma: no cover  # argon2-cffi is a required runtime dep in CI/.deb
    logger.warning("argon2-cffi not available, falling back to scrypt")
    ARGON2_AVAILABLE = False
    PasswordHasher = None  # type: ignore[misc, assignment]
    InvalidHash = type("InvalidHash", (Exception,), {})  # type: ignore[misc, assignment]
    VerifyMismatchError = type("VerifyMismatchError", (Exception,), {})  # type: ignore[misc, assignment]


DAMAGED_MESSAGE = (
    "Lock settings are damaged. Turn the lock off below, then set a new PIN in Preferences."
)


def _read_lock_json(path: Path) -> dict | None:
    """The settings in ``path``, or None if it is missing, unreadable or not a JSON object."""
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        # RecursionError: deeply nested JSON. Treat it as damaged, never crash startup.
        return None
    return data if isinstance(data, dict) else None


def _legacy_lock_file() -> Path:
    """Where lock.json lived before 0.3.10, whatever XDG_CONFIG_HOME says."""
    return Path.home() / ".config" / "clipvault" / "lock.json"


def _write_private_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` (0600) so ``path`` is never left partly written.

    The bytes go to a temp file in the same directory, are fsynced, then
    os.replace() swaps it in and the directory is fsynced. On an error before
    the swap only that temp file is removed and the error is raised; an
    existing ``path`` is left as it was. After the swap the write counts as
    done; a directory-sync error is only logged (CV-15).
    """
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    # The new file is in place now; a failed directory sync only weakens crash
    # durability, so it must not look like a failed write to callers.
    try:
        _fsync_dir(path.parent)
    except OSError as e:
        logger.warning(f"Lock settings saved, but the folder could not be synced: {e}")


class LockManager:
    """Manages app lock state and authentication."""

    # Rate limiting: every MAX_ATTEMPTS wrong credentials in a row lock the
    # entry for the next duration (30 s, 2 min, then 5 min for every later
    # lockout). A correct credential resets the escalation. Kept in memory only.
    MAX_ATTEMPTS = 5
    LOCKOUT_DURATIONS = (30, 120, 300)

    def __init__(self, config_dir: Path | None = None):
        """Initialize lock manager.

        Args:
            config_dir: Configuration directory (defaults to paths.config_dir(),
                which honours XDG_CONFIG_HOME)
        """
        if config_dir is None:
            config_dir = self._carry_over_legacy_lock(paths.config_dir())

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
        self.lockout_count = 0
        # lock.json exists but cannot be read: stay locked, no credential unlocks.
        self.config_damaged = False
        # Called after every change to is_locked or lock_enabled (CV-25).
        self._listeners: list = []

        self._load_config()

        if ARGON2_AVAILABLE:
            self.ph = PasswordHasher(
                time_cost=2,
                memory_cost=65536,  # 64 MB
                parallelism=1,
                hash_len=32,
                salt_len=16,
            )
        else:
            self.ph = None

    @staticmethod
    def _carry_over_legacy_lock(config_dir: Path) -> Path:
        """Keep a lock set up under ~/.config when XDG_CONFIG_HOME points elsewhere.

        Before 0.3.10 lock.json always lived in ~/.config/clipvault. If the XDG
        config dir has no lock.json yet, copy the old one there (0600) so an
        enabled lock is never dropped by the move. If the copy fails, use the
        old directory. A readable lock.json in the XDG dir always wins; a
        damaged one is replaced by a readable old one (CV-15, fail closed).
        """
        target = config_dir / "lock.json"
        legacy = _legacy_lock_file()
        if _read_lock_json(target) is not None or not legacy.is_file():
            return config_dir
        if _read_lock_json(legacy) is None:
            # Both damaged or only a damaged old file: load it so it fails closed.
            return config_dir if target.exists() else legacy.parent
        try:
            _write_private_atomic(target, legacy.read_bytes())
        except OSError as e:
            logger.warning(f"Could not copy the old lock settings, using them in place: {e}")
            return legacy.parent
        logger.info("Copied lock settings from ~/.config/clipvault to the XDG config dir")
        return config_dir

    def _load_config(self):
        """Load lock configuration from file."""
        if not self.lock_file.exists():
            return

        config = _read_lock_json(self.lock_file)
        if config is None:
            # Fail closed (CV-15): a damaged file must never turn the lock off.
            logger.error("Lock settings file is damaged; staying locked")
            self.config_damaged = True
            self.lock_enabled = True
            self.is_locked = True
            self.use_system_auth = False
            self.pin_hash = None
            return

        self.lock_enabled = config.get("enabled", False)
        self.use_system_auth = config.get("use_system_auth", False)
        self.pin_hash = config.get("pin_hash")
        self.auto_lock_minutes = config.get("auto_lock_minutes", 5)

        # Start locked if enabled
        self.is_locked = self.lock_enabled

        logger.info(
            f"Lock config loaded: enabled={self.lock_enabled}, system_auth={self.use_system_auth}"
        )

    def _save_config(self):
        """Save lock configuration to file.

        Skipped while the file is damaged: saving the locked placeholder would
        replace the damaged file with one that looks valid but no PIN opens,
        and the recovery message would be gone (CV-15). enable_lock() and
        reset_damaged_lock() clear the damaged state first, so they still save.
        """
        if self.config_damaged:
            logger.warning("Lock settings are damaged; not saving until the lock is reset")
            return
        try:
            config = {
                "enabled": self.lock_enabled,
                "use_system_auth": self.use_system_auth,
                "pin_hash": self.pin_hash,
                "auto_lock_minutes": self.auto_lock_minutes,
            }

            _write_private_atomic(self.lock_file, json.dumps(config, indent=2).encode())

        except Exception as e:
            logger.error(f"Failed to save lock config: {e}")

    def add_listener(self, callback) -> None:
        """Call ``callback()`` after each lock-state change (CV-25).

        A change is any switch of ``is_locked`` or ``lock_enabled``: lock,
        unlock, auto-lock, turning the lock on or off, and resetting a damaged
        lock. The app uses it to rebuild the tray snapshot, so a locked app
        never leaves readable clips in the tray menu.
        """
        self._listeners.append(callback)

    def _notify(self) -> None:
        for callback in list(self._listeners):
            try:
                callback()
            except Exception as e:
                logger.warning("Lock listener failed: %s", e)

    def enable_lock(self, use_system_auth: bool = False, pin: str | None = None):
        """Enable app lock.

        Args:
            use_system_auth: Use system password via PAM
            pin: App-specific PIN (required if not using system auth)

        Raises RuntimeError while a working lock is on: changing the PIN or
        method then needs the current credential, via disable_lock() (CV-20).
        A damaged lock can still get a new PIN, as its recovery (CV-15).
        """
        if self.lock_enabled and not self.config_damaged:
            raise RuntimeError("Lock is on; turn it off with the current PIN first")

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
        self.config_damaged = False
        self._save_config()
        self._notify()

        logger.info(f"App lock enabled (system_auth={use_system_auth})")

    def disable_lock(self, credential: str) -> tuple[bool, str]:
        """Turn the app lock off, only with the current PIN or password (CV-20).

        The credential is checked like unlock(): wrong ones count toward the
        lockout, and a damaged lock.json refuses every credential. Use
        reset_damaged_lock() for that case.

        Returns:
            Tuple of (success, error_message)
        """
        if self.lock_enabled:
            ok, msg = self._check_credential(credential)
            if not ok:
                return False, msg
        self._turn_off()
        logger.info("App lock disabled")
        return True, ""

    def reset_damaged_lock(self) -> bool:
        """Turn the lock off when lock.json is damaged; no credential needed.

        No PIN can be checked against a damaged file, and anyone who can damage
        it can already delete it (the lock is UI-only), so this is the recovery
        path (CV-15, CV-20). Does nothing unless the settings are damaged.

        Returns:
            True if the lock was reset
        """
        if not self.config_damaged:
            return False
        self._turn_off()
        logger.warning("Damaged lock settings reset; app lock is off")
        return True

    def recovery_files(self) -> list[Path]:
        """Files to delete to reset a forgotten PIN (CV-20).

        lock.json, plus the pre-0.3.10 ~/.config copy when it is elsewhere and
        exists: _carry_over_legacy_lock() copies that one back at start.
        """
        files = [self.lock_file]
        legacy = _legacy_lock_file()
        if legacy != self.lock_file and legacy.is_file():
            files.append(legacy)
        return files

    def _turn_off(self):
        self.lock_enabled = False
        self.is_locked = False
        self.pin_hash = None
        self.config_damaged = False
        self._save_config()
        self._notify()

    def lock(self):
        """Lock the application."""
        if self.lock_enabled:
            was_locked = self.is_locked
            self.is_locked = True
            self.last_unlock_time = 0
            logger.info("App locked")
            if not was_locked:
                self._notify()

    def unlock(self, credential: str) -> tuple[bool, str]:
        """Attempt to unlock the application.

        Args:
            credential: PIN or password

        Returns:
            Tuple of (success, error_message)
        """
        if not self.lock_enabled:
            return True, ""

        ok, msg = self._check_credential(credential)
        if ok:
            self.is_locked = False
            self.last_unlock_time = time.time()
            logger.info("App unlocked")
            self._notify()
        return ok, msg

    def _check_credential(self, credential: str) -> tuple[bool, str]:
        """Check the PIN or password, with the damaged-file and lockout rules.

        A correct credential resets the failure count and lockout; a wrong one
        counts toward the next lockout.

        Returns:
            Tuple of (success, error_message)
        """
        if self.config_damaged:
            return False, DAMAGED_MESSAGE

        # Check rate limiting
        if self._is_locked_out():
            return False, self.lockout_message()

        # Verify credential
        if self.use_system_auth:
            success = self._verify_system_auth(credential)
        else:
            success = self._verify_pin(credential)

        if success:
            self.failed_attempts = 0
            self.lockout_until = 0
            self.lockout_count = 0
            return True, ""

        self.failed_attempts += 1

        if self.failed_attempts >= self.MAX_ATTEMPTS:
            step = min(self.lockout_count, len(self.LOCKOUT_DURATIONS) - 1)
            duration = self.LOCKOUT_DURATIONS[step]
            self.lockout_count += 1
            self.lockout_until = time.time() + duration
            logger.warning(f"Max attempts reached, locked out for {duration} s")
            return False, self.lockout_message()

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
            hash_bytes = hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
            # Store as base64: salt + hash
            import base64

            combined = salt + hash_bytes
            return base64.b64encode(combined).decode("ascii")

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

                computed_hash = hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)

                # Constant-time comparison
                return hmac.compare_digest(stored_hash, computed_hash)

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
            import importlib.util

            return importlib.util.find_spec("pam") is not None
        except Exception:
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
            import getpass

            import pam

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

    def lockout_remaining(self) -> int:
        """Whole seconds left in the current lockout (0 when not locked out)."""
        if not self._is_locked_out():
            return 0
        return math.ceil(self.lockout_until - time.time())

    def lockout_message(self) -> str:
        """Lock-screen text for the current lockout, e.g. "... Try again in 1:05."."""
        remaining = self.lockout_remaining()
        minutes, seconds = divmod(remaining, 60)
        return f"Too many failed attempts. Try again in {minutes}:{seconds:02d}."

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
            "enabled": self.lock_enabled,
            "locked": self.is_locked,
            "use_system_auth": self.use_system_auth,
            "auto_lock_minutes": self.auto_lock_minutes,
            "failed_attempts": self.failed_attempts,
            "locked_out": self._is_locked_out(),
        }
