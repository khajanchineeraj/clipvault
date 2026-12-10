"""Drive security-critical modules to 100% line+branch coverage."""

from __future__ import annotations

import base64
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from clipvault.crypto import (
    CryptoManager,
    FallbackKeyringManager,
    GnomeKeyringManager,
    get_keyring_manager,
)
from clipvault.lock import LockManager
from clipvault.memory_store import MemoryEntry, MemorySensitiveStore, _secure_zero
from clipvault.secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    SecretDetector,
    charset_classes,
    clear_detector_caches,
    mime_is_password_manager_hint,
)
from clipvault.storage import ClipboardStorage


class TestSecretsFull(unittest.TestCase):
    def setUp(self):
        clear_detector_caches()
        self.d = SecretDetector()

    def tearDown(self):
        clear_detector_caches()

    def test_mime_empty(self):
        self.assertFalse(mime_is_password_manager_hint(""))

    def test_charset_classes(self):
        self.assertIn("lower", charset_classes("abc"))
        self.assertIn("upper", charset_classes("ABC"))
        self.assertIn("digit", charset_classes("123"))
        self.assertIn("symbol", charset_classes("!@#"))

    def test_enable_heuristics_off(self):
        d = SecretDetector(enable_heuristics=False)
        sens, reason = d.is_sensitive("Abcd1234!")
        self.assertFalse(sens)
        self.assertEqual(reason, "")

    def test_non_string_and_empty(self):
        self.assertEqual(self.d.is_sensitive(""), (False, ""))
        self.assertEqual(self.d.is_sensitive(None), (False, ""))  # type: ignore[arg-type]

    def test_jwt_and_empty_absolute(self):
        self.assertIsNone(self.d._absolute_strong_signal("   "))
        jwt = (
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
            "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
            "signaturepartgoeshere000"
        )
        sens, reason = self.d.is_sensitive(jwt)
        self.assertTrue(sens)
        self.assertEqual(reason, "strong:jwt")
        self.assertIsNone(self.d._mixed_charset_token("short"))
        self.assertIsNone(self.d._mixed_charset_token("a" * 70))
        self.assertIsNone(self.d._mixed_charset_token("has space here"))

    def test_negative_empty_and_paths(self):
        self.assertEqual(self.d._negative_signal("   "), "empty")
        self.assertEqual(self.d._negative_signal("https://example.com/x"), "url")
        self.assertEqual(self.d._negative_signal("a@b.co"), "email")
        self.assertEqual(self.d._negative_signal("/usr/bin/foo"), "file_path")
        self.assertEqual(self.d._negative_signal("42"), "plain_number")
        self.assertEqual(self.d._negative_signal("x" * 70), "too_long")

    def test_should_mask_enable_off_and_marked(self):
        self.assertFalse(self.d.should_mask_in_ui("x", enable_masking=False, mask_override="bogus"))
        self.assertTrue(self.d.should_mask_in_ui("x", is_marked_sensitive=True))

    def test_safe_notification_paths(self):
        self.assertIn("hidden", self.d.get_safe_notification_text("x", is_sensitive=True).lower())
        long = "plain text that is not a secret " + ("y" * 40)
        out = self.d.get_safe_notification_text(long)
        self.assertTrue(out.endswith("...") or len(out) <= 53)
        self.assertEqual(self.d.get_safe_notification_text("hi"), "hi")

    def test_dict_load_oserror_and_empty_path(self):
        clear_detector_caches()
        from clipvault import secrets as sec

        # Every dictionary candidate raises OSError on open → None
        denied = mock.Mock()
        denied.is_file.return_value = True
        denied.open.side_effect = OSError("denied")
        with mock.patch.object(sec, "Path", return_value=denied):
            sec._load_dictionary_words.cache_clear()
            self.assertIsNone(sec._load_dictionary_words())

        clear_detector_caches()
        # empty PATH directory entries → no basenames (which also fails with empty PATH)
        with mock.patch.dict(os.environ, {"PATH": os.pathsep + os.pathsep}):
            clear_detector_caches()
            names = sec._path_executables()
            self.assertEqual(names, frozenset())

    def test_path_exec_oserror_on_iterdir(self):
        clear_detector_caches()
        with mock.patch("clipvault.secrets.Path") as P:
            bad = mock.Mock()
            bad.iterdir.side_effect = OSError("x")
            P.side_effect = lambda *a, **k: bad
            with mock.patch.dict(os.environ, {"PATH": "/nope"}):
                with mock.patch("clipvault.secrets.shutil.which", return_value=None):
                    from clipvault.secrets import _path_executables

                    _path_executables.cache_clear()
                    out = _path_executables()
                    self.assertEqual(out, frozenset())

    def test_dictionary_empty_and_oserror_branches(self):
        clear_detector_caches()
        from clipvault import secrets as sec

        calls = {"n": 0}

        def fake_path(p):
            m = mock.Mock()
            # First path: not a file → continue (line 77)
            # Second: file but empty words → continue after empty set
            # Third: OSError on open
            calls["n"] += 1
            if calls["n"] == 1:
                m.is_file.return_value = False
            elif calls["n"] == 2:
                m.is_file.return_value = True
                fh = mock.MagicMock()
                fh.__enter__.return_value = iter(["!!!", "123", ""])  # no alpha words
                fh.__exit__.return_value = False
                m.open.return_value = fh
            else:
                m.is_file.return_value = True
                m.open.side_effect = OSError("denied")
            return m

        with mock.patch.object(sec, "Path", side_effect=fake_path):
            sec._load_dictionary_words.cache_clear()
            self.assertIsNone(sec._load_dictionary_words())

    def test_dictionary_loads_lowercased_alpha_words(self):
        # Must not depend on the host having /usr/share/dict (GitHub runners don't).
        clear_detector_caches()
        from clipvault import secrets as sec

        words_file = mock.Mock()
        words_file.is_file.return_value = True
        fh = mock.MagicMock()
        fh.__enter__.return_value = iter(["Apple\n", "banana\n", "x1\n", "\n", "Ünïcode\n"])
        fh.__exit__.return_value = False
        words_file.open.return_value = fh
        with mock.patch.object(sec, "Path", return_value=words_file):
            sec._load_dictionary_words.cache_clear()
            self.assertEqual(
                sec._load_dictionary_words(), frozenset({"apple", "banana", "ünïcode"})
            )
        sec._load_dictionary_words.cache_clear()

    def test_path_entry_oserror(self):
        clear_detector_caches()
        from clipvault import secrets as sec

        entry = mock.Mock()
        entry.is_file.side_effect = OSError("x")
        directory = mock.Mock()
        directory.iterdir.return_value = [entry]

        with mock.patch.object(sec, "Path", return_value=directory):
            with mock.patch.dict(os.environ, {"PATH": "/bin"}):
                with mock.patch.object(sec.shutil, "which", return_value=None):
                    sec._path_executables.cache_clear()
                    self.assertEqual(sec._path_executables(), frozenset())

    def test_charset_whitespace_skip(self):
        # spaces should not add a class (branch 143->136)
        self.assertEqual(charset_classes("  "), set())


