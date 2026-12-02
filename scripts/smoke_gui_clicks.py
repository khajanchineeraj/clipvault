#!/usr/bin/env python3
"""Xvfb GUI click smoke: eye/mask, search, pin, delete — disk and memory-only.

Exercises real Gtk.Button.clicked() on ClipboardHistoryRow under X11.
Exit non-zero on failure. Intended for ``xvfb-run -a``.
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback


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
        def set_clipboard_text(self, text: str):
            pass

        def set_clipboard_image(self, data: bytes):
            pass

        def set_paused(self, paused: bool):
            pass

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
    app.hold()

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
            mem_row.sens_btn.emit("clicked")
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
            got = storage.get_entry(disk_id) if hasattr(storage, "get_entry") else None
            # Fallback: scan history
            hist = {e["id"]: e for e in storage.get_history()}
            if hist[disk_id]["mask_override"] != MASK_OVERRIDE_ALWAYS_MASK:
                fail(f"disk mask not persisted: {hist[disk_id]['mask_override']}")

            # Search filter
            win.search_entry.set_text("plain-disk")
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
            mem_row.del_btn.emit("clicked")
            if mem.get(mem_entry.id) is not None:
                fail("memory delete via button did not remove store entry")

            # Pin disk item
            child = win.history_list.get_first_child()
            disk_row = None
            while child is not None:
                if isinstance(child, ClipboardHistoryRow) and child.entry.get("id") == disk_id:
                    disk_row = child
                    break
                child = child.get_next_sibling()
            assert disk_row is not None
            disk_row.pin_btn.emit("clicked")
            hist = {e["id"]: e for e in storage.get_history()}
            if not hist[disk_id].get("pinned"):
                fail("disk pin click did not persist")

            # Cycle presentation helper
            icon, tip = ClipboardHistoryRow._mask_button_presentation(
                MASK_OVERRIDE_AUTO, True
            )
            if icon != "conceal" or "Auto-hidden" not in tip:
                fail(f"bad auto-hidden presentation {icon} {tip}")
            icon, tip = ClipboardHistoryRow._mask_button_presentation(
                MASK_OVERRIDE_ALWAYS_SHOW, False
            )
            if icon != "reveal" or "Always show" not in tip:
                fail(f"bad always-show presentation {icon} {tip}")

            print("GUI click smoke OK", flush=True)
        except Exception as e:
            fail("".join(traceback.format_exception(type(e), e, e.__traceback__)))
        finally:
            loop.quit()

    Adw.init()
    loop = GLib.MainLoop()
    GLib.idle_add(step)
    GLib.timeout_add_seconds(20, loop.quit)
    loop.run()
    app.release()
    if errors:
        print("GUI click smoke FAILED:", file=sys.stderr)
        for e in errors:
            print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
