"""Secret and sensitive data detection for clipboard content."""

import re
import math
from typing import Tuple
import logging

logger = logging.getLogger(__name__)


class SecretDetector:
    """Detects potentially sensitive content in clipboard data."""
    
    # Patterns for known secret formats
    PATTERNS = {
        # API Keys and tokens
        'github_token': re.compile(r'ghp_[A-Za-z0-9]{36}'),
        'github_oauth': re.compile(r'gho_[A-Za-z0-9]{36}'),
        'github_app': re.compile(r'(ghu|ghs)_[A-Za-z0-9]{36}'),
        'github_refresh': re.compile(r'ghr_[A-Za-z0-9]{36}'),
        
        'gitlab_token': re.compile(r'glpat-[A-Za-z0-9_\-]{20,}'),
        
        'openai_key': re.compile(r'sk-[A-Za-z0-9]{20,}'),
        'openai_org': re.compile(r'org-[A-Za-z0-9]{24}'),
        
        'anthropic_key': re.compile(r'sk-ant-api03-[A-Za-z0-9_\-]{95,}'),
        
        'aws_access_key': re.compile(r'AKIA[0-9A-Z]{16}'),
        'aws_secret_key': re.compile(r'(?i)aws(.{0,20})?[\'"\\s][A-Za-z0-9/+=]{40}[\'"\\s]'),
        
        'stripe_live': re.compile(r'sk_live_[A-Za-z0-9]{24,}'),
        'stripe_test': re.compile(r'sk_test_[A-Za-z0-9]{24,}'),
        
        'slack_token': re.compile(r'xox[baprs]-[0-9]{10,13}-[0-9]{10,13}-[A-Za-z0-9]{24,}'),
        'slack_webhook': re.compile(r'https://hooks\.slack\.com/services/T[A-Z0-9]{8,}/B[A-Z0-9]{8,}/[A-Za-z0-9]{24,}'),
        
        'discord_webhook': re.compile(r'https://discord(?:app)?\.com/api/webhooks/[0-9]{17,19}/[A-Za-z0-9_\-]{60,}'),
        'discord_token': re.compile(r'[MNO][A-Za-z0-9_\-]{23,25}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,}'),
        
        'jwt': re.compile(r'eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+'),
        
        'private_key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
        
        'generic_api_key': re.compile(r'(?i)(?:api[_\-]?key|apikey|access[_\-]?token|secret[_\-]?key)[\s:=]+[\'"]?([A-Za-z0-9_\-]{20,})[\'"]?'),
        
        # Password-like patterns
        'password_field': re.compile(r'(?i)(?:password|passwd|pwd)[\s:=]+[\'"]?([^\s\'"]{6,})[\'"]?'),
        
        # OTP codes (6-8 digits)
        'otp_code': re.compile(r'^\d{6,8}$'),
        
        # SSH private key
        'ssh_key': re.compile(r'-----BEGIN OPENSSH PRIVATE KEY-----'),
        
        # Certificate
        'certificate': re.compile(r'-----BEGIN CERTIFICATE-----'),
        
        # Database connection strings
        'connection_string': re.compile(r'(?i)(mongodb|postgresql|mysql|redis)://[^\s]+:[^\s]+@'),
        
        # Bearer tokens
        'bearer_token': re.compile(r'(?i)bearer\s+[A-Za-z0-9_\-\.]{20,}'),
    }
    
    def __init__(self, enable_heuristics: bool = True):
        """Initialize secret detector.
        
        Args:
            enable_heuristics: Enable entropy-based heuristic detection
        """
        self.enable_heuristics = enable_heuristics
    
    def is_sensitive(self, text: str) -> Tuple[bool, str]:
        """Check if text contains sensitive data.
        
        Args:
            text: Text to analyze
            
        Returns:
            Tuple of (is_sensitive, reason)
        """
        if not text or not isinstance(text, str):
            return False, ""
        
        # Strip whitespace for analysis
        text_stripped = text.strip()
        
        # Check known patterns
        for pattern_name, pattern in self.PATTERNS.items():
            if pattern.search(text_stripped):
                logger.debug(f"Detected sensitive content: {pattern_name}")
                return True, f"pattern:{pattern_name}"
        
        # Heuristic checks
        if self.enable_heuristics:
            # Check for high-entropy short strings (likely tokens)
            if self._is_high_entropy_token(text_stripped):
                logger.debug("Detected high-entropy token")
                return True, "heuristic:high_entropy"
            
            # Check for base64-like strings
            if self._looks_like_base64(text_stripped):
                logger.debug("Detected base64-like content")
                return True, "heuristic:base64"
            
            # Check for hex strings (potential keys/hashes)
            if self._looks_like_hex_key(text_stripped):
                logger.debug("Detected hex key")
                return True, "heuristic:hex_key"
        
        return False, ""
    
    def _is_high_entropy_token(self, text: str) -> bool:
        """Check if text is a high-entropy token without spaces.
        
        High entropy suggests random/cryptographic content.
        """
        # Must be between 16 and 200 characters
        if len(text) < 16 or len(text) > 200:
            return False
        
        # Must have no spaces (tokens are usually single strings)
        if ' ' in text or '\n' in text or '\t' in text:
            return False
        
        # Calculate Shannon entropy
        entropy = self._calculate_entropy(text)
        
        # High entropy threshold (> 4.0 is quite random)
        # For comparison: "password123" ≈ 3.0, random base64 ≈ 5.2
        if entropy > 4.5:
            return True
        
        return False
    
    def _calculate_entropy(self, text: str) -> float:
        """Calculate Shannon entropy of text.
        
        Args:
            text: Text to analyze
            
        Returns:
            Entropy value (higher = more random)
        """
        if not text:
            return 0.0
        
        # Count character frequencies
        freq = {}
        for char in text:
            freq[char] = freq.get(char, 0) + 1
        
        # Calculate entropy
        length = len(text)
        entropy = 0.0
        
        for count in freq.values():
            if count > 0:
                probability = count / length
                entropy -= probability * math.log2(probability)
        
        return entropy
    
    def _looks_like_base64(self, text: str) -> bool:
        """Check if text looks like a base64-encoded secret."""
        # Must be reasonable length
        if len(text) < 20 or len(text) > 500:
            return False
        
        # Must be primarily base64 characters
        base64_chars = set('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=')
        
        # At least 90% base64 characters
        base64_count = sum(1 for c in text if c in base64_chars)
        if base64_count / len(text) < 0.9:
            return False
        
        # Has typical base64 characteristics
        # - Length is multiple of 4 (or close to it with padding)
        # - Ends with 0-2 '=' padding characters
        if text.endswith('==') or text.endswith('='):
            if len(text) % 4 == 0:
                # High entropy base64 without spaces is suspicious
                entropy = self._calculate_entropy(text.rstrip('='))
                if entropy > 4.0:
                    return True
        
        return False
    
    def _looks_like_hex_key(self, text: str) -> bool:
        """Check if text looks like a hexadecimal key."""
        # Must be hex characters only
        try:
            int(text, 16)
        except ValueError:
            return False
        
        # Common key lengths in hex: 32 (16 bytes), 40 (20 bytes), 64 (32 bytes), 128 (64 bytes)
        length = len(text)
        if length in [32, 40, 64, 128, 256]:
            return True
        
        # Also check for reasonably long hex strings (potential keys/tokens)
        if 40 <= length <= 256:
            return True
        
        return False
    
    def should_mask_in_ui(self, text: str, is_marked_sensitive: bool = False, 
                          enable_masking: bool = True) -> bool:
        """Determine if text should be masked in the UI.
        
        Args:
            text: Text content
            is_marked_sensitive: Whether user explicitly marked as sensitive
            enable_masking: Whether auto-masking is enabled globally
            
        Returns:
            True if should be masked
        """
        # Always mask if manually marked
        if is_marked_sensitive:
            return True
        
        # Check auto-detection if enabled
        if enable_masking:
            is_sensitive, _ = self.is_sensitive(text)
            return is_sensitive
        
        return False
    
    def get_masked_preview(self, text: str, preview_chars: int = 4) -> str:
        """Get masked preview of sensitive text.
        
        Args:
            text: Text to mask
            preview_chars: Number of characters to show at start (0 = fully masked)
            
        Returns:
            Masked preview string
        """
        if not text:
            return "••••••••"
        
        length = len(text)
        
        if preview_chars > 0 and length > preview_chars:
            # Show first few chars + masked
            visible = text[:preview_chars]
            mask_length = min(length - preview_chars, 20)  # Cap visual length
            return f"{visible}{'•' * mask_length}"
        else:
            # Fully masked, but indicate approximate length
            if length <= 10:
                return '•' * 8
            elif length <= 30:
                return '•' * 12
            elif length <= 60:
                return '•' * 16
            else:
                return '•' * 20
    
    def get_safe_notification_text(self, text: str, is_sensitive: bool = False) -> str:
        """Get safe text for notifications (never show sensitive content).
        
        Args:
            text: Text content
            is_sensitive: Whether marked as sensitive
            
        Returns:
            Safe text for notification
        """
        if is_sensitive:
            return "Sensitive content (hidden)"
        
        # Check for auto-detected sensitive content
        detected_sensitive, reason = self.is_sensitive(text)
        if detected_sensitive:
            return "Sensitive content detected (hidden)"
        
        # Return truncated text for non-sensitive content
        max_len = 50
        if len(text) > max_len:
            return text[:max_len] + "..."
        return text