class TestMemoryFull(unittest.TestCase):
    def test_secure_zero_and_image_dict(self):
        buf = bytearray(b"abcd")
        _secure_zero(buf)
        self.assertEqual(buf, bytearray([0, 0, 0, 0]))
        e = MemoryEntry(id="mem-1", content_type="image/png", data=bytearray(b"PNG"))
        d = e.to_dict()
        self.assertEqual(d["data"], b"PNG")
        e2 = MemoryEntry(id="mem-2", content_type="image/png", data=None)
        self.assertEqual(e2.to_dict()["data"], b"")

    def test_missing_ops(self):
        s = MemorySensitiveStore()
        self.assertIsNone(s.get("nope"))
        self.assertEqual(s.set_mask_override("nope", MASK_OVERRIDE_ALWAYS_SHOW), MASK_OVERRIDE_AUTO)
        self.assertEqual(s.cycle_mask_override("nope"), MASK_OVERRIDE_AUTO)
        self.assertFalse(s.remove("nope"))
        self.assertIsNone(s.pop_for_persist("nope"))
        self.assertFalse(s.has_hash("x"))
        e = s.add_text("t", "h")
        self.assertTrue(s.has_hash("h"))
        self.assertIsNotNone(s.get(e.id))
        s._try_mlock()
        s._try_mlock()  # second call no-op

    def test_multi_entry_loop_continue_branches(self):
        """Lookup/mutate non-head entries so the for-loop continue path is hit."""
        s = MemorySensitiveStore()
        a = s.add_text("alpha", "ha")
        b = s.add_text("beta", "hb")
        c = s.add_text("gamma", "hc")
        # newest-first: c, b, a — look up older ids so the loop continues
        self.assertEqual(s.get(a.id)["text"], "alpha")
        self.assertEqual(s.get(b.id)["text"], "beta")
        self.assertEqual(s.get(c.id)["text"], "gamma")
        # _find continue path via set_mask_override / set_pinned on non-head
        self.assertEqual(
            s.set_mask_override(a.id, MASK_OVERRIDE_ALWAYS_SHOW),
            MASK_OVERRIDE_ALWAYS_SHOW,
        )
        self.assertEqual(s.get(a.id)["mask_override"], MASK_OVERRIDE_ALWAYS_SHOW)
        self.assertTrue(s.set_pinned(b.id, True))
        self.assertTrue(s.get(b.id)["pinned"])
        self.assertTrue(s.remove(b.id))
        self.assertIsNone(s.get(b.id))
        popped = s.pop_for_persist(a.id)
        self.assertIsNotNone(popped)
        self.assertEqual(popped.text, "alpha")
        self.assertEqual(s.count(), 1)
        self.assertEqual(s.get(c.id)["text"], "gamma")


