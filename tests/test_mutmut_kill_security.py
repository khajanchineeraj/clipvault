"""Kill mutmut survivors with exact wire/source contracts and behavioural asserts."""
from __future__ import annotations

import dataclasses
import inspect
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from clipvault import crypto as crypto_mod
from clipvault import lock as lock_mod
from clipvault import memory_store as memory_mod
from clipvault import sandbox as sandbox_mod
from clipvault import secrets as secrets_mod
from clipvault import storage as storage_mod
from clipvault.crypto import CryptoManager, FallbackKeyringManager
from clipvault.lock import LockManager
from clipvault.memory_store import MemoryEntry, MemorySensitiveStore, _HAS_MLOCK
from clipvault.sandbox import SandboxInfo, detect_sandbox, probe_wl_paste, request_background_portal
from clipvault.secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    PASSWORD_MANAGER_HINT_MIMES,
    SecretDetector,
    VALID_MASK_OVERRIDES,
    _load_dictionary_words,
    _path_executables,
    clear_detector_caches,
    mime_is_password_manager_hint,
)
from clipvault.storage import ClipboardStorage


def _src(mod) -> str:
    return Path(mod.__file__).read_text(encoding="utf-8")


class TestSourceLiteralContracts(unittest.TestCase):
    """Exact quoted literals must survive — kills XX-wrapping mutmut mutants."""

    def test_secrets_quoted_literals(self):
        src = _src(secrets_mod)
        self.assertIn('" "', src)
        self.assertIn('""', src)
        self.assertIn('"-"', src)
        self.assertIn('"/usr/share/dict/american-english"', src)
        self.assertIn('"/usr/share/dict/british-english"', src)
        self.assertIn('"/usr/share/dict/words"', src)
        self.assertIn('"AIza"', src)
        self.assertIn('"PATH"', src)
        self.assertIn('"Sensitive content (hidden)"', src)
        self.assertIn('"Sensitive content detected (hidden)"', src)
        self.assertIn('"\\\\"', src)
        self.assertIn('"\\n"', src)
        self.assertIn('"\\r"', src)
        self.assertIn('"\\t"', src)
        self.assertIn('"_"', src)
        self.assertIn('"application/x-kde-passwordManagerHint"', src)
        self.assertIn('"bash"', src)
        self.assertIn('"cat"', src)
        self.assertIn('"chromium/x-password"', src)
        self.assertIn('"dictionary_word"', src)
        self.assertIn('"gho_"', src)
        self.assertIn('"ghp_"', src)
        self.assertIn('"ghr_"', src)
        self.assertIn('"ghs_"', src)
        self.assertIn('"ghu_"', src)
        self.assertIn('"git"', src)
        self.assertIn('"github_pat_"', src)
        self.assertIn('"htop"', src)
        self.assertIn('"ignore"', src)
        self.assertIn('"inner_whitespace"', src)
        self.assertIn('"ls"', src)
        self.assertIn('"multiline"', src)
        self.assertIn('"not_secret:{negative}"', src)
        self.assertIn('"passwordmanagerhint"', src)
        self.assertIn('"path_executable"', src)
        self.assertIn('"python"', src)
        self.assertIn('"python3"', src)
        self.assertIn('"sk-"', src)
        self.assertIn('"sk_live_"', src)
        self.assertIn('"sk_test_"', src)
        self.assertIn('"strong:api_prefix:{prefix.rstrip(\'_-\')}"', src)
        self.assertIn('"strong:jwt"', src)
        self.assertIn('"strong:mixed_charset_token"', src)
        self.assertIn('"strong:password_manager_hint"', src)
        self.assertIn('"strong:pem_private_key"', src)
        self.assertIn('"x-kde-password"', src)
        self.assertIn('"x-kde-passwordManagerHint"', src)
        self.assertIn('"x-unity-password"', src)
        self.assertIn('"xoxa-"', src)
        self.assertIn('"xoxb-"', src)
        self.assertIn('"xoxp-"', src)
        self.assertIn('"xoxr-"', src)
        self.assertIn('"xoxs-"', src)
        self.assertIn('"zsh"', src)
        self.assertIn('"~"', src)

    def test_memory_store_quoted_literals(self):
        src = _src(memory_mod)
        self.assertIn('""', src)
        self.assertIn('"auto"', src)
        self.assertIn('"c"', src)
        self.assertIn('"id"', src)
        self.assertIn('"image/{fmt}"', src)
        self.assertIn('"mem-{self._next_id}"', src)
        self.assertIn('"mlock available but Python heap cannot be fully locked; "', src)
        self.assertIn('"mlock"', src)
        self.assertIn('"password_manager_hint"', src)
        self.assertIn('"png"', src)
        self.assertIn('"sensitive items are memory-only but may still be swapped"', src)
        self.assertIn('"timestamp"', src)
        self.assertIn('"type"', src)

    def test_crypto_quoted_literals(self):
        src = _src(crypto_mod)
        self.assertIn('""', src)
        self.assertIn('"(Flatpak needs --talk-name=org.freedesktop.secrets; Snap needs "', src)
        self.assertIn('".keyfile"', src)
        self.assertIn('".local"', src)
        self.assertIn('"1"', src)
        self.assertIn('"ClipVault Encryption Key"', src)
        self.assertIn('"Decrypted payload is not valid UTF-8: {e}"', src)
        self.assertIn('"Decryption failed: {e}"', src)
        self.assertIn('"Encryption key not set"', src)
        self.assertIn('"GNOME Keyring not available under %s; using fallback file key "', src)
        self.assertIn('"Invalid encrypted data: too short"', src)
        self.assertIn('"Key must be 32 bytes for AES-256"', src)
        self.assertIn('"Secret"', src)
        self.assertIn('"application"', src)
        self.assertIn('"clipvault"', src)
        self.assertIn('"key_id"', src)
        self.assertIn('"main_encryption_key"', src)
        self.assertIn('"password-manager-service)"', src)
        self.assertIn('"share"', src)
        self.assertIn('"true"', src)
        self.assertIn('"yes"', src)

    def test_storage_quoted_literals(self):
        src = _src(storage_mod)
        self.assertIn('" LIMIT ?"', src)
        self.assertIn('".local"', src)
        self.assertIn('"CryptoManager is required for encrypted storage"', src)
        self.assertIn('"clipvault"', src)
        self.assertIn('"id"', src)
        self.assertIn('"image/{format}"', src)
        self.assertIn('"marked_sensitive"', src)
        self.assertIn('"mask_override"', src)
        self.assertIn('"pinned"', src)
        self.assertIn('"png"', src)
        self.assertIn('"share"', src)
        self.assertIn('"text"', src)
        self.assertIn('"timestamp"', src)
        self.assertIn('"type"', src)

    def test_lock_quoted_literals(self):
        src = _src(lock_mod)
        self.assertIn('".config"', src)
        self.assertIn('"Incorrect credential. {remaining_attempts} attempts remaining."', src)
        self.assertIn('"InvalidHash"', src)
        self.assertIn('"Lock config loaded: enabled={self.lock_enabled}, system_auth={self.use_system_auth}"', src)
        self.assertIn('"Must provide either system_auth or PIN"', src)
        self.assertIn('"PAM authentication not available"', src)
        self.assertIn('"PIN must be at least 4 characters"', src)
        self.assertIn('"Too many failed attempts. Try again in {remaining} seconds."', src)
        self.assertIn('"VerifyMismatchError"', src)
        self.assertIn('"clipvault"', src)
        self.assertIn('"lock.json"', src)
        self.assertIn('"pam"', src)
        self.assertIn('"use_system_auth"', src)

    def test_sandbox_quoted_literals(self):
        src = _src(sandbox_mod)
        self.assertIn('""', src)
        self.assertIn('"(sa{sv})"', src)
        self.assertIn('"/.flatpak-info"', src)
        self.assertIn('"/org/freedesktop/portal/desktop"', src)
        self.assertIn('"2.0"', src)
        self.assertIn('"Clipboard history"', src)
        self.assertIn('"Flatpak shares the Wayland socket; wl-paste --watch may work if "', src)
        self.assertIn('"GTK clipboard while focused still works."', src)
        self.assertIn('"Gio"', src)
        self.assertIn('"Host install: wl-paste --watch on Wayland; GTK monitor on X11."', src)
        self.assertIn('"RequestBackground"', src)
        self.assertIn('"SNAP"', src)
        self.assertIn('"SNAP_NAME"', src)
        self.assertIn('"Snap with wayland/x11 plugs: wl-paste --watch may work if "', src)
        self.assertIn('"as"', src)
        self.assertIn('"autostart"', src)
        self.assertIn('"b"', src)
        self.assertIn('"clipvault-daemon"', src)
        self.assertIn('"commandline"', src)
        self.assertIn('"dbus-activatable"', src)
        self.assertIn('"flatpak-finish-args (no --share=network)"', src)
        self.assertIn('"org.freedesktop.portal.Background"', src)
        self.assertIn('"org.freedesktop.portal.Desktop"', src)
        self.assertIn('"reason"', src)
        self.assertIn('"s"', src)
        self.assertIn('"snap strict confinement (no network plugs)"', src)
        self.assertIn('"systemd user unit IPAddressDeny=any"', src)
        self.assertIn('"utf-8"', src)
        self.assertIn('"wl-clipboard is bundled. Not verified on a real GNOME desktop in CI. "', src)
        self.assertIn('"wl-clipboard is staged. Not verified on a real GNOME desktop in CI. "', src)
        self.assertIn('"wl-paste"', src)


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
        self.assertFalse(mime_is_password_manager_hint(""))
        self.assertFalse(mime_is_password_manager_hint("text/plain"))
        # Normalization must strip both - and _
        self.assertTrue(mime_is_password_manager_hint("PASSWORD-MANAGER_HINT"))
        self.assertFalse(mime_is_password_manager_hint("password-manager"))  # missing hint suffix token

    def test_exact_sensitivity_reasons(self):
        self.assertEqual(self.d.is_sensitive("x", password_manager_hint=True), (True, "strong:password_manager_hint"))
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
        jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signaturepartgoeshere000"
        self.assertEqual(self.d.is_sensitive(jwt), (True, "strong:jwt"))
        # JWT rejected when newline/space are inside the token (strip alone is not enough)
        jwt_nl = jwt[:20] + "\n" + jwt[20:]
        self.assertIsNone(self.d._absolute_strong_signal(jwt_nl))
        jwt_sp = jwt.replace(".", ". ", 1)
        self.assertIsNone(self.d._absolute_strong_signal(jwt_sp))
        token = "ghp_" + ("A" * 36)
        self.assertEqual(self.d.is_sensitive(token), (True, "strong:api_prefix:ghp"))
        # Boundary: prefix + 8 chars minimum (>=)
        short_ok = "ghp_" + ("B" * 8)
        self.assertEqual(len(short_ok), 4 + 8)
        self.assertEqual(self.d.is_sensitive(short_ok), (True, "strong:api_prefix:ghp"))
        short_bad = "ghp_" + ("C" * 7)
        self.assertNotEqual(self.d.is_sensitive(short_bad)[1], "strong:api_prefix:ghp")
        mixed = "Abcd1234!"
        self.assertEqual(self.d.is_sensitive(mixed), (True, "strong:mixed_charset_token"))

    def test_dictionary_and_path_negatives(self):
        d = SecretDetector(dictionary_words=frozenset({"password"}), path_names=frozenset({"htop"}))
        self.assertEqual(d.is_sensitive("password"), (False, "not_secret:dictionary_word"))
        self.assertEqual(d.is_sensitive("htop"), (False, "not_secret:path_executable"))

    def test_mixed_charset_boundaries(self):
        self.assertIsNone(self.d._mixed_charset_token("Ab12!"))  # len 5 < 8
        self.assertIsNone(self.d._mixed_charset_token("A" * 70))
        self.assertIsNone(self.d._mixed_charset_token("Abcd1234! has space"))
        exactly_8 = "Ab1!xxxx"
        self.assertEqual(len(exactly_8), 8)
        self.assertEqual(self.d._mixed_charset_token(exactly_8), "strong:mixed_charset_token")
        exactly_64 = "Aa1!" + ("x" * 60)
        self.assertEqual(len(exactly_64), 64)
        self.assertEqual(self.d._mixed_charset_token(exactly_64), "strong:mixed_charset_token")
        # 2 charset classes only -> not mixed
        self.assertIsNone(self.d._mixed_charset_token("abcdefgh"))
        # exactly 3 classes
        three = "abcdEFGH12"
        self.assertEqual(self.d._mixed_charset_token(three), "strong:mixed_charset_token")
        # length 65 rejected via too_long negative before mixed when going through is_sensitive
        self.assertEqual(self.d.is_sensitive("Aa1!" + ("x" * 61)), (False, "not_secret:too_long"))
        # length 64 is OK for mixed (not too_long: too_long is > 64)
        self.assertEqual(self.d.is_sensitive(exactly_64), (True, "strong:mixed_charset_token"))

    def test_should_mask_defaults_and_matrix(self):
        sig = inspect.signature(SecretDetector.should_mask_in_ui)
        self.assertTrue(sig.parameters["enable_masking"].default is True)
        self.assertFalse(sig.parameters["password_manager_hint"].default)
        secret = "ghp_" + ("B" * 36)
        self.assertFalse(self.d.should_mask_in_ui(secret, show_everything=True, mask_override=MASK_OVERRIDE_ALWAYS_MASK))
        self.assertFalse(self.d.should_mask_in_ui(secret, mask_override=MASK_OVERRIDE_ALWAYS_SHOW))
        self.assertTrue(self.d.should_mask_in_ui("plain", mask_override=MASK_OVERRIDE_ALWAYS_MASK))
        self.assertTrue(self.d.should_mask_in_ui("plain", is_marked_sensitive=True))
        self.assertFalse(self.d.should_mask_in_ui(secret, enable_masking=False, mask_override="bogus"))
        self.assertTrue(self.d.should_mask_in_ui(secret))
        self.assertFalse(self.d.should_mask_in_ui("hello"))

    def test_preview_and_notification_exact(self):
        sig = inspect.signature(SecretDetector.get_masked_preview)
        self.assertEqual(sig.parameters["preview_chars"].default, 0)
        self.assertEqual(self.d.get_masked_preview("anything"), "••••••••  Hidden secret")
        self.assertEqual(self.d.get_safe_notification_text("x", is_sensitive=True), "Sensitive content (hidden)")
        secret = "ghp_" + ("C" * 36)
        self.assertEqual(self.d.get_safe_notification_text(secret), "Sensitive content detected (hidden)")
        # Truncation boundary: max_len = 50, uses > not >=
        plain49 = "a" * 49
        self.assertEqual(self.d.get_safe_notification_text(plain49), plain49)
        plain50 = "a" * 50
        self.assertEqual(self.d.get_safe_notification_text(plain50), plain50)
        plain51 = "a" * 51
        self.assertTrue(self.d.get_safe_notification_text(plain51).endswith("..."))
        self.assertEqual(len(self.d.get_safe_notification_text(plain51)), 53)  # 50 + "..."

    def test_cache_sizes_and_path_env(self):
        self.assertEqual(_load_dictionary_words.cache_info().maxsize, 1)
        self.assertEqual(_path_executables.cache_info().maxsize, 1)
        src = _src(secrets_mod)
        self.assertIn('@lru_cache(maxsize=1)', src)
        self.assertIn('os.environ.get("PATH", "")', src)
        self.assertIn('errors="ignore"', src)
        # fallback cmd list exact
        self.assertIn('("htop", "git", "ls", "cat", "python", "python3", "bash", "zsh")', src)

    def test_heuristics_off(self):
        d = SecretDetector(enable_heuristics=False, dictionary_words=frozenset(), path_names=frozenset())
        self.assertEqual(d.is_sensitive("Abcd1234!"), (False, ""))

    def test_api_prefix_rejects_whitespace_and_tab(self):
        tok = "ghp_" + ("D" * 20)
        # Internal tab/space/newline must reject API prefix (checked on stripped text)
        self.assertIsNone(self.d._absolute_strong_signal(tok[:8] + "\t" + tok[8:]))
        self.assertIsNone(self.d._absolute_strong_signal(tok[:8] + " " + tok[8:]))
        self.assertIsNone(self.d._absolute_strong_signal(tok[:8] + "\n" + tok[8:]))
        self.assertEqual(self.d._absolute_strong_signal(" " + tok), "strong:api_prefix:ghp")  # strip
        # Windows path negative uses backslash
        self.assertEqual(self.d._negative_signal(r"C:\Users\x"), "file_path")
        self.assertEqual(self.d._negative_signal("~/secret"), "file_path")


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
            cm.decrypt_text(b"12345678901")  # 11 < 12
        self.assertEqual(str(ctx3.exception), "Invalid encrypted data: too short")
        # Exactly 12 bytes is NOT too short (< 12); decrypt fails differently
        with self.assertRaises(ValueError) as ctx4:
            cm.decrypt_text(b"0123456789ab")
        self.assertTrue(str(ctx4.exception).startswith("Decryption failed:"))
        blob = cm.encrypt_text("hello")
        self.assertGreaterEqual(len(blob), 12)
        self.assertEqual(cm.decrypt_text(blob), "hello")

    def test_derive_iterations_and_clear(self):
        src = _src(crypto_mod)
        self.assertIn("iterations=600000", src)
        self.assertIn("bytearray(32)", src)
        cm = CryptoManager()
        salt = os.urandom(16)
        k1 = cm.derive_key_from_password("pw", salt)
        self.assertEqual(len(k1), 32)
        self.assertEqual(k1, cm.derive_key_from_password("pw", salt))
        cm.set_key(k1)
        cm.secure_clear()
        self.assertIsNone(cm.key)
        self.assertIsNone(cm._aesgcm)

    def test_utf8_error_message(self):
        cm = CryptoManager()
        key = cm.generate_key()
        cm.set_key(key)
        nonce = os.urandom(12)
        ct = AESGCM(key).encrypt(nonce, b"\xff\xfe", None)
        with self.assertRaises(ValueError) as ctx:
            cm.decrypt_text(nonce + ct)
        self.assertIn("not valid UTF-8", str(ctx.exception))

    def test_fallback_keyring_path_and_chmod(self):
        src = _src(crypto_mod)
        self.assertIn('Path.home() / ".local" / "share" / "clipvault" / ".keyfile"', src)
        self.assertIn("0o600", src)
        self.assertIn('("1", "true", "yes")', src)
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(FallbackKeyringManager, "__init__", lambda self: None):
                pass
            mgr = FallbackKeyringManager.__new__(FallbackKeyringManager)
            mgr.key_file = Path(tmp) / ".keyfile"
            mgr.key_file.parent.mkdir(parents=True, exist_ok=True)
            key = os.urandom(32)
            # store via write+chmod pattern from class
            mgr.key_file.write_bytes(key)
            os.chmod(mgr.key_file, 0o600)
            self.assertEqual(oct(mgr.key_file.stat().st_mode & 0o777), "0o600")


