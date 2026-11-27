"""Ensure logs and source never embed clipboard item content patterns carelessly."""

import unittest
from pathlib import Path


class TestLogSafety(unittest.TestCase):
    """Logs must not interpolate raw clipboard text variables into messages."""

    FORBIDDEN_FSTRING_FRAGMENTS = [
        "text[:",
        "{text}",
        "{text!",
        "content_text",
        "plaintext",
    ]

    def test_no_content_in_logger_calls(self):
        root = Path(__file__).resolve().parent.parent / "clipvault"
        violations = []
        for path in root.rglob("*.py"):
            src = path.read_text(encoding="utf-8")
            # Quick string scan for known leak patterns in logger lines
            for i, line in enumerate(src.splitlines(), 1):
                if "logger." not in line:
                    continue
                for frag in self.FORBIDDEN_FSTRING_FRAGMENTS:
                    if frag in line and "len(text)" not in line:
                        violations.append(f"{path.name}:{i}: {line.strip()}")
        self.assertEqual(
            violations, [], "Clipboard content must not appear in logs:\n" + "\n".join(violations)
        )

    def test_daemon_does_not_log_safe_preview(self):
        daemon = (Path(__file__).resolve().parent.parent / "clipvault" / "daemon.py").read_text()
        self.assertNotIn("get_safe_notification_text", daemon)
        self.assertNotIn("Captured text:", daemon)


class TestPublicApiDocstrings(unittest.TestCase):
    """Smoke-check that key public classes have docstrings."""

    def test_core_classes_documented(self):
        from clipvault import autoclear, lock, memory_store, panic, secrets, storage

        for cls in [
            storage.ClipboardStorage,
            secrets.SecretDetector,
            lock.LockManager,
            autoclear.AutoClearManager,
            memory_store.MemorySensitiveStore,
            panic.PanicWipe,
        ]:
            self.assertTrue(cls.__doc__, f"{cls.__name__} missing docstring")


if __name__ == "__main__":
    unittest.main()
