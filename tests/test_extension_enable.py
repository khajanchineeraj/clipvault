"""Auto-enable Shell extension via Gio.Settings without clobbering."""

from __future__ import annotations

import unittest
from unittest import mock


class TestEnsureEnabled(unittest.TestCase):
    def test_appends_uuid_without_clobbering(self):
        from clipvault import extension as ext

        settings = mock.Mock()
        settings.get_boolean.return_value = False
        settings.get_strv.return_value = ["other@example.com"]
        with (
            mock.patch.object(ext, "_shell_settings", return_value=settings),
            mock.patch.object(ext, "_packaged_extension_dir", return_value=mock.Mock()),
            mock.patch.object(ext, "is_extension_active", return_value=False),
            mock.patch.object(ext, "user_extensions_disabled", return_value=False),
        ):
            result = ext.ensure_enabled(allow_user_copy=False)

        self.assertTrue(result["ok"])
        self.assertTrue(result["enabled"])
        self.assertTrue(result["needs_relogin"])
        settings.set_strv.assert_called_once()
        args = settings.set_strv.call_args[0]
        self.assertEqual(args[0], "enabled-extensions")
        self.assertEqual(
            args[1],
            ["other@example.com", ext.EXTENSION_UUID],
        )

    def test_respects_disable_user_extensions(self):
        from clipvault import extension as ext

        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=mock.Mock()),
            mock.patch.object(ext, "user_extensions_disabled", return_value=True),
            mock.patch.object(ext, "_shell_settings") as settings_fn,
        ):
            result = ext.ensure_enabled(allow_user_copy=False)

        self.assertTrue(result["ok"])
        self.assertTrue(result["blocked"])
        self.assertIn("turned off", (result.get("message") or "").lower())
        settings_fn.assert_not_called()

    def test_disabled_message_points_to_extensions_app(self):
        # CV-8: Ubuntu's GNOME Settings has no Extensions page; the switch is the
        # "Use Extensions" toggle in the separate Extensions app.
        from clipvault import extension as ext

        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=mock.Mock()),
            mock.patch.object(ext, "user_extensions_disabled", return_value=True),
            mock.patch.object(ext, "_shell_settings"),
        ):
            result = ext.ensure_enabled(allow_user_copy=False)

        message = result.get("message") or ""
        self.assertIn("Extensions app", message)
        self.assertIn('"Use Extensions"', message)
        self.assertNotIn("Settings → Extensions", message)

    def test_disabled_message_gives_command_without_relogin(self):
        # CV-8 review: the Extensions app may be missing (fallback command).
        # CV-10: the daemon now re-enables live, so no log out/in is asked for.
        # CV-9: the per-extension switch alone does nothing while this is off.
        from clipvault import extension as ext

        with (
            mock.patch.object(ext, "_packaged_extension_dir", return_value=mock.Mock()),
            mock.patch.object(ext, "user_extensions_disabled", return_value=True),
            mock.patch.object(ext, "_shell_settings"),
        ):
            result = ext.ensure_enabled(allow_user_copy=False)

        message = result.get("message") or ""
        self.assertIn("gsettings set org.gnome.shell disable-user-extensions false", message)
        self.assertNotIn("log out", message.lower())
        self.assertIn("ClipVault switch alone has no effect", message)

    def test_idempotent_when_already_listed(self):
        from clipvault import extension as ext

        settings = mock.Mock()
        settings.get_boolean.return_value = False
        settings.get_strv.side_effect = lambda key: (
            [ext.EXTENSION_UUID] if key == "enabled-extensions" else []
        )
        with (
            mock.patch.object(ext, "_shell_settings", return_value=settings),
            mock.patch.object(ext, "_packaged_extension_dir", return_value=mock.Mock()),
            mock.patch.object(ext, "is_extension_active", return_value=True),
            mock.patch.object(ext, "user_extensions_disabled", return_value=False),
        ):
            result = ext.ensure_enabled(allow_user_copy=False)

        self.assertTrue(result["ok"])
        self.assertTrue(result["active"])
        self.assertFalse(result["needs_relogin"])
        settings.set_strv.assert_not_called()


if __name__ == "__main__":
    unittest.main()
