"""Secret and sensitive data detection for clipboard content.

Principle: lean toward masking. Negative signals are reasons NOT to mask,
but strong positive signals always win.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

# Clipboard MIME labels that mean a password manager offered the selection.
PASSWORD_MANAGER_HINT_MIMES = frozenset(
    {
        "x-kde-passwordManagerHint",
        "x-kde-password",
        "chromium/x-password",
        "application/x-kde-passwordManagerHint",
        "x-unity-password",
    }
)

MASK_OVERRIDE_AUTO = "auto"
MASK_OVERRIDE_ALWAYS_MASK = "always_mask"
MASK_OVERRIDE_ALWAYS_SHOW = "always_show"
VALID_MASK_OVERRIDES = frozenset(
    {MASK_OVERRIDE_AUTO, MASK_OVERRIDE_ALWAYS_MASK, MASK_OVERRIDE_ALWAYS_SHOW}
)

_URL_RE = re.compile(r"(?i)^(https?|ftp|file)://\S+$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FILE_PATH_RE = re.compile(r"^(?:~|/|\./|\.\./|[A-Za-z]:[\\/])[\w.\- /\\]+$")
_PLAIN_NUMBER_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_JWT_RE = re.compile(
    r"^eyJ[A-Za-z0-9_\-]+(?:={0,2})\.eyJ[A-Za-z0-9_\-]+(?:={0,2})\.[A-Za-z0-9_\-]+(?:={0,2})$"
)
_PEM_PRIVATE_RE = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")

# Strong API/token prefixes (prefix match on the whole trimmed token).
_API_PREFIXES = (
    "ghp_",
    "gho_",
    "ghu_",
    "ghs_",
    "ghr_",
    "github_pat_",
    "sk-",
    "sk_live_",
    "sk_test_",
    "AKIA",
    "xoxb-",
    "xoxp-",
    "xoxa-",
    "xoxr-",
    "xoxs-",
    "glpat-",
    "AIza",
)


@lru_cache(maxsize=1)
def _load_dictionary_words() -> frozenset[str] | None:
    """Load /usr/share/dict/words if present; None means unavailable."""
    for path in (
        Path("/usr/share/dict/words"),
        Path("/usr/share/dict/american-english"),
        Path("/usr/share/dict/british-english"),
    ):
        try:
            if not path.is_file():
                continue
            words: set[str] = set()
            with path.open(encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    w = line.strip()
                    if w and w.isalpha():
                        words.add(w.lower())
            if words:
                logger.debug("Loaded %d dictionary words from %s", len(words), path)
                return frozenset(words)
        except OSError as e:
            logger.debug("Could not read dictionary %s: %s", path, e)
    return None


@lru_cache(maxsize=1)
def _path_executables() -> frozenset[str]:
    """Basenames of executables found on PATH (best-effort, local only)."""
    names: set[str] = set()
    path_env = os.environ.get("PATH", "")
    for directory in path_env.split(os.pathsep):
        if not directory:
            continue
        try:
            for entry in Path(directory).iterdir():
                try:
                    if entry.is_file() and os.access(entry, os.X_OK):
                        names.add(entry.name.lower())
                except OSError:
                    continue
        except OSError:
            continue
    # Also include common names even if PATH scan missed them
    for cmd in ("htop", "git", "ls", "cat", "python", "python3", "bash", "zsh"):
        if shutil.which(cmd):
            names.add(cmd.lower())
    return frozenset(names)


def clear_detector_caches() -> None:
    """Test helper: reset cached dict / PATH lookups."""
    _load_dictionary_words.cache_clear()
    _path_executables.cache_clear()


def mime_is_password_manager_hint(mime: str) -> bool:
    """True if a clipboard MIME type indicates a password-manager offer."""
    if not mime:
        return False
    lower = mime.lower()
    for hint in PASSWORD_MANAGER_HINT_MIMES:
        if hint.lower() in lower:
            return True
    return "passwordmanagerhint" in lower.replace("-", "").replace("_", "")


def charset_classes(text: str) -> set[str]:
    """Return which of lowercase/uppercase/digits/symbols appear."""
    classes: set[str] = set()
    for ch in text:
        if ch.islower():
            classes.add("lower")
        elif ch.isupper():
            classes.add("upper")
        elif ch.isdigit():
            classes.add("digit")
        elif not ch.isspace():
            classes.add("symbol")
    return classes


class SecretDetector:
    """Detects potentially sensitive content in clipboard data."""

    def __init__(
        self,
        enable_heuristics: bool = True,
        dictionary_words: frozenset[str] | None = ...,  # type: ignore[assignment]
        path_names: frozenset[str] | None = ...,  # type: ignore[assignment]
    ):
        """Initialize secret detector.

        Args:
            enable_heuristics: Enable mixed-charset / token heuristics
            dictionary_words: Optional inject for tests; ``...`` loads system dict
            path_names: Optional inject for tests; ``...`` scans PATH
        """
        self.enable_heuristics = enable_heuristics
        if dictionary_words is ...:
            self._dictionary = _load_dictionary_words()
        else:
            self._dictionary = dictionary_words
        if path_names is ...:
            self._path_names = _path_executables()
        else:
            self._path_names = path_names if path_names is not None else frozenset()

    def is_sensitive(
        self,
        text: str,
        *,
        password_manager_hint: bool = False,
    ) -> tuple[bool, str]:
        """Check if text should be treated as sensitive (mask + memory-only).

        Args:
            text: Clipboard text
            password_manager_hint: True when the offer included a PM MIME hint

        Returns:
            ``(is_sensitive, reason)``
        """
        if password_manager_hint:
            return True, "strong:password_manager_hint"

        if not text or not isinstance(text, str):
            return False, ""

        # Absolute strong signals always win (including over whitespace / paths).
        absolute = self._absolute_strong_signal(text)
        if absolute:
            return True, absolute

        if not self.enable_heuristics:
            return False, ""

        # Structural / lexical negatives: do not mask.
        negative = self._negative_signal(text)
        if negative:
            return False, f"not_secret:{negative}"

        # Mixed-charset token only when no negative applies.
        mixed = self._mixed_charset_token(text)
        if mixed:
            return True, mixed

        return False, ""

    def _absolute_strong_signal(self, text: str) -> str | None:
        """PM-independent strong signals that override negatives (API/JWT/PEM)."""
        stripped = text.strip()
        if not stripped:
            return None

        # PEM private key (may be multi-line)
        if _PEM_PRIVATE_RE.search(text):
            return "strong:pem_private_key"

        # JWT: three base64url segments
        if _JWT_RE.match(stripped) and "\n" not in stripped and " " not in stripped:
            return "strong:jwt"

        if "\n" not in stripped and " " not in stripped and "\t" not in stripped:
            for prefix in _API_PREFIXES:
                if stripped.startswith(prefix) and len(stripped) >= len(prefix) + 8:
                    return f"strong:api_prefix:{prefix.rstrip('_-')}"
        return None

    def _mixed_charset_token(self, text: str) -> str | None:
        stripped = text.strip()
        if not stripped or "\n" in stripped or any(ch.isspace() for ch in stripped):
            return None
        if not (8 <= len(stripped) <= 64):
            return None
        if len(charset_classes(stripped)) >= 3:
            return "strong:mixed_charset_token"
        return None

    def _negative_signal(self, text: str) -> str | None:
        """Return why this is NOT a password (when no absolute strong signal)."""
        stripped = text.strip()
        if not stripped:
            return "empty"

        # Multi-line (after trim of outer whitespace — inner newlines count)
        if "\n" in stripped or "\r" in stripped:
            return "multiline"

        # Inner whitespace → passphrase / sentence (accept passphrases missed)
        if any(ch.isspace() for ch in stripped):
            return "inner_whitespace"

        if len(stripped) > 64:
            return "too_long"

        if _URL_RE.match(stripped):
            return "url"
        if _EMAIL_RE.match(stripped):
            return "email"
        if _FILE_PATH_RE.match(stripped) and (
            "/" in stripped or "\\" in stripped or stripped.startswith("~")
        ):
            return "file_path"
        if _PLAIN_NUMBER_RE.match(stripped):
            return "plain_number"

        lower = stripped.lower()
        if self._dictionary is not None and lower in self._dictionary:
            return "dictionary_word"

        if lower in self._path_names:
            return "path_executable"

        return None

    def should_mask_in_ui(
        self,
        text: str,
        is_marked_sensitive: bool = False,
        enable_masking: bool = True,
        *,
        mask_override: str = MASK_OVERRIDE_AUTO,
        password_manager_hint: bool = False,
        show_everything: bool = False,
    ) -> bool:
        """Determine if text should be masked in the UI."""
        # Show-everything mode: nothing is masked (including Always-mask items).
        if show_everything:
            return False
        override = mask_override if mask_override in VALID_MASK_OVERRIDES else MASK_OVERRIDE_AUTO
        if override == MASK_OVERRIDE_ALWAYS_SHOW:
            return False
        if override == MASK_OVERRIDE_ALWAYS_MASK:
            return True
        if is_marked_sensitive:
            return True
        if not enable_masking:
            return False
        is_sens, _ = self.is_sensitive(text, password_manager_hint=password_manager_hint)
        return is_sens

    def get_masked_preview(self, text: str, preview_chars: int = 0) -> str:
        """Return a fully opaque mask that reveals neither content nor length."""
        return "••••••••  Hidden secret"

    def get_safe_notification_text(self, text: str, is_sensitive: bool = False) -> str:
        """Get safe text for notifications (never show sensitive content)."""
        if is_sensitive:
            return "Sensitive content (hidden)"
        detected_sensitive, _reason = self.is_sensitive(text)
        if detected_sensitive:
            return "Sensitive content detected (hidden)"
        max_len = 50
        if len(text) > max_len:
            return text[:max_len] + "..."
        return text
