#!/usr/bin/env python3
"""Xvfb clicks for What's new banner: dismiss vs open, upgrade-only notice.

Inventory markers (tests/ui_actions.yaml)::
  dismiss, open_banner, open_menu
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

ACTION_MARKERS = ("dismiss", "open_banner", "open_menu")


def main() -> int:
    errors: list[str] = []

    def fail(msg: str):
        errors.append(msg)

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib, Gtk

    def count_whats_new_pages() -> int:
        pages = Gtk.Window.get_toplevels()
        n = 0
        for i in range(pages.get_n_items()):
            title = pages.get_item(i).get_title() or ""
            if "What's new" in title:
                n += 1
        return n

    def visible_whats_new_pages() -> int:
        pages = Gtk.Window.get_toplevels()
        n = 0
        for i in range(pages.get_n_items()):
            w = pages.get_item(i)
            title = w.get_title() or ""
            if "What's new" in title and w.get_visible():
                n += 1
        return n

    from clipvault import __version__, whats_new
    from clipvault.config import Config
    from clipvault.crypto import CryptoManager
    from clipvault.gui import ClipboardHistoryWindow, ClipVaultApp
    from clipvault.memory_store import MemorySensitiveStore
    from clipvault.secrets import SecretDetector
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

    def make_home():
        home = tempfile.mkdtemp(prefix="clipvault-wn-")
        runtime = tempfile.mkdtemp(prefix="clipvault-wn-run-")
        os.chmod(runtime, 0o700)
        os.environ["HOME"] = home
        os.environ["XDG_RUNTIME_DIR"] = runtime
        os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
        os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")
        os.environ.setdefault("GDK_BACKEND", "x11")
        os.environ.setdefault("NO_AT_BRIDGE", "1")
        os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"
        return Path(home)

    Adw.init()

    # --- Fresh install: no banner ---
    # Do not pre-create the config dir — Config creates it and What's new writes
    # the install marker so this is not mistaken for an upgrade.
    home = make_home()
    cfg_path = home / ".config" / "clipvault" / "config.json"
    crypto = CryptoManager()
    crypto.set_key(crypto.generate_key())
    storage = ClipboardStorage(crypto_manager=crypto, max_history=20)
    config = Config(config_path=cfg_path)
    if whats_new.should_show_notice(config, __version__):
        fail("fresh install should not show What's new notice")

    # --- Upgrade: prior config exists ---
    home = make_home()
    cfg_path = home / ".config" / "clipvault" / "config.json"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps({"max_history": 100, "whats_new_seen_version": "0.3.7"}))
    config = Config(config_path=cfg_path)
    config.set("whats_new_last_running_version", "0.3.7")
    config.set("whats_new_seen_version", "0.3.7")
    if not whats_new.should_show_notice(config, __version__):
        fail("upgrade should show What's new notice")

    crypto = CryptoManager()
    crypto.set_key(crypto.generate_key())
    storage = ClipboardStorage(crypto_manager=crypto, max_history=20)
    storage.add_text("hello")
    mem = MemorySensitiveStore()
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
    app.props.application_id = "io.github.khajanchineeraj.ClipVault.SmokeWhatsNew"
    # GTK 4 requires the application to be registered before a window is added
    # and before its actions can be activated.
    if not app.register(None):
        fail("failed to register smoke application")
    app.hold()
    completed = False

    def menu_action(win, label: str) -> str | None:
        """Action name bound to a hamburger-menu item, e.g. 'app.whats-new'."""
        model = win.menu_button.get_menu_model()
        for i in range(model.get_n_items()):
            lab = model.get_item_attribute_value(i, "label", GLib.VariantType.new("s"))
            act = model.get_item_attribute_value(i, "action", GLib.VariantType.new("s"))
            if lab is not None and lab.get_string() == label and act is not None:
                return act.get_string()
        return None

    def step():
        nonlocal completed
        try:
            win = ClipboardHistoryWindow(
                app, storage, monitor, detector, None, mem, config, None, None
            )
            app.window = win
            win.present()
            win._update_whats_new_banner()
            if not win._whats_new_banner.get_revealed():
                fail("banner not revealed after upgrade")
            if not win._whats_new_open_btn.get_visible():
                fail("dedicated What's new button not visible")

            # Dismiss must hide and must NOT open the page
            before_pages = count_whats_new_pages()
            win._whats_new_banner.emit("button-clicked")  # dismiss
            if win._whats_new_banner.get_revealed():
                fail("Dismiss did not hide banner")
            if win._whats_new_open_btn.get_visible():
                fail("Dismiss left open button visible")
            if whats_new.should_show_notice(config, __version__):
                fail("Dismiss did not mark notice seen")
            if count_whats_new_pages() != before_pages:
                fail("Dismiss also opened What's new page")

            # Stays hidden after "restart" (new should_show)
            if whats_new.should_show_notice(Config(config_path=cfg_path), __version__):
                fail("notice reappeared after restart post-dismiss")

            # Re-arm upgrade state for open_banner / open_menu
            config.set("whats_new_seen_version", "0.3.7")
            config.set("whats_new_last_running_version", "0.3.7")
            win._update_whats_new_banner()
            if not win._whats_new_banner.get_revealed():
                fail("banner not shown when re-armed")

            # Dedicated open button marks seen and opens
            before_open = count_whats_new_pages()
            win._whats_new_open_btn.emit("clicked")  # open_banner
            if whats_new.should_show_notice(config, __version__):
                fail("opening from banner button did not mark seen")
            if win._whats_new_banner.get_revealed():
                fail("banner still revealed after open")
            if count_whats_new_pages() <= before_open:
                fail("banner open did not create What's new toplevel")
            if visible_whats_new_pages() < 1:
                fail("What's new page not visible after banner open")

            # Menu path
            config.set("whats_new_seen_version", "0.3.7")
            config.set("whats_new_last_running_version", "0.3.7")
            win._update_whats_new_banner()
            before_menu = count_whats_new_pages()
            action = menu_action(win, "What's new")
            if action != "app.whats-new":
                fail(f"menu item What's new is bound to {action!r}, not app.whats-new")
            else:
                app.activate_action(action.split(".", 1)[1], None)  # open_menu
            if whats_new.should_show_notice(config, __version__):
                fail("menu What's new did not mark seen")
            if win._whats_new_banner.get_revealed():
                fail("banner still revealed after menu open")
            if count_whats_new_pages() <= before_menu:
                fail("menu open did not create What's new toplevel")
            if visible_whats_new_pages() < 1:
                fail("What's new page not visible after menu open")

            _ = ACTION_MARKERS
            completed = True
            if not errors:
                print("What's new click smoke OK", flush=True)
        except Exception:
            fail("".join(traceback.format_exception(*sys.exc_info())))
        finally:
            loop.quit()

    def on_timeout():
        fail("timed out before the click checks completed")
        loop.quit()
        return False

    loop = GLib.MainLoop()
    GLib.idle_add(step)
    GLib.timeout_add_seconds(25, on_timeout)
    loop.run()
    app.release()
    if not completed and not errors:
        fail("click checks did not complete")
    if errors:
        print("What's new click smoke FAILED:", file=sys.stderr)
        for e in errors:
            print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
