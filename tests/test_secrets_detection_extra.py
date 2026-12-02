"""Extra secret / mask detection cases for mutation resistance."""

from __future__ import annotations

import unittest

from clipvault.secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    SecretDetector,
)


class TestSecretsDetectionExtra(unittest.TestCase):
    def setUp(self):
        self.d = SecretDetector()

    def test_aws_access_key_flagged(self):
        text = "AKIAIOSFODNN7EXAMPLE"
        sens, reason = self.d.is_sensitive(text)
        self.assertTrue(sens)
        self.assertTrue(reason)

    def test_private_key_pem_flagged(self):
        pem = (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            "MIIEowIBAAKCAQEA0Z3VS5JJcds3xfn/ygWyF6P\n"
            "-----END RSA PRIVATE KEY-----"
        )
        sens, _ = self.d.is_sensitive(pem)
        self.assertTrue(sens)

    def test_password_manager_hint_alone(self):
        sens, reason = self.d.is_sensitive("randomplaintext", password_manager_hint=True)
        self.assertTrue(sens)
        self.assertIn("password", reason.lower())

    def test_masked_preview_hides_content(self):
        raw = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
        masked = self.d.get_masked_preview(raw)
        self.assertNotIn("ABCDEF", masked)
        self.assertIn("Hidden", masked)

    def test_should_mask_respects_overrides(self):
        secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
        self.assertTrue(
            self.d.should_mask_in_ui(
                secret,
                enable_masking=True,
                show_everything=False,
                mask_override=MASK_OVERRIDE_AUTO,
            )
        )
        self.assertFalse(
            self.d.should_mask_in_ui(
                secret,
                enable_masking=True,
                show_everything=False,
                mask_override=MASK_OVERRIDE_ALWAYS_SHOW,
            )
        )
        self.assertTrue(
            self.d.should_mask_in_ui(
                "hello",
                enable_masking=True,
                show_everything=False,
                mask_override=MASK_OVERRIDE_ALWAYS_MASK,
            )
        )

    def test_benign_sentence_not_sensitive(self):
        sens, _ = self.d.is_sensitive("Meeting notes for Tuesday standup")
        self.assertFalse(sens)

    def test_safe_notification_for_sensitive(self):
        note = self.d.get_safe_notification_text("ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12")
        self.assertNotIn("ghp_", note)


if __name__ == "__main__":
    unittest.main()
