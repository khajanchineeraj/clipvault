"""Extra crypto / keyring coverage (file-keyring path used in CI)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault.crypto import CryptoManager


class TestCryptoRoundtrip(unittest.TestCase):
    def test_key_must_be_32_bytes(self):
        c = CryptoManager()
        with self.assertRaises(ValueError):
            c.set_key(b"short")

    def test_encrypt_requires_key(self):
        c = CryptoManager()
        with self.assertRaises(ValueError):
            c.encrypt(b"data")

    def test_decrypt_requires_key(self):
        c = CryptoManager()
        with self.assertRaises(ValueError):
            c.decrypt(b"\x00" * 20)

    def test_decrypt_too_short(self):
        c = CryptoManager()
        c.set_key(c.generate_key())
        with self.assertRaises(ValueError):
            c.decrypt(b"short")

    def test_text_roundtrip(self):
        c = CryptoManager()
        key = c.generate_key()
        c.set_key(key)
        ct = c.encrypt_text("secret-line\n dual")
        self.assertEqual(c.decrypt_text(ct), "secret-line\n dual")

    def test_derive_key_from_password(self):
        c = CryptoManager()
        salt = os.urandom(16)
        k1 = c.derive_key_from_password("pw", salt)
        k2 = c.derive_key_from_password("pw", salt)
        self.assertEqual(k1, k2)
        self.assertEqual(len(k1), 32)
        self.assertNotEqual(c.derive_key_from_password("other", salt), k1)

    def test_tamper_fails(self):
        c = CryptoManager()
        c.set_key(c.generate_key())
        blob = bytearray(c.encrypt(b"payload"))
        blob[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            c.decrypt(bytes(blob))


class TestFileKeyring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / ".local" / "share" / "clipvault").mkdir(parents=True)
        self.env = {
            "HOME": str(self.home),
            "CLIPVAULT_FORCE_FILE_KEYRING": "1",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_store_and_retrieve(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            from clipvault.crypto import FallbackKeyringManager

            km = FallbackKeyringManager()
            key = os.urandom(32)
            self.assertTrue(km.store_key(key))
            self.assertEqual(km.retrieve_key(), key)
            self.assertTrue(km.delete_key())
            self.assertIsNone(km.retrieve_key())

    def test_get_keyring_manager_honors_force_file(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            from clipvault.crypto import FallbackKeyringManager, get_keyring_manager

            km = get_keyring_manager()
            self.assertIsInstance(km, FallbackKeyringManager)


if __name__ == "__main__":
    unittest.main()
