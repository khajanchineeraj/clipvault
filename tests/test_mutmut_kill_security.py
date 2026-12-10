"""Behavioural contracts that kill security-module mutmut survivors.

Asserts inputs→outputs, side effects, errors, and boundaries through the
public/internal API. No source-file / literal-freeze checks.
"""

from __future__ import annotations

import base64
import dataclasses
import inspect
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from clipvault import KEYRING_SCHEMA
from clipvault.crypto import CryptoManager, FallbackKeyringManager, GnomeKeyringManager
from clipvault.lock import LockManager
from clipvault.memory_store import _HAS_MLOCK, MemoryEntry, MemorySensitiveStore
from clipvault.sandbox import SandboxInfo, detect_sandbox, probe_wl_paste, request_background_portal
from clipvault.secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    PASSWORD_MANAGER_HINT_MIMES,
    VALID_MASK_OVERRIDES,
    SecretDetector,
    _load_dictionary_words,
    _path_executables,
    clear_detector_caches,
    mime_is_password_manager_hint,
)
from clipvault.storage import ClipboardStorage


class TestSecretsBehaviour(unittest.TestCase):
    def setUp(self):
        clear_detector_caches()
        self.d = SecretDetector(dictionary_words=frozenset(), path_names=frozenset())

    def tearDown(self):
        clear_detector_caches()

    def test_mask_and_mime_constants(self):
        self.assertEqual(MASK_OVERRIDE_AUTO, "auto")
        self.assertEqual(MASK_OVERRIDE_ALWAYS_MASK, "always_mask")
        self.assertEqual(MASK_OVERRIDE_ALWAYS_SHOW, "always_show")
        self.assertEqual(VALID_MASK_OVERRIDES, frozenset({"auto", "always_mask", "always_show"}))
        self.assertIn("x-kde-passwordManagerHint", PASSWORD_MANAGER_HINT_MIMES)
        self.assertTrue(mime_is_password_manager_hint("x-kde-passwordManagerHint"))
        self.assertTrue(mime_is_password_manager_hint("application/x-kde-passwordManagerHint"))
        self.assertTrue(mime_is_password_manager_hint("x_password_manager_hint"))
        self.assertTrue(mime_is_password_manager_hint("PASSWORD-MANAGER_HINT"))
        self.assertFalse(mime_is_password_manager_hint(""))
        self.assertFalse(mime_is_password_manager_hint("text/plain"))
        self.assertFalse(mime_is_password_manager_hint("password-manager"))

    def test_exact_sensitivity_reasons(self):
        self.assertEqual(
            self.d.is_sensitive("x", password_manager_hint=True),
            (True, "strong:password_manager_hint"),
        )
        self.assertEqual(self.d.is_sensitive(""), (False, ""))
        self.assertEqual(self.d.is_sensitive("https://example.com/a"), (False, "not_secret:url"))
        self.assertEqual(self.d.is_sensitive("a@b.co"), (False, "not_secret:email"))
        self.assertEqual(self.d.is_sensitive("/usr/bin/foo"), (False, "not_secret:file_path"))
        self.assertEqual(self.d.is_sensitive("42"), (False, "not_secret:plain_number"))
        self.assertEqual(self.d.is_sensitive("x" * 70), (False, "not_secret:too_long"))
        self.assertEqual(self.d.is_sensitive("hello world"), (False, "not_secret:inner_whitespace"))
        self.assertEqual(self.d.is_sensitive("line1\nline2"), (False, "not_secret:multiline"))
        pem = "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(self.d.is_sensitive(pem), (True, "strong:pem_private_key"))
        jwt = (
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
            "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
            "signaturepartgoeshere000"
        )
        self.assertEqual(self.d.is_sensitive(jwt), (True, "strong:jwt"))
        jwt_nl = jwt[:20] + "\n" + jwt[20:]
        self.assertIsNone(self.d._absolute_strong_signal(jwt_nl))
        jwt_sp = jwt.replace(".", ". ", 1)
        self.assertIsNone(self.d._absolute_strong_signal(jwt_sp))
        token = "ghp_" + ("A" * 36)
        self.assertEqual(self.d.is_sensitive(token), (True, "strong:api_prefix:ghp"))
        short_ok = "ghp_" + ("B" * 8)
        self.assertEqual(self.d.is_sensitive(short_ok), (True, "strong:api_prefix:ghp"))
        short_bad = "ghp_" + ("C" * 7)
        self.assertNotEqual(self.d.is_sensitive(short_bad)[1], "strong:api_prefix:ghp")
        for prefix, label in (
            ("gho_", "gho"),
            ("ghs_", "ghs"),
            ("github_pat_", "github_pat"),
            ("sk_live_", "sk_live"),
            ("xoxb-", "xoxb"),
            ("AIza", "AIza"),
        ):
            tok = prefix + ("Z" * 16)
            self.assertEqual(self.d.is_sensitive(tok), (True, f"strong:api_prefix:{label}"))
        self.assertEqual(self.d.is_sensitive("Abcd1234!"), (True, "strong:mixed_charset_token"))

    def test_final_nonsensitive_reason_empty(self):
        self.assertEqual(self.d.is_sensitive("zzzzzzzz"), (False, ""))
        self.assertEqual(self.d.is_sensitive("abcdefgh"), (False, ""))

    def test_dictionary_and_path_negatives(self):
        d = SecretDetector(
            dictionary_words=frozenset({"password"}),
            path_names=frozenset({"htop"}),
        )
        self.assertEqual(d.is_sensitive("password"), (False, "not_secret:dictionary_word"))
        self.assertEqual(d.is_sensitive("htop"), (False, "not_secret:path_executable"))

    def test_mixed_charset_boundaries(self):
        self.assertIsNone(self.d._mixed_charset_token("Ab12!"))
        self.assertIsNone(self.d._mixed_charset_token("A" * 70))
        self.assertIsNone(self.d._mixed_charset_token("Abcd1234! has space"))
        exactly_8 = "Ab1!xxxx"
        self.assertEqual(len(exactly_8), 8)
        self.assertEqual(self.d._mixed_charset_token(exactly_8), "strong:mixed_charset_token")
        exactly_64 = "Aa1!" + ("x" * 60)
        self.assertEqual(len(exactly_64), 64)
        self.assertEqual(self.d._mixed_charset_token(exactly_64), "strong:mixed_charset_token")
        self.assertIsNone(self.d._mixed_charset_token("abcdefgh"))
        three = "abcdEFGH12"
        self.assertEqual(self.d._mixed_charset_token(three), "strong:mixed_charset_token")
        self.assertEqual(self.d.is_sensitive("Aa1!" + ("x" * 61)), (False, "not_secret:too_long"))
        self.assertEqual(self.d.is_sensitive(exactly_64), (True, "strong:mixed_charset_token"))
        tok65 = "Aa1!" + ("x" * 61)
        self.assertEqual(len(tok65), 65)
        self.assertIsNone(self.d._mixed_charset_token(tok65))

    def test_should_mask_defaults_and_matrix(self):
        sig = inspect.signature(SecretDetector.should_mask_in_ui)
        self.assertIs(sig.parameters["enable_masking"].default, True)
        self.assertIs(sig.parameters["password_manager_hint"].default, False)
        secret = "ghp_" + ("B" * 36)
        self.assertFalse(
            self.d.should_mask_in_ui(
                secret, show_everything=True, mask_override=MASK_OVERRIDE_ALWAYS_MASK
            )
        )
        self.assertFalse(self.d.should_mask_in_ui(secret, mask_override=MASK_OVERRIDE_ALWAYS_SHOW))
        self.assertTrue(self.d.should_mask_in_ui("plain", mask_override=MASK_OVERRIDE_ALWAYS_MASK))
        self.assertTrue(self.d.should_mask_in_ui("plain", is_marked_sensitive=True))
        self.assertFalse(
            self.d.should_mask_in_ui(secret, enable_masking=False, mask_override="bogus")
        )
        self.assertTrue(self.d.should_mask_in_ui(secret))
        self.assertFalse(self.d.should_mask_in_ui("hello"))

    def test_preview_and_notification_exact(self):
        sig = inspect.signature(SecretDetector.get_masked_preview)
        self.assertEqual(sig.parameters["preview_chars"].default, 0)
        self.assertEqual(self.d.get_masked_preview("anything"), "••••••••  Hidden secret")
        self.assertEqual(
            self.d.get_safe_notification_text("x", is_sensitive=True),
            "Sensitive content (hidden)",
        )
        secret = "ghp_" + ("C" * 36)
        self.assertEqual(
            self.d.get_safe_notification_text(secret),
            "Sensitive content detected (hidden)",
        )
        plain49 = "a" * 49
        self.assertEqual(self.d.get_safe_notification_text(plain49), plain49)
        plain50 = "a" * 50
        self.assertEqual(self.d.get_safe_notification_text(plain50), plain50)
        plain51 = "a" * 51
        out = self.d.get_safe_notification_text(plain51)
        self.assertTrue(out.endswith("..."))
        self.assertEqual(len(out), 53)

    def test_dictionary_read_as_utf8_from_a_real_file(self):
        # A real file, not a mock: the open() arguments must work on any host,
        # with or without /usr/share/dict (GitHub runners have none).
        from clipvault import secrets as sec

        with tempfile.TemporaryDirectory() as tmp:
            words = Path(tmp) / "words"
            words.write_bytes("Apple\nÜnïcode\nx1\n".encode())
            with mock.patch.object(sec, "Path", return_value=words):
                _load_dictionary_words.cache_clear()
                try:
                    self.assertEqual(_load_dictionary_words(), frozenset({"apple", "ünïcode"}))
                finally:
                    _load_dictionary_words.cache_clear()

    def test_cache_maxsize_runtime(self):
        self.assertEqual(_load_dictionary_words.cache_info().maxsize, 1)
        self.assertEqual(_path_executables.cache_info().maxsize, 1)

    def test_heuristics_off(self):
        d = SecretDetector(
            enable_heuristics=False, dictionary_words=frozenset(), path_names=frozenset()
        )
        self.assertEqual(d.is_sensitive("Abcd1234!"), (False, ""))

    def test_api_prefix_rejects_whitespace_and_tab(self):
        tok = "ghp_" + ("D" * 20)
        self.assertIsNone(self.d._absolute_strong_signal(tok[:8] + "\t" + tok[8:]))
        self.assertIsNone(self.d._absolute_strong_signal(tok[:8] + " " + tok[8:]))
        self.assertIsNone(self.d._absolute_strong_signal(tok[:8] + "\n" + tok[8:]))
        self.assertEqual(self.d._absolute_strong_signal(" " + tok), "strong:api_prefix:ghp")
        self.assertEqual(self.d._negative_signal(r"C:\Users\x"), "file_path")
        self.assertEqual(self.d._negative_signal("~/secret"), "file_path")

    def test_path_exec_requires_file_and_executable(self):
        clear_detector_caches()
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            plain = d / "notexec"
            plain.write_text("x", encoding="utf-8")
            plain.chmod(0o644)
            exe = d / "isexec"
            exe.write_text("#!/bin/sh\n", encoding="utf-8")
            exe.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": str(d)}, clear=False):
                clear_detector_caches()
                names = _path_executables()
            self.assertIn("isexec", names)
            self.assertNotIn("notexec", names)

    def test_empty_path_component_skipped(self):
        clear_detector_caches()
        with mock.patch.dict(os.environ, {"PATH": "::/usr/bin"}, clear=False):
            clear_detector_caches()
            names = _path_executables()
            self.assertIsInstance(names, frozenset)

    def test_detector_ellipsis_vs_inject(self):
        clear_detector_caches()
        d = SecretDetector()
        self.assertIsInstance(d._path_names, frozenset)
        self.assertTrue(d._dictionary is None or isinstance(d._dictionary, frozenset))
        d2 = SecretDetector(dictionary_words=None, path_names=None)
        self.assertIsNone(d2._dictionary)
        self.assertEqual(d2._path_names, frozenset())


