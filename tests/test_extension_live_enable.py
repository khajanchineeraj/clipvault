"""CV-9 / CV-10: re-enable the Shell extension when "Use Extensions" is turned on.

The daemon watches org.gnome.shell disable-user-extensions and the extension's
D-Bus name, so the banner follows the real state without a daemon restart.
"""

from __future__ import annotations

import unittest
from unittest import mock

from clipvault import extension as ext
from clipvault.daemon import ClipVaultDaemon


def _run_now(fn, *args):
    return fn(*args)


class TestWatchUserExtensions(unittest.TestCase):
    def test_connects_and_calls_back_on_change(self):
        settings = mock.Mock()
        callback = mock.Mock()
        with mock.patch.object(ext, "_shell_settings", return_value=settings):
            watch = ext.watch_user_extensions(callback)
        self.assertIs(watch, settings)
        signal, handler = settings.connect.call_args[0]
        self.assertEqual(signal, "changed::disable-user-extensions")
        callback.assert_not_called()
        handler(settings, "disable-user-extensions")
        callback.assert_called_once_with()

    def test_reads_key_after_connecting(self):
        # PR #39 review: GIO documents that changed::<key> is emitted only after
        # the watching object has read the key with a handler connected.
        settings = mock.Mock()
        with mock.patch.object(ext, "_shell_settings", return_value=settings):
            ext.watch_user_extensions(mock.Mock())
        names = [c[0] for c in settings.method_calls]
        self.assertIn("connect", names)
        self.assertIn(mock.call.get_boolean("disable-user-extensions"), settings.method_calls)
        read_at = settings.method_calls.index(mock.call.get_boolean("disable-user-extensions"))
        self.assertLess(names.index("connect"), read_at)

    def test_none_without_schema(self):
        with mock.patch.object(ext, "_shell_settings", return_value=None):
            self.assertIsNone(ext.watch_user_extensions(mock.Mock()))

    def test_none_when_connect_fails(self):
        settings = mock.Mock()
        settings.connect.side_effect = TypeError("no such signal")
        with mock.patch.object(ext, "_shell_settings", return_value=settings):
            self.assertIsNone(ext.watch_user_extensions(mock.Mock()))


class TestWatchExtensionLoaded(unittest.TestCase):
    def test_watches_extension_bus_name(self):
        from gi.repository import Gio

        callback = mock.Mock()
        with mock.patch.object(Gio, "bus_watch_name", return_value=7) as watch:
            self.assertEqual(ext.watch_extension_loaded(callback), 7)
        args = watch.call_args[0]
        self.assertEqual(args[0], Gio.BusType.SESSION)
        self.assertEqual(args[1], ext.EXTENSION_BUS_NAME)
        callback.assert_not_called()
        args[3](mock.Mock(), ext.EXTENSION_BUS_NAME, ":1.42")  # name appeared
        callback.assert_called_once_with()
        self.assertIsNone(args[4])  # nothing to do when the name vanishes

    def test_zero_when_bus_unavailable(self):
        from gi.repository import Gio

        with mock.patch.object(Gio, "bus_watch_name", side_effect=RuntimeError("no bus")):
            self.assertEqual(ext.watch_extension_loaded(mock.Mock()), 0)

    def test_unwatch(self):
        from gi.repository import Gio

        with mock.patch.object(Gio, "bus_unwatch_name") as unwatch:
            ext.unwatch_extension_loaded(0)
            unwatch.assert_not_called()
            ext.unwatch_extension_loaded(7)
            unwatch.assert_called_once_with(7)
            unwatch.side_effect = RuntimeError("gone")
            ext.unwatch_extension_loaded(8)  # errors are logged, not raised


def _bare_daemon(status=None):
    daemon = ClipVaultDaemon.__new__(ClipVaultDaemon)
    daemon.app = mock.Mock()
    daemon.app.window._update_extension_banner = mock.Mock()
    daemon._extension_status = status or {
        "needs_relogin": False,
        "blocked": False,
        "message": None,
    }
    return daemon


class TestDaemonLiveEnable(unittest.TestCase):
    def test_turning_extensions_on_enables_and_clears_banner(self):
        daemon = _bare_daemon(
            {"blocked": True, "needs_relogin": False, "message": ext.EXTENSIONS_DISABLED_MESSAGE}
        )
        enabled = {
            "ok": True,
            "enabled": True,
            "active": True,
            "needs_relogin": False,
            "blocked": False,
            "message": None,
        }
        with (
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_run_now),
            mock.patch.object(ext, "ensure_enabled", return_value=enabled) as ensure,
        ):
            daemon._on_user_extensions_changed()
        ensure.assert_called_once_with(allow_user_copy=False)
        self.assertFalse(daemon.extension_ui_hint()["blocked"])
        self.assertIsNone(daemon.extension_ui_hint()["message"])
        daemon.app.window._update_extension_banner.assert_called_once_with()

    def test_turning_extensions_off_shows_blocked_banner(self):
        daemon = _bare_daemon()
        blocked = {"ok": True, "blocked": True, "message": ext.EXTENSIONS_DISABLED_MESSAGE}
        with (
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_run_now),
            mock.patch.object(ext, "ensure_enabled", return_value=blocked),
        ):
            daemon._on_user_extensions_changed()
        self.assertTrue(daemon.extension_ui_hint()["blocked"])
        daemon.app.window._update_extension_banner.assert_called_once_with()

    def test_extension_loaded_clears_relogin_hint(self):
        daemon = _bare_daemon(
            {
                "enabled": True,
                "active": False,
                "needs_relogin": True,
                "blocked": False,
                "message": ext.RELOGIN_MESSAGE,
            }
        )
        daemon._on_extension_loaded()
        hint = daemon.extension_ui_hint()
        self.assertFalse(hint["needs_relogin"])
        self.assertTrue(hint["active"])
        self.assertIsNone(hint["message"])
        daemon.app.window._update_extension_banner.assert_called_once_with()

    def test_extension_loaded_keeps_blocked_status(self):
        blocked = {"blocked": True, "needs_relogin": False, "message": "off"}
        daemon = _bare_daemon(dict(blocked))
        daemon._on_extension_loaded()
        self.assertEqual(daemon.extension_ui_hint(), blocked)
        daemon.app.window._update_extension_banner.assert_not_called()

    def test_refresh_without_window(self):
        daemon = _bare_daemon()
        daemon.app = None
        daemon._refresh_extension_banner()  # no window yet: nothing to refresh

    def test_stop_unwatches_extension_name(self):
        daemon = _bare_daemon()
        daemon._ext_loaded_watch = 5
        daemon._ext_settings_watch = mock.Mock()
        daemon._stopped = False
        daemon._holding_app = False
        daemon._pid_claimed = False
        daemon.tray = None
        daemon.monitor = mock.Mock()
        daemon.memory_store = mock.Mock()
        daemon.crypto = mock.Mock()
        with mock.patch.object(ext, "unwatch_extension_loaded") as unwatch:
            daemon.stop()
        unwatch.assert_called_once_with(5)
        self.assertEqual(daemon._ext_loaded_watch, 0)
        self.assertIsNone(daemon._ext_settings_watch)


if __name__ == "__main__":
    unittest.main()
