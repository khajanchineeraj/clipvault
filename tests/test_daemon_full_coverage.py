"""Broad ClipVaultDaemon coverage: init backends, handlers, lifecycle.

Prefer real behaviour with file keyring; mock D-Bus / compositor / tray at the
boundary. GTK init needs a display — tests start Xvfb when DISPLAY is unset.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

# Isolate HOME before importing clipvault modules that touch paths.
_TEST_HOME = tempfile.mkdtemp(prefix="cv-daemon-cov-")
os.environ.setdefault("CLIPVAULT_FORCE_FILE_KEYRING", "1")
os.environ["HOME"] = _TEST_HOME
os.environ["XDG_CONFIG_HOME"] = str(Path(_TEST_HOME) / ".config")
os.environ["XDG_DATA_HOME"] = str(Path(_TEST_HOME) / ".local" / "share")
os.environ["XDG_CACHE_HOME"] = str(Path(_TEST_HOME) / ".cache")
os.environ.setdefault("XDG_RUNTIME_DIR", str(Path(_TEST_HOME) / "run"))
Path(os.environ["XDG_RUNTIME_DIR"]).mkdir(parents=True, exist_ok=True)
os.environ.setdefault("NO_AT_BRIDGE", "1")
os.environ.setdefault("GDK_BACKEND", "x11")

_xvfb_proc: subprocess.Popen | None = None


_saved_signals: dict = {}


def setUpModule():
    global _xvfb_proc
    _saved_signals.update({sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)})
    if os.environ.get("DISPLAY"):
        return
    if shutil.which("Xvfb") is None:
        # autopkgtest (debian/tests) runs headless without xvfb installed.
        raise unittest.SkipTest("EXPLICIT: Xvfb required for daemon full coverage")
    display = ":91"
    _xvfb_proc = subprocess.Popen(
        ["Xvfb", display, "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os.environ["DISPLAY"] = display
    atexit.register(_stop_xvfb)
    deadline = time.time() + 5
    while time.time() < deadline:
        if _xvfb_proc.poll() is not None:
            raise RuntimeError("Xvfb exited early")
        if (
            Path(f"/tmp/.X{display[1:]}-lock").exists()
            or Path(f"/tmp/.X11-unix/X{display[1:]}").exists()
        ):
            break
        time.sleep(0.05)
    time.sleep(0.2)


def tearDownModule():
    # Leave Xvfb and DISPLAY in place: GTK keeps its default display open, so
    # later GTK test modules in this process still need the server. It is
    # stopped at interpreter exit instead (atexit hook in setUpModule).
    signal.signal(signal.SIGINT, _saved_signals[signal.SIGINT])
    signal.signal(signal.SIGTERM, _saved_signals[signal.SIGTERM])


def _stop_xvfb():
    global _xvfb_proc
    if _xvfb_proc is not None:
        _xvfb_proc.terminate()
        try:
            _xvfb_proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _xvfb_proc.kill()
        _xvfb_proc = None


class _RestoreSignalsMixin:
    """ClipVaultDaemon() installs SIGINT/SIGTERM handlers; restore after each test."""

    def setUp(self):
        saved = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
        for sig, handler in saved.items():
            self.addCleanup(signal.signal, sig, handler)
        super().setUp()


def _idle_run(fn, *a, **k):
    if callable(fn):
        return fn(*a)
    return 0


def _no_extension_watchers():
    """Patches for the CV-10 watchers a gnome-shell daemon starts.

    Unpatched, watch_extension_loaded() watches a name on the real session bus.
    Without one (headless CI), D-Bus autolaunches a bus on this module's Xvfb,
    and stopping Xvfb at exit then kills the test process with SIGTERM.
    """
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch("clipvault.extension.watch_user_extensions", return_value=None))
    stack.enter_context(mock.patch("clipvault.extension.watch_extension_loaded", return_value=0))
    return stack


def _common_init_patches(**extra):
    """Patches shared by ClipVaultDaemon() construction."""
    patches = {
        "glib_idle": mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
        "glib_timeout": mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
        "tray_cls": mock.patch("clipvault.daemon.TrayIndicator"),
    }
    patches.update(extra)
    return patches


class TestSignalHandlersRestored(unittest.TestCase):
    def test_constructor_handlers_do_not_leak(self):
        """A daemon built inside a test must not leave its SIGTERM handler behind."""
        from clipvault.daemon import ClipVaultDaemon

        before = signal.getsignal(signal.SIGTERM)

        class Probe(_RestoreSignalsMixin, unittest.TestCase):
            def runTest(self):
                with (
                    mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gtk"),
                    mock.patch("clipvault.daemon.is_wayland", return_value=False),
                    mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
                    mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
                    mock.patch("clipvault.daemon.TrayIndicator"),
                ):
                    daemon = ClipVaultDaemon()
                assert signal.getsignal(signal.SIGTERM) == daemon._handle_signal
                daemon.stop()

        result = unittest.TestResult()
        Probe().run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)


class TestDaemonInitBackends(_RestoreSignalsMixin, unittest.TestCase):
    def test_init_gtk_x11_backend(self):
        from clipvault.daemon import ClipVaultDaemon

        with (
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gtk"),
            mock.patch("clipvault.daemon.is_wayland", return_value=False),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator") as tray_cls,
        ):
            tray_cls.return_value = mock.Mock()
            daemon = ClipVaultDaemon()
        self.assertEqual(daemon.monitor_type, "x11")
        self.assertFalse(daemon._extension_status.get("blocked"))
        # CV-28: our own pastes are cleared through the monitor's ownership check.
        self.assertEqual(daemon.auto_clear.clear_if_owned, daemon._clear_if_owned)
        self.assertEqual(daemon.auto_clear.still_owned, daemon._still_owns)
        daemon.stop()

    def test_init_gnome_shell_backend_auto_enables(self):
        from clipvault.daemon import ClipVaultDaemon

        status = {
            "ok": True,
            "enabled": True,
            "active": False,
            "needs_relogin": True,
            "blocked": False,
            "message": "Log out once",
            "detail": "waiting",
        }
        with (
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gnome-shell"),
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator", side_effect=RuntimeError("no tray")),
            mock.patch("clipvault.extension.ensure_enabled", return_value=status),
            mock.patch("clipvault.extension.watch_user_extensions") as watch_settings,
            mock.patch("clipvault.extension.watch_extension_loaded", return_value=3) as watch_name,
        ):
            daemon = ClipVaultDaemon()
        self.assertEqual(daemon.monitor_type, "gnome-shell")
        self.assertTrue(daemon._extension_status.get("needs_relogin"))
        # CV-10: the daemon keeps watching the switch and the extension's bus name.
        watch_settings.assert_called_once_with(daemon._on_user_extensions_changed)
        self.assertIs(daemon._ext_settings_watch, watch_settings.return_value)
        watch_name.assert_called_once_with(daemon._on_extension_loaded)
        self.assertEqual(daemon._ext_loaded_watch, 3)
        self.assertIsNone(daemon.tray)
        daemon.stop()

    def test_init_gnome_shell_blocked_and_active_branches(self):
        from clipvault.daemon import ClipVaultDaemon

        for status in (
            {"blocked": True, "message": "extensions off", "detail": "x"},
            {
                "blocked": False,
                "needs_relogin": False,
                "enabled": True,
                "active": True,
                "message": None,
            },
        ):
            with (
                mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gnome-shell"),
                mock.patch("clipvault.daemon.is_wayland", return_value=True),
                mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
                mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
                mock.patch("clipvault.daemon.TrayIndicator", return_value=mock.Mock()),
                mock.patch("clipvault.extension.ensure_enabled", return_value=status),
                _no_extension_watchers(),
            ):
                daemon = ClipVaultDaemon()
            self.assertEqual(daemon.monitor_type, "gnome-shell")
            daemon.stop()

    def test_init_gnome_shell_extension_import_error(self):
        """Extension import failure is swallowed; gnome-shell monitor still starts."""
        import builtins

        from clipvault.daemon import ClipVaultDaemon

        real = builtins.__import__

        def selective(name, globals=None, locals=None, fromlist=(), level=0):
            if level > 0 and fromlist and "extension" in fromlist:
                raise RuntimeError("extension import failed")
            return real(name, globals, locals, fromlist, level)

        with (
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gnome-shell"),
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator", return_value=mock.Mock()),
            mock.patch("builtins.__import__", side_effect=selective),
        ):
            daemon = ClipVaultDaemon()
        self.assertEqual(daemon.monitor_type, "gnome-shell")
        daemon.stop()

    def test_init_keyring_total_failure(self):
        from clipvault.daemon import ClipVaultDaemon

        keyring = mock.Mock()
        keyring.retrieve_key.return_value = None
        keyring.store_key.return_value = False
        fallback = mock.Mock()
        fallback.store_key.return_value = False
        with (
            mock.patch("clipvault.daemon.get_keyring_manager", return_value=keyring),
            mock.patch("clipvault.crypto.FallbackKeyringManager", return_value=fallback),
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gtk"),
            mock.patch("clipvault.daemon.is_wayland", return_value=False),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator", return_value=mock.Mock()),
            self.assertRaises(RuntimeError),
        ):
            ClipVaultDaemon()

    def test_gnome_shell_banner_callback_with_window(self):
        """Cover win._update_extension_banner idle path (lines 118-121)."""
        from clipvault.daemon import ClipVaultDaemon

        status = {
            "ok": True,
            "enabled": True,
            "active": True,
            "needs_relogin": False,
            "blocked": False,
            "message": None,
        }
        banner = mock.Mock()

        captured = []

        def idle_add(fn, *a, **k):
            # Hold the production extension callback until a window exists;
            # run every other idle callback immediately.
            if callable(fn) and getattr(fn, "__name__", "") == "_auto_enable_extension":
                captured.append(fn)
                return 1
            if callable(fn):
                return fn(*a)
            return 0

        with (
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gnome-shell"),
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=idle_add),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator", return_value=mock.Mock()),
            mock.patch("clipvault.extension.ensure_enabled", return_value=status),
            _no_extension_watchers(),
        ):
            daemon = ClipVaultDaemon()
            self.assertEqual(len(captured), 1, "daemon did not schedule extension auto-enable")
            daemon.app.window = mock.Mock()
            daemon.app.window._update_extension_banner = banner
            # Run the daemon's own idle callback, not a copy of it.
            self.assertFalse(captured[0]())
            banner.assert_called_once()
            self.assertEqual(daemon._extension_status, status)
        daemon.stop()

    def test_init_wl_clipboard_success_and_fallback(self):
        from clipvault.daemon import ClipVaultDaemon

        with (
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="wl-clipboard"),
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator", return_value=mock.Mock()),
            mock.patch(
                "clipvault.daemon.WaylandClipboardMonitor",
                side_effect=RuntimeError("no wl"),
            ),
        ):
            daemon = ClipVaultDaemon()
        self.assertEqual(daemon.monitor_type, "gtk-fallback")
        daemon.stop()

        fake_wl = mock.Mock()
        fake_wl.skip_password_managers = True
        with (
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="wl-clipboard"),
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator", return_value=mock.Mock()),
            mock.patch("clipvault.daemon.WaylandClipboardMonitor", return_value=fake_wl),
            mock.patch(
                "clipvault.daemon.detect_sandbox",
                return_value=mock.Mock(
                    kind="host",
                    is_sandboxed=False,
                    network_enforced_by="systemd",
                    clipboard_watch_notes="notes",
                    prefers_background_portal=False,
                ),
            ),
        ):
            daemon = ClipVaultDaemon()
        self.assertEqual(daemon.monitor_type, "wayland")
        daemon.stop()

    def test_init_sandboxed_wl_without_wl_paste_falls_to_gtk(self):
        from clipvault.daemon import ClipVaultDaemon

        sandbox = mock.Mock(
            kind="flatpak",
            is_sandboxed=True,
            network_enforced_by="flatpak",
            clipboard_watch_notes="limited",
            prefers_background_portal=True,
        )
        with (
            mock.patch("clipvault.daemon.detect_sandbox", return_value=sandbox),
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="wl-clipboard"),
            mock.patch("clipvault.daemon.probe_wl_paste", return_value=False),
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            mock.patch("clipvault.daemon.TrayIndicator", return_value=mock.Mock()),
            mock.patch("clipvault.daemon.request_background_portal", return_value=True),
        ):
            daemon = ClipVaultDaemon()
        self.assertIn(daemon.monitor_type, ("gtk", "x11"))
        daemon.stop()

    def test_init_clears_persisted_incognito_and_keyring_fallback(self):
        from clipvault.config import Config
        from clipvault.daemon import ClipVaultDaemon

        cfg_path = Path(_TEST_HOME) / "cfg-incog.json"
        cfg = Config(config_path=cfg_path)
        cfg.set("incognito_mode", True)
        cfg.set("enable_tray_icon", False)

        keyring = mock.Mock()
        keyring.retrieve_key.return_value = None
        keyring.store_key.side_effect = [False, True]  # first GNOME fails; fallback ok

        fallback = mock.Mock()
        fallback.store_key.return_value = True
        fallback.retrieve_key.return_value = b"k" * 32

        with (
            mock.patch("clipvault.daemon.Config", return_value=cfg),
            mock.patch("clipvault.daemon.get_keyring_manager", return_value=keyring),
            mock.patch("clipvault.daemon.CryptoManager") as crypto_cls,
            mock.patch("clipvault.crypto.FallbackKeyringManager", return_value=fallback),
            mock.patch("clipvault.daemon.choose_monitor_backend", return_value="gtk"),
            mock.patch("clipvault.daemon.is_wayland", return_value=False),
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
        ):
            crypto = crypto_cls.return_value
            crypto.generate_key.return_value = b"n" * 32
            crypto.set_key = mock.Mock()
            # ClipboardStorage needs a real crypto for DB — use real CryptoManager
            from clipvault.crypto import CryptoManager as RealCrypto

            real = RealCrypto()
            key = real.generate_key()
            real.set_key(key)
            crypto_cls.return_value = real
            keyring.store_key.side_effect = [False]
            # FallbackKeyringManager is imported inside __init__ from .crypto
            with mock.patch("clipvault.crypto.FallbackKeyringManager", return_value=fallback):
                daemon = ClipVaultDaemon()
        self.assertFalse(daemon.config.incognito_mode)
        daemon.stop()


class TestDaemonHandlers(_RestoreSignalsMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from clipvault.config import Config
        from clipvault.crypto import CryptoManager
        from clipvault.daemon import ClipVaultDaemon
        from clipvault.incognito import IncognitoTimer
        from clipvault.memory_store import MemorySensitiveStore
        from clipvault.secrets import SecretDetector
        from clipvault.storage import ClipboardStorage

        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = Config(config_path=root / "config.json")
        self.config.set("memory_only_sensitive", True)
        self.config.set("skip_password_managers", True)
        self.config.set("auto_clear_seconds", 10)
        self.config.set("incognito_duration_minutes", 15)
        self.crypto = CryptoManager()
        self.crypto.set_key(self.crypto.generate_key())
        self.storage = ClipboardStorage(
            db_path=root / "h.db", crypto_manager=self.crypto, max_history=20
        )
        self.daemon = ClipVaultDaemon.__new__(ClipVaultDaemon)
        self.daemon.config = self.config
        self.daemon.secret_detector = SecretDetector()
        self.daemon.memory_store = MemorySensitiveStore()
        self.daemon.storage = self.storage
        self.daemon.crypto = self.crypto
        self.daemon.keyring = mock.Mock()
        self.daemon.auto_clear = mock.Mock()
        self.daemon.incognito = IncognitoTimer(
            on_expire=lambda: self.daemon._on_incognito_expired()
        )
        self.daemon.monitor = mock.Mock()
        self.daemon.app = mock.Mock()
        self.daemon.app.window = mock.Mock()
        self.daemon.app.window.refresh_history = mock.Mock()
        self.daemon.app.window.update_clear_countdown = mock.Mock()
        self.daemon.app.window.update_incognito_ui = mock.Mock()
        self.daemon.app.window.storage = self.storage
        self.daemon.app.refresh_tray_recent = mock.Mock()
        self.daemon.app.set_incognito_info_state = mock.Mock()
        self.daemon.app.storage = self.storage
        self.daemon._extension_status = {
            "needs_relogin": False,
            "blocked": False,
            "message": None,
        }
        self.daemon.tray = mock.Mock()
        self.daemon.pid_file = root / "daemon.pid"
        self.daemon._stopped = False
        self.daemon._holding_app = False
        self.daemon._pid_claimed = False

    def tearDown(self):
        self.daemon.memory_store.clear()
        self.tmp.cleanup()

    def test_text_capture_exception_path(self):
        before = len(self.daemon.storage.get_history())
        mem_before = self.daemon.memory_store.count()
        with mock.patch.object(
            self.daemon.secret_detector, "is_sensitive", side_effect=RuntimeError("x")
        ):
            self.daemon._on_text_captured("normal text here")
        self.assertEqual(len(self.daemon.storage.get_history()), before)
        self.assertEqual(self.daemon.memory_store.count(), mem_before)
        self.daemon.auto_clear.schedule.assert_not_called()

    def test_text_capture_success_branches(self):
        with mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run):
            before = len(self.daemon.storage.get_history())
            self.daemon._on_text_captured("\x89PNG binary")
            self.assertEqual(len(self.daemon.storage.get_history()), before)
            self.daemon._on_text_captured("from-pm", password_manager_hint=True)
            self.assertEqual(self.daemon.memory_store.count(), 0)
            self.config.set("skip_password_managers", False)
            self.config.set("memory_only_sensitive", True)
            secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
            self.daemon._on_text_captured(secret)
            self.assertEqual(self.daemon.memory_store.count(), 1)
            # second time same hash — has_hash short-circuit
            self.daemon._on_text_captured(secret)
            self.assertEqual(self.daemon.memory_store.count(), 1)
            self.daemon._on_text_captured("ordinary clipboard note for disk")
            self.assertGreaterEqual(len(self.daemon.storage.get_history()), 1)

    def test_image_capture_success_and_exception(self):
        with (
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run) as idle,
            mock.patch.object(self.daemon.storage, "add_image", return_value=True),
        ):
            self.daemon._on_image_captured(b"\x89PNG\r\n\x1a\nxxxx", "png")
            self.assertGreaterEqual(idle.call_count, 1)
        idle_before = 0
        with (
            mock.patch("clipvault.daemon.GLib.idle_add") as idle2,
            mock.patch.object(self.daemon.storage, "add_image", side_effect=RuntimeError("img")),
        ):
            self.daemon._on_image_captured(b"\x89PNG", "png")
            self.assertEqual(idle2.call_count, idle_before)

    def test_notify_history_changed(self):
        with mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run) as idle:
            self.daemon._notify_history_changed()
        self.assertGreaterEqual(idle.call_count, 1)

    def test_schedule_auto_clear_nonsensitive(self):
        self.daemon.schedule_auto_clear_for_text("plain meeting notes")
        self.daemon.auto_clear.schedule.assert_not_called()

    def test_get_live_clipboard_hash_wayland(self):
        with (
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout=b"clip")
            h = self.daemon._get_live_clipboard_hash()
        self.assertIsNotNone(h)

    def test_get_live_clipboard_hash_errors(self):
        with (
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("subprocess.run", side_effect=OSError("no")),
        ):
            self.assertIsNone(self.daemon._get_live_clipboard_hash())
        with mock.patch("clipvault.daemon.is_wayland", return_value=False):
            self.assertIsNone(self.daemon._get_live_clipboard_hash())

    def test_clear_live_clipboard_wayland_and_error(self):
        with (
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("subprocess.run") as run,
        ):
            self.daemon._clear_live_clipboard()
            run.assert_called()
        with (
            mock.patch("clipvault.daemon.is_wayland", return_value=True),
            mock.patch("subprocess.run", side_effect=OSError("fail")),
        ):
            self.daemon._clear_live_clipboard()

    def test_on_clear_countdown(self):
        with mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run):
            self.daemon._on_clear_countdown(5)
        self.daemon.app.window.update_clear_countdown.assert_called_with(5)

    def test_tray_pause_toggle(self):
        with mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run):
            self.daemon._on_tray_pause(True)
            self.assertTrue(self.config.incognito_mode)
            self.daemon._on_tray_pause(False)
            self.assertFalse(self.config.incognito_mode)

    def test_enable_incognito_default_duration(self):
        with mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run):
            self.daemon.enable_incognito(None)
        self.assertTrue(self.config.incognito_mode)
        self.assertEqual(self.config.incognito_duration_minutes, 15)

    def test_incognito_expired_and_tick(self):
        with mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run):
            self.daemon.enable_incognito(5)
            self.daemon._on_incognito_expired()
            self.assertFalse(self.config.incognito_mode)
            self.daemon.enable_incognito(60)
            self.assertTrue(self.daemon._incognito_tick())
            self.daemon.disable_incognito()
            self.assertTrue(self.daemon._incognito_tick())

    def test_incognito_status_and_extension_hint(self):
        st = self.daemon.incognito_status()
        self.assertIn("enabled", st)
        self.assertEqual(self.daemon.extension_ui_hint()["blocked"], False)

    def test_sync_incognito_ui_enabled_label(self):
        with mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run):
            self.daemon.enable_incognito(5)
            self.daemon.app.set_incognito_info_state.reset_mock()
            self.daemon.app.window.update_incognito_ui.reset_mock()
            self.daemon._sync_incognito_ui()
            info = self.daemon.app.set_incognito_info_state.call_args[0][0]
            self.assertTrue(info.startswith("Incognito"))
            self.daemon.app.window.update_incognito_ui.assert_called()
            status = self.daemon.app.window.update_incognito_ui.call_args[0][0]
            self.assertTrue(status.get("enabled"))

            self.daemon.disable_incognito()
            self.daemon.app.set_incognito_info_state.reset_mock()
            self.daemon.app.window.update_incognito_ui.reset_mock()
            self.daemon._sync_incognito_ui()
            self.daemon.app.set_incognito_info_state.assert_called_with("")
            off = self.daemon.app.window.update_incognito_ui.call_args[0][0]
            self.assertFalse(off.get("enabled"))

    def test_panic_wipe(self):
        with (
            mock.patch("clipvault.daemon.GLib.idle_add", side_effect=_idle_run),
            mock.patch("clipvault.daemon.PanicWipe") as wipe_cls,
        ):
            wipe_cls.return_value.wipe.return_value = {"ok": True}
            results = self.daemon.panic_wipe()
        self.assertEqual(results["ok"], True)
        self.assertIs(self.daemon.app.storage, self.daemon.storage)
        self.assertEqual(
            wipe_cls.call_args.kwargs["clear_clipboard"], self.daemon._panic_clear_clipboard
        )

    def test_panic_clear_stops_our_pastes_before_clearing(self):
        """CodeRabbit on PR #60: no pending paste may publish after Panic Wipe."""
        calls = []
        monitor = mock.Mock(spec=["release_all_pastes"])
        monitor.release_all_pastes.side_effect = lambda: calls.append("release")
        with (
            mock.patch.object(self.daemon, "monitor", monitor),
            mock.patch.object(self.daemon.auto_clear, "cancel") as cancel,
            mock.patch.object(
                self.daemon, "_clear_live_clipboard", side_effect=lambda: calls.append("clear")
            ),
        ):
            self.daemon._panic_clear_clipboard()
        cancel.assert_called_once_with()
        self.assertEqual(calls, ["release", "clear"])

    def test_panic_clear_still_clears_if_stopping_pastes_fails(self):
        monitor = mock.Mock(spec=["release_all_pastes"])
        monitor.release_all_pastes.side_effect = RuntimeError("boom")
        with (
            mock.patch.object(self.daemon, "monitor", monitor),
            mock.patch.object(self.daemon, "_clear_live_clipboard") as clear,
            self.assertRaises(RuntimeError),
        ):
            self.daemon._panic_clear_clipboard()
        clear.assert_called_once_with()

    def test_panic_wipe_marks_the_clipboard_step_failed_if_pastes_survive(self):
        """CodeRabbit on PR #60: a surviving paste must not read as a safe clipboard."""
        from clipvault.panic import PanicWipe

        monitor = mock.Mock(spec=["release_all_pastes"])
        monitor.release_all_pastes.side_effect = RuntimeError("boom")
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp}),
            mock.patch.object(self.daemon, "monitor", monitor),
            mock.patch.object(self.daemon, "_clear_live_clipboard"),
        ):
            results = PanicWipe(
                data_dir=Path(tmp) / "d",
                config_dir=Path(tmp) / "c",
                clear_clipboard=self.daemon._panic_clear_clipboard,
            ).wipe()
        self.assertFalse(results["clipboard"])

    def test_ensure_login_autostart(self):
        self.config.set("start_at_login", True)
        with (
            mock.patch("clipvault.autostart.is_enabled", return_value=False),
            mock.patch("clipvault.autostart.set_enabled", return_value={"ok": True}) as se,
        ):
            self.daemon._ensure_login_autostart()
        se.assert_called_with(True)
        self.config.set("start_at_login", False)
        with mock.patch("clipvault.autostart.set_enabled") as se2:
            self.daemon._ensure_login_autostart()
        se2.assert_not_called()

    def test_handle_signal(self):
        with (
            mock.patch.object(self.daemon, "stop") as stop,
            mock.patch("clipvault.daemon.sys.exit", side_effect=SystemExit(0)),
            self.assertRaises(SystemExit),
        ):
            self.daemon._handle_signal(15, None)
        stop.assert_called()

    def test_start_happy_path(self):
        self.daemon.tray = mock.Mock()
        self.daemon.monitor.start = mock.Mock()
        self.daemon.app.hold = mock.Mock()
        self.daemon.app.run = mock.Mock()
        self.daemon.app.release = mock.Mock()
        with (
            mock.patch("clipvault.daemon.claim_pid_file", return_value=(True, "claimed")),
            mock.patch("clipvault.daemon.remove_pid_file"),
            mock.patch("clipvault.desktop_cleanup.cleanup_legacy_desktop_files"),
            mock.patch("clipvault.lock_cleanup.remove_leftover_lock_files") as rm_lock,
            mock.patch.object(self.daemon, "_ensure_login_autostart"),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
        ):
            self.daemon.start(pid_already_claimed=False)
        self.daemon.tray.start.assert_called()
        self.daemon.monitor.start.assert_called()
        self.daemon.app.run.assert_called()
        rm_lock.assert_called_once_with()

    def test_start_pid_already_claimed(self):
        self.daemon.tray = None
        self.daemon.monitor.start = mock.Mock()
        self.daemon.app.hold = mock.Mock()
        self.daemon.app.run = mock.Mock(side_effect=RuntimeError("boom"))
        self.daemon.app.release = mock.Mock()
        with (
            mock.patch("clipvault.daemon.remove_pid_file"),
            mock.patch("clipvault.desktop_cleanup.cleanup_legacy_desktop_files"),
            mock.patch("clipvault.lock_cleanup.remove_leftover_lock_files"),
            mock.patch.object(self.daemon, "_ensure_login_autostart"),
            mock.patch("clipvault.daemon.GLib.timeout_add_seconds", return_value=1),
            self.assertRaises(RuntimeError),
        ):
            self.daemon.start(pid_already_claimed=True)

    def test_exit_already_running(self):
        with self.assertRaises(SystemExit) as cm:
            self.daemon._exit_already_running("already up")
        self.assertEqual(cm.exception.code, 3)
        self.daemon.tray.stop.assert_called()

    def test_stop_idempotent(self):
        self.daemon._holding_app = True
        self.daemon._pid_claimed = True
        self.daemon.app.release = mock.Mock()
        with mock.patch("clipvault.daemon.remove_pid_file") as rem:
            self.daemon.stop()
            self.daemon.stop()  # second call no-op
        rem.assert_called_once()
        self.daemon.tray.stop.assert_called()
        self.daemon.monitor.stop.assert_called()


