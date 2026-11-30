"""Tests for sandbox detection and shortcut/network fallbacks."""

import os
import unittest
from unittest import mock

from clipvault.sandbox import SandboxInfo, detect_sandbox, probe_wl_paste
from clipvault.shortcuts import ShortcutManager


class TestSandboxDetection(unittest.TestCase):
    def test_host_by_default(self):
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("clipvault.sandbox.Path.exists", return_value=False),
        ):
            # Ensure SNAP/FLATPAK vars gone
            for k in list(os.environ):
                if k.startswith(("SNAP", "FLATPAK")):
                    del os.environ[k]
            info = detect_sandbox()
        self.assertEqual(info.kind, "host")
        self.assertFalse(info.is_sandboxed)
        self.assertTrue(info.uses_systemd_network_block)
        self.assertIn("systemd", info.network_enforced_by)
        self.assertTrue(info.can_write_gsettings_shortcuts)

    def test_flatpak_via_env(self):
        with mock.patch.dict(os.environ, {"FLATPAK_ID": "io.github.khajanchineeraj.ClipVault"}):
            info = detect_sandbox()
        self.assertEqual(info.kind, "flatpak")
        self.assertTrue(info.is_sandboxed)
        self.assertFalse(info.uses_systemd_network_block)
        self.assertIn("flatpak", info.network_enforced_by)
        self.assertFalse(info.can_write_gsettings_shortcuts)
        self.assertTrue(info.prefers_background_portal)

    def test_flatpak_via_info_file(self):
        with (
            mock.patch.dict(os.environ, {}, clear=False),
            mock.patch("clipvault.sandbox.Path.exists", return_value=True),
            mock.patch(
                "clipvault.sandbox.Path.read_text",
                return_value="[Application]\nname=io.github.khajanchineeraj.ClipVault\n",
            ),
        ):
            os.environ.pop("FLATPAK_ID", None)
            os.environ.pop("SNAP", None)
            os.environ.pop("SNAP_NAME", None)
            info = detect_sandbox()
        self.assertEqual(info.kind, "flatpak")
        self.assertEqual(info.app_path, "io.github.khajanchineeraj.ClipVault")

    def test_snap_via_env(self):
        with mock.patch.dict(os.environ, {"SNAP": "/snap/clipvault/x1", "SNAP_NAME": "clipvault"}):
            info = detect_sandbox()
        self.assertEqual(info.kind, "snap")
        self.assertTrue(info.is_sandboxed)
        self.assertIn("snap", info.network_enforced_by)
        self.assertFalse(info.can_write_gsettings_shortcuts)

    def test_clipboard_notes_mention_ci_limits(self):
        for kind in ("flatpak", "snap"):
            notes = SandboxInfo(kind=kind).clipboard_watch_notes
            self.assertIn("Not verified", notes)

    def test_probe_wl_paste(self):
        with mock.patch("shutil.which", return_value="/usr/bin/wl-paste"):
            self.assertTrue(probe_wl_paste())
        with mock.patch("shutil.which", return_value=None):
            self.assertFalse(probe_wl_paste())


class TestShortcutSandboxFallback(unittest.TestCase):
    def test_install_skipped_in_flatpak(self):
        mgr = ShortcutManager(run_cmd=mock.Mock())
        with mock.patch(
            "clipvault.sandbox.detect_sandbox",
            return_value=SandboxInfo(kind="flatpak"),
        ):
            result = mgr.install()
        self.assertTrue(result.get("skipped"))
        self.assertIsNone(result.get("path"))
        self.assertTrue(
            any("manually" in n.lower() or "flatpak" in n.lower() for n in result["notes"])
        )
        mgr._run.assert_not_called()
