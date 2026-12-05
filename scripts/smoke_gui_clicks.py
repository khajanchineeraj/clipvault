#!/usr/bin/env python3
"""Xvfb GUI click smoke: eye/mask, search, pin, delete — disk and memory-only.

Exercises real Gtk.Button.clicked() on ClipboardHistoryRow under X11.
Exit non-zero on failure. Intended for ``xvfb-run -a``.

Inventory markers (tests/ui_actions.yaml click_test)::
  mask_override, pin, pin_memory, delete, reveal_text, activate_paste, search,
  clear_history, filter_chips, incognito, unlock, shortcut_pin, shortcut_delete,
  mask_presentation
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback

# Referenced by scripts/check_ui_action_inventory.py
ACTION_MARKERS = (
    "mask_override",
    "pin",
    "pin_memory",
    "delete",
    "reveal_text",
    "activate_paste",
    "search",
    "clear_history",
    "filter_chips",
    "incognito",
    "unlock",
    "shortcut_pin",
    "shortcut_delete",
    "mask_presentation",
)


def main() -> int:
    home = tempfile.mkdtemp(prefix="clipvault-clicks-")
    runtime = tempfile.mkdtemp(prefix="clipvault-clicks-run-")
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
    from gi.repository import Adw, GLib, Gtk

    from clipvault.autoclear import AutoClearManager
    from clipvault.config import Config
    from clipvault.crypto import CryptoManager
    from clipvault.gui import ClipboardHistoryRow, ClipboardHistoryWindow, ClipVaultApp
    from clipvault.memory_store import MemorySensitiveStore
    from clipvault.secrets import (
        MASK_OVERRIDE_ALWAYS_MASK,
        MASK_OVERRIDE_ALWAYS_SHOW,
        MASK_OVERRIDE_AUTO,
        SecretDetector,
    )
    from clipvault.storage import ClipboardStorage

    class FakeMonitor:
        pasted: list[str] = []

        def set_clipboard_text(self, text: str):
            self.pasted.append(text)

        def set_clipboard_image(self, data: bytes):
            pass

        paused = False

        def set_paused(self, paused: bool):
            self.paused = paused

        def start(self):
            pass

        def stop(self):
            pass

    errors: list[str] = []

    def fail(msg: str):
        errors.append(msg)

    crypto = CryptoManager()
    crypto.set_key(crypto.generate_key())
    storage = ClipboardStorage(crypto_manager=crypto, max_history=50)
    if not storage.add_text("plain-disk-item"):
        fail("failed to add disk item")
        return 1
    disk_id = storage.get_history(limit=1)[0]["id"]
    secret = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ12"
    mem = MemorySensitiveStore()
    mem_entry = mem.add_text(secret, AutoClearManager.hash_text(secret))
    config = Config()
    config.set("show_everything", False)
    config.set("auto_mask_secrets", True)
    detector = SecretDetector()
    monitor = FakeMonitor()

    app = ClipVaultApp(
        storage=storage,
        monitor=monitor,
        secret_detector=detector,
        lock_mgr=None,
        memory_store=mem,
        config=config,
        auto_clear=None,
        daemon=None,
    )
    app.props.application_id = "io.github.khajanchineeraj.ClipVault.SmokeClicks"
    # GTK 4 requires the application to be registered before a window is added.
    if not app.register(None):
        fail("failed to register smoke application")
        return 1
    app.hold()

    completed = False

    def step():
        try:
            win = ClipboardHistoryWindow(
                app,
                storage,
                monitor,
                detector,
                None,
                mem,
                config,
                None,
                None,
            )
            win.present()
            win.refresh_history()

            # Locate memory row + disk row
            mem_row = disk_row = None
            child = win.history_list.get_first_child()
            while child is not None:
                if isinstance(child, ClipboardHistoryRow):
                    eid = child.entry.get("id")
                    if eid == mem_entry.id:
                        mem_row = child
                    elif eid == disk_id:
                        disk_row = child
                child = child.get_next_sibling()

            if mem_row is None or disk_row is None:
                fail(f"rows missing mem={mem_row} disk={disk_row}")
                return

            # Eye click on memory-only must persist across refresh
            assert mem_row.sens_btn is not None
            tip0 = mem_row.sens_btn.get_tooltip_text() or ""
            if "Auto-hidden" not in tip0 and "Auto" not in tip0:
                fail(f"expected Auto tooltip for masked secret, got {tip0!r}")
            mem_row.sens_btn.emit("clicked")  # mask_override
            # Handler calls on_changed → refresh; re-find row
            win.refresh_history()
            child = win.history_list.get_first_child()
            mem_row = None
            while child is not None:
                if isinstance(child, ClipboardHistoryRow) and child.entry.get("id") == mem_entry.id:
                    mem_row = child
                    break
                child = child.get_next_sibling()
            if mem_row is None:
                fail("memory row vanished after eye click")
                return
            if mem.get(mem_entry.id)["mask_override"] != MASK_OVERRIDE_ALWAYS_MASK:
                fail(
                    f"memory mask_override not persisted: {mem.get(mem_entry.id)['mask_override']}"
                )
            if mem_row.entry.get("mask_override") != MASK_OVERRIDE_ALWAYS_MASK:
                fail("refreshed row did not show always_mask")

            # Disk eye cycle
            assert disk_row.sens_btn is not None
            disk_row = None
            child = win.history_list.get_first_child()
            while child is not None:
                if isinstance(child, ClipboardHistoryRow) and child.entry.get("id") == disk_id:
                    disk_row = child
                    break
                child = child.get_next_sibling()
            assert disk_row is not None and disk_row.sens_btn is not None
            disk_row.sens_btn.emit("clicked")
            win.refresh_history()
            hist = {e["id"]: e for e in storage.get_history()}
            if hist[disk_id]["mask_override"] != MASK_OVERRIDE_ALWAYS_MASK:
                fail(f"disk mask not persisted: {hist[disk_id]['mask_override']}")

            # Search filter
            win.search_entry.set_text("plain-disk")  # search
            win.refresh_history()
            visible = 0
            child = win.history_list.get_first_child()
            while child is not None:
                if isinstance(child, ClipboardHistoryRow):
                    visible += 1
                child = child.get_next_sibling()
            if visible != 1:
                fail(f"search should leave 1 row, got {visible}")

            win.search_entry.set_text("")
            win.refresh_history()

            # Delete memory-only via button
            child = win.history_list.get_first_child()
            mem_row = None
            while child is not None:
                if isinstance(child, ClipboardHistoryRow) and child.entry.get("id") == mem_entry.id:
                    mem_row = child
                    break
                child = child.get_next_sibling()
            assert mem_row is not None
            mem_row.del_btn.emit("clicked")  # delete
            if mem.get(mem_entry.id) is not None:
                fail("memory delete via button did not remove store entry")

            # Pin disk item (marker: pin)
            child = win.history_list.get_first_child()
            disk_row = None
            while child is not None:
                if isinstance(child, ClipboardHistoryRow) and child.entry.get("id") == disk_id:
                    disk_row = child
                    break
                child = child.get_next_sibling()
            assert disk_row is not None
            disk_row.pin_btn.emit("clicked")  # pin
            hist = {e["id"]: e for e in storage.get_history()}
            if not hist[disk_id].get("pinned"):
                fail("disk pin click did not persist")

            # Re-add memory item for pin_memory path
            mem2 = mem.add_text(secret + "x", AutoClearManager.hash_text(secret + "x"))
            win.refresh_history()
            saw_pin_memory = {"ok": False}

            def _capture(action=None, entry=None):
                if action == "pin-memory":
                    saw_pin_memory["ok"] = True
                    return
                win.refresh_history()

            child = win.history_list.get_first_child()
            while child is not None:
                if isinstance(child, ClipboardHistoryRow) and child.entry.get("id") == mem2.id:
                    child.on_changed = _capture
                    child.pin_btn.emit("clicked")  # pin_memory
                    break
                child = child.get_next_sibling()
            if not saw_pin_memory["ok"]:
                fail("memory pin did not request pin-memory confirm path")

            # Filter chips
            if "text" in win._filter_buttons:
                win._filter_buttons["text"].set_active(True)  # filter_chips
                win.refresh_history()
            win._filter_buttons["all"].set_active(True)

            # Incognito toggle
            win.incognito_switch.set_active(True)  # incognito
            # Enabling opens the duration popover; pick "5 minutes".
            five = None
            stack = [win.incognito_switch]
            while stack and five is None:
                w = stack.pop()
                if isinstance(w, Gtk.Button) and w.get_label() == "5 minutes":
                    five = w
                    break
                c = w.get_first_child()
                while c is not None:
                    stack.append(c)
                    c = c.get_next_sibling()
            if five is None:
                fail("incognito duration popover has no '5 minutes' button")
            else:
                five.emit("clicked")
                if not (win.config.incognito_mode and monitor.paused):
                    fail("incognito on: config/monitor not paused")
                if not win.incognito_switch.get_active():
                    fail("incognito switch turned off after choosing a duration")
                win.incognito_switch.set_active(False)
                if win.config.incognito_mode or monitor.paused:
                    fail("incognito off: recording not resumed")

            # Clear history button opens dialog — just emit click (dialog present)
            win.clear_button.emit("clicked")  # clear_history

            # Reveal masked text via gesture handler
            storage.add_text(secret)
            win.refresh_history()
            child = win.history_list.get_first_child()
            while child is not None:
                if (
                    isinstance(child, ClipboardHistoryRow)
                    and child.entry.get("type") == "text"
                    and secret in (child.entry.get("text") or "")
                ):
                    child._on_reveal_clicked(None, 1, 0, 0)  # reveal_text
                    break
                child = child.get_next_sibling()

            # Activate paste: a disk row must put its text on the clipboard
            child = win.history_list.get_first_child()
            pasted_row = None
            while child is not None:
                if (
                    isinstance(child, ClipboardHistoryRow)
                    and not child.entry.get("in_memory")
                    and child.entry.get("type") == "text"
                ):
                    pasted_row = child
                    break
                child = child.get_next_sibling()
            if pasted_row is None:
                fail("no disk text row to paste")
            else:
                monitor.pasted.clear()
                win._on_row_activated(win.history_list, pasted_row)  # activate_paste
                if monitor.pasted != [pasted_row.entry.get("text")]:
                    fail(f"paste did not set the row text: {monitor.pasted!r}")

            # Shortcuts
            from gi.repository import Gdk

            class _FakeKey:
                pass

            # Select first row then shortcut handlers
            row0 = win.history_list.get_row_at_index(0)
            if row0:
                win.history_list.select_row(row0)
                win._on_key_pressed(
                    None, Gdk.KEY_p, 0, Gdk.ModifierType.CONTROL_MASK
                )  # shortcut_pin
                win._on_key_pressed(None, Gdk.KEY_Delete, 0, 0)  # shortcut_delete

            # Unlock path: enable lock briefly
            from clipvault.lock import LockManager

            lock = LockManager()
            try:
                lock.enable_lock(use_system_auth=False, pin="1234")
                lock.lock()
                win.lock_mgr = lock
                win._update_lock_visibility()
                win.unlock_entry.set_text("1234")
                win._on_unlock_activate()  # unlock
                if lock.is_locked:
                    fail("unlock with the correct PIN left the app locked")
            except Exception as e:
                fail(f"unlock path: {e}")

            # Cycle presentation helper (mask_presentation)
            icon, tip = ClipboardHistoryRow._mask_button_presentation(MASK_OVERRIDE_AUTO, True)
            if icon != "conceal" or "Auto-hidden" not in tip:
                fail(f"bad auto-hidden presentation {icon} {tip}")
            icon, tip = ClipboardHistoryRow._mask_button_presentation(
                MASK_OVERRIDE_ALWAYS_SHOW, False
            )
            if icon != "reveal" or "Always show" not in tip:
                fail(f"bad always-show presentation {icon} {tip}")

            # Also record mask_override marker coverage above
            _ = ACTION_MARKERS
            nonlocal completed
            completed = True
            if not errors:
                print("GUI click smoke OK", flush=True)
        except Exception as e:
            fail("".join(traceback.format_exception(type(e), e, e.__traceback__)))
        finally:
            loop.quit()

    def on_timeout():
        fail("watchdog: timed out before the click checks completed")
        loop.quit()
        return False

    Adw.init()
    loop = GLib.MainLoop()
    GLib.idle_add(step)
    GLib.timeout_add_seconds(20, on_timeout)
    loop.run()
    app.release()
    if not completed and not errors:
        fail("click checks did not complete")
    if errors:
        print("GUI click smoke FAILED:", file=sys.stderr)
        for e in errors:
            print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
