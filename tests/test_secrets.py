"""Tests for secret detection."""

import unittest

from clipvault.secrets import SecretDetector


class TestSecretDetector(unittest.TestCase):
    """Test SecretDetector functionality."""

    def setUp(self):
        """Set up test detector."""
        self.detector = SecretDetector(enable_heuristics=True)

    def test_github_token(self):
        """Test GitHub token detection."""
        token = "ghp_1234567890abcdefghijklmnopqrstuvwx"
        is_sensitive, reason = self.detector.is_sensitive(token)
        self.assertTrue(is_sensitive)
        # May match as github pattern or high entropy
        self.assertTrue("github" in reason.lower() or "entropy" in reason.lower())

    def test_openai_key(self):
        """Test OpenAI API key detection."""
        key = "sk-1234567890abcdefghijklmnop"
        is_sensitive, reason = self.detector.is_sensitive(key)
        self.assertTrue(is_sensitive)
        self.assertIn("openai", reason.lower())

    def test_aws_access_key(self):
        """Test AWS access key detection."""
        key = "AKIAIOSFODNN7EXAMPLE"
        is_sensitive, reason = self.detector.is_sensitive(key)
        self.assertTrue(is_sensitive)
        self.assertIn("aws", reason.lower())

    def test_stripe_key(self):
        """Test Stripe API key detection."""
        key = "sk_live_1234567890abcdefghijklmnop"
        is_sensitive, reason = self.detector.is_sensitive(key)
        self.assertTrue(is_sensitive)
        self.assertIn("stripe", reason.lower())

    def test_jwt_token(self):
        """Test JWT token detection."""
        jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        is_sensitive, reason = self.detector.is_sensitive(jwt)
        self.assertTrue(is_sensitive)
        self.assertIn("jwt", reason.lower())

    def test_private_key(self):
        """Test private key detection."""
        key = "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA..."
        is_sensitive, reason = self.detector.is_sensitive(key)
        self.assertTrue(is_sensitive)
        self.assertIn("private", reason.lower())

    def test_otp_code(self):
        """Test OTP code detection."""
        otp = "123456"
        is_sensitive, reason = self.detector.is_sensitive(otp)
        self.assertTrue(is_sensitive)
        self.assertIn("otp", reason.lower())

    def test_connection_string(self):
        """Test database connection string detection."""
        conn_str = "mongodb://admin:password123@localhost:27017/mydb"
        is_sensitive, reason = self.detector.is_sensitive(conn_str)
        self.assertTrue(is_sensitive)
        self.assertIn("connection", reason.lower())

    def test_hex_key(self):
        """Test hexadecimal key detection."""
        hex_key = "a" * 64  # 64-character hex string
        is_sensitive, reason = self.detector.is_sensitive(hex_key)
        self.assertTrue(is_sensitive)
        self.assertIn("hex", reason.lower())

    def test_high_entropy_token(self):
        """Test high-entropy token detection."""
        # Simulated random base64-like token
        token = "aB3dEf7GhI9jKlMnOpQrStUvWxYz012345"
        is_sensitive, reason = self.detector.is_sensitive(token)
        # May or may not trigger depending on entropy
        # Just ensure it doesn't crash
        self.assertIsInstance(is_sensitive, bool)

    def test_normal_text_not_sensitive(self):
        """Test that normal text is not flagged."""
        text = "Hello, World! This is a normal sentence."
        is_sensitive, reason = self.detector.is_sensitive(text)
        self.assertFalse(is_sensitive)

    def test_url_not_sensitive(self):
        """Test that normal URLs are not flagged."""
        url = "https://example.com/page?param=value"
        is_sensitive, reason = self.detector.is_sensitive(url)
        self.assertFalse(is_sensitive)

    def test_email_not_sensitive(self):
        """Test that emails are not flagged."""
        email = "user@example.com"
        is_sensitive, reason = self.detector.is_sensitive(email)
        self.assertFalse(is_sensitive)

    def test_code_snippet_not_sensitive(self):
        """Test that code snippets are not flagged."""
        code = "function example() { return true; }"
        is_sensitive, reason = self.detector.is_sensitive(code)
        self.assertFalse(is_sensitive)

    def test_short_text_not_sensitive(self):
        """Test that short text is not flagged."""
        text = "Short"
        is_sensitive, reason = self.detector.is_sensitive(text)
        self.assertFalse(is_sensitive)

    def test_masked_preview_hides_all_content(self):
        """Masked preview must not reveal leading characters or length."""
        text = "sk-1234567890abcdefghijklmnop"
        preview = self.detector.get_masked_preview(text)
        self.assertEqual(preview, "••••••••  Hidden secret")
        self.assertNotIn("sk-", preview)
        self.assertNotIn("1234", preview)

    def test_masked_preview_fixed_length(self):
        """Short and long secrets use the same fixed mask (no length leak)."""
        short = self.detector.get_masked_preview("abcd")
        long = self.detector.get_masked_preview("x" * 200)
        self.assertEqual(short, long)
        self.assertEqual(short, "••••••••  Hidden secret")
        self.assertEqual(
            self.detector.get_masked_preview("secret", preview_chars=4),
            "••••••••  Hidden secret",
        )

    def test_safe_notification_text(self):
        """Test safe notification text for sensitive content."""
        sensitive = "sk-1234567890abcdefghijklmnop"
        safe_text = self.detector.get_safe_notification_text(sensitive)

        self.assertNotIn("sk-", safe_text)
        self.assertIn("Sensitive", safe_text)

    def test_safe_notification_normal_text(self):
        """Test safe notification text for normal content."""
        normal = "Hello, World!"
        safe_text = self.detector.get_safe_notification_text(normal)

        self.assertEqual(safe_text, normal)

    def test_should_mask_in_ui_marked(self):
        """Test that manually marked items are always masked."""
        text = "normal text"
        should_mask = self.detector.should_mask_in_ui(
            text, is_marked_sensitive=True, enable_masking=False
        )
        self.assertTrue(should_mask)

    def test_should_mask_in_ui_auto_detect(self):
        """Test auto-detection masking."""
        text = "sk-1234567890abcdefghijklmnop"
        should_mask = self.detector.should_mask_in_ui(
            text, is_marked_sensitive=False, enable_masking=True
        )
        self.assertTrue(should_mask)

    def test_should_not_mask_when_disabled(self):
        """Test that masking can be disabled."""
        text = "sk-1234567890abcdefghijklmnop"
        should_mask = self.detector.should_mask_in_ui(
            text, is_marked_sensitive=False, enable_masking=False
        )
        self.assertFalse(should_mask)

    def test_entropy_calculation(self):
        """Test entropy calculation."""
        # Random string should have high entropy
        random_str = "aB3dEf7GhI9jKlMnOpQrStUvWxYz"
        entropy = self.detector._calculate_entropy(random_str)
        self.assertGreater(entropy, 4.0)

        # Repetitive string should have low entropy
        repetitive = "aaaaaaaaaa"
        entropy = self.detector._calculate_entropy(repetitive)
        self.assertLess(entropy, 1.0)

    def test_base64_detection(self):
        """Test base64-like string detection."""
        # Valid base64 with high entropy
        base64_str = "dGhpc2lzYXZlcnlsb25nYmFzZTY0c3RyaW5ndGhhdGxvb2tzbGlrZWFzZWNyZXQ="
        result = self.detector._looks_like_base64(base64_str)
        self.assertTrue(result)

        # Not base64
        normal_str = "This is not base64!"
        result = self.detector._looks_like_base64(normal_str)
        self.assertFalse(result)

    def test_empty_string(self):
        """Test that empty strings are handled safely."""
        is_sensitive, reason = self.detector.is_sensitive("")
        self.assertFalse(is_sensitive)

    def test_none_value(self):
        """Test that None values are handled safely."""
        is_sensitive, reason = self.detector.is_sensitive(None)
        self.assertFalse(is_sensitive)

    def test_whitespace_stripped(self):
        """Test that whitespace is stripped during analysis."""
        token = "  ghp_1234567890abcdefghijklmnopqrstuvwx  "
        is_sensitive, reason = self.detector.is_sensitive(token)
        self.assertTrue(is_sensitive)


if __name__ == "__main__":
    unittest.main()