class TestDaemonMain(_RestoreSignalsMixin, unittest.TestCase):
    def test_main_success_path(self):
        from clipvault import daemon as daemon_mod

        fake = mock.Mock()
        with (
            mock.patch.object(daemon_mod, "claim_pid_file", return_value=(True, "ok")),
            mock.patch.object(daemon_mod, "ClipVaultDaemon", return_value=fake),
            mock.patch.object(daemon_mod.logging, "basicConfig"),
            mock.patch.object(daemon_mod.logging, "FileHandler"),
            mock.patch.object(Path, "mkdir"),
        ):
            daemon_mod.main()
        fake.start.assert_called_with(pid_already_claimed=True)

    def test_main_claim_fails(self):
        from clipvault import daemon as daemon_mod

        with (
            mock.patch.object(daemon_mod, "claim_pid_file", return_value=(False, "already")),
            mock.patch.object(daemon_mod.logging, "basicConfig"),
            mock.patch.object(daemon_mod.logging, "FileHandler"),
            mock.patch.object(Path, "mkdir"),
            self.assertRaises(SystemExit) as cm,
        ):
            daemon_mod.main()
        self.assertEqual(cm.exception.code, 3)

    def test_main_init_failure_removes_pid(self):
        from clipvault import daemon as daemon_mod

        with (
            mock.patch.object(daemon_mod, "claim_pid_file", return_value=(True, "ok")),
            mock.patch.object(daemon_mod, "ClipVaultDaemon", side_effect=RuntimeError("init fail")),
            mock.patch.object(daemon_mod, "remove_pid_file") as rem,
            mock.patch.object(daemon_mod.logging, "basicConfig"),
            mock.patch.object(daemon_mod.logging, "FileHandler"),
            mock.patch.object(Path, "mkdir"),
            self.assertRaises(RuntimeError),
        ):
            daemon_mod.main()
        rem.assert_called()

    def test_main_systemexit_passthrough(self):
        from clipvault import daemon as daemon_mod

        fake = mock.Mock()
        fake.start.side_effect = SystemExit(0)
        with (
            mock.patch.object(daemon_mod, "claim_pid_file", return_value=(True, "ok")),
            mock.patch.object(daemon_mod, "ClipVaultDaemon", return_value=fake),
            mock.patch.object(daemon_mod, "remove_pid_file") as rem,
            mock.patch.object(daemon_mod.logging, "basicConfig"),
            mock.patch.object(daemon_mod.logging, "FileHandler"),
            mock.patch.object(Path, "mkdir"),
            self.assertRaises(SystemExit),
        ):
            daemon_mod.main()
        rem.assert_not_called()


if __name__ == "__main__":
    unittest.main()