class TestCryptoBehaviour(unittest.TestCase):
    def test_key_and_messages(self):
        cm = CryptoManager()
        self.assertIsNone(cm.key)
        self.assertIsNone(cm._aesgcm)
        with self.assertRaises(ValueError) as ctx:
            cm.set_key(b"short")
        self.assertEqual(str(ctx.exception), "Key must be 32 bytes for AES-256")
        key = cm.generate_key()
        self.assertEqual(len(key), 32)
        cm.set_key(key)
        self.assertEqual(cm.key, key)

    def test_encrypt_decrypt_boundaries(self):
        cm = CryptoManager()
        with self.assertRaises(ValueError) as ctx:
            cm.encrypt_text("x")
        self.assertEqual(str(ctx.exception), "Encryption key not set")
        with self.assertRaises(ValueError) as ctx2:
            cm.decrypt_text(b"12345678901")
        self.assertEqual(str(ctx2.exception), "Encryption key not set")
        cm.set_key(cm.generate_key())
        with self.assertRaises(ValueError) as ctx3:
            cm.decrypt_text(b"12345678901")
        self.assertEqual(str(ctx3.exception), "Invalid encrypted data: too short")
        with self.assertRaises(ValueError) as ctx4:
            cm.decrypt_text(b"0123456789ab")
        self.assertTrue(str(ctx4.exception).startswith("Decryption failed:"))
        blob = cm.encrypt_text("hello")
        self.assertGreaterEqual(len(blob), 12)
        self.assertEqual(cm.decrypt_text(blob), "hello")

    def test_derive_and_clear(self):
        cm = CryptoManager()
        salt = os.urandom(16)
        k1 = cm.derive_key_from_password("pw", salt)
        self.assertEqual(len(k1), 32)
        self.assertEqual(k1, cm.derive_key_from_password("pw", salt))
        self.assertNotEqual(k1, cm.derive_key_from_password("other", salt))
        cm.set_key(k1)
        cm.secure_clear()
        self.assertIsNone(cm.key)
        self.assertIsNone(cm._aesgcm)

    def test_pbkdf2_known_answer_vector(self):
        """Fixed password+salt → fixed 32-byte key (kills iterations ±1)."""
        cm = CryptoManager()
        salt = bytes(range(16))
        key = cm.derive_key_from_password("clipvault-kat", salt)
        self.assertEqual(
            key.hex(),
            "ccff83e63590b057ccb7c2978717d5a3c0da4840ad3ed390ce3988488a890e45",
        )
        self.assertEqual(len(key), 32)
        # Old ciphertext built with this KDF must still decrypt.
        cm.set_key(key)
        nonce = bytes(range(12))
        # Precomputed AES-256-GCM for plaintext b"kat-v1" under the KAT key.
        ct = AESGCM(key).encrypt(nonce, b"kat-v1", None)
        blob = nonce + ct
        self.assertEqual(cm.decrypt(blob), b"kat-v1")
        self.assertEqual(cm.decrypt_text(blob), "kat-v1")

    def test_utf8_error_message(self):
        cm = CryptoManager()
        key = cm.generate_key()
        cm.set_key(key)
        nonce = os.urandom(12)
        ct = AESGCM(key).encrypt(nonce, b"\xff\xfe", None)
        with self.assertRaises(ValueError) as ctx:
            cm.decrypt_text(nonce + ct)
        msg = str(ctx.exception)
        self.assertTrue(
            msg.startswith("Decrypted payload is not valid UTF-8:"),
            msg,
        )
        self.assertNotIn("XX", msg)

    def test_fallback_keyring_roundtrip_and_chmod(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = FallbackKeyringManager.__new__(FallbackKeyringManager)
            mgr.key_file = Path(tmp) / ".keyfile"
            key = os.urandom(32)
            self.assertTrue(mgr.store_key(key))
            self.assertEqual(oct(mgr.key_file.stat().st_mode & 0o777), "0o600")
            self.assertEqual(mgr.retrieve_key(), key)
            self.assertTrue(mgr.delete_key())
            self.assertFalse(mgr.key_file.exists())
            self.assertIsNone(mgr.retrieve_key())

    def test_fallback_keyring_default_path_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with mock.patch.object(Path, "home", return_value=home):
                mgr = FallbackKeyringManager()
            self.assertEqual(
                mgr.key_file,
                home / ".local" / "share" / "clipvault" / ".keyfile",
            )
            self.assertEqual(mgr.key_file.name, ".keyfile")
            self.assertEqual(mgr.key_file.parent.name, "clipvault")
            self.assertEqual(mgr.key_file.parent.parent.name, "share")
            self.assertEqual(mgr.key_file.parent.parent.parent.name, ".local")

    def test_force_file_keyring_env_truthy(self):
        with mock.patch.dict(os.environ, {"CLIPVAULT_FORCE_FILE_KEYRING": "true"}):
            from clipvault.crypto import get_keyring_manager

            mgr = get_keyring_manager()
            self.assertIsInstance(mgr, FallbackKeyringManager)
        with mock.patch.dict(os.environ, {"CLIPVAULT_FORCE_FILE_KEYRING": "yes"}):
            from clipvault.crypto import get_keyring_manager

            self.assertIsInstance(get_keyring_manager(), FallbackKeyringManager)
        with mock.patch.dict(os.environ, {"CLIPVAULT_FORCE_FILE_KEYRING": "1"}):
            from clipvault.crypto import get_keyring_manager

            self.assertIsInstance(get_keyring_manager(), FallbackKeyringManager)

    def test_gnome_keyring_attrs_label_and_schema(self):
        """Mock libsecret: attrs/label/schema/base64 must match (kills XX-wraps)."""
        secret = mock.MagicMock()
        secret.SchemaFlags.NONE = 0
        secret.SchemaAttributeType.STRING = 1
        secret.COLLECTION_DEFAULT = "default"
        schema_obj = mock.Mock(name="schema")
        secret.Schema.new.return_value = schema_obj
        secret.password_store_sync.return_value = True
        key = b"K" * 32
        secret.password_lookup_sync.return_value = base64.b64encode(key).decode("ascii")
        secret.password_clear_sync.return_value = True
        gi = mock.MagicMock()
        gi.repository.Secret = secret
        require = mock.Mock()
        with (
            mock.patch.dict(
                sys.modules,
                {"gi": gi, "gi.repository": gi.repository, "gi.repository.Secret": secret},
            ),
            mock.patch("gi.require_version", require),
        ):
            gk = GnomeKeyringManager()
        require.assert_called_with("Secret", "1")
        secret.Schema.new.assert_called()
        schema_args = secret.Schema.new.call_args
        self.assertEqual(schema_args[0][0], KEYRING_SCHEMA)
        self.assertEqual(
            schema_args[0][2],
            {
                "application": secret.SchemaAttributeType.STRING,
                "key_id": secret.SchemaAttributeType.STRING,
            },
        )
        self.assertEqual(gk.SCHEMA_NAME, KEYRING_SCHEMA)
        attrs = {"application": "clipvault", "key_id": "main_encryption_key"}
        self.assertTrue(gk.store_key(key))
        store_args = secret.password_store_sync.call_args[0]
        self.assertIs(store_args[0], schema_obj)
        self.assertEqual(store_args[1], attrs)
        self.assertEqual(store_args[2], secret.COLLECTION_DEFAULT)
        self.assertEqual(store_args[3], "ClipVault Encryption Key")
        self.assertEqual(store_args[4], base64.b64encode(key).decode("ascii"))
        self.assertEqual(gk.retrieve_key(), key)
        lookup_args = secret.password_lookup_sync.call_args[0]
        self.assertEqual(lookup_args[1], attrs)
        self.assertTrue(gk.delete_key())
        clear_args = secret.password_clear_sync.call_args[0]
        self.assertEqual(clear_args[1], attrs)

    def test_get_keyring_manager_requires_secret_gi(self):
        """Without FORCE_FILE, get_keyring_manager must require Secret 1 then construct."""
        secret = mock.MagicMock()
        secret.SchemaFlags.NONE = 0
        secret.SchemaAttributeType.STRING = 1
        secret.Schema.new.return_value = mock.Mock()
        gi = mock.MagicMock()
        gi.repository.Secret = secret

        def _require(name: str, version: str) -> None:
            if name != "Secret" or version != "1":
                raise ValueError(f"unexpected gi.require_version({name!r}, {version!r})")

        require = mock.Mock(side_effect=_require)
        env = {k: v for k, v in os.environ.items() if k != "CLIPVAULT_FORCE_FILE_KEYRING"}
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.dict(
                sys.modules,
                {"gi": gi, "gi.repository": gi.repository, "gi.repository.Secret": secret},
            ),
            mock.patch("gi.require_version", require),
        ):
            from clipvault.crypto import get_keyring_manager

            mgr = get_keyring_manager()
        require.assert_any_call("Secret", "1")
        self.assertIsInstance(mgr, GnomeKeyringManager)