def test_secret_detector():
    """Test the secret detector with various inputs."""
    detector = SecretDetector()
    
    test_cases = [
        # Should detect
        ("ghp_1234567890abcdefghijklmnopqrstuvwx", True, "GitHub PAT"),
        ("sk-1234567890abcdefghijklmnop", True, "OpenAI key"),
        ("AKIAIOSFODNN7EXAMPLE", True, "AWS access key"),
        ("sk_live_1234567890abcdefghijklmnop", True, "Stripe live key"),
        ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U", True, "JWT"),
        ("-----BEGIN RSA PRIVATE KEY-----", True, "Private key"),
        ("123456", True, "OTP code"),
        ("dGhpc2lzYXZlcnlsb25nYmFzZTY0c3RyaW5ndGhhdGxvb2tzbGlrZWFzZWNyZXQ=", True, "Base64 token"),
        ("a" * 64, True, "64-char hex"),
        ("mongodb://user:password@localhost:27017/db", True, "Connection string"),
        
        # Should NOT detect
        ("Hello, World!", False, "Normal text"),
        ("This is a normal sentence with some words.", False, "Normal sentence"),
        ("https://example.com/page", False, "Normal URL"),
        ("user@example.com", False, "Email"),
        ("2024-11-27 09:30:00", False, "Timestamp"),
        ("Short", False, "Too short"),
        ("function myFunction() { return true; }", False, "Code snippet"),
    ]
    
    print("Testing SecretDetector:")
    print("=" * 60)
    
    passed = 0
    failed = 0
    
    for text, expected, description in test_cases:
        is_sensitive, reason = detector.is_sensitive(text)
        status = "✓" if is_sensitive == expected else "✗"
        
        if is_sensitive == expected:
            passed += 1
        else:
            failed += 1
        
        result = f"{status} {description}: "
        result += f"{'SENSITIVE' if is_sensitive else 'SAFE'}"
        if reason:
            result += f" ({reason})"
        
        # Show preview if detected
        if is_sensitive:
            preview = detector.get_masked_preview(text, preview_chars=4)
            result += f" → {preview}"
        
        print(result)
    
    print("=" * 60)
    print(f"Results: {passed} passed, {failed} failed")
    
    return failed == 0


if __name__ == "__main__":
    test_secret_detector()
