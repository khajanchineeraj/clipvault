"""Table-driven tests for password auto-mask heuristics."""

from __future__ import annotations

import unittest

from clipvault.secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    SecretDetector,
    clear_detector_caches,
    mime_is_password_manager_hint,
)

# Fake dict / PATH for deterministic tests (avoid depending on host dict).
FAKE_DICT = frozenset({"sunshine", "password", "correct", "horse", "battery", "staple", "hello"})
FAKE_PATH = frozenset({"htop", "git", "ls", "cat", "python3"})


class TestSecretDetectorTable(unittest.TestCase):
    def setUp(self):
        clear_detector_caches()
        self.det = SecretDetector(
            enable_heuristics=True,
            dictionary_words=FAKE_DICT,
            path_names=FAKE_PATH,
        )

    def _assert_sensitive(self, text, *, hint=False, msg=""):
        ok, reason = self.det.is_sensitive(text, password_manager_hint=hint)
        self.assertTrue(ok, f"expected sensitive for {text!r}: {reason} ({msg})")

    def _assert_not(self, text, *, hint=False, msg=""):
        ok, reason = self.det.is_sensitive(text, password_manager_hint=hint)
        self.assertFalse(ok, f"expected NOT sensitive for {text!r}: {reason} ({msg})")

    # --- Strong signals ---

    def test_password_manager_hint_always(self):
        self._assert_sensitive("sunshine", hint=True, msg="PM hint overrides dict word")
        self._assert_sensitive("htop", hint=True)
        self._assert_sensitive("anything goes here", hint=True)

    def test_api_prefixes(self):
        cases = [
            "ghp_1234567890abcdefghijklmnopqrstuvwx",
            "gho_1234567890abcdefghijklmnopqrstuvwx",
            "github_pat_11AAAAAAA0abcdefghijklmnopqrstuvwxyzABCDEFG",
            "sk-1234567890abcdefghijklmnop",
            "sk_live_1234567890abcdefghijklmnop",
            "AKIAIOSFODNN7EXAMPLE",
            "xoxb-12345678901-123456789012-abcdefghijklmnopqrstuvwx",
            "glpat-abcdefghijklmnopqrstuv",
            "AIzaSyA-abcdefghijklmnopqrstuvwxyz12",
        ]
        for c in cases:
            with self.subTest(c=c):
                self._assert_sensitive(c)

    def test_jwt(self):
        jwt = (
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
            "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
            "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        )
        self._assert_sensitive(jwt)

    def test_pem_private_key(self):
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA...\n-----END RSA PRIVATE KEY-----"
        self._assert_sensitive(pem, msg="PEM overrides multiline")

    def test_mixed_charset_token(self):
        # 3 of: lower, upper, digit, symbol — length 8-64
        self._assert_sensitive("Abcd1234!")
        self._assert_sensitive("P@ssw0rdX")
        self._assert_sensitive("aB3$eF7h")

    # --- Negative signals ---

    def test_dictionary_word(self):
        self._assert_not("sunshine")
        self._assert_not("Sunshine")
        self._assert_not("PASSWORD")

    def test_path_executable(self):
        self._assert_not("htop")
        self._assert_not("git")

    def test_passphrase_inner_whitespace(self):
        self._assert_not("correct horse battery staple")

    def test_url_email_path_number(self):
        self._assert_not("https://example.com/page?param=value")
        self._assert_not("user@example.com")
        self._assert_not("/usr/bin/htop")
        self._assert_not("~/Documents/notes.txt")
        self._assert_not("123456")
        self._assert_not("42.5")

    def test_multiline_and_long(self):
        self._assert_not("line one\nline two")
        self._assert_not("a" * 65)

    def test_short_or_normal(self):
        self._assert_not("Short")
        self._assert_not("Hello, World! This is a normal sentence.")
        self._assert_not("function example() { return true; }")

    def test_whitespace_stripped_token(self):
        self._assert_sensitive("  Abcd1234!  ")

    def test_empty_none(self):
        self._assert_not("")
        ok, _ = self.det.is_sensitive(None)  # type: ignore[arg-type]
        self.assertFalse(ok)

    # --- Mask override / UI ---

    def test_mask_override_always_show(self):
        token = "ghp_1234567890abcdefghijklmnopqrstuvwx"
        self.assertFalse(
            self.det.should_mask_in_ui(
                token, enable_masking=True, mask_override=MASK_OVERRIDE_ALWAYS_SHOW
            )
        )

    def test_mask_override_always_mask(self):
        self.assertTrue(
            self.det.should_mask_in_ui(
                "sunshine", enable_masking=True, mask_override=MASK_OVERRIDE_ALWAYS_MASK
            )
        )

    def test_show_everything_overrides_always_mask(self):
        self.assertFalse(
            self.det.should_mask_in_ui(
                "sunshine",
                enable_masking=True,
                mask_override=MASK_OVERRIDE_ALWAYS_MASK,
                show_everything=True,
            )
        )
        self.assertFalse(
            self.det.should_mask_in_ui(
                "ghp_ShowEverythingTokenExample0000000001",
                enable_masking=True,
                show_everything=True,
            )
        )

    def test_mask_auto_with_hint(self):
        self.assertTrue(
            self.det.should_mask_in_ui(
                "sunshine",
                enable_masking=True,
                mask_override=MASK_OVERRIDE_AUTO,
                password_manager_hint=True,
            )
        )

    def test_masked_preview_opaque(self):
        preview = self.det.get_masked_preview("sk-secret")
        self.assertEqual(preview, "••••••••  Hidden secret")
        self.assertNotIn("sk-", preview)

    def test_mime_hint_detection(self):
        self.assertTrue(mime_is_password_manager_hint("x-kde-passwordManagerHint"))
        self.assertTrue(mime_is_password_manager_hint("application/x-kde-passwordManagerHint"))
        self.assertFalse(mime_is_password_manager_hint("text/plain"))


class TestSecretDetectorSystemDict(unittest.TestCase):
    """When system dict is missing, detector still works (graceful fallback)."""

    def test_no_dict_still_masks_tokens(self):
        det = SecretDetector(dictionary_words=None, path_names=frozenset())
        ok, reason = det.is_sensitive("Abcd1234!")
        self.assertTrue(ok)
        self.assertIn("mixed_charset", reason)


if __name__ == "__main__":
    unittest.main()
