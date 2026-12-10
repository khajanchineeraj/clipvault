"""Tests for legacy clipvault.desktop deduplication."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import APP_ID
from clipvault.desktop_cleanup import (
    CANONICAL_DESKTOP_NAME,
    LEGACY_DESKTOP_NAME,
    _looks_like_ours,
    cleanup_legacy_desktop_files,
)

OUR_CONTENT = """[Desktop Entry]
Type=Application
Name=ClipVault
Exec=clipvault show
Icon=io.github.khajanchineeraj.ClipVault
Terminal=false
Categories=Utility;GTK;
"""


class TestLooksLikeOurs(unittest.TestCase):
    def test_symlink_to_canonical(self):
        with tempfile.TemporaryDirectory() as td:
            apps = Path(td)
            target = apps / CANONICAL_DESKTOP_NAME
            target.write_text(OUR_CONTENT)
            legacy = apps / LEGACY_DESKTOP_NAME
            legacy.symlink_to(CANONICAL_DESKTOP_NAME)
            self.assertTrue(_looks_like_ours(legacy))

    def test_our_file_content(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / LEGACY_DESKTOP_NAME
            path.write_text(OUR_CONTENT)
            self.assertTrue(_looks_like_ours(path))

    def test_foreign_file_left_alone_heuristic(self):
        # Still has Name=ClipVault and "clipvault" in Exec — matches ours.
        # Use a file without clipvault markers.
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / LEGACY_DESKTOP_NAME
            path.write_text("[Desktop Entry]\nType=Application\nName=Other App\nExec=foo\n")
            self.assertFalse(_looks_like_ours(path))


class TestCleanupLegacy(unittest.TestCase):
    def test_removes_symlink_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            data_home = Path(td) / "data"
            apps = data_home / "applications"
            apps.mkdir(parents=True)
            (apps / CANONICAL_DESKTOP_NAME).write_text(OUR_CONTENT)
            legacy = apps / LEGACY_DESKTOP_NAME
            legacy.symlink_to(CANONICAL_DESKTOP_NAME)
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home)}):
                removed = cleanup_legacy_desktop_files()
            self.assertEqual(removed, [str(legacy)])
            self.assertFalse(legacy.exists())
            self.assertTrue((apps / CANONICAL_DESKTOP_NAME).is_file())

    def test_removes_our_file_copy(self):
        with tempfile.TemporaryDirectory() as td:
            data_home = Path(td) / "data"
            apps = data_home / "applications"
            apps.mkdir(parents=True)
            legacy = apps / LEGACY_DESKTOP_NAME
            legacy.write_text(OUR_CONTENT)
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home)}):
                removed = cleanup_legacy_desktop_files()
            self.assertEqual(removed, [str(legacy)])

    def test_leaves_unrelated_desktop(self):
        with tempfile.TemporaryDirectory() as td:
            data_home = Path(td) / "data"
            apps = data_home / "applications"
            apps.mkdir(parents=True)
            legacy = apps / LEGACY_DESKTOP_NAME
            legacy.write_text("[Desktop Entry]\nType=Application\nName=Notes\nExec=notes\n")
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home)}):
                removed = cleanup_legacy_desktop_files()
            self.assertEqual(removed, [])
            self.assertTrue(legacy.is_file())

    def test_noop_when_absent(self):
        with tempfile.TemporaryDirectory() as td:
            data_home = Path(td) / "data"
            (data_home / "applications").mkdir(parents=True)
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home)}):
                self.assertEqual(cleanup_legacy_desktop_files(), [])


class TestPackagingNoDuplicateDesktop(unittest.TestCase):
    """Assert the package tree does not ship a second visible launcher."""

    def test_source_desktop_exec_is_launch(self):
        root = Path(__file__).resolve().parents[1]
        desktop = root / "data" / f"{APP_ID}.desktop"
        text = desktop.read_text(encoding="utf-8")
        self.assertTrue(
            "Exec=clipvault launch" in text or "Exec=/usr/bin/clipvault launch" in text,
            text,
        )
        self.assertIn("DBusActivatable=true", text)
        self.assertNotIn("clipvault show", text)

    def test_autostart_helper_is_nodisplay(self):
        root = Path(__file__).resolve().parents[1]
        auto = root / "data" / f"{APP_ID}-autostart.desktop"
        text = auto.read_text(encoding="utf-8")
        self.assertIn("NoDisplay=true", text)
        self.assertIn("X-GNOME-Autostart-enabled=true", text)

    def test_autostart_entries_skip_under_systemd(self):
        """The unit starts the daemon; the autostart entry must not race it."""
        root = Path(__file__).resolve().parents[1]
        auto = root / "data" / f"{APP_ID}-autostart.desktop"
        self.assertIn("X-GNOME-HiddenUnderSystemd=true", auto.read_text(encoding="utf-8"))
        install = (root / "install.sh").read_text(encoding="utf-8")
        self.assertIn("X-GNOME-HiddenUnderSystemd=true", install)

    def test_install_hides_autostart_only_when_unit_enabled(self):
        """Without an enabled unit the autostart entry is the only login start."""
        root = Path(__file__).resolve().parents[1]
        install = (root / "install.sh").read_text(encoding="utf-8")
        heredoc = install.split('-autostart.desktop" << EOF', 1)[1].split("\nEOF\n", 1)[0]
        self.assertNotIn("HiddenUnderSystemd", heredoc)
        self.assertRegex(
            install,
            r'if \[ "\$UNIT_ENABLED" = 1 \]; then\n\s+echo "X-GNOME-HiddenUnderSystemd=true"',
        )

    def test_build_deb_does_not_symlink_clipvault_desktop(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "scripts" / "build_deb.sh").read_text(encoding="utf-8")
        self.assertNotIn('ln -sfn "${APP_ID}.desktop"', script)
        self.assertNotIn("applications/clipvault.desktop", script.split("postinst")[0])

    def test_install_sh_removes_legacy(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "install.sh").read_text(encoding="utf-8")
        self.assertIn('rm -f "$APPS_DIR/clipvault.desktop"', script)
        self.assertNotIn('ln -sfn "${APP_ID}.desktop"', script)

    def test_exactly_one_visible_desktop_in_data(self):
        root = Path(__file__).resolve().parents[1]
        data = root / "data"
        visible = []
        for path in sorted(data.glob("*.desktop")):
            text = path.read_text(encoding="utf-8")
            if "NoDisplay=true" in text:
                continue
            visible.append(path.name)
        self.assertEqual(
            visible,
            [f"{APP_ID}.desktop"],
            f"expected one visible launcher, got {visible}",
        )

    def test_desktop_file_validate(self):
        import shutil
        import subprocess

        root = Path(__file__).resolve().parents[1]
        validate = shutil.which("desktop-file-validate")
        if not validate:
            self.skipTest("desktop-file-validate not installed")
        for name in (f"{APP_ID}.desktop", f"{APP_ID}-autostart.desktop"):
            path = root / "data" / name
            r = subprocess.run([validate, str(path)], capture_output=True, text=True)
            self.assertEqual(
                r.returncode,
                0,
                f"{name}: {r.stdout}{r.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
