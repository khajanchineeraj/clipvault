"""Xvfb coverage for clipvault.preferences handlers (offline, no AI).

Real Adw.PreferencesWindow under X11. Mocks only boundary helpers
(autostart failure / ShortcutManager.install / lock_mgr edges).
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib  # noqa: E402

from clipvault.config import Config  # noqa: E402
from clipvault.crypto import CryptoManager  # noqa: E402
from clipvault.gui import ClipVaultApp  # noqa: E402
from clipvault.lock import LockManager  # noqa: E402
from clipvault.memory_store import MemorySensitiveStore  # noqa: E402
from clipvault.preferences import PreferencesWindow  # noqa: E402
from clipvault.secrets import SecretDetector  # noqa: E402
from clipvault.shortcuts import DEFAULT_BINDING  # noqa: E402
from clipvault.storage import ClipboardStorage  # noqa: E402


class FakeMonitor:
    def __init__(self):
        self.paused = False

    def set_clipboard_text(self, text: str):
        pass

    def set_clipboard_image(self, data: bytes):
        pass

    def set_paused(self, paused: bool):
        self.paused = paused


class FakeAutoClear:
    def __init__(self):
        self.timeout = None

    def set_timeout(self, secs):
        self.timeout = secs


class FakeDaemon:
    def __init__(self, storage=None, memory_store=None, monitor=None, auto_clear=None):
        self.storage = storage
        self.memory_store = memory_store
        self.monitor = monitor
        self.auto_clear = auto_clear
        self.app = None
        self.enabled = []
        self.disabled = 0

    def enable_incognito(self, minutes=None):
        self.enabled.append(minutes)

    def disable_incognito(self):
        self.disabled += 1


def _pump(rounds: int = 50) -> None:
    """Run pending GTK work, so deferred widget notifications fire."""
    ctx = GLib.MainContext.default()
    for _ in range(rounds):
        ctx.iteration(False)


def _temp_env():
    home = tempfile.mkdtemp(prefix="clipvault-pref-cov-")
    runtime = tempfile.mkdtemp(prefix="clipvault-pref-cov-run-")
    os.chmod(runtime, 0o700)
    env = {
        "HOME": home,
        "XDG_RUNTIME_DIR": runtime,
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
        "CLIPVAULT_FORCE_FILE_KEYRING": "1",
        "GDK_BACKEND": "x11",
        "NO_AT_BRIDGE": "1",
    }
    return home, env


class TestPreferencesCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Prefer Gtk.init_check over DISPLAY|/tmp/.X11-unix: a stale socket dir
        # does not prove a usable display, and Adw.init() can abort the process.
        # Gtk.init_check() alone returns True without a display on GTK >= 4.14
        # (Ubuntu 24.04+, Debian sid), so also require a default Gdk display.
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk

            if not Gtk.init_check() or Gdk.Display.get_default() is None:
                raise unittest.SkipTest("EXPLICIT: DISPLAY required for preferences coverage")
        except unittest.SkipTest:
            raise
        except Exception as e:
            raise unittest.SkipTest(
                f"EXPLICIT: DISPLAY required for preferences coverage ({e})"
            ) from e
        Adw.init()

    def setUp(self):
        self._home, env = _temp_env()
        self.addCleanup(shutil.rmtree, self._home, True)
        self.addCleanup(shutil.rmtree, env["XDG_RUNTIME_DIR"], True)
        self._env_patch = mock.patch.dict(os.environ, env, clear=False)
        self._env_patch.start()
        Path(env["XDG_CONFIG_HOME"]).mkdir(parents=True, exist_ok=True)
        Path(env["XDG_DATA_HOME"]).mkdir(parents=True, exist_ok=True)

        crypto = CryptoManager()
        crypto.set_key(crypto.generate_key())
        self.storage = ClipboardStorage(crypto_manager=crypto, max_history=50)
        self.storage.add_text("pref-seed")
        self.mem = MemorySensitiveStore()
        self.config = Config()
        self.config.set("ignored_apps", ["SecretApp"])
        self.config.set("incognito_duration_minutes", 15)
        self.config.set("auto_clear_seconds", 30)
        self.config.set("auto_expire_days", 7)
        self.config.set("show_everything", False)
        self.config.set("keyboard_shortcut", "<Control><Alt>v")
        self.monitor = FakeMonitor()
        self.auto_clear = FakeAutoClear()
        self.lock = LockManager(config_dir=Path(self._home) / ".config" / "clipvault")
        self.daemon = FakeDaemon(
            storage=self.storage,
            memory_store=self.mem,
            monitor=self.monitor,
            auto_clear=self.auto_clear,
        )
        self.app = ClipVaultApp(
            storage=self.storage,
            monitor=self.monitor,
            secret_detector=SecretDetector(),
            lock_mgr=self.lock,
            memory_store=self.mem,
            config=self.config,
            auto_clear=self.auto_clear,
            daemon=self.daemon,
        )
        self.daemon.app = self.app
        self.app.props.application_id = (
            f"io.github.khajanchineeraj.ClipVault.PrefCov{uuid.uuid4().hex[:8]}"
        )
        self.assertTrue(self.app.register(None))
        self.app.activate()
        self.win = self.app.window

        self._dialogs = []
        self._orig_present = Adw.MessageDialog.present

        def _track(dialog, *a, **k):
            self._dialogs.append(dialog)
            return self._orig_present(dialog, *a, **k)

        Adw.MessageDialog.present = _track

    def tearDown(self):
        Adw.MessageDialog.present = self._orig_present
        try:
            if self.app.get_is_registered():
                self.app.quit()
        except Exception:
            pass
        self._env_patch.stop()

    def _open_prefs(self, **kwargs):
        prefs = PreferencesWindow(
            self.win,
            self.config,
            self.storage.get_stats(),
            lock_mgr=kwargs.get("lock_mgr", self.lock),
            daemon=kwargs.get("daemon", self.daemon),
        )
        prefs.present()
        return prefs

    def test_autostart_toggle_success_and_failure(self):
        with mock.patch("clipvault.autostart._systemd_unit_available", return_value=False):
            prefs = self._open_prefs()
            # Find Start at login switch by walking pages is hard; call handler via
            # reconstructing the toggle path through notify on a fresh SwitchRow.
            # Drive the nested callback by re-invoking _add_general_page after patching.
            called = {}

            def set_ok(want):
                called["want"] = want
                return {"ok": True, "method": "xdg-autostart"}

            with (
                mock.patch("clipvault.autostart.is_enabled", return_value=False),
                mock.patch("clipvault.autostart.set_enabled", side_effect=set_ok),
            ):
                # Build another prefs so nested _on_autostart_toggled closes over mocks
                prefs2 = PreferencesWindow(
                    self.win,
                    self.config,
                    self.storage.get_stats(),
                    lock_mgr=self.lock,
                    daemon=self.daemon,
                )
                # Locate autostart switch: General page first SwitchRow in Startup group
                # Prefer invoking by scanning widgets for title.
                switch = self._find_switch_row(prefs2, "Start at login")
                self.assertIsNotNone(switch)
                switch.set_active(True)
                self.assertEqual(called.get("want"), True)
                self.assertTrue(self.config.get("start_at_login"))

            with (
                mock.patch("clipvault.autostart.is_enabled", return_value=False),
                mock.patch(
                    "clipvault.autostart.set_enabled",
                    return_value={"ok": False, "method": "xdg-autostart", "detail": "fail"},
                ),
            ):
                prefs3 = PreferencesWindow(
                    self.win,
                    self.config,
                    self.storage.get_stats(),
                    lock_mgr=self.lock,
                    daemon=self.daemon,
                )
                switch = self._find_switch_row(prefs3, "Start at login")
                switch.set_active(True)
                # Reverted to is_enabled() → False
                self.assertFalse(switch.get_active())

        # Import failure path → insensitive row
        with mock.patch.dict("sys.modules", {"clipvault.autostart": None}):
            # Force exception inside try by making import fail
            real_import = __import__

            def boom(name, *a, **k):
                if name.endswith("autostart") or name == "clipvault.autostart":
                    raise ImportError("no autostart")
                return real_import(name, *a, **k)

            with mock.patch("builtins.__import__", side_effect=boom):
                prefs4 = PreferencesWindow(
                    self.win,
                    self.config,
                    {"total": 0, "text": 0, "images": 0, "pinned": 0},
                    lock_mgr=None,
                    daemon=None,
                )
                switch = self._find_switch_row(prefs4, "Start at login")
                self.assertIsNotNone(switch)
                self.assertFalse(switch.get_sensitive())

        # First prefs still reflects successful toggle from earlier in the test
        self.assertTrue(prefs is not None)
        self.assertTrue(self.config.get("start_at_login"))

    def test_show_everything_and_masking_refresh(self):
        prefs = self._open_prefs()
        row = prefs._show_everything_row
        self._dialogs.clear()
        row.set_active(True)
        self.assertTrue(self._dialogs)
        # Cancel keeps show_everything off
        self._dialogs[-1].emit("response", "cancel")
        self.assertFalse(self.config.show_everything)
        self.assertFalse(row.get_active())

        self._dialogs.clear()
        row.set_active(True)
        self._dialogs[-1].emit("response", "enable")
        self.assertTrue(self.config.show_everything)

        # Turning off
        row.set_active(False)
        self.assertFalse(self.config.show_everything)

        # _after_masking_mode_change with app.window + tray refresh
        with mock.patch.object(self.app, "refresh_tray_recent") as tray:
            prefs._after_masking_mode_change()
            tray.assert_called()

    def test_incognito_auto_clear_lock_panic_shortcuts(self):
        prefs = self._open_prefs()

        # Incognito via daemon
        incog = self._find_switch_row(prefs, "Incognito mode")
        self.assertIsNotNone(incog)
        incog.set_active(True)
        self.assertTrue(self.daemon.enabled)
        incog.set_active(False)
        self.assertGreaterEqual(self.daemon.disabled, 1)

        # Incognito without daemon.enable_incognito → config + monitor
        prefs.daemon = type(
            "D",
            (),
            {"monitor": self.monitor, "auto_clear": self.auto_clear, "app": self.app},
        )()
        prefs._on_incognito_changed(incog, None)
        # Force paused True path without enable_incognito attr
        incog.set_active(True)
        # Manually call with a daemon missing enable_incognito
        prefs._on_incognito_changed(incog, None)
        self.assertTrue(self.config.incognito_mode)
        self.assertTrue(self.monitor.paused)

        # Auto-clear combo
        options = [
            ("Off", 0),
            ("10 seconds", 10),
            ("30 seconds", 30),
            ("60 seconds", 60),
            ("120 seconds", 120),
        ]
        fake_row = mock.Mock()
        fake_row.get_selected.return_value = 1
        prefs.daemon = self.daemon
        prefs._on_auto_clear_changed(fake_row, options)
        self.assertEqual(self.config.auto_clear_seconds, 10)
        self.assertEqual(self.auto_clear.timeout, 10)

        # Lock enable with short PIN → reject
        lock_row = self._find_switch_row(prefs, "Require unlock to view history")
        self.assertIsNotNone(lock_row)
        prefs.pin_row.set_text("12")
        self._dialogs.clear()
        lock_row.set_active(True)
        _pump()
        self.assertFalse(lock_row.get_active())
        # CV-20: reverting the switch must not ask for a PIN to turn off a lock
        # that never went on (it re-entered the handler and hung the suite).
        self.assertEqual(self._dialogs, [])
        self.assertFalse(self.lock.lock_enabled)

        # Lock enable success
        prefs.pin_row.set_text("1234")
        lock_row.set_active(True)
        self.assertTrue(self.lock.lock_enabled)
        self.assertFalse(prefs.pin_row.get_sensitive())

        # Lock disable needs the current PIN (CV-20): wrong PIN and Cancel keep it on
        for pin, response in (("0000", "off"), ("1234", "cancel"), ("1234", "close")):
            self._dialogs.clear()
            lock_row.set_active(False)
            _pump()
            self.assertTrue(lock_row.get_active())
            # Exactly one dialog: the switch's echo after the revert must not
            # start another round (it looped forever and hung CI, CV-20).
            self.assertEqual(len(self._dialogs), 1)
            prefs._lock_off_entry.set_text(pin)
            self._dialogs[-1].emit("response", response)
            self.assertEqual(prefs._lock_off_entry.get_text(), "")
            self.assertTrue(self.lock.lock_enabled)
            self.assertTrue(lock_row.get_active())
            self.assertFalse(prefs.pin_row.get_sensitive())
        self.assertEqual(self.lock.failed_attempts, 1)

        # Correct PIN turns it off
        self._dialogs.clear()
        lock_row.set_active(False)  # prefs.lock_off
        prefs._lock_off_entry.set_text("1234")
        self._dialogs[-1].emit("response", "off")
        self.assertFalse(self.lock.lock_enabled)
        self.assertFalse(lock_row.get_active())
        self.assertTrue(prefs.pin_row.get_sensitive())

        # Lock enable exception
        prefs.pin_row.set_text("5678")
        self._dialogs.clear()
        with mock.patch.object(self.lock, "enable_lock", side_effect=RuntimeError("nope")):
            lock_row.set_active(True)
            self.assertFalse(lock_row.get_active())
        self.assertEqual(self._dialogs, [])

        # No lock_mgr early return — lock state unchanged
        was_enabled = self.lock.lock_enabled
        prefs.lock_mgr = None
        prefs._on_lock_toggled(lock_row, None)
        self.assertEqual(self.lock.lock_enabled, was_enabled)

        # Auto-lock minutes
        prefs.lock_mgr = self.lock
        spin = mock.Mock()
        spin.get_value.return_value = 12
        prefs._on_auto_lock_changed(spin, None)
        self.assertEqual(self.lock.auto_lock_minutes, 12)

        # Panic → activate app panic action
        activated = {"n": 0}

        def _act(name, param):
            activated["n"] += 1

        self.app.activate_action = _act  # type: ignore[method-assign]
        prefs.daemon = self.daemon
        prefs._on_panic_clicked(None)
        self.assertEqual(activated["n"], 1)

        # Secure clear
        self.storage.add_text("to-clear")
        self.mem.add_text("m", "h")
        prefs._on_secure_clear(None)
        self.assertEqual(self.mem.count(), 0)

        # Shortcuts install / change (mock gsettings boundary)
        with mock.patch(
            "clipvault.preferences.ShortcutManager.install",
            return_value={"binding": "<Control><Alt>v", "path": "/x", "notes": []},
        ) as inst:
            prefs._on_install_shortcut(None)
            inst.assert_called_once_with(binding="<Control><Alt>v")
            self.assertEqual(self.config.keyboard_shortcut, "<Control><Alt>v")

        with mock.patch(
            "clipvault.preferences.ShortcutManager.install",
            return_value={"binding": "<Super>v", "path": "/x", "notes": []},
        ) as inst:
            prefs._on_change_shortcut(None)
            # Next binding after <Control><Alt>v in the cycle is <Super>v.
            inst.assert_called_once_with(binding="<Super>v", move_super_v=True)
            self.assertEqual(self.config.keyboard_shortcut, "<Super>v")

        # Unknown current → DEFAULT_BINDING
        self.config.set("keyboard_shortcut", "<Control>q")
        with mock.patch(
            "clipvault.preferences.ShortcutManager.install",
            return_value={"binding": DEFAULT_BINDING, "path": "/x", "notes": []},
        ) as inst:
            prefs._on_change_shortcut(None)
            inst.assert_called_once_with(
                binding=DEFAULT_BINDING, move_super_v=(DEFAULT_BINDING == "<Super>v")
            )
            self.assertEqual(self.config.keyboard_shortcut, DEFAULT_BINDING)

    def test_duration_and_expire_combos(self):
        # Odd duration / expire values hit ValueError / default selection branches
        self.config.set("incognito_duration_minutes", 99)
        self.config.set("auto_expire_days", 123)
        prefs = self._open_prefs()
        self.assertIsNotNone(prefs)

        # Unknown duration 99 → ComboRow falls back to index 0 ("Until I turn it off")
        combo = self._find_combo_row(prefs, "Incognito duration")
        self.assertIsNotNone(combo)
        self.assertEqual(combo.get_selected(), 0)
        expire = self._find_combo_row(prefs, "Auto-delete items after")
        self.assertIsNotNone(expire)
        # Unknown 123 days → fallback selection index 0
        self.assertEqual(expire.get_selected(), 0)
        # Change away then back
        combo.set_selected(2)  # 15 minutes
        self.assertEqual(self.config.incognito_duration_minutes, 15)
        combo.set_selected(0)  # Until I turn it off → None
        self.assertIsNone(self.config.incognito_duration_minutes)

    @staticmethod
    def _find_switch_row(prefs: PreferencesWindow, title: str):
        return TestPreferencesCoverage._find_by_title(prefs, Adw.SwitchRow, title)

    @staticmethod
    def _find_combo_row(prefs: PreferencesWindow, title: str):
        return TestPreferencesCoverage._find_by_title(prefs, Adw.ComboRow, title)

    @staticmethod
    def _find_by_title(root, cls, title: str):
        found = []

        def walk(w):
            if isinstance(w, cls):
                try:
                    if w.get_title() == title:
                        found.append(w)
                except Exception:
                    pass
            # Adw preferences: pages via get_visible_page isn't enough; walk children
            child = w.get_first_child() if hasattr(w, "get_first_child") else None
            while child is not None:
                walk(child)
                child = child.get_next_sibling()

        walk(root)
        # Also iterate preference pages if exposed
        try:
            page = root.get_visible_page()
            if page:
                walk(page)
        except Exception:
            pass
        # Brute: use Gtk.Widget observe — fall back to recursive via content
        if not found:
            try:
                for p in getattr(root, "_pages", []) or []:
                    walk(p)
            except Exception:
                pass
        # Last resort: scan all widgets via CSS/node — walk from transient
        if not found:

            def walk_all(obj, seen=None):
                if seen is None:
                    seen = set()
                oid = id(obj)
                if oid in seen:
                    return
                seen.add(oid)
                if isinstance(obj, cls):
                    try:
                        if obj.get_title() == title:
                            found.append(obj)
                            return
                    except Exception:
                        pass
                for attr in ("get_content", "get_child", "get_first_child"):
                    if hasattr(obj, attr):
                        try:
                            c = getattr(obj, attr)()
                        except Exception:
                            c = None
                        if c is not None:
                            walk_all(c, seen)
                            if hasattr(c, "get_next_sibling"):
                                n = c.get_next_sibling()
                                while n is not None:
                                    walk_all(n, seen)
                                    n = n.get_next_sibling()

            walk_all(root)
        return found[0] if found else None


if __name__ == "__main__":
    unittest.main()
