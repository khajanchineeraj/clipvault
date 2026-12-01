"""Encryption utilities for clipboard data using AES-GCM."""

import base64
import logging
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)


class CryptoManager:
    """Manages encryption/decryption of clipboard data."""

    def __init__(self):
        """Initialize crypto manager."""
        self.key = None
        self._aesgcm = None

    def set_key(self, key: bytes):
        """Set encryption key (must be 32 bytes for AES-256).

        Args:
            key: 32-byte encryption key
        """
        if len(key) != 32:
            raise ValueError("Key must be 32 bytes for AES-256")

        self.key = key
        self._aesgcm = AESGCM(key)
        logger.info("Encryption key set")

    def generate_key(self) -> bytes:
        """Generate a new random 32-byte encryption key.

        Returns:
            32-byte random key
        """
        return os.urandom(32)

    def derive_key_from_password(self, password: str, salt: bytes) -> bytes:
        """Derive encryption key from password using PBKDF2.

        Args:
            password: User password
            salt: Salt for key derivation (16+ bytes)

        Returns:
            32-byte derived key
        """
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=600000,  # OWASP recommendation
        )
        return kdf.derive(password.encode())

    def encrypt(self, plaintext: bytes) -> bytes:
        """Encrypt data using AES-256-GCM.

        Args:
            plaintext: Data to encrypt

        Returns:
            Encrypted data with format: nonce (12 bytes) + ciphertext + tag
        """
        if not self._aesgcm:
            raise ValueError("Encryption key not set")

        # Generate random nonce (96 bits for GCM)
        nonce = os.urandom(12)

        # Encrypt and get ciphertext with authentication tag
        ciphertext = self._aesgcm.encrypt(nonce, plaintext, None)

        # Return nonce + ciphertext (ciphertext already includes tag)
        return nonce + ciphertext

    def decrypt(self, encrypted_data: bytes) -> bytes:
        """Decrypt data encrypted with encrypt().

        Args:
            encrypted_data: Data encrypted by encrypt()

        Returns:
            Decrypted plaintext

        Raises:
            ValueError: If decryption fails (wrong key or corrupted data)
        """
        if not self._aesgcm:
            raise ValueError("Encryption key not set")

        if len(encrypted_data) < 12:
            raise ValueError("Invalid encrypted data: too short")

        # Extract nonce and ciphertext
        nonce = encrypted_data[:12]
        ciphertext = encrypted_data[12:]

        # Decrypt and verify authentication tag
        try:
            plaintext = self._aesgcm.decrypt(nonce, ciphertext, None)
            return plaintext
        except Exception as e:
            raise ValueError(f"Decryption failed: {e}") from e

    def encrypt_text(self, text: str) -> bytes:
        """Encrypt text string.

        Args:
            text: Text to encrypt

        Returns:
            Encrypted data
        """
        return self.encrypt(text.encode("utf-8"))

    def decrypt_text(self, encrypted_data: bytes) -> str:
        """Decrypt to text string.

        Args:
            encrypted_data: Encrypted data

        Returns:
            Decrypted text

        Raises:
            ValueError: If decryption or UTF-8 decode fails
        """
        plaintext = self.decrypt(encrypted_data)
        try:
            return plaintext.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError(f"Decrypted payload is not valid UTF-8: {e}") from e

    def secure_clear(self):
        """Securely clear the encryption key from memory."""
        if self.key:
            # Overwrite key in memory before deleting
            self.key = bytearray(32)
            self.key = None
        self._aesgcm = None
        logger.info("Encryption key cleared from memory")


def get_keyring_manager():
    """Get appropriate keyring manager based on available backends.

    Set ``CLIPVAULT_FORCE_FILE_KEYRING=1`` to skip libsecret (CI / headless smoke).

    Returns:
        KeyringManager instance
    """
    import os

    from .sandbox import detect_sandbox

    sandbox = detect_sandbox()
    if os.environ.get("CLIPVAULT_FORCE_FILE_KEYRING", "").strip() in ("1", "true", "yes"):
        logger.info("CLIPVAULT_FORCE_FILE_KEYRING set; using fallback file key")
        return FallbackKeyringManager()
    try:
        import gi

        gi.require_version("Secret", "1")
        from gi.repository import Secret  # noqa: F401

        return GnomeKeyringManager()
    except (ImportError, ValueError):
        logger.warning(
            "GNOME Keyring not available under %s; using fallback file key "
            "(Flatpak needs --talk-name=org.freedesktop.secrets; Snap needs "
            "password-manager-service)",
            sandbox.kind,
        )
        return FallbackKeyringManager()


