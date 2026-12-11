"""Xvfb GTK coverage for clipvault.gui missed handlers (no AI; offline).

Drives real ClipboardHistoryRow / ClipboardHistoryWindow / ClipVaultApp under
X11. Mocks only D-Bus/daemon boundaries (FakeMonitor / FakeDaemon).
"""

from __future__ import annotations

import base64
import json
import os
import struct
import tempfile
import unittest
import uuid
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

import clipvault.lock as lock_module  # noqa: E402
from clipvault.autoclear import AutoClearManager  # noqa: E402
from clipvault.config import RESTORE_NOTICE_KEY, Config, restore_notice_message  # noqa: E402
from clipvault.crypto import CryptoManager  # noqa: E402
from clipvault.gui import (  # noqa: E402
    ClipboardHistoryRow,
    ClipVaultApp,
    _relative_time,
)
from clipvault.lock import LockManager  # noqa: E402
from clipvault.memory_store import MemorySensitiveStore  # noqa: E402
from clipvault.secrets import (  # noqa: E402
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    SecretDetector,
)
from clipvault.storage import ClipboardStorage  # noqa: E402


def _png(width: int = 48, height: int = 24, rgb=(0x20, 0xA0, 0xE0)) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


class FakeMonitor:
    def __init__(self):
        self.last_text = None
        self.last_image = None
        self.paused = False
        self.ingested = []
        self.ingested_images = []

    def set_clipboard_text(self, text: str):
        self.last_text = text

    def set_clipboard_image(self, data: bytes):
        self.last_image = data

    def set_paused(self, paused: bool):
        self.paused = paused

    def ingest_text(self, text: str, password_manager_hint: bool = False):
        self.ingested.append((text, password_manager_hint))
        return True

    def ingest_image_b64(self, b64: str):
        self.ingested_images.append(b64)
        return True


class FakeDaemon:
    def __init__(self, monitor=None, storage=None, memory_store=None, auto_clear=None):
        self.monitor = monitor
        self.storage = storage
        self.memory_store = memory_store
        self.auto_clear = auto_clear
        self.app = None
        self._extension_status = {"needs_relogin": False, "blocked": False, "message": None}
        self.incognito = type("I", (), {"enabled": False})()
        self.enabled_minutes = []
        self.disabled = 0
        self.cleared_texts = []
        self.panicked = 0
        self.captured_text = []
        self.captured_images = []

    def extension_ui_hint(self):
        return dict(self._extension_status)

    def enable_incognito(self, minutes=None):
        self.incognito.enabled = True
        self.enabled_minutes.append(minutes)

    def disable_incognito(self):
        self.incognito.enabled = False
        self.disabled += 1

    def schedule_auto_clear_for_text(self, text: str):
        self.cleared_texts.append(text)

    def panic_wipe(self):
        self.panicked += 1
        return {}

    def _on_text_captured(self, text, password_manager_hint=False):
        self.captured_text.append((text, password_manager_hint))

    def _on_image_captured(self, data, fmt="png"):
        self.captured_images.append((data, fmt))


class FakeAutoClear:
    def __init__(self):
        self.scheduled = []

    def schedule(self, h):
        self.scheduled.append(h)

    def set_timeout(self, secs):
        self.timeout = secs


def _temp_env():
    home = tempfile.mkdtemp(prefix="clipvault-gui-cov-")
    runtime = tempfile.mkdtemp(prefix="clipvault-gui-cov-run-")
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


def _find_buttons(widget):
    found = []
    if isinstance(widget, Gtk.Button):
        found.append(widget)
    child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
    while child is not None:
        found.extend(_find_buttons(child))
        child = child.get_next_sibling()
    return found


def _banner_button(banner):
    """The banner's own action button (Adw.Banner keeps it internal)."""
    buttons = [b for b in _find_buttons(banner) if b.get_label() == banner.get_button_label()]
    assert len(buttons) == 1, buttons
    return buttons[0]


def _find_widget(widget, match):
    if match(widget):
        return widget
    child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
    while child is not None:
        found = _find_widget(child, match)
        if found is not None:
            return found
        child = child.get_next_sibling()
    return None


def _click_gesture(widget):
    """The Gtk.GestureClick attached to ``widget``."""
    controllers = widget.observe_controllers()
    for i in range(controllers.get_n_items()):
        ctl = controllers.get_item(i)
        if isinstance(ctl, Gtk.GestureClick):
            return ctl
    raise AssertionError(f"no GestureClick on {widget}")


