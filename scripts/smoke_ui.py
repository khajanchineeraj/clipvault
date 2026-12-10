#!/usr/bin/env python3
"""Exercise real GTK4/Adw UI paths under Xvfb (no mocks of GI APIs).

Constructs the history window (unlock + main), preferences, about dialog,
and MessageDialog paths. Uses a temporary HOME so it does not touch the
caller's real keyring/history. Exits non-zero on any traceback.
"""

from __future__ import annotations

# ACTION_MARKERS claimed only for controls this smoke actually activates.
# Inventory: tests/ui_actions.yaml → menu.preferences / menu.about
ACTION_MARKERS = (
    "preferences",
    "about",
)


import os
import sys
import tempfile
import traceback


def main() -> int:
    home = tempfile.mkdtemp(prefix="clipvault-ui-")
    runtime = tempfile.mkdtemp(prefix="clipvault-ui-run-")
    os.chmod(runtime, 0o700)
    os.environ["HOME"] = home
    os.environ["XDG_RUNTIME_DIR"] = runtime
    os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
    os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")
    os.environ.setdefault("GDK_BACKEND", "x11")
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, GLib, Gtk, Pango

    # Contract checks that previously shipped broken
    from gi.repository import GLib as GLibMod

    assert not hasattr(GLibMod, "getpid"), "GLib.getpid must not be used"
    assert hasattr(Gtk.Window, "set_hide_on_close")
    assert Pango.EllipsizeMode.END

    from clipvault.config import Config
    from clipvault.crypto import CryptoManager
    from clipvault.gui import ClipVaultApp
    from clipvault.lock import LockManager
    from clipvault.memory_store import MemorySensitiveStore
    from clipvault.paths import claim_pid_file, remove_pid_file, write_pid_file
    from clipvault.preferences import PreferencesWindow
    from clipvault.secrets import SecretDetector
    from clipvault.storage import ClipboardStorage

    class FakeMonitor:
        def __init__(self):
            self.last_text = None

        def set_clipboard_text(self, text: str):
            self.last_text = text

        def set_clipboard_image(self, data: bytes):
            pass

        def set_paused(self, paused: bool):
            pass

        def start(self):
            pass

        def stop(self):
            pass

    # PID helpers (real filesystem)
    ok, msg = claim_pid_file()
    assert ok, msg
    remove_pid_file()
    p = write_pid_file()
    assert p.exists() and oct(p.stat().st_mode & 0o777) == "0o600"
    remove_pid_file()

    crypto = CryptoManager()
    key = crypto.generate_key()
    crypto.set_key(key)
    storage = ClipboardStorage(crypto_manager=crypto, max_history=50)
    storage.add_text("smoke-test-entry")
    storage.add_text("line1\nline2\nline3")

    config = Config()
    lock_mgr = LockManager()
    # Enable lock so the unlock view and the locked-key check are exercised;
    # a failure here (e.g. PIN hashing) must fail the smoke.
    lock_mgr.enable_lock(use_system_auth=False, pin="1234")
    lock_mgr.lock()
    assert lock_mgr.is_locked, "smoke lock setup failed"

    monitor = FakeMonitor()
    detector = SecretDetector()
    memory = MemorySensitiveStore()

    errors: list[str] = []

    def fail(exc: BaseException):
        errors.append("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))

    app = ClipVaultApp(
        storage=storage,
        monitor=monitor,
        secret_detector=detector,
        lock_mgr=lock_mgr,
        memory_store=memory,
        config=config,
        auto_clear=None,
        daemon=None,
    )
    # Unique id so we don't collide with a live daemon in the same session
    app.props.application_id = "io.github.khajanchineeraj.ClipVault.SmokeUI"
    app.hold()

    def step_build():
        try:
            app.activate()
            win = app.window
            assert win is not None
            assert bool(win.get_property("hide-on-close")) is True
            win.present()
            # Toggle lock views if available
            win._update_lock_visibility()
            win.refresh_history()
            # Locked: Preferences must not open; the unlock screen shows (CV-20).
            # It opens after the unlock in step_dialogs.
            app.activate_action("preferences", None)
            assert getattr(app, "prefs_window", None) is None, "preferences opened while locked"
            assert win.unlock_box.get_visible(), "locked preferences did not show unlock"
            # About (menu.about)
            before = set(Gtk.Window.list_toplevels())
            app.activate_action("about", None)  # about
            opened = [
                w
                for w in Gtk.Window.list_toplevels()
                if w not in before and isinstance(w, Adw.AboutWindow)
            ]
            assert opened, "about action opened no About window"
            # Hide (must not shut down app)
            win.set_visible(False)
            assert app.get_is_registered()
            GLib.timeout_add(200, step_dialogs)
        except Exception as e:
            fail(e)
            app.quit()
        return False

    def step_dialogs():
        try:
            dialog = Adw.MessageDialog.new(app.window)
            dialog.set_heading("Smoke")
            dialog.set_body("ok")
            dialog.add_response("ok", "OK")
            dialog.present()
            dialog.close()
            # Esc / toggle hide paths
            if app.window:
                app.window.set_visible(True)
                app.activate_action("toggle", None)
                assert app.window.get_visible() is False
                # show action (CLI `clipvault show` / shortcut) presents the window
                app.activate_action("show", None)  # show
                assert app.window.get_visible() is True, "show action did not present"
                # Escape shortcut action hides the popup
                app.window._on_escape_action(None, None)  # escape
                assert app.window.get_visible() is False, "escape action did not hide"
                # Synthetic Escape (CAPTURE controller / ShortcutController)
                app.window.set_visible(True)
                app.window.present()
                # Focus search so Esc would previously be swallowed by SearchEntry
                if hasattr(app.window, "search_entry"):
                    app.window.search_entry.grab_focus()
                    app.window.search_entry.set_text("query")
                handled = app.window._on_key_pressed(None, Gdk.KEY_Escape, 9, Gdk.ModifierType(0))
                assert handled is True
                assert app.window.get_visible() is False, "Esc must hide popup"
                assert app.get_is_registered(), "daemon app must keep running after Esc"
                # Locked: shortcuts leave keys to the PIN entry (CV-15); then unlock.
                app.window.set_visible(True)
                assert lock_mgr.is_locked, "smoke expected the window to start locked"
                ctrl = Gdk.ModifierType.CONTROL_MASK
                assert app.window._on_key_pressed(None, Gdk.KEY_p, 0, ctrl) is False
                assert lock_mgr.unlock("1234")[0], "smoke PIN did not unlock"
                app.window._update_lock_visibility()
                # Preferences (menu.preferences): once unlocked, the action opens it.
                app.activate_action("preferences", None)  # preferences
                prefs = getattr(app, "prefs_window", None)
                assert isinstance(prefs, PreferencesWindow), "preferences action opened no window"
                prefs.close()
                # Documented shortcuts still wired (Ctrl+P / Delete / Enter return True)
                app.window.refresh_history()
                row = app.window.history_list.get_row_at_index(0)
                if row is not None:
                    app.window.history_list.select_row(row)
                assert (
                    app.window._on_key_pressed(None, Gdk.KEY_p, 0, Gdk.ModifierType.CONTROL_MASK)
                    is True
                )
                assert (
                    app.window._on_key_pressed(None, Gdk.KEY_Delete, 0, Gdk.ModifierType(0)) is True
                )
            print("UI smoke OK", flush=True)
        except Exception as e:
            fail(e)
        finally:
            app.release()
            app.quit()
        return False

    GLib.idle_add(step_build)
    # Hard timeout
    GLib.timeout_add_seconds(15, lambda: (app.quit(), False)[1])
    app.run(None)

    if errors:
        print("UI smoke FAILED:", file=sys.stderr)
        for e in errors:
            print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # Allow running under xvfb-run from CI or smoke_daemon.sh
    raise SystemExit(main())