class GnomeKeyringManager:
    """Manages encryption key storage in GNOME Keyring via libsecret."""

    SCHEMA = None

    def __init__(self):
        """Initialize GNOME Keyring manager."""
        import gi

        from . import KEYRING_SCHEMA

        gi.require_version("Secret", "1")
        from gi.repository import Secret

        self.SCHEMA_NAME = KEYRING_SCHEMA
        # Define schema for storing the key
        self.SCHEMA = Secret.Schema.new(
            self.SCHEMA_NAME,
            Secret.SchemaFlags.NONE,
            {
                "application": Secret.SchemaAttributeType.STRING,
                "key_id": Secret.SchemaAttributeType.STRING,
            },
        )
        self.Secret = Secret
        logger.info("Using GNOME Keyring for key storage")

    def store_key(self, key: bytes) -> bool:
        """Store encryption key in GNOME Keyring.

        Args:
            key: Encryption key to store

        Returns:
            True if successful
        """
        try:
            # Store as base64 to safely handle binary data
            key_b64 = base64.b64encode(key).decode("ascii")

            result = self.Secret.password_store_sync(
                self.SCHEMA,
                {"application": "clipvault", "key_id": "main_encryption_key"},
                self.Secret.COLLECTION_DEFAULT,
                "ClipVault Encryption Key",
                key_b64,
                None,
            )

            logger.info("Encryption key stored in GNOME Keyring")
            return result

        except Exception as e:
            logger.error(f"Failed to store key in keyring: {e}")
            return False

    def retrieve_key(self) -> bytes | None:
        """Retrieve encryption key from GNOME Keyring.

        Returns:
            Encryption key or None if not found
        """
        try:
            key_b64 = self.Secret.password_lookup_sync(
                self.SCHEMA, {"application": "clipvault", "key_id": "main_encryption_key"}, None
            )

            if key_b64:
                key = base64.b64decode(key_b64)
                logger.info("Encryption key retrieved from GNOME Keyring")
                return key

            logger.info("No encryption key found in keyring")
            return None

        except Exception as e:
            logger.error(f"Failed to retrieve key from keyring: {e}")
            return None

    def delete_key(self) -> bool:
        """Delete encryption key from GNOME Keyring.

        Returns:
            True if successful
        """
        try:
            result = self.Secret.password_clear_sync(
                self.SCHEMA, {"application": "clipvault", "key_id": "main_encryption_key"}, None
            )

            logger.info("Encryption key deleted from GNOME Keyring")
            return result

        except Exception as e:
            logger.error(f"Failed to delete key from keyring: {e}")
            return False


class FallbackKeyringManager:
    """Fallback key manager when GNOME Keyring is not available.

    WARNING: This stores the key in a file with restricted permissions.
    It's less secure than GNOME Keyring but better than plaintext in the DB.
    """

    def __init__(self):
        """Initialize fallback keyring manager."""
        from pathlib import Path

        self.key_file = Path.home() / ".local" / "share" / "clipvault" / ".keyfile"
        logger.warning("Using fallback file-based key storage (less secure than GNOME Keyring)")

    def store_key(self, key: bytes) -> bool:
        """Store encryption key in file with restricted permissions.

        Args:
            key: Encryption key to store

        Returns:
            True if successful
        """
        try:
            self.key_file.parent.mkdir(parents=True, exist_ok=True)

            # Write key with restrictive permissions
            self.key_file.write_bytes(key)
            os.chmod(self.key_file, 0o600)  # Read/write for owner only

            logger.info("Encryption key stored in fallback file")
            return True

        except Exception as e:
            logger.error(f"Failed to store key in file: {e}")
            return False

    def retrieve_key(self) -> bytes | None:
        """Retrieve encryption key from file.

        Returns:
            Encryption key or None if not found
        """
        try:
            if not self.key_file.exists():
                logger.info("No encryption key file found")
                return None

            key = self.key_file.read_bytes()
            logger.info("Encryption key retrieved from fallback file")
            return key

        except Exception as e:
            logger.error(f"Failed to retrieve key from file: {e}")
            return None

    def delete_key(self) -> bool:
        """Delete encryption key file.

        Returns:
            True if successful
        """
        try:
            if self.key_file.exists():
                # Overwrite before deleting
                size = self.key_file.stat().st_size
                self.key_file.write_bytes(os.urandom(size))
                self.key_file.unlink()
                logger.info("Encryption key file deleted")
            return True

        except Exception as e:
            logger.error(f"Failed to delete key file: {e}")
            return False