class TestStorageFull(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_crypto(self):
        with self.assertRaises(ValueError):
            ClipboardStorage(db_path=self.root / "x.db", crypto_manager=None)

    def test_default_db_path(self):
        with mock.patch.object(Path, "home", return_value=self.root):
            st = ClipboardStorage(crypto_manager=self.crypto, max_history=5)
            self.assertTrue(str(st.db_path).endswith("history.db"))

    def test_migrate_mask_override_column(self):
        db = self.root / "old.db"
        conn = sqlite3.connect(str(db))
        conn.execute(
            """CREATE TABLE clipboard_history (
                id INTEGER PRIMARY KEY, content_type TEXT, encrypted_content BLOB,
                content_hash TEXT UNIQUE, timestamp TEXT, pinned INTEGER DEFAULT 0,
                marked_sensitive INTEGER DEFAULT 0)"""
        )
        conn.commit()
        conn.close()
        ClipboardStorage(db_path=db, crypto_manager=self.crypto)
        cols = {
            r[1] for r in sqlite3.connect(str(db)).execute("PRAGMA table_info(clipboard_history)")
        }
        self.assertIn("mask_override", cols)

    def test_image_encrypt_fail_and_duplicate(self):
        st = ClipboardStorage(db_path=self.root / "i.db", crypto_manager=self.crypto)
        data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        self.assertTrue(st.add_image(data, "png"))
        self.assertFalse(st.add_image(data, "png"))  # IntegrityError path
        with mock.patch.object(self.crypto, "encrypt", side_effect=RuntimeError("x")):
            self.assertFalse(st.add_image(b"other", "png"))

    def test_add_text_bad_override_and_encrypt_fail(self):
        st = ClipboardStorage(db_path=self.root / "t.db", crypto_manager=self.crypto)
        self.assertTrue(st.add_text("ok", mask_override="not-valid"))
        with mock.patch.object(self.crypto, "encrypt_text", side_effect=RuntimeError("x")):
            self.assertFalse(st.add_text("failme"))

    def test_auto_expire_and_clear_all(self):
        st = ClipboardStorage(
            db_path=self.root / "e.db",
            crypto_manager=self.crypto,
            auto_expire_days=1,
            max_history=2,
        )
        st.add_text("a")
        st.add_text("b")
        st.add_text("c")
        st.clear_history(keep_pinned=False)
        self.assertEqual(len(st.get_history()), 0)

    def test_auto_expire_retains_new_deletes_aged(self):
        """Kill expire cutoff sign flip: new rows survive; aged unpinned rows go."""
        import sqlite3
        from datetime import datetime, timedelta

        st = ClipboardStorage(
            db_path=self.root / "expire.db",
            crypto_manager=self.crypto,
            auto_expire_days=7,
            max_history=50,
        )
        self.assertTrue(st.add_text("fresh-keep-me"))
        # Inject an aged unpinned row directly (older than 7 days).
        old_ts = (datetime.now() - timedelta(days=30)).isoformat()
        blob = self.crypto.encrypt_text("aged")
        conn = sqlite3.connect(str(st.db_path))
        conn.execute(
            "INSERT INTO clipboard_history "
            "(timestamp, content_type, encrypted_content, content_hash, pinned, "
            "marked_sensitive, mask_override) "
            "VALUES (?, 'text', ?, 'agedhash', 0, 0, 'auto')",
            (old_ts, blob),
        )
        conn.commit()
        conn.close()
        # Trigger expire cleanup (runs on write paths).
        self.assertTrue(st.add_text("second-fresh"))
        hist = st.get_history()
        texts = [h.get("text") for h in hist if h.get("type") == "text"]
        self.assertIn("fresh-keep-me", texts)
        self.assertIn("second-fresh", texts)
        self.assertNotIn("aged", texts)

    def test_get_entry_decrypt_fail_and_image(self):
        st = ClipboardStorage(db_path=self.root / "g.db", crypto_manager=self.crypto)
        st.add_image(b"\x89PNG" + b"\x00" * 10, "png")
        hist = st.get_history()
        self.assertTrue(hist)
        eid = hist[0]["id"]
        entry = st.get_entry(eid)
        self.assertIsNotNone(entry)
        self.assertIn("data", entry)
        with mock.patch.object(self.crypto, "decrypt", side_effect=ValueError("bad")):
            with mock.patch.object(self.crypto, "decrypt_text", side_effect=ValueError("bad")):
                self.assertIsNone(st.get_entry(eid))

    def test_mask_cycle_and_toggle_missing(self):
        st = ClipboardStorage(db_path=self.root / "m.db", crypto_manager=self.crypto)
        st.add_text("hello")
        eid = st.get_history()[0]["id"]
        st.set_mask_override(eid, "bogus")
        st.set_mask_override(eid, MASK_OVERRIDE_ALWAYS_MASK)
        st.set_mask_override(eid, MASK_OVERRIDE_ALWAYS_SHOW)
        st.cycle_mask_override(eid)
        # corrupt override then cycle ValueError path
        conn = sqlite3.connect(str(st.db_path))
        conn.execute("UPDATE clipboard_history SET mask_override='weird' WHERE id=?", (eid,))
        conn.commit()
        conn.close()
        st.cycle_mask_override(eid)
        self.assertEqual(st.cycle_mask_override(99999), MASK_OVERRIDE_AUTO)
        self.assertFalse(st.toggle_pin(99999))
        self.assertFalse(st.toggle_sensitive(99999))
        self.assertTrue(isinstance(st.toggle_sensitive(eid), bool))


class TestCryptoFull(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        env_patch = mock.patch.dict(
            os.environ,
            {"HOME": str(self.home), "CLIPVAULT_FORCE_FILE_KEYRING": "1"},
            clear=False,
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def test_secure_clear_and_utf8_fail(self):
        c = CryptoManager()
        c.set_key(c.generate_key())
        bad = c.encrypt(b"\xff\xfe not utf8 text \x80")
        with self.assertRaises(ValueError):
            c.decrypt_text(bad)
        c.secure_clear()
        self.assertIsNone(c.key)
        c.secure_clear()  # key already None — branch 142->146

    def test_get_keyring_gnome_success_path(self):
        secret = mock.MagicMock()
        secret.SchemaFlags.NONE = 0
        secret.SchemaAttributeType.STRING = 1
        secret.Schema.new.return_value = mock.Mock()
        gi = mock.MagicMock()
        gi.repository.Secret = secret
        with mock.patch.dict(os.environ, {"CLIPVAULT_FORCE_FILE_KEYRING": ""}):
            with mock.patch.dict(
                sys.modules,
                {"gi": gi, "gi.repository": gi.repository, "gi.repository.Secret": secret},
            ):
                with mock.patch("gi.require_version"):
                    mgr = get_keyring_manager()
                    self.assertIsInstance(mgr, GnomeKeyringManager)
                    self.assertFalse(isinstance(mgr, FallbackKeyringManager))
                    self.assertTrue(hasattr(mgr, "store_key"))
                    self.assertTrue(hasattr(mgr, "retrieve_key"))
        os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"

    def test_fallback_delete_missing_file(self):
        fb = FallbackKeyringManager()
        if fb.key_file.exists():
            fb.key_file.unlink()
        self.assertFalse(fb.key_file.exists())
        self.assertTrue(fb.delete_key())  # no file — still True (344->350)
        self.assertIsNone(fb.retrieve_key())

    def test_get_keyring_force_file(self):
        mgr = get_keyring_manager()
        self.assertIsInstance(mgr, FallbackKeyringManager)
        self.assertTrue(str(mgr.key_file).endswith(".keyfile"))
        key = CryptoManager().generate_key()
        self.assertTrue(mgr.store_key(key))
        self.assertEqual(mgr.retrieve_key(), key)

    def test_get_keyring_import_fail(self):
        with mock.patch.dict(os.environ, {"CLIPVAULT_FORCE_FILE_KEYRING": ""}, clear=False):
            with mock.patch("gi.require_version", side_effect=ValueError("no secret")):
                mgr = get_keyring_manager()
                self.assertIsInstance(mgr, FallbackKeyringManager)
                self.assertTrue(str(mgr.key_file).endswith(".keyfile"))
        os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"

    def test_fallback_key_roundtrip_and_errors(self):
        fb = FallbackKeyringManager()
        key = CryptoManager().generate_key()
        self.assertTrue(fb.store_key(key))
        self.assertEqual(fb.retrieve_key(), key)
        self.assertTrue(fb.delete_key())
        self.assertIsNone(fb.retrieve_key())
        # error paths
        with mock.patch.object(Path, "write_bytes", side_effect=OSError("x")):
            self.assertFalse(fb.store_key(key))
        fb2 = FallbackKeyringManager()
        fb2.key_file.parent.mkdir(parents=True, exist_ok=True)
        fb2.key_file.write_bytes(key)
        with mock.patch.object(Path, "read_bytes", side_effect=OSError("x")):
            self.assertIsNone(fb2.retrieve_key())
        fb3 = FallbackKeyringManager()
        fb3.key_file.parent.mkdir(parents=True, exist_ok=True)
        fb3.key_file.write_bytes(key)
        with mock.patch.object(Path, "write_bytes", return_value=None):
            with mock.patch.object(Path, "unlink", side_effect=OSError("x")):
                self.assertFalse(fb3.delete_key())

    def test_gnome_keyring_mocked(self):
        secret = mock.MagicMock()
        secret.SchemaFlags.NONE = 0
        secret.SchemaAttributeType.STRING = 1
        secret.COLLECTION_DEFAULT = "default"
        secret.Schema.new.return_value = mock.Mock()
        secret.password_store_sync.return_value = True
        secret.password_lookup_sync.return_value = base64.b64encode(b"k" * 32).decode()
        secret.password_clear_sync.return_value = True
        gi = mock.MagicMock()
        gi.repository.Secret = secret
        with mock.patch.dict(
            sys.modules,
            {"gi": gi, "gi.repository": gi.repository, "gi.repository.Secret": secret},
        ):
            with mock.patch("gi.require_version"):
                gk = GnomeKeyringManager()
                self.assertTrue(gk.store_key(b"k" * 32))
                self.assertEqual(gk.retrieve_key(), b"k" * 32)
                secret.password_lookup_sync.return_value = None
                self.assertIsNone(gk.retrieve_key())
                self.assertTrue(gk.delete_key())
                secret.password_store_sync.side_effect = RuntimeError("x")
                self.assertFalse(gk.store_key(b"k" * 32))
                secret.password_lookup_sync.side_effect = RuntimeError("x")
                self.assertIsNone(gk.retrieve_key())
                secret.password_clear_sync.side_effect = RuntimeError("x")
                self.assertFalse(gk.delete_key())


class TestLockFull(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_config_dir(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.cfg)}):
            lm = LockManager()
        self.assertEqual(lm.config_dir, self.cfg / "clipvault")
        self.assertEqual(lm.lock_file, lm.config_dir / "lock.json")
        self.assertTrue(lm.config_dir.is_dir())
        self.assertFalse(lm.lock_enabled)
        self.assertFalse(lm.is_locked)

    def test_corrupt_lock_file(self):
        (self.cfg / "lock.json").write_text("{bad")
        lm = LockManager(config_dir=self.cfg)
        # CV-15: fail closed — a damaged file keeps the lock on.
        self.assertTrue(lm.config_damaged)
        self.assertTrue(lm.lock_enabled)
        self.assertTrue(lm.is_locked)
        self.assertIsNone(lm.pin_hash)
        self.assertEqual(lm.auto_lock_minutes, 5)

    def test_save_fail(self):
        lm = LockManager(config_dir=self.cfg)
        lm.lock_enabled = True
        lm.pin_hash = "abc"
        with mock.patch("clipvault.lock.os.fsync", side_effect=OSError("x")):
            lm._save_config()  # logs, does not raise
        self.assertTrue(lm.lock_enabled)
        self.assertEqual(lm.pin_hash, "abc")
        self.assertFalse(lm.lock_file.exists())
        self.assertEqual(list(self.cfg.iterdir()), [])  # temp file removed

    def test_pam_enable_and_paths(self):
        lm = LockManager(config_dir=self.cfg)
        with mock.patch.object(lm, "_check_pam_available", return_value=False):
            with self.assertRaises(RuntimeError) as ctx:
                lm.enable_lock(use_system_auth=True)
            self.assertEqual(str(ctx.exception), "PAM authentication not available")
        with mock.patch.object(lm, "_check_pam_available", return_value=True):
            lm.enable_lock(use_system_auth=True)
            self.assertTrue(lm.use_system_auth)
            self.assertTrue(lm.lock_enabled)
            self.assertTrue(lm.is_locked)
        with mock.patch.object(lm, "_verify_system_auth", return_value=True):
            ok, msg = lm.unlock("pw")
            self.assertTrue(ok)
            self.assertEqual(msg, "")
            self.assertFalse(lm.is_locked)
        lm.lock()  # when enabled
        self.assertTrue(lm.is_locked)
        lm2 = LockManager(config_dir=self.cfg)
        lm2.lock_enabled = False
        lm2.is_locked = False
        lm2.lock()  # no-op path
        self.assertFalse(lm2.is_locked)

    def test_auto_lock(self):
        lm = LockManager(config_dir=self.cfg)
        lm.enable_lock(use_system_auth=False, pin="abcd")
        lm.unlock("abcd")
        lm.auto_lock_minutes = 0
        lm.check_auto_lock()  # disabled auto-lock
        lm.auto_lock_minutes = 5
        lm.last_unlock_time = time.time()
        lm.check_auto_lock()  # not yet idle (215->exit)
        lm.last_unlock_time = 0
        lm.check_auto_lock()
        self.assertTrue(lm.is_locked)
        lm.update_activity()  # locked → 221->exit
        lm.check_auto_lock()  # already locked → 207 early return
        lm2 = LockManager(config_dir=self.cfg)
        lm2.lock_enabled = False
        lm2.check_auto_lock()  # not enabled
        lm.unlock("abcd")
        lm.update_activity()

    def test_scrypt_fallback_paths(self):
        import clipvault.lock as lockmod

        with mock.patch.object(lockmod, "ARGON2_AVAILABLE", False):
            with mock.patch.object(lockmod, "PasswordHasher", None):
                lm = LockManager(config_dir=self.cfg)
                h = lm._hash_pin("abcd")
                lm.pin_hash = h
                self.assertTrue(lm._verify_pin("abcd"))
                self.assertFalse(lm._verify_pin("wrong"))
                lm.pin_hash = None
                self.assertFalse(lm._verify_pin("abcd"))
                lm.pin_hash = "!!!notbase64!!!"
                self.assertFalse(lm._verify_pin("abcd"))

    def test_argon2_rehash_and_errors(self):
        lm = LockManager(config_dir=self.cfg)
        lm.enable_lock(use_system_auth=False, pin="abcd")
        ph = mock.Mock()
        ph.verify = mock.Mock(return_value=True)
        ph.check_needs_rehash = mock.Mock(return_value=True)
        ph.hash = mock.Mock(return_value="newhash")
        lm.ph = ph
        lm.pin_hash = "oldhash"
        self.assertTrue(lm._verify_pin("abcd"))
        ph.hash.assert_called()
        ph.verify.side_effect = RuntimeError("x")
        self.assertFalse(lm._verify_pin("abcd"))

    def test_pam_available_and_verify(self):
        lm = LockManager(config_dir=self.cfg)
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertFalse(lm._check_pam_available())
        with mock.patch("importlib.util.find_spec", side_effect=Exception("x")):
            self.assertFalse(lm._check_pam_available())
        with mock.patch("importlib.util.find_spec", return_value=object()):
            self.assertTrue(lm._check_pam_available())
        # verify_system_auth import/error paths
        with mock.patch.dict(sys.modules, {"pam": None}):
            self.assertFalse(lm._verify_system_auth("x"))
        pam_mod = mock.MagicMock()
        inst = mock.Mock()
        inst.authenticate.return_value = False
        inst.reason = "no"
        pam_mod.pam.return_value = inst
        with mock.patch.dict(sys.modules, {"pam": pam_mod}):
            with mock.patch("getpass.getuser", return_value="u"):
                self.assertFalse(lm._verify_system_auth("bad"))
                inst.authenticate.return_value = True
                self.assertTrue(lm._verify_system_auth("ok"))
                inst.authenticate.side_effect = RuntimeError("x")
                self.assertFalse(lm._verify_system_auth("ok"))


if __name__ == "__main__":
    unittest.main()
