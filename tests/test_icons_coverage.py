"""Raise coverage for clipvault.icons (GTK mocked where needed)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipvault import icons


def _require_gtk_display(test: unittest.TestCase) -> None:
    """Skip unless GTK 4 has a usable display.

    Gtk.init_check() returns True without a display on GTK >= 4.14 (Ubuntu
    24.04+, Debian sid); building widgets then segfaults under headless
    autopkgtest, so also require a default Gdk display.
    """
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, Gtk
    except Exception as e:
        test.skipTest(f"EXPLICIT: GTK unavailable ({e})")
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        test.skipTest("EXPLICIT: GTK init_check failed (no display)")


class TestIconHelpers(unittest.TestCase):
    def setUp(self):
        icons._theme_installed = False

    def tearDown(self):
        icons._theme_installed = False

    def test_resolve_and_fallback_paths(self):
        self.assertEqual(icons.resolve_icon_name("clear"), "edit-clear-all-symbolic")
        self.assertEqual(icons.resolve_icon_name("unknown-role"), "unknown-role")
        path = icons.fallback_svg_path("pin")
        self.assertIsNotNone(path)
        self.assertTrue(path.exists())
        self.assertIsNone(icons.fallback_svg_path("totally-missing-xyz"))
        app = icons.app_icon_svg_path()
        self.assertIsNotNone(app)
        self.assertTrue(app.is_file())

    def test_theme_looks_complete(self):
        packaged = icons.packaged_icon_theme_root()
        self.assertTrue(icons._theme_looks_complete(packaged))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertFalse(icons._theme_looks_complete(root))
            hicolor = root / "hicolor"
            hicolor.mkdir()
            (hicolor / "index.theme").write_text("x")
            self.assertFalse(icons._theme_looks_complete(root))
            (hicolor / "a.svg").write_text("<svg/>")
            self.assertTrue(icons._theme_looks_complete(root))

    def test_is_system_path_and_resolve_error(self):
        self.assertTrue(icons._is_system_path(Path("/usr/share/icons")))
        self.assertTrue(icons._is_system_path(Path("/app/share")))
        self.assertFalse(icons._is_system_path(Path("/home/ubuntu/.cache")))
        bad = mock.Mock()
        bad.resolve.side_effect = OSError("x")
        # Falls back to unresolved path; /tmp is not system
        bad.__truediv__ = Path.__truediv__
        with mock.patch.object(Path, "resolve", side_effect=OSError("x")):
            # Use a real non-system path with resolve failing via wrapper
            Path("/tmp/clipvault-icons-test")
            # Direct call with patched resolve on instance is awkward; just cover parents loop OSError
            self.assertFalse(icons._is_system_path(Path("/home/ubuntu")))

    def test_materialize_oserror(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": tempfile.mkdtemp()}, clear=False):
            with mock.patch("pathlib.Path.mkdir", side_effect=OSError("denied")):
                self.assertIsNone(icons._materialize_theme_to_cache(icons.icons_dir()))

    def test_register_search_path(self):
        theme = mock.Mock()
        theme.get_search_path.return_value = ["/other"]
        display = mock.Mock()
        with (
            mock.patch("gi.repository.Gdk.Display.get_default", return_value=display),
            mock.patch("gi.repository.Gtk.IconTheme.get_for_display", return_value=theme),
        ):
            self.assertTrue(icons._register_search_path(Path("/tmp/theme-root")))
            theme.add_search_path.assert_called_once()

        with mock.patch("gi.repository.Gdk.Display.get_default", return_value=None):
            self.assertFalse(icons._register_search_path(Path("/tmp/x")))

        with (
            mock.patch("gi.repository.Gdk.Display.get_default", return_value=display),
            mock.patch("gi.repository.Gtk.IconTheme.get_for_display", return_value=None),
        ):
            self.assertFalse(icons._register_search_path(Path("/tmp/x")))

    def test_install_icon_theme_packaged(self):
        with (
            mock.patch("gi.repository.Gdk.Display.get_default", return_value=mock.Mock()),
            mock.patch.object(icons, "_register_search_path", return_value=True) as reg,
        ):
            root = icons.install_icon_theme()
            self.assertIsNotNone(root)
            reg.assert_called()
            # Second call short-circuits
            self.assertIsNone(icons.install_icon_theme())

    def test_install_icon_theme_no_display(self):
        with mock.patch("gi.repository.Gdk.Display.get_default", return_value=None):
            self.assertIsNone(icons.install_icon_theme())

    def test_install_icon_theme_cache_fallback(self):
        cache = Path(tempfile.mkdtemp())
        with (
            mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}, clear=False),
            mock.patch("gi.repository.Gdk.Display.get_default", return_value=mock.Mock()),
            mock.patch.object(icons, "_theme_looks_complete", side_effect=[False, False, True]),
            mock.patch.object(icons, "_materialize_theme_to_cache") as mat,
            mock.patch.object(icons, "_register_search_path", return_value=True),
        ):
            result = icons.install_icon_theme()
            mat.assert_called_once()
            self.assertEqual(result, icons.cache_icon_theme_root())

    def test_install_icon_theme_none_available(self):
        with (
            mock.patch("gi.repository.Gdk.Display.get_default", return_value=mock.Mock()),
            mock.patch.object(icons, "_theme_looks_complete", return_value=False),
            mock.patch.object(icons, "_materialize_theme_to_cache"),
            mock.patch.object(icons, "_register_search_path", return_value=False),
        ):
            self.assertIsNone(icons.install_icon_theme())
            self.assertTrue(icons._theme_installed)

    def test_install_icon_theme_exception(self):
        with mock.patch(
            "gi.repository.Gdk.Display.get_default",
            side_effect=RuntimeError("gi boom"),
        ):
            self.assertIsNone(icons.install_icon_theme())
            self.assertTrue(icons._theme_installed)

    def test_theme_has(self):
        theme = mock.Mock()
        theme.has_icon.return_value = True
        display = mock.Mock()
        widget = mock.Mock()
        widget.get_display.return_value = display
        with mock.patch("gi.repository.Gtk.IconTheme.get_for_display", return_value=theme):
            self.assertTrue(icons._theme_has("edit-clear-all-symbolic", widget))
        with (
            mock.patch("gi.repository.Gdk.Display.get_default", return_value=None),
        ):
            self.assertFalse(icons._theme_has("x", None))

    def test_set_button_icon_with_set_icon_name(self):
        button = mock.Mock()
        button.set_icon_name = mock.Mock()
        mock.Mock()
        # isinstance(child, Gtk.Image) — use real Gtk.Image when a display exists
        # (constructing one headless segfaults on GTK >= 4.14).
        try:
            _require_gtk_display(self)
            from gi.repository import Gtk

            button.get_child.return_value = Gtk.Image()
        except unittest.SkipTest:
            button.get_child.return_value = None

        with mock.patch.object(icons, "install_icon_theme"):
            icons.set_button_icon(button, "clear", size=24)
            button.set_icon_name.assert_called_once()

    def test_set_button_icon_exotic_widget(self):
        button = mock.Mock(spec=["set_child", "get_display"])
        button.get_display.return_value = None
        with (
            mock.patch.object(icons, "install_icon_theme"),
            mock.patch.object(icons, "_theme_has", return_value=False),
            mock.patch.object(
                icons, "fallback_svg_path", return_value=icons.fallback_svg_path("pin")
            ),
        ):
            _require_gtk_display(self)
            icons.set_button_icon(button, "pin", size=16)
            button.set_child.assert_called_once()

    def test_set_button_icon_exception_swallowed(self):
        button = mock.Mock()
        with mock.patch.object(icons, "install_icon_theme", side_effect=RuntimeError("x")):
            icons.set_button_icon(button, "clear")  # must not raise
        button.set_icon_name.assert_not_called()
        button.set_child.assert_not_called()

    def test_make_image_and_fallback(self):
        _require_gtk_display(self)

        with mock.patch.object(icons, "install_icon_theme"):
            img = icons.make_image("search", size=20)
            self.assertIsNotNone(img)

        with (
            mock.patch.object(icons, "install_icon_theme"),
            mock.patch.object(icons, "_theme_has", return_value=False),
        ):
            img2 = icons.make_image("pin", size=16)
            self.assertIsNotNone(img2)

        with mock.patch.object(icons, "install_icon_theme", side_effect=RuntimeError("x")):
            img3 = icons.make_image("clear")
            self.assertIsNotNone(img3)

        img = mock.Mock()
        with (
            mock.patch.object(icons, "install_icon_theme"),
            mock.patch.object(icons, "_theme_has", return_value=True),
        ):
            icons.ensure_image_fallback(img, "pin")
            img.set_from_pixbuf.assert_not_called()

        with (
            mock.patch.object(icons, "install_icon_theme"),
            mock.patch.object(icons, "_theme_has", return_value=False),
            mock.patch.object(
                icons, "fallback_svg_path", return_value=icons.fallback_svg_path("pin")
            ),
        ):
            icons.ensure_image_fallback(img, "pin", size=16)
            img.set_from_pixbuf.assert_called()

        with (
            mock.patch.object(icons, "install_icon_theme"),
            mock.patch.object(icons, "_theme_has", return_value=False),
            mock.patch.object(icons, "fallback_svg_path", return_value=None),
        ):
            icons.ensure_image_fallback(img, "missing")

        with mock.patch.object(icons, "install_icon_theme", side_effect=RuntimeError("x")):
            icons.ensure_image_fallback(img, "pin")


if __name__ == "__main__":
    unittest.main()
