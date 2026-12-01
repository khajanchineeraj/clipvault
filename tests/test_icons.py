"""Icon theme must never write under the install tree at runtime."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import icons


class TestIconThemePaths(unittest.TestCase):
    def test_packaged_theme_is_prebuilt(self):
        root = icons.packaged_icon_theme_root()
        self.assertTrue(
            (root / "hicolor" / "index.theme").is_file(),
            "prebuilt icon-theme missing; run scripts/build_icon_theme.py",
        )
        self.assertTrue(any((root / "hicolor").rglob("*.svg")))

    def test_install_icon_theme_never_writes_packaged_tree(self):
        packaged = icons.packaged_icon_theme_root()
        before = {p: p.stat().st_mtime_ns for p in packaged.rglob("*") if p.is_file()}
        # Simulate a display-less call (returns early) and a cache materialize
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": tempfile.mkdtemp()}, clear=False):
            # Force cache path by temporarily renaming lookup — call materialize directly
            src = icons.icons_dir()
            dest = icons._materialize_theme_to_cache(src)
            self.assertIsNotNone(dest)
            self.assertTrue(str(dest).startswith(os.environ["XDG_CACHE_HOME"]))
            self.assertFalse(icons._is_system_path(dest))

        after = {p: p.stat().st_mtime_ns for p in packaged.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_materialize_refuses_system_cache_env(self):
        with mock.patch.dict(
            os.environ, {"XDG_CACHE_HOME": "/usr/share/clipvault-cache"}, clear=False
        ):
            # _is_system_path on the cache root should block
            self.assertTrue(icons._is_system_path(icons.cache_icon_theme_root()))
            self.assertIsNone(icons._materialize_theme_to_cache(icons.icons_dir()))

    def test_build_script_roundtrip(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "build_icon_theme",
            Path(__file__).resolve().parents[1] / "scripts" / "build_icon_theme.py",
        )
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "theme"
            mod.build_icon_theme(icons.icons_dir(), dest)
            self.assertTrue((dest / "hicolor" / "index.theme").is_file())
            share = Path(td) / "share" / "icons"
            mod.install_into_hicolor_share(dest, share)
            self.assertTrue(
                (share / "hicolor" / "scalable" / "apps" / "clipvault-symbolic.svg").is_file()
            )
            self.assertTrue(
                (
                    share
                    / "hicolor"
                    / "scalable"
                    / "apps"
                    / "io.github.khajanchineeraj.ClipVault.svg"
                ).is_file()
            )
            # Must NOT shadow Adwaita UI symbolics in the overlay
            self.assertFalse(
                (
                    share / "hicolor" / "scalable" / "actions" / "edit-clear-all-symbolic.svg"
                ).exists()
            )


if __name__ == "__main__":
    unittest.main()