class TestLockBehaviour(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_constants_defaults(self):
        self.assertEqual(LockManager.MAX_ATTEMPTS, 5)
        self.assertEqual(LockManager.LOCKOUT_DURATIONS, (30, 120, 300))
        lm = LockManager(config_dir=self.root)
        self.assertEqual(lm.auto_lock_minutes, 5)
        self.assertIs(lm.is_locked, False)
        self.assertIs(lm.lock_enabled, False)
        self.assertIs(lm.use_system_auth, False)
        self.assertEqual(lm.lock_file, self.root / "lock.json")
        self.assertEqual(lm.config_dir, self.root)
        self.assertEqual(lm.lockout_until, 0)
        self.assertEqual(lm.lockout_count, 0)
        self.assertEqual(lm.failed_attempts, 0)
        sig = inspect.signature(LockManager.enable_lock)
        self.assertIs(sig.parameters["use_system_auth"].default, False)

    def test_failed_attempts_and_messages(self):
        lm = LockManager(config_dir=self.root)
        lm.enable_lock(use_system_auth=False, pin="1234")
        lm.lock()
        for i in range(LockManager.MAX_ATTEMPTS - 1):
            ok, msg = lm.unlock("wrong")
            self.assertFalse(ok)
            remaining = LockManager.MAX_ATTEMPTS - (i + 1)
            self.assertEqual(msg, f"Incorrect credential. {remaining} attempts remaining.")
        with mock.patch("clipvault.lock.time.time", return_value=1_000_000.0):
            ok, msg = lm.unlock("wrong")
            self.assertFalse(ok)
            self.assertEqual(msg, "Too many failed attempts. Try again in 0:30.")
            ok2, msg2 = lm.unlock("1234")
        self.assertFalse(ok2)
        self.assertEqual(msg2, "Too many failed attempts. Try again in 0:30.")

    def test_pin_validation_messages(self):
        lm = LockManager(config_dir=self.root)
        with self.assertRaises(ValueError) as ctx:
            lm.enable_lock(use_system_auth=False, pin="12")
        self.assertEqual(str(ctx.exception), "PIN must be at least 4 characters")
        with self.assertRaises(ValueError) as ctx2:
            lm.enable_lock(use_system_auth=False, pin=None)
        self.assertEqual(str(ctx2.exception), "Must provide either system_auth or PIN")

    def test_auto_lock_idle_boundary(self):
        lm = LockManager(config_dir=self.root)
        lm.enable_lock(use_system_auth=False, pin="9999")
        lm.unlock("9999")
        lm.auto_lock_minutes = 5
        now = 1_700_000_000.0
        # Fixed clock: exactly 5 min idle locks, one second less does not.
        with mock.patch("clipvault.lock.time.time", return_value=now):
            lm.last_unlock_time = now - 5 * 60
            lm.check_auto_lock()
            self.assertTrue(lm.is_locked)
        lm.unlock("9999")
        with mock.patch("clipvault.lock.time.time", return_value=now):
            lm.last_unlock_time = now - (5 * 60 - 1)
            lm.check_auto_lock()
            self.assertFalse(lm.is_locked)

    def test_config_defaults_when_keys_missing(self):
        cfg = self.root / "lock.json"
        cfg.write_text("{}", encoding="utf-8")
        lm = LockManager(config_dir=self.root)
        self.assertIs(lm.lock_enabled, False)
        self.assertIs(lm.use_system_auth, False)
        self.assertEqual(lm.auto_lock_minutes, 5)

    def test_lock_file_chmod(self):
        lm = LockManager(config_dir=self.root)
        lm.enable_lock(use_system_auth=False, pin="5678")
        self.assertEqual(oct(lm.lock_file.stat().st_mode & 0o777), "0o600")

    def test_argon2_pin_hash_parameters_and_lengths(self):
        """Encoded PIN hash must embed Argon2id params (kills time/memory/parallelism/len ±1)."""
        lm = LockManager(config_dir=self.root)
        self.assertIsNotNone(lm.ph)
        lm.enable_lock(use_system_auth=False, pin="kat-pin")
        h = lm.pin_hash
        self.assertIsInstance(h, str)
        parts = h.split("$")
        # $argon2id$v=19$m=65536,t=2,p=1$<salt>$<digest>
        self.assertGreaterEqual(len(parts), 6)
        self.assertEqual(parts[1], "argon2id")
        self.assertEqual(parts[3], "m=65536,t=2,p=1")
        salt = base64.b64decode(parts[4] + "=" * (-len(parts[4]) % 4))
        digest = base64.b64decode(parts[5] + "=" * (-len(parts[5]) % 4))
        self.assertEqual(len(salt), 16)
        self.assertEqual(len(digest), 32)
        ok, _msg = lm.unlock("kat-pin")
        self.assertTrue(ok)


class TestStorageBehaviour(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_crypto_defaults(self):
        with self.assertRaises(ValueError) as ctx:
            ClipboardStorage(db_path=self.root / "x.db", crypto_manager=None)
        self.assertEqual(str(ctx.exception), "CryptoManager is required for encrypted storage")
        default = inspect.signature(ClipboardStorage.__init__).parameters["max_history"].default
        self.assertEqual(default, 1000)
        sig_clear = inspect.signature(ClipboardStorage.clear_history)
        self.assertIs(sig_clear.parameters["keep_pinned"].default, True)
        sig_add = inspect.signature(ClipboardStorage.add_text)
        self.assertIs(sig_add.parameters["marked_sensitive"].default, False)

    def test_mask_override_and_history_keys(self):
        st = ClipboardStorage(
            db_path=self.root / "h.db", crypto_manager=self.crypto, max_history=1000
        )
        self.assertTrue(st.add_text("hello", mask_override="not-a-valid-override"))
        entries = st.get_history(limit=1)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e["mask_override"], MASK_OVERRIDE_AUTO)
        self.assertEqual(e["text"], "hello")
        for key in (
            "id",
            "type",
            "timestamp",
            "pinned",
            "marked_sensitive",
            "mask_override",
            "text",
        ):
            self.assertIn(key, e)
        st.add_text("second")
        self.assertEqual(len(st.get_history(limit=1)), 1)
        self.assertEqual(len(st.get_history(limit=2)), 2)

    def test_cycle_and_pin_toggle(self):
        st = ClipboardStorage(db_path=self.root / "c.db", crypto_manager=self.crypto)
        st.add_text("alpha")
        eid = st.get_history(limit=1)[0]["id"]
        self.assertEqual(st.cycle_mask_override(eid), MASK_OVERRIDE_ALWAYS_MASK)
        self.assertEqual(st.cycle_mask_override(eid), MASK_OVERRIDE_ALWAYS_SHOW)
        self.assertEqual(st.cycle_mask_override(eid), MASK_OVERRIDE_AUTO)
        before = st.get_history(limit=1)[0]["pinned"]
        st.toggle_pin(eid)
        after = st.get_history(limit=1)[0]["pinned"]
        self.assertNotEqual(before, after)
        st.toggle_pin(eid)
        self.assertEqual(st.get_history(limit=1)[0]["pinned"], before)

    def test_clear_history_keeps_pinned_default(self):
        st = ClipboardStorage(db_path=self.root / "cl.db", crypto_manager=self.crypto)
        st.add_text("a")
        st.add_text("b")
        eid = st.get_history(limit=1)[0]["id"]
        st.toggle_pin(eid)
        st.clear_history()
        hist = st.get_history()
        self.assertEqual(len(hist), 1)
        self.assertTrue(hist[0]["pinned"])

    def test_db_file_chmod(self):
        db = self.root / "perm.db"
        ClipboardStorage(db_path=db, crypto_manager=self.crypto)
        self.assertEqual(oct(db.stat().st_mode & 0o777), "0o600")


class TestMemoryBehaviour(unittest.TestCase):
    def test_entry_type_hints_resolve(self):
        # Type checkers and dataclass tooling evaluate these hints. On Python
        # 3.14 annotations are lazy (PEP 649), so a broken hint such as
        # `str & None` only fails when something resolves it.
        import typing

        hints = typing.get_type_hints(MemoryEntry)
        self.assertEqual(hints["text"], str | None)
        self.assertEqual(hints["data"], bytearray | None)

    def test_entry_defaults_and_dict_keys(self):
        e = MemoryEntry(id="mem-1", content_type="text", text="secret")
        self.assertIsNone(e.data)
        self.assertIs(e.pinned, False)
        self.assertIs(e.marked_sensitive, True)
        self.assertEqual(e.mask_override, "auto")
        self.assertEqual(e.content_hash, "")
        self.assertIs(e.password_manager_hint, False)
        d = e.to_dict()
        for key in (
            "id",
            "type",
            "timestamp",
            "pinned",
            "marked_sensitive",
            "mask_override",
            "password_manager_hint",
            "in_memory",
            "text",
        ):
            self.assertIn(key, d)
        # Kill timestamp default_factory→None: to_dict must expose a parseable ISO stamp
        self.assertIsInstance(d["timestamp"], str)
        self.assertGreater(len(d["timestamp"]), 0)
        datetime.fromisoformat(d["timestamp"])
        self.assertEqual(d["text"], "secret")
        self.assertIs(d["in_memory"], True)
        e.wipe()
        self.assertIsNone(e.text)
        self.assertIsNone(e.data)

    def test_store_ids_order_and_overrides(self):
        sig = inspect.signature(MemorySensitiveStore.__init__)
        self.assertEqual(sig.parameters["max_items"].default, 50)
        s = MemorySensitiveStore(max_items=3)
        self.assertIs(s._mlock_attempted, False)
        a = s.add_text("alpha", "ha")
        self.assertEqual(a.id, "mem-1")
        b = s.add_text("beta", "hb")
        self.assertEqual(b.id, "mem-2")
        self.assertEqual(s.get_all()[0]["id"], "mem-2")
        img = s.add_image(b"PNGDATA", "hi", fmt="png")
        self.assertEqual(img.content_type, "image/png")
        self.assertEqual(img.id, "mem-3")
        s.add_text("gamma", "hg")
        self.assertIsNone(s.get("mem-1"))
        self.assertEqual(
            s.set_mask_override(b.id, MASK_OVERRIDE_ALWAYS_MASK), MASK_OVERRIDE_ALWAYS_MASK
        )
        self.assertIs(s.get(b.id)["marked_sensitive"], True)
        self.assertEqual(
            s.set_mask_override(b.id, MASK_OVERRIDE_ALWAYS_SHOW), MASK_OVERRIDE_ALWAYS_SHOW
        )
        self.assertIs(s.get(b.id)["marked_sensitive"], True)
        self.assertEqual(s.set_mask_override(b.id, MASK_OVERRIDE_AUTO), MASK_OVERRIDE_AUTO)
        self.assertIs(s.get(b.id)["marked_sensitive"], True)
        self.assertEqual(s.cycle_mask_override(b.id), MASK_OVERRIDE_ALWAYS_MASK)
        self.assertIs(s.get(b.id)["marked_sensitive"], True)
        self.assertTrue(s.set_pinned(b.id, True))
        self.assertTrue(s.remove(b.id))
        self.assertIsNone(s.get(b.id))

    def test_mlock_flag_is_bool(self):
        self.assertIsInstance(_HAS_MLOCK, bool)


class TestSandboxBehaviour(unittest.TestCase):
    def test_network_and_clipboard_notes(self):
        self.assertTrue(dataclasses.is_dataclass(SandboxInfo))
        self.assertTrue(SandboxInfo.__dataclass_params__.frozen)
        host = SandboxInfo(kind="host")
        self.assertFalse(host.is_sandboxed)
        self.assertEqual(host.network_enforced_by, "systemd user unit IPAddressDeny=any")
        self.assertEqual(
            host.clipboard_watch_notes,
            "Host install: wl-paste --watch on Wayland; GTK monitor on X11.",
        )
        fp = SandboxInfo(kind="flatpak")
        self.assertTrue(fp.is_sandboxed)
        self.assertEqual(fp.network_enforced_by, "flatpak-finish-args (no --share=network)")
        self.assertIn("Flatpak shares the Wayland socket", fp.clipboard_watch_notes)
        sn = SandboxInfo(kind="snap")
        self.assertTrue(sn.is_sandboxed)
        self.assertEqual(sn.network_enforced_by, "snap strict confinement (no network plugs)")
        self.assertIn("Snap with wayland", sn.clipboard_watch_notes)

    def test_detect_probe_and_portal(self):
        info = detect_sandbox()
        self.assertIn(info.kind, ("host", "flatpak", "snap"))
        self.assertIsInstance(info.is_sandboxed, bool)
        self.assertIsInstance(probe_wl_paste(), bool)
        # Host: portal must short-circuit False without a real portal request
        with mock.patch(
            "clipvault.sandbox.detect_sandbox",
            return_value=SandboxInfo(kind="host"),
        ):
            self.assertIs(request_background_portal("org.example.App"), False)
        # Flatpak: portal path mocked so CI never hits a live desktop portal
        with (
            mock.patch(
                "clipvault.sandbox.detect_sandbox",
                return_value=SandboxInfo(kind="flatpak", app_path="org.example.App"),
            ),
            mock.patch.dict(
                sys.modules, {"gi": mock.MagicMock(), "gi.repository": mock.MagicMock()}
            ),
        ):
            gi = sys.modules["gi"]
            gi.require_version = mock.Mock(side_effect=ValueError("no portal"))
            self.assertIs(request_background_portal("org.example.App"), False)


class TestFixtureGapKills(unittest.TestCase):
    """Behaviour the allowlist used to call equivalent because fixtures hid it."""

    def test_default_db_path_is_under_local_share(self):
        from clipvault.crypto import CryptoManager
        from clipvault.storage import ClipboardStorage

        with tempfile.TemporaryDirectory() as td:
            crypto = CryptoManager()
            crypto.set_key(crypto.generate_key())
            with mock.patch("clipvault.storage.Path.home", return_value=Path(td)):
                st = ClipboardStorage(crypto_manager=crypto)
            expected = Path(td) / ".local" / "share" / "clipvault" / "history.db"
            self.assertEqual(Path(st.db_path), expected)
            self.assertTrue(expected.is_file())

    def test_memory_images_are_newest_first(self):
        from clipvault.memory_store import MemorySensitiveStore

        s = MemorySensitiveStore()
        older = s.add_image(b"IMG-A", "ha")
        newer = s.add_image(b"IMG-B", "hb")
        self.assertEqual([e["id"] for e in s.get_all()], [newer.id, older.id])


class TestStorageEntryShape(unittest.TestCase):
    """CV-14: entries keep every field and their stored override on every read path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        crypto = CryptoManager()
        crypto.set_key(crypto.generate_key())
        self.st = ClipboardStorage(db_path=Path(self.tmp.name) / "h.db", crypto_manager=crypto)

    def tearDown(self):
        self.tmp.cleanup()

    def _ids(self):
        return {e["id"]: e for e in self.st.get_history()}

    def test_text_and_image_entries_have_the_same_fields_on_both_read_paths(self):
        self.st.add_text("hello")
        self.st.add_image(b"\x89PNG-bytes", "png")
        common = {"id", "type", "timestamp", "pinned", "marked_sensitive", "mask_override"}
        for entry in self.st.get_history():
            payload = "text" if entry["type"] == "text" else "data"
            self.assertEqual(set(entry), common | {payload})
            self.assertEqual(self.st.get_entry(entry["id"]), entry)
        image = next(e for e in self.st.get_history() if e["type"] != "text")
        self.assertEqual(image["data"], b"\x89PNG-bytes")
        self.assertEqual(image["mask_override"], MASK_OVERRIDE_AUTO)
        self.assertFalse(image["pinned"])
        self.assertFalse(image["marked_sensitive"])

    def test_stored_override_is_returned_for_text_and_image(self):
        self.st.add_text("hello")
        self.st.add_image(b"img", "png")
        for entry_id in self._ids():
            self.st.set_mask_override(entry_id, MASK_OVERRIDE_ALWAYS_SHOW)
        for entry_id, entry in self._ids().items():
            self.assertEqual(entry["mask_override"], MASK_OVERRIDE_ALWAYS_SHOW)
            self.assertEqual(
                self.st.get_entry(entry_id)["mask_override"], MASK_OVERRIDE_ALWAYS_SHOW
            )

    def test_search_with_limit_returns_exactly_limit_matches(self):
        for text in ("match one", "match two", "match three", "other"):
            self.st.add_text(text)
        self.assertEqual(len(self.st.get_history(limit=2, search="match")), 2)
        self.assertEqual(len(self.st.get_history(limit=1, search="match")), 1)

    def test_toggle_sensitive_flips_back_and_forth(self):
        self.st.add_text("hello")
        (entry_id,) = self._ids()
        self.assertTrue(self.st.toggle_sensitive(entry_id))
        self.assertTrue(self._ids()[entry_id]["marked_sensitive"])
        self.assertFalse(self.st.toggle_sensitive(entry_id))
        self.assertFalse(self._ids()[entry_id]["marked_sensitive"])


class TestLockMessagesAndPam(unittest.TestCase):
    """CV-14: lockout countdown and the user PAM authenticates."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lm = LockManager(config_dir=Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_lockout_message_counts_down_remaining_seconds(self):
        self.lm.enable_lock(pin="1234")
        with (
            mock.patch.object(self.lm, "_verify_pin", return_value=False),
            mock.patch("clipvault.lock.time.time", return_value=1_000_000.0),
        ):
            for _ in range(LockManager.MAX_ATTEMPTS):
                self.lm.unlock("0000")
        with mock.patch("clipvault.lock.time.time", return_value=1_000_005.5):
            ok, message = self.lm.unlock("1234")
            self.assertEqual(self.lm.lockout_remaining(), 25)
        self.assertFalse(ok)
        self.assertEqual(message, "Too many failed attempts. Try again in 0:25.")

    def test_system_auth_checks_the_current_user(self):
        pam_mod = mock.Mock()
        pam_mod.pam.return_value.authenticate.return_value = True
        with (
            mock.patch.dict(sys.modules, {"pam": pam_mod}),
            mock.patch("getpass.getuser", return_value="alice"),
        ):
            self.assertTrue(self.lm._verify_system_auth("secret"))
        pam_mod.pam.return_value.authenticate.assert_called_once_with("alice", "secret")


if __name__ == "__main__":
    unittest.main()
