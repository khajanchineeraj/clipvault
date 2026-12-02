"""Full SandboxInfo / portal / detect coverage."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from clipvault import sandbox


class TestSandboxInfo(unittest.TestCase):
    def test_host_properties(self):
        info = sandbox.SandboxInfo(kind="host")
        self.assertFalse(info.is_sandboxed)
        self.assertTrue(info.uses_systemd_network_block)
        self.assertIn("systemd", info.network_enforced_by)
        self.assertTrue(info.can_write_gsettings_shortcuts)
        self.assertFalse(info.prefers_background_portal)
        self.assertIn("Host install", info.clipboard_watch_notes)

    def test_flatpak_properties(self):
        info = sandbox.SandboxInfo(kind="flatpak", app_path="io.x")
        self.assertTrue(info.is_sandboxed)
        self.assertFalse(info.uses_systemd_network_block)
        self.assertIn("flatpak", info.network_enforced_by)
        self.assertFalse(info.can_write_gsettings_shortcuts)
        self.assertTrue(info.prefers_background_portal)
        self.assertIn("Flatpak", info.clipboard_watch_notes)

    def test_snap_properties(self):
        info = sandbox.SandboxInfo(kind="snap", app_path="clipvault")
        self.assertTrue(info.is_sandboxed)
        self.assertIn("snap", info.network_enforced_by)
        self.assertIn("Snap", info.clipboard_watch_notes)


class TestDetectSandbox(unittest.TestCase):
    def test_detect_flatpak_env(self):
        with (
            mock.patch("clipvault.sandbox.Path") as P,
            mock.patch.dict(os.environ, {"FLATPAK_ID": "io.github.ClipVault"}, clear=False),
        ):
            P.return_value.exists.return_value = False
            # Path("/.flatpak-info") construction — patch exists on instance
            inst = mock.Mock()
            inst.exists.return_value = False
            P.return_value = inst
            os.environ.pop("SNAP", None)
            os.environ.pop("SNAP_NAME", None)
            info = sandbox.detect_sandbox()
        self.assertEqual(info.kind, "flatpak")
        self.assertEqual(info.app_path, "io.github.ClipVault")

    def test_detect_snap(self):
        env = {"SNAP": "/snap/clipvault", "SNAP_NAME": "clipvault"}
        with (
            mock.patch("clipvault.sandbox.Path") as P,
            mock.patch.dict(os.environ, env, clear=False),
        ):
            inst = mock.Mock()
            inst.exists.return_value = False
            P.return_value = inst
            os.environ.pop("FLATPAK_ID", None)
            info = sandbox.detect_sandbox()
        self.assertEqual(info.kind, "snap")
        self.assertEqual(info.app_path, "clipvault")

    def test_detect_host(self):
        with mock.patch("clipvault.sandbox.Path") as P:
            inst = mock.Mock()
            inst.exists.return_value = False
            P.return_value = inst
            with mock.patch.dict(os.environ, {}, clear=True):
                info = sandbox.detect_sandbox()
        self.assertEqual(info.kind, "host")

    def test_detect_flatpak_via_info_file(self):
        with (
            mock.patch("clipvault.sandbox.Path") as P,
            mock.patch.object(sandbox, "_flatpak_id_from_info", return_value="io.from.info"),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            inst = mock.Mock()
            inst.exists.return_value = True
            P.return_value = inst
            info = sandbox.detect_sandbox()
        self.assertEqual(info.kind, "flatpak")
        self.assertEqual(info.app_path, "io.from.info")


class TestFlatpakIdFromInfo(unittest.TestCase):
    def test_reads_name(self):
        with mock.patch.object(
            Path, "read_text", return_value="[Application]\nname=io.example.App\n"
        ):
            self.assertEqual(sandbox._flatpak_id_from_info(), "io.example.App")

    def test_oserror(self):
        with mock.patch.object(Path, "read_text", side_effect=OSError("nope")):
            self.assertIsNone(sandbox._flatpak_id_from_info())

    def test_no_name_line(self):
        with mock.patch.object(Path, "read_text", return_value="[Application]\nfoo=bar\n"):
            self.assertIsNone(sandbox._flatpak_id_from_info())


class TestBackgroundPortal(unittest.TestCase):
    def test_skips_on_host(self):
        with mock.patch.object(
            sandbox, "detect_sandbox", return_value=sandbox.SandboxInfo(kind="host")
        ):
            self.assertFalse(sandbox.request_background_portal("io.x"))

    def test_attempts_on_flatpak_success(self):
        fake_bus = mock.Mock()
        gi = mock.MagicMock()
        gio = mock.MagicMock()
        glib = mock.MagicMock()
        gio.bus_get_sync.return_value = fake_bus
        gi.repository.Gio = gio
        gi.repository.GLib = glib
        with (
            mock.patch.object(
                sandbox, "detect_sandbox", return_value=sandbox.SandboxInfo(kind="flatpak")
            ),
            mock.patch.dict(
                sys.modules,
                {
                    "gi": gi,
                    "gi.repository": gi.repository,
                    "gi.repository.Gio": gio,
                    "gi.repository.GLib": glib,
                },
            ),
        ):
            ok = sandbox.request_background_portal("io.x")
        self.assertTrue(ok)
        fake_bus.call_sync.assert_called()

    def test_portal_exception_returns_false(self):
        with (
            mock.patch.object(
                sandbox, "detect_sandbox", return_value=sandbox.SandboxInfo(kind="flatpak")
            ),
            mock.patch.dict(sys.modules, {"gi": None}),
        ):
            # ImportError when gi is None
            self.assertFalse(sandbox.request_background_portal("io.x"))


class TestProbeWlPaste(unittest.TestCase):
    def test_probe_true_false(self):
        with mock.patch("shutil.which", return_value="/usr/bin/wl-paste"):
            self.assertTrue(sandbox.probe_wl_paste())
        with mock.patch("shutil.which", return_value=None):
            self.assertFalse(sandbox.probe_wl_paste())


if __name__ == "__main__":
    unittest.main()
