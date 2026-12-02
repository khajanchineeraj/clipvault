"""Literal contracts that kill constant/default mutmut survivors."""

from __future__ import annotations

import dataclasses
import unittest

from clipvault.crypto import CryptoManager
from clipvault.lock import LockManager
from clipvault.memory_store import _HAS_MLOCK
from clipvault.sandbox import SandboxInfo
from clipvault.secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    VALID_MASK_OVERRIDES,
)
from clipvault.storage import ClipboardStorage


class TestMutmutConstantContracts(unittest.TestCase):
    def test_mask_override_wire_literals(self):
        self.assertEqual(MASK_OVERRIDE_AUTO, "auto")
        self.assertEqual(MASK_OVERRIDE_ALWAYS_MASK, "always_mask")
        self.assertEqual(MASK_OVERRIDE_ALWAYS_SHOW, "always_show")
        self.assertEqual(
            VALID_MASK_OVERRIDES,
            frozenset({"auto", "always_mask", "always_show"}),
        )

    def test_lock_rate_limit_constants(self):
        self.assertEqual(LockManager.MAX_ATTEMPTS, 5)
        self.assertEqual(LockManager.LOCKOUT_DURATION, 300)

    def test_crypto_key_starts_none(self):
        cm = CryptoManager()
        self.assertIsNone(cm.key)
        self.assertIsNone(cm._aesgcm)

    def test_storage_default_max_history(self):
        # Signature default must stay 1000 (mutmut flips to 1001).
        import inspect

        default = inspect.signature(ClipboardStorage.__init__).parameters["max_history"].default
        self.assertEqual(default, 1000)

    def test_sandboxinfo_frozen(self):
        self.assertTrue(dataclasses.is_dataclass(SandboxInfo))
        self.assertTrue(SandboxInfo.__dataclass_params__.frozen)

    def test_mlock_probe_default_false_before_ctypes(self):
        # Module-level initial assignment before try must be False in source.
        from pathlib import Path

        import clipvault.memory_store as ms

        src = Path(ms.__file__).read_text(encoding="utf-8")
        self.assertIn("_HAS_MLOCK = False", src)
        self.assertIsInstance(_HAS_MLOCK, bool)