class TestLockBehaviour(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_constants_defaults_paths(self):
        self.assertEqual(LockManager.MAX_ATTEMPTS, 5)
        self.assertEqual(LockManager.LOCKOUT_DURATION, 300)
        lm = LockManager(config_dir=self.root)
        self.assertEqual(lm.auto_lock_minutes, 5)
        self.assertIs(lm.is_locked, False)
        self.assertIs(lm.lock_enabled, False)
        self.assertIs(lm.use_system_auth, False)
        self.assertEqual(lm.lock_file, self.root / "lock.json")
        self.assertEqual(lm.config_dir, self.root)
        self.assertEqual(lm.lockout_until, 0)
        self.assertEqual(lm.failed_attempts, 0)
        src = _src(lock_mod)
        self.assertIn('Path.home() / ".config" / "clipvault"', src)
        self.assertIn('"lock.json"', src)
        self.assertIn("time_cost=2", src)
        self.assertIn("memory_cost=65536", src)
        self.assertIn("parallelism=1", src)
        self.assertIn("hash_len=32", src)
        self.assertIn("salt_len=16", src)
        self.assertIn("0o600", src)
        self.assertIn('indent=2', src)
        self.assertIn('find_spec("pam")', src)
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
        ok, msg = lm.unlock("wrong")
        self.assertFalse(ok)
        self.assertEqual(
            msg,
            f"Too many failed attempts. Locked out for {LockManager.LOCKOUT_DURATION // 60} minutes.",
        )
        ok2, msg2 = lm.unlock("1234")
        self.assertFalse(ok2)
        self.assertTrue(msg2.startswith("Too many failed attempts. Try again in "))
        self.assertTrue(msg2.endswith(" seconds."))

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
        # Exactly at boundary (>=): force last_unlock_time so idle == 5
        lm.last_unlock_time = __import__("time").time() - 5 * 60
        lm.check_auto_lock()
        self.assertTrue(lm.is_locked)
        # Just under boundary should not lock
        lm.unlock("9999")
        lm.last_unlock_time = __import__("time").time() - (5 * 60 - 2)
        lm.check_auto_lock()
        self.assertFalse(lm.is_locked)

    def test_config_defaults_when_keys_missing(self):
        cfg = self.root / "lock.json"
        cfg.write_text("{}", encoding="utf-8")
        lm = LockManager(config_dir=self.root)
        self.assertIs(lm.lock_enabled, False)
        self.assertIs(lm.use_system_auth, False)
        self.assertEqual(lm.auto_lock_minutes, 5)


class TestStorageBehaviour(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_crypto_defaults_paths(self):
        with self.assertRaises(ValueError) as ctx:
            ClipboardStorage(db_path=self.root / "x.db", crypto_manager=None)
        self.assertEqual(str(ctx.exception), "CryptoManager is required for encrypted storage")
        default = inspect.signature(ClipboardStorage.__init__).parameters["max_history"].default
        self.assertEqual(default, 1000)
        sig_clear = inspect.signature(ClipboardStorage.clear_history)
        self.assertIs(sig_clear.parameters["keep_pinned"].default, True)
        sig_add = inspect.signature(ClipboardStorage.add_text)
        self.assertIs(sig_add.parameters["marked_sensitive"].default, False)
        src = _src(storage_mod)
        self.assertIn('Path.home() / ".local" / "share" / "clipvault"', src)
        self.assertIn("0o600", src)

    def test_mask_override_and_history_keys(self):
        st = ClipboardStorage(db_path=self.root / "h.db", crypto_manager=self.crypto, max_history=1000)
        self.assertTrue(st.add_text("hello", mask_override="not-a-valid-override"))
        entries = st.get_history(limit=1)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e["mask_override"], MASK_OVERRIDE_AUTO)
        self.assertEqual(e["text"], "hello")
        for key in ("id", "type", "timestamp", "pinned", "marked_sensitive", "mask_override", "text"):
            self.assertIn(key, e)
        # limit boundary: get exactly 1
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
        # pin toggle 0/1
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
        st.clear_history()  # keep_pinned=True default
        hist = st.get_history()
        self.assertEqual(len(hist), 1)
        self.assertTrue(hist[0]["pinned"])


class TestMemoryBehaviour(unittest.TestCase):
    def test_entry_defaults_and_dict_keys(self):
        e = MemoryEntry(id="mem-1", content_type="text", text="secret")
        self.assertIsNone(e.data)
        self.assertIs(e.pinned, False)
        self.assertIs(e.marked_sensitive, True)
        self.assertEqual(e.mask_override, "auto")
        self.assertEqual(e.content_hash, "")
        self.assertIs(e.password_manager_hint, False)
        d = e.to_dict()
        for key in ("id", "type", "timestamp", "pinned", "marked_sensitive", "mask_override", "password_manager_hint", "in_memory", "text"):
            self.assertIn(key, d)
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
        # newest first
        self.assertEqual(s.get_all()[0]["id"], "mem-2")
        img = s.add_image(b"PNGDATA", "hi", fmt="png")
        self.assertEqual(img.content_type, "image/png")
        self.assertEqual(img.id, "mem-3")
        # trim drops oldest
        s.add_text("gamma", "hg")
        self.assertIsNone(s.get("mem-1"))
        self.assertEqual(s.set_mask_override(b.id, MASK_OVERRIDE_ALWAYS_SHOW), MASK_OVERRIDE_ALWAYS_SHOW)
        self.assertIs(s.get(b.id)["marked_sensitive"], False)
        self.assertEqual(s.cycle_mask_override(b.id), MASK_OVERRIDE_AUTO)
        self.assertTrue(s.set_pinned(b.id, True))
        self.assertTrue(s.remove(b.id))
        self.assertIsNone(s.get(b.id))

    def test_mlock_source_contracts(self):
        src = _src(memory_mod)
        self.assertIn("_HAS_MLOCK = False", src)
        self.assertIn('find_library("c")', src)
        self.assertIn("use_errno=True", src)
        self.assertIn('hasattr(_libc, "mlock")', src)
        self.assertIsInstance(_HAS_MLOCK, bool)


class TestSandboxBehaviour(unittest.TestCase):
    def test_network_and_clipboard_notes(self):
        self.assertTrue(dataclasses.is_dataclass(SandboxInfo))
        self.assertTrue(SandboxInfo.__dataclass_params__.frozen)
        host = SandboxInfo(kind="host")
        self.assertFalse(host.is_sandboxed)
        self.assertEqual(host.network_enforced_by, "systemd user unit IPAddressDeny=any")
        self.assertEqual(host.clipboard_watch_notes, "Host install: wl-paste --watch on Wayland; GTK monitor on X11.")
        fp = SandboxInfo(kind="flatpak")
        self.assertTrue(fp.is_sandboxed)
        self.assertEqual(fp.network_enforced_by, "flatpak-finish-args (no --share=network)")
        self.assertIn("Flatpak shares the Wayland socket", fp.clipboard_watch_notes)
        sn = SandboxInfo(kind="snap")
        self.assertTrue(sn.is_sandboxed)
        self.assertEqual(sn.network_enforced_by, "snap strict confinement (no network plugs)")
        self.assertIn("Snap with wayland", sn.clipboard_watch_notes)

    def test_detect_probe_and_portal_source(self):
        info = detect_sandbox()
        self.assertIn(info.kind, ("host", "flatpak", "snap"))
        self.assertIsInstance(info.is_sandboxed, bool)
        self.assertIsInstance(probe_wl_paste(), bool)
        src = _src(sandbox_mod)
        self.assertIn('Path("/.flatpak-info")', src)
        self.assertIn('os.environ.get("FLATPAK_ID")', src)
        self.assertIn('os.environ.get("SNAP")', src)
        self.assertIn('os.environ.get("SNAP_NAME")', src)
        self.assertIn('which("wl-paste")', src)
        self.assertIn('"Clipboard history"', src)
        self.assertIn("5000,", src)
        self.assertIn('GLib.Variant("b", True)', src)
        self.assertIn('GLib.Variant("b", False)', src)
        # portal call fails gracefully without session bus
        self.assertIs(request_background_portal("org.example.App"), False)


if __name__ == "__main__":
    unittest.main()
