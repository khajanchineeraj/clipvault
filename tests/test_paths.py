"""Unit tests for PID file / XDG helpers (no display required)."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import paths


class TestPidFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runtime = Path(self.tmp.name) / "run"
        self.runtime.mkdir()
        self.env = {
            "XDG_RUNTIME_DIR": str(self.runtime),
            "XDG_DATA_HOME": str(Path(self.tmp.name) / "data"),
            "XDG_CONFIG_HOME": str(Path(self.tmp.name) / "config"),
            "HOME": str(Path(self.tmp.name) / "home"),
        }
        Path(self.env["HOME"]).mkdir()

    def test_write_pid_atomic_mode_0600(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            path = paths.write_pid_file()
            self.assertEqual(path, self.runtime / "clipvault.pid")
            self.assertTrue(path.exists())
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)
            self.assertEqual(paths.read_pid_file(path), os.getpid())
            self.assertFalse(path.with_suffix(path.suffix + ".tmp").exists())

    def test_claim_rejects_live_pid(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            paths.write_pid_file(pid=os.getpid())
            # Simulate another process seeing our live PID
            with mock.patch("clipvault.paths.os.getpid", return_value=os.getpid() + 99999):
                ok, msg = paths.claim_pid_file()
            self.assertFalse(ok)
            self.assertIn("already running", msg)

    def test_claim_replaces_stale_pid(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            stale = self.runtime / "clipvault.pid"
            stale.write_text("1\n", encoding="utf-8")  # PID 1 may be alive; force dead check
            with mock.patch("clipvault.paths.pid_is_alive", return_value=False):
                ok, msg = paths.claim_pid_file()
            self.assertTrue(ok)
            self.assertEqual(paths.read_pid_file(), os.getpid())

    def test_glib_has_no_getpid(self):
        # Regression guard for the 0.2.5 crash
        import gi

        gi.require_version("GLib", "2.0")
        from gi.repository import GLib

        self.assertFalse(hasattr(GLib, "getpid"))


if __name__ == "__main__":
    unittest.main()