class TestGuiCoverage(unittest.TestCase):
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
                raise unittest.SkipTest("EXPLICIT: DISPLAY required for GTK gui coverage")
        except unittest.SkipTest:
            raise
        except Exception as e:
            raise unittest.SkipTest(f"EXPLICIT: DISPLAY required for GTK gui coverage ({e})") from e
        Adw.init()

    def setUp(self):
        self._home, env = _temp_env()
        self._env_patch = mock.patch.dict(os.environ, env, clear=False)
        self._env_patch.start()
        Path(env["XDG_CONFIG_HOME"]).mkdir(parents=True, exist_ok=True)
        Path(env["XDG_DATA_HOME"]).mkdir(parents=True, exist_ok=True)

        crypto = CryptoManager()
        crypto.set_key(crypto.generate_key())
        self.storage = ClipboardStorage(crypto_manager=crypto, max_history=50)
        self.mem = MemorySensitiveStore()
        self.config = Config()
        self.config.set("auto_mask_secrets", True)
        self.config.set("show_everything", False)
        self.config.set("incognito_mode", False)
        self.monitor = FakeMonitor()
        self.detector = SecretDetector()
        self.daemon = FakeDaemon(monitor=self.monitor, storage=self.storage, memory_store=self.mem)
        self.lock = LockManager(config_dir=Path(self._home) / ".config" / "clipvault")
        self.auto_clear = FakeAutoClear()
        self.app = ClipVaultApp(
            storage=self.storage,
            monitor=self.monitor,
            secret_detector=self.detector,
            lock_mgr=self.lock,
            memory_store=self.mem,
            config=self.config,
            auto_clear=self.auto_clear,
            daemon=self.daemon,
        )
        self.daemon.app = self.app
        self.app.props.application_id = (
            f"io.github.khajanchineeraj.ClipVault.GuiCov{uuid.uuid4().hex[:8]}"
        )
        self.assertTrue(self.app.register(None))
        self.app.activate()
        self.win = self.app.window
        self.assertIsNotNone(self.win)
        self._dialogs = []
        self._orig_dialog_present = Adw.MessageDialog.present

        def _track_present(dialog, *a, **k):
            self._dialogs.append(dialog)
            return self._orig_dialog_present(dialog, *a, **k)

        Adw.MessageDialog.present = _track_present
        self._pops = []
        self._orig_pop_popup = Gtk.Popover.popup

        def _track_popup(pop):
            # Do not call real popup() — realizing a Popover without a native
            # parent segfaults under headless Xvfb in some GTK builds.
            self._pops.append(pop)
            return None

        Gtk.Popover.popup = _track_popup

    def tearDown(self):
        Adw.MessageDialog.present = self._orig_dialog_present
        Gtk.Popover.popup = self._orig_pop_popup
        try:
            if self.app.get_is_registered():
                self.app.quit()
        except Exception:
            pass
        self._env_patch.stop()

    def test_locked_window_leaves_editing_keys_to_unlock_entry(self):
        """CV-15: Backspace/Delete/Return must reach the PIN entry, not the history."""
        self.storage.add_text("keep-me-while-locked")
        self.win.refresh_history()
        row = self.win.history_list.get_row_at_index(0)
        self.assertIsNotNone(row)
        self.win.history_list.select_row(row)
        self.lock.enable_lock(use_system_auth=False, pin="9999")
        self.lock.lock()
        self.win._update_lock_visibility()
        self.assertTrue(self.win.unlock_box.get_visible())
        none = Gdk.ModifierType(0)
        for key in (Gdk.KEY_BackSpace, Gdk.KEY_Delete, Gdk.KEY_KP_Delete, Gdk.KEY_Return):
            self.assertFalse(self.win._on_key_pressed(None, key, 0, none), key)
        ctrl = Gdk.ModifierType.CONTROL_MASK
        self.assertFalse(self.win._on_key_pressed(None, Gdk.KEY_p, 0, ctrl))
        texts = [e.get("text") for e in self.storage.get_history()]
        self.assertIn("keep-me-while-locked", texts)

    def test_lockout_disables_entry_and_counts_down(self):
        """CV-15: a lockout disables the PIN entry and shows a live countdown."""
        self.lock.enable_lock(use_system_auth=False, pin="9999")
        self.lock.lock()
        self.win._update_lock_visibility()
        now = 1_000_000.0
        with mock.patch("clipvault.lock.time.time", return_value=now):
            for _ in range(LockManager.MAX_ATTEMPTS):
                self.win.unlock_entry.set_text("0000")
                self.win._on_unlock_activate()
            self.assertFalse(self.win.unlock_entry.get_sensitive())
            self.assertFalse(self.win.unlock_btn.get_sensitive())
            self.assertEqual(self.win.unlock_error.get_label(), self.lock.lockout_message())
            timer = self.win._lockout_timer
            self.assertTrue(timer)
            # Reopening the popup during a lockout keeps the countdown going.
            self.win._update_lock_visibility()
            self.assertFalse(self.win.unlock_entry.get_sensitive())
        with mock.patch("clipvault.lock.time.time", return_value=now + 5):
            self.assertTrue(self.win._on_lockout_tick())
            self.assertIn("0:25", self.win.unlock_error.get_label())
        with mock.patch("clipvault.lock.time.time", return_value=now + 30):
            self.assertFalse(self.win._on_lockout_tick())
        GLib.source_remove(timer)  # the real 1 s source; ticks were driven by hand
        self.assertEqual(self.win._lockout_timer, 0)
        self.assertTrue(self.win.unlock_entry.get_sensitive())
        self.assertTrue(self.win.unlock_btn.get_sensitive())
        self.assertEqual(self.win.unlock_error.get_label(), "")

    def test_backspace_in_search_box_edits_text_not_history(self):
        """CV-15: Backspace in the search box must not remove the selected clip."""
        self.storage.add_text("keep-me-while-searching")
        self.win.refresh_history()
        row = self.win.history_list.get_row_at_index(0)
        self.assertIsNotNone(row)
        self.win.history_list.select_row(row)
        search_text = self.win.search_entry.get_delegate()
        none = Gdk.ModifierType(0)
        with mock.patch.object(self.win, "get_focus", return_value=search_text):
            self.assertFalse(self.win._on_key_pressed(None, Gdk.KEY_BackSpace, 0, none))
        texts = [e.get("text") for e in self.storage.get_history()]
        self.assertIn("keep-me-while-searching", texts)
        # With focus on the list, Backspace still removes the selected clip.
        with mock.patch.object(self.win, "get_focus", return_value=row):
            self.assertTrue(self.win._on_key_pressed(None, Gdk.KEY_BackSpace, 0, none))

    def test_damaged_lock_settings_show_recovery_message(self):
        """CV-15: a damaged lock.json opens on the lock screen with a recovery hint."""
        self.lock.lock_file.write_text("{damaged")
        self.lock._load_config()
        self.win._update_lock_visibility()
        self.assertTrue(self.win.unlock_box.get_visible())
        self.assertEqual(self.win.unlock_error.get_label(), lock_module.DAMAGED_MESSAGE)
        self.win.unlock_entry.set_text("9999")
        self.win._on_unlock_activate()
        self.assertTrue(self.lock.is_locked)
        self.assertEqual(self.win.unlock_error.get_label(), lock_module.DAMAGED_MESSAGE)

    def test_damaged_lock_can_be_turned_off_from_the_lock_screen(self):
        """CV-20: Preferences needs an unlock now, so a damaged lock.json is reset
        from the lock screen; the PIN entry is hidden because no PIN can work."""
        self.lock.lock_file.write_text("{damaged")
        self.lock._load_config()
        self.win._update_lock_visibility()
        self.assertTrue(self.win.reset_lock_btn.get_visible())
        self.assertFalse(self.win.unlock_entry.get_visible())
        self.assertFalse(self.win.unlock_btn.get_visible())
        self.win.reset_lock_btn.emit("clicked")  # window.reset_damaged_lock
        self.assertFalse(self.lock.lock_enabled)
        self.assertFalse(self.lock.config_damaged)
        self.assertFalse(self.win.unlock_box.get_visible())
        self.assertTrue(self.win.main_box.get_visible())
        self.assertFalse(self.win.reset_lock_btn.get_visible())
        self.assertTrue(self.win.unlock_entry.get_visible())

    def test_reset_button_is_hidden_and_inert_for_a_working_lock(self):
        self.lock.enable_lock(use_system_auth=False, pin="2468")
        self.win._update_lock_visibility()
        self.assertTrue(self.win.unlock_box.get_visible())
        self.assertFalse(self.win.reset_lock_btn.get_visible())
        self.assertTrue(self.win.unlock_entry.get_visible())
        self.win._on_reset_damaged_lock()
        self.assertTrue(self.lock.lock_enabled)
        self.assertTrue(self.win.unlock_box.get_visible())

    def test_preferences_do_not_open_while_locked(self):
        """CV-20: while locked, Preferences shows the unlock screen instead."""
        self.lock.enable_lock(use_system_auth=False, pin="2468")
        self.app.prefs_window = None
        self.app.activate_action("preferences", None)
        self.assertIsNone(self.app.prefs_window)
        self.assertTrue(self.win.unlock_box.get_visible())
        self.assertTrue(self.lock.unlock("2468")[0])
        self.app.activate_action("preferences", None)
        self.assertIsNotNone(self.app.prefs_window)
        self.app.prefs_window.destroy()

    def test_preferences_honour_an_overdue_auto_lock(self):
        self.lock.enable_lock(use_system_auth=False, pin="2468")
        self.assertTrue(self.lock.unlock("2468")[0])
        self.lock.auto_lock_minutes = 1
        self.lock.last_unlock_time -= 120
        self.app.prefs_window = None
        self.app.activate_action("preferences", None)
        self.assertIsNone(self.app.prefs_window)
        self.assertTrue(self.lock.is_locked)

    def test_relative_time_branches(self):
        now = datetime.now()
        self.assertIn("s ago", _relative_time((now - timedelta(seconds=12)).isoformat()))
        self.assertIn("m ago", _relative_time((now - timedelta(minutes=5)).isoformat()))
        self.assertIn("h ago", _relative_time((now - timedelta(hours=3)).isoformat()))
        self.assertEqual(
            _relative_time((now - timedelta(days=3)).isoformat()),
            (now - timedelta(days=3)).strftime("%Y-%m-%d"),
        )
        self.assertEqual(_relative_time("not-iso"), "")

    def test_locked_row_and_image_mask_paths(self):
        locked = ClipboardHistoryRow(
            {"id": 1, "type": "text", "text": "x", "timestamp": datetime.now().isoformat()},
            self.storage,
            self.monitor,
            self.detector,
            locked=True,
        )
        self.assertFalse(locked.get_activatable())

        # Non-text / non-image type label
        other = ClipboardHistoryRow(
            {
                "id": 2,
                "type": "application/octet-stream",
                "timestamp": datetime.now().isoformat(),
                "pinned": False,
            },
            self.storage,
            self.monitor,
            self.detector,
        )
        self.assertIsNotNone(other.get_child())

        png = _png()
        # Masked image (auto + marked_sensitive) → placeholder + reveal
        masked_entry = {
            "id": 10,
            "type": "image/png",
            "data": png,
            "timestamp": datetime.now().isoformat(),
            "pinned": False,
            "marked_sensitive": True,
            "mask_override": MASK_OVERRIDE_AUTO,
            "in_memory": False,
        }
        changed = {"n": 0}

        def on_ch(*_a, **_k):
            changed["n"] += 1

        masked = ClipboardHistoryRow(
            masked_entry,
            self.storage,
            self.monitor,
            self.detector,
            enable_masking=True,
            on_changed=on_ch,
        )
        self.assertTrue(masked._image_should_mask())
        self.assertIsNone(masked.thumb_picture)
        placeholder = _find_widget(
            masked, lambda w: isinstance(w, Gtk.Label) and w.get_label() == "••••"
        )
        gesture = _click_gesture(placeholder)
        gesture.emit("pressed", 1, 0.0, 0.0)  # row.image_reveal
        self.assertTrue(masked.revealed)
        self.assertEqual(changed["n"], 1)

        # show_everything / masking off / always_show short-circuit
        self.assertFalse(
            ClipboardHistoryRow(
                dict(masked_entry),
                self.storage,
                self.monitor,
                self.detector,
                show_everything=True,
            )._image_should_mask()
        )
        self.assertFalse(
            ClipboardHistoryRow(
                dict(masked_entry),
                self.storage,
                self.monitor,
                self.detector,
                enable_masking=False,
            )._image_should_mask()
        )
        show_e = dict(masked_entry)
        show_e["mask_override"] = MASK_OVERRIDE_ALWAYS_SHOW
        show_row = ClipboardHistoryRow(show_e, self.storage, self.monitor, self.detector)
        self.assertFalse(show_row._image_should_mask())
        self.assertIsNotNone(show_row.thumb_picture)
        self.assertIsNotNone(show_row.preview_popover)
        # Parent inside the live window before popover hover (needs Gdk surface)
        self.win.history_list.append(show_row)
        self.win.present()
        show_row._on_thumb_hover_enter(None, 0, 0)
        show_row._on_thumb_hover_leave(None)
        # Selection flags path (may no-op if not selected)
        show_row._on_row_state_flags(show_row, 0)
        # Masked hover early-return
        masked._on_thumb_hover_enter(None, 0, 0)
        masked._on_thumb_hover_leave(None)
        masked._on_row_state_flags(masked, 0)

        always_mask = dict(masked_entry)
        always_mask["mask_override"] = MASK_OVERRIDE_ALWAYS_MASK
        am_row = ClipboardHistoryRow(always_mask, self.storage, self.monitor, self.detector)
        self.assertTrue(am_row._image_should_mask())

        # Empty / invalid image data
        empty = dict(masked_entry)
        empty["data"] = b""
        empty["marked_sensitive"] = False
        empty["mask_override"] = MASK_OVERRIDE_ALWAYS_SHOW
        ClipboardHistoryRow(empty, self.storage, self.monitor, self.detector)
        bad = dict(empty)
        bad["data"] = b"not-a-png"
        ClipboardHistoryRow(bad, self.storage, self.monitor, self.detector)

        # Long text truncation + reveal hide path
        long_secret = "ghp_" + ("A" * 80)
        self.storage.add_text(long_secret)
        hist = [e for e in self.storage.get_history() if e.get("text") == long_secret][0]
        row = ClipboardHistoryRow(
            hist, self.storage, self.monitor, self.detector, enable_masking=True
        )
        row._on_reveal_clicked(None, 1, 0, 0)
        self.assertTrue(row.revealed)
        row._on_reveal_clicked(None, 1, 0, 0)
        self.assertFalse(row.revealed)

        # Unmasked long text hits preview truncation (line ~119)
        long_plain = "plain-visible-" + ("Z" * 120)
        self.storage.add_text(long_plain)
        plain_e = [e for e in self.storage.get_history() if e.get("text") == long_plain][0]
        ClipboardHistoryRow(plain_e, self.storage, self.monitor, self.detector, enable_masking=True)

        # Memory mask override without store → early return
        mem_e = {
            "id": "mem-x",
            "type": "text",
            "text": "plain",
            "timestamp": datetime.now().isoformat(),
            "in_memory": True,
            "mask_override": MASK_OVERRIDE_AUTO,
            "marked_sensitive": False,
        }
        orphan = ClipboardHistoryRow(
            mem_e, self.storage, self.monitor, self.detector, memory_store=None
        )
        if orphan.sens_btn:
            orphan._on_mask_override_clicked(orphan.sens_btn)

        # Disk pin + delete handlers
        disk_id = plain_e["id"]
        disk_row = ClipboardHistoryRow(
            plain_e, self.storage, self.monitor, self.detector, on_changed=lambda *a, **k: None
        )
        disk_row._on_pin_clicked(None)
        disk_row._on_delete_clicked(None)
        self.assertIsNone(self.storage.get_entry(disk_id))

        # Selected-row popover path (line ~309)
        self.win.history_list.select_row(show_row)
        show_row._on_row_state_flags(show_row, 0)

    def test_config_restore_banner(self):
        """A damaged settings file is restored, the window says so, OK hides it."""
        self.config.set("max_history", 42)
        self.config.config_path.write_text("{damaged", encoding="utf-8")
        self.win._update_lock_visibility()  # reloads config, as opening the popup does
        self.assertEqual(self.config.max_history, 42)
        banner = self.win._restore_banner
        self.assertTrue(banner.get_revealed())
        self.assertIn("restored the settings saved on", banner.get_title())
        # Press the banner's own OK button through GTK.
        self.assertEqual(banner.get_button_label(), "OK")
        # Another process restores again while this banner is up: OK keeps
        # that newer notice and shows it, instead of hiding it unseen.
        newer = {"restored_from": "2026-12-06T10:00:00+05:30", "id": "later-restore"}
        on_disk = json.loads(self.config.config_path.read_text(encoding="utf-8"))
        on_disk[RESTORE_NOTICE_KEY] = newer
        self.config.config_path.write_text(json.dumps(on_disk), encoding="utf-8")
        _banner_button(banner).emit("clicked")  # banner.config_restore_ok
        self.assertTrue(banner.get_revealed())
        self.assertEqual(banner.get_title(), restore_notice_message(newer))
        _banner_button(banner).emit("clicked")
        self.assertFalse(banner.get_revealed())
        self.assertIsNone(Config().get(RESTORE_NOTICE_KEY))
        self.win._update_restore_banner()
        self.assertFalse(banner.get_revealed())
        # No config: stays hidden.
        cfg, self.win.config = self.win.config, None
        self.win._update_restore_banner()
        self.win._on_restore_banner_dismiss()
        self.win.config = cfg
        self.assertFalse(banner.get_revealed())

    def test_restore_banner_appears_on_background_refreshes(self):
        """A history or tray refresh that restores damaged settings shows the
        banner in the open window at once, not only on the next open."""
        banner = self.win._restore_banner
        self.config.set("max_history", 42)
        for refresh in (self.win.refresh_history, self.app.refresh_tray_recent):
            with self.subTest(refresh=refresh.__name__):
                self.config.set(RESTORE_NOTICE_KEY, None)
                self.win._update_restore_banner()
                self.assertFalse(banner.get_revealed())
                self.config.config_path.write_text("{damaged", encoding="utf-8")
                refresh()
                self.assertTrue(banner.get_revealed())
                self.assertEqual(self.config.max_history, 42)

    def test_old_extensions_banner_dismissal_does_not_hide_corrected_banner(self):
        # CV-8: the old banner pointed to a Settings page Ubuntu lacks. A user who
        # dismissed it must still see the corrected guidance once.
        self.config.set("extensions_disabled_banner_dismissed", True)
        self.daemon._extension_status = {
            "blocked": True,
            "needs_relogin": False,
            "message": "Extensions disabled",
        }
        self.win._update_extension_banner()
        self.assertTrue(self.win._ext_banner.get_revealed())

    def test_extension_banner_and_incognito_popover(self):
        # Blocked banner + dismiss
        self.daemon._extension_status = {
            "blocked": True,
            "needs_relogin": False,
            "message": "Extensions disabled",
        }
        self.win._update_extension_banner()
        self.assertTrue(self.win._ext_banner.get_revealed())
        _banner_button(self.win._ext_banner).emit("clicked")  # banner.extension_dismiss
        self.assertTrue(self.config.get("extensions_disabled_banner_dismissed_v2"))
        self.win._update_extension_banner()
        self.assertFalse(self.win._ext_banner.get_revealed())

        # Relogin banner
        self.config.set("extensions_disabled_banner_dismissed_v2", False)
        self.daemon._extension_status = {
            "blocked": False,
            "needs_relogin": True,
            "message": "Please re-login",
        }
        self.win._update_extension_banner()
        self.assertTrue(self.win._ext_banner.get_revealed())
        _banner_button(self.win._ext_banner).emit("clicked")
        self.assertTrue(self.config.get("relogin_banner_dismissed"))
        self.win._update_extension_banner()
        self.assertFalse(self.win._ext_banner.get_revealed())

        # Message present but neither blocked nor needs_relogin → final else
        self.config.set("relogin_banner_dismissed", False)
        self.daemon._extension_status = {
            "blocked": False,
            "needs_relogin": False,
            "message": "Informational only",
        }
        self.win._update_extension_banner()
        self.assertFalse(self.win._ext_banner.get_revealed())

        # No message / no daemon / no config dismiss early-return
        self.daemon._extension_status = {"message": None}
        self.win._update_extension_banner()
        self.win.daemon = None
        self.win._on_ext_banner_dismiss()
        cfg = self.win.config
        self.win.config = None
        self.win._on_ext_banner_dismiss()
        self.win.config = cfg
        self.win.daemon = self.daemon
        # Missing banner attr early-return
        banner = self.win._ext_banner
        del self.win._ext_banner
        self.win._update_extension_banner()
        self.win._ext_banner = banner

        # Unlock with no lock manager
        self.win.lock_mgr = None
        self.win._on_unlock_activate()
        self.win.lock_mgr = self.lock

        # Incognito enable via popover (daemon path)
        self._pops.clear()
        self.win.incognito_switch.set_active(False)
        self.win._choose_incognito_duration()
        self.assertTrue(self._pops)
        pop = self._pops[-1]
        labels = {b.get_label(): b for b in _find_buttons(pop.get_child())}
        labels["15 minutes"].emit("clicked")  # window.incognito_duration
        self.assertEqual(self.daemon.enabled_minutes[-1], 15)

        # Cancel path (no daemon → config/monitor)
        self.win.daemon = None
        self._pops.clear()
        self.win._choose_incognito_duration()
        labels = {b.get_label(): b for b in _find_buttons(self._pops[-1].get_child())}
        labels["Cancel"].emit("clicked")  # window.incognito_cancel
        self.assertFalse(self.win.incognito_switch.get_active())

        # Until-off without daemon
        self._pops.clear()
        self.win._choose_incognito_duration()
        labels = {b.get_label(): b for b in _find_buttons(self._pops[-1].get_child())}
        labels["Until I turn it off"].emit("clicked")
        self.assertTrue(self.config.incognito_mode)
        self.assertTrue(self.monitor.paused)

        # Disable via switch (daemon path restored)
        self.win.daemon = self.daemon
        self.daemon.incognito.enabled = True
        self.win.incognito_switch.set_active(True)
        self.win._on_incognito_toggled(self.win.incognito_switch, None)
        # toggled with active True opens duration — force disable path:
        self.win.incognito_switch.set_active(False)
        self.assertGreaterEqual(self.daemon.disabled, 1)

        self.win.update_incognito_ui({"enabled": True, "label": "4m left"})
        self.assertTrue(self.win.incognito_remaining.get_visible())
        self.win.update_incognito_ui({"enabled": False, "label": ""})
        self.win.update_clear_countdown(9)
        self.assertIn("9s", self.win.clear_hint.get_label())
        self.win.update_clear_countdown(0)

    def test_filters_empty_states_and_pin_persist(self):
        # Empty history messages
        self.win.refresh_history()
        self.config.set("incognito_mode", True)
        self.win.refresh_history()
        self.config.set("incognito_mode", False)
        self.win._filter_buttons["images"].set_active(True)
        self.win.refresh_history()
        self.win._filter_buttons["all"].set_active(True)

        # Deactivate current filter keeps it on
        self.win.active_filter = "all"
        self.win._filter_buttons["all"].set_active(False)
        self.assertTrue(self.win._filter_buttons["all"].get_active())

        # Populate text / image / pinned / memory for filters
        self.storage.add_text("filter-text-item")
        self.storage.add_image(_png())
        # ensure a text id for pin
        texts = [e for e in self.storage.get_history() if e["type"] == "text"]
        self.assertTrue(texts)
        pinned_id = texts[0]["id"]
        self.assertTrue(self.storage.toggle_pin(pinned_id))
        pinned_entry = self.storage.get_entry(pinned_id)
        self.assertIsNotNone(pinned_entry)
        self.assertTrue(pinned_entry.get("pinned"))
        secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ99"
        mem_entry = self.mem.add_text(secret, AutoClearManager.hash_text(secret))
        self.win.refresh_history()

        self.win._filter_buttons["text"].set_active(True)
        self.win.refresh_history()
        self.assertEqual(self.win.active_filter, "text")
        self.win._filter_buttons["images"].set_active(True)
        self.win.refresh_history()
        self.assertEqual(self.win.active_filter, "images")
        self.win._filter_buttons["pinned"].set_active(True)
        self.win.refresh_history()
        self.assertEqual(self.win.active_filter, "pinned")
        self.win._filter_buttons["all"].set_active(True)
        self.assertEqual(self.win.active_filter, "all")
        # Memory search miss → continue; keep a live memory item
        self.mem.add_text("memory-search-miss", AutoClearManager.hash_text("memory-search-miss"))
        self.win.search_entry.set_text("no-such-memory-match")
        self.win.refresh_history()
        # Disk text that slipped past storage search → pass branch (~821)
        with mock.patch.object(
            self.storage,
            "get_history",
            return_value=[
                {
                    "id": 4242,
                    "type": "text",
                    "text": "unrelated-disk",
                    "timestamp": datetime.now().isoformat(),
                    "pinned": False,
                    "marked_sensitive": False,
                    "mask_override": MASK_OVERRIDE_AUTO,
                }
            ],
        ):
            self.win.refresh_history()
        self.win.search_entry.set_text("")
        self.win.refresh_history()

        # Pin memory → confirm dialog → pin response
        self._dialogs.clear()
        self.win._on_row_changed("pin-memory", {"id": mem_entry.id})
        self.assertTrue(self._dialogs)
        self._dialogs[-1].emit("response", "pin")  # dialog.persist_sensitive_confirm
        self.assertIsNone(self.mem.get(mem_entry.id))

        # Pin confirm when entry already gone
        self._dialogs.clear()
        self.win._on_row_changed("pin-memory", {"id": "mem-missing"})
        self._dialogs[-1].emit("response", "pin")

        # Clear history dialog confirm
        self._dialogs.clear()
        self.win._on_clear_clicked(None)
        self._dialogs[-1].emit("response", "clear")  # dialog.clear_confirm

        # Escape action + Enter paste on selected row
        self.storage.add_text("paste-me-please")
        self.win.refresh_history()
        row = self.win.history_list.get_row_at_index(0)
        if row is not None:
            self.win.history_list.select_row(row)
        self.assertTrue(self.win._on_escape_action(None, None))
        self.win.set_visible(True)
        row = self.win.history_list.get_row_at_index(0)
        if row is not None:
            self.win.history_list.select_row(row)
            self.assertTrue(self.win._on_key_pressed(None, Gdk.KEY_Return, 0, Gdk.ModifierType(0)))
        self.win.history_list.unselect_all()
        self.assertTrue(self.win._on_key_pressed(None, Gdk.KEY_KP_Enter, 0, Gdk.ModifierType(0)))
        # Unhandled key → return False
        self.assertFalse(self.win._on_key_pressed(None, Gdk.KEY_a, 0, Gdk.ModifierType(0)))

        # Image activate + auto_clear / daemon schedule
        img_entries = [
            e for e in self.storage.get_history() if str(e.get("type", "")).startswith("image")
        ]
        if not img_entries:
            self.storage.add_image(_png())
            img_entries = [
                e for e in self.storage.get_history() if str(e.get("type", "")).startswith("image")
            ]
        img_row = ClipboardHistoryRow(
            img_entries[0], self.storage, self.monitor, self.detector, memory_store=self.mem
        )
        self.win._on_row_activated(self.win.history_list, img_row)
        self.assertIsNotNone(self.monitor.last_image)

        sens = "password=SuperSecretValue99"
        self.storage.add_text(sens)
        se = [e for e in self.storage.get_history() if e.get("text") == sens][0]
        se["marked_sensitive"] = True
        srow = ClipboardHistoryRow(se, self.storage, self.monitor, self.detector)
        self.win._on_row_activated(self.win.history_list, srow)
        self.assertIn(sens, self.daemon.cleared_texts)

        # Without daemon → auto_clear path
        self.win.daemon = None
        self.win._on_row_activated(self.win.history_list, srow)
        self.assertTrue(self.auto_clear.scheduled)
        self.win.daemon = self.daemon

        # Unlock failure
        self.lock.enable_lock(use_system_auth=False, pin="9999")
        self.lock.lock()
        self.win.lock_mgr = self.lock
        self.win._update_lock_visibility()
        self.win.unlock_entry.set_text("0000")
        self.win._on_unlock_activate()
        self.assertTrue(self.win.unlock_error.get_label())

        # Locked refresh early-return — history list stays empty / locked UI
        self.win.refresh_history()
        self.assertTrue(self.lock.is_locked)
        self.assertTrue(self.win.unlock_box.get_visible() or self.win.unlock_entry.get_visible())

        # Non-entry row activation — must not paste / clear
        before_text = self.monitor.last_text
        plain = Gtk.ListBoxRow()
        self.win._on_row_activated(self.win.history_list, plain)
        self.assertEqual(self.monitor.last_text, before_text)

    def test_lock_and_unlock_rebuild_the_tray_recent_action(self):
        """CV-25: the app's own lock listener empties the tray on lock, refills on unlock."""
        import json

        def drain():
            # Bounded: GTK can keep sources pending, so never loop until empty.
            ctx = GLib.MainContext.default()
            for _ in range(200):
                if not ctx.pending():
                    break
                ctx.iteration(False)

        def tray_state():
            drain()
            return json.loads(self.app._tray_recent.get_state().get_string())

        self.storage.add_text("tray-visible-before-lock")
        self.lock.enable_lock(use_system_auth=False, pin="9999")
        self.lock.unlock("9999")
        self.app.refresh_tray_recent()
        self.assertEqual([i["label"] for i in tray_state()["items"]], ["tray-visible-before-lock"])

        self.lock.lock()
        locked = tray_state()
        self.assertTrue(locked["locked"])
        self.assertEqual(locked["items"], [])

        self.lock.unlock("9999")
        unlocked = tray_state()
        self.assertFalse(unlocked["locked"])
        self.assertEqual([i["label"] for i in unlocked["items"]], ["tray-visible-before-lock"])

    def test_paste_recent_while_locked_does_not_touch_the_clipboard(self):
        """CV-25: a tray paste while locked shows the unlock screen instead."""
        self.storage.add_text("locked-paste-target")
        disk = self.storage.get_history(limit=1)[0]
        self.lock.enable_lock(use_system_auth=False, pin="9999")
        self.app.lock_mgr = self.lock
        before = self.monitor.last_text
        self.app.activate_action("paste-recent", GLib.Variant.new_string(f"d:{disk['id']}"))
        self.assertEqual(self.monitor.last_text, before)
        self.assertTrue(self.app.window.unlock_box.get_visible())

    def test_app_actions_paste_capture_panic(self):
        self.storage.add_text("disk-paste-target")
        disk = self.storage.get_history(limit=1)[0]
        self.app.activate_action("paste-recent", GLib.Variant.new_string(f"d:{disk['id']}"))
        self.assertEqual(self.monitor.last_text, disk["text"])

        # bad disk ref / empty / None
        self.app._on_paste_recent(None, None)
        self.app.activate_action("paste-recent", GLib.Variant.new_string(""))
        self.app.activate_action("paste-recent", GLib.Variant.new_string("d:notint"))
        self.app.activate_action("paste-recent", GLib.Variant.new_string("d:999999"))

        mem = self.mem.add_text("mem-paste", AutoClearManager.hash_text("mem-paste"))
        self.app.activate_action("paste-recent", GLib.Variant.new_string(f"m:{mem.id}"))
        self.assertEqual(self.monitor.last_text, "mem-paste")

        self.storage.add_image(_png())
        img = [e for e in self.storage.get_history() if str(e.get("type", "")).startswith("image")][
            0
        ]
        self.app.activate_action("paste-recent", GLib.Variant.new_string(f"d:{img['id']}"))
        self.assertIsNotNone(self.monitor.last_image)

        # Sensitive paste schedules clear
        secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
        self.storage.add_text(secret)
        sid = [e for e in self.storage.get_history() if e.get("text") == secret][0]["id"]
        self.app.activate_action("paste-recent", GLib.Variant.new_string(f"d:{sid}"))
        self.assertTrue(self.daemon.cleared_texts)

        # Preferences / clear / toggle-incognito / about / show / quit paths
        self.app.activate_action("preferences", None)
        self.assertIsNotNone(self.app.prefs_window)
        self.app.activate_action("clear-history", None)
        self.daemon.incognito.enabled = False
        self.app.activate_action("toggle-incognito", None)
        self.assertTrue(self.daemon.incognito.enabled)
        self.app.activate_action("toggle-incognito", None)
        self.assertFalse(self.daemon.incognito.enabled)
        # No daemon → early return
        self.app.daemon = None
        self.app.activate_action("toggle-incognito", None)
        self.app.daemon = self.daemon
        self.app.set_incognito_info_state("3m")
        self.app.activate_action("about", None)
        self.app.activate_action("show", None)
        self.win.set_visible(True)
        self.app.activate_action("toggle", None)
        self.assertFalse(self.win.get_visible())
        self.app.activate_action("toggle", None)

        # Capture text / secret / image via monitor ingest
        self.app.activate_action("capture-text", GLib.Variant.new_string("captured"))
        self.assertEqual(self.monitor.ingested[-1], ("captured", False))
        self.app.activate_action("capture-text-secret", GLib.Variant.new_string("secret-captured"))
        self.assertEqual(self.monitor.ingested[-1], ("secret-captured", True))
        b64 = base64.b64encode(_png()).decode("ascii")
        self.app.activate_action("capture-image", GLib.Variant.new_string(b64))
        self.assertTrue(self.monitor.ingested_images)

        # Fallback when monitor has no ingest_* (daemon._on_*)
        self.daemon.monitor = object()
        self.app._on_capture_text(None, GLib.Variant.new_string("fb-text"))
        self.app._on_capture_text_secret(None, GLib.Variant.new_string("fb-secret"))
        self.app._on_capture_image(None, GLib.Variant.new_string(b64))
        self.assertTrue(self.daemon.captured_text)
        self.assertTrue(self.daemon.captured_images)
        self.app._on_capture_text(None, None)
        self.app._on_capture_text(None, GLib.Variant.new_string(""))
        self.app._on_capture_image(None, None)
        self.app._on_capture_image(None, GLib.Variant.new_string(""))
        self.app._on_capture_image(None, GLib.Variant.new_string("!!!not-b64!!!"))

        # Panic dialog confirm
        self._dialogs.clear()
        self.app.activate_action("panic", None)
        self.assertTrue(self._dialogs)
        self._dialogs[-1].emit("response", "wipe")  # dialog.panic_confirm
        self.assertEqual(self.daemon.panicked, 1)

        # command_line show path
        class _CL:
            def get_arguments(self):
                return ["clipvault", "--show"]

        self.assertEqual(self.app.do_command_line(_CL()), 0)

        class _CLBad:
            def get_arguments(self):
                raise RuntimeError("no argv")

        self.assertEqual(self.app.do_command_line(_CLBad()), 0)

        # refresh_tray_recent error path
        with mock.patch(
            "clipvault.tray_recent.build_tray_recent_payload", side_effect=RuntimeError("x")
        ):
            self.app.refresh_tray_recent()

        # icon theme failure on activate
        with mock.patch("clipvault.gui.install_icon_theme", side_effect=RuntimeError("no icons")):
            self.app.do_activate()

        # quit
        self.app.activate_action("quit", None)


if __name__ == "__main__":
    unittest.main()
