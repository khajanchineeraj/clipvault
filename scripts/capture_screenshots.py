#!/usr/bin/env python3
"""Capture ClipVault UI screenshots under a virtual display.

Run with: xvfb-run -a -s '-screen 0 1280x800x24' python3 scripts/capture_screenshots.py
"""

import os
import sys
import tempfile
import time
from pathlib import Path

# Ensure project root on path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("GDK_BACKEND", "x11")

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Gio

from clipvault.crypto import CryptoManager
from clipvault.storage import ClipboardStorage
from clipvault.secrets import SecretDetector
from clipvault.config import Config
from clipvault.lock import LockManager
from clipvault.memory_store import MemorySensitiveStore
from clipvault.autoclear import AutoClearManager
from clipvault.gui import ClipboardHistoryWindow, ClipVaultApp
from clipvault.preferences import PreferencesWindow


OUT = ROOT / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)


class FakeMonitor:
    def set_clipboard_text(self, text): pass
    def set_clipboard_image(self, data): pass
    def set_paused(self, paused): pass
    def start(self): pass
    def stop(self): pass


def take_shot(name: str):
    """Capture the whole Xvfb screen with scrot."""
    path = OUT / f"{name}.png"
    # scrot writes the file
    import subprocess
    subprocess.run(["scrot", "-o", str(path)], check=True)
    print(f"Saved {path} ({path.stat().st_size} bytes)")
    return path


def main():
    Adw.init()

    tmp = Path(tempfile.mkdtemp())
    crypto = CryptoManager()
    crypto.set_key(crypto.generate_key())
    storage = ClipboardStorage(db_path=tmp / "history.db", crypto_manager=crypto)

    # Seed sample history matching mockup content
    storage.add_text("Pathik NEET batch registration link")
    hist = storage.get_history(limit=1)
    if hist:
        storage.toggle_pin(hist[0]["id"])
    storage.add_text("Meeting at 5 pm with the team.")
    storage.add_text("sk-1234567890abcdefghijklmnop")  # will be masked
    storage.add_text("https://pathik.in")

    mem = MemorySensitiveStore()
    mem.add_text("SuperSecretPassword123!", AutoClearManager.hash_text("SuperSecretPassword123!"))

    config = Config(config_path=tmp / "config.json")
    lock_mgr = LockManager(config_dir=tmp)
    monitor = FakeMonitor()
    detector = SecretDetector()

    app = ClipVaultApp(
        storage=storage,
        monitor=monitor,
        secret_detector=detector,
        lock_mgr=lock_mgr,
        memory_store=mem,
        config=config,
        auto_clear=None,
        daemon=None,
    )

    state = {"step": 0}

    def step():
        s = state["step"]
        if s == 0:
            app.activate()
            win = app.window
            win.set_default_size(520, 560)
            win.present()
            state["step"] = 1
            return True
        if s == 1:
            # Main popup
            take_shot("popup")
            state["step"] = 2
            return True
        if s == 2:
            # Enable lock and show unlock screen
            lock_mgr.enable_lock(use_system_auth=False, pin="1234")
            app.window._update_lock_visibility()
            state["step"] = 3
            return True
        if s == 3:
            take_shot("unlock")
            # Unlock again for prefs
            lock_mgr.unlock("1234")
            app.window._update_lock_visibility()
            state["step"] = 4
            return True
        if s == 4:
            prefs = PreferencesWindow(app.window, config, storage.get_stats(), lock_mgr=lock_mgr)
            prefs.present()
            # Navigate isn't easy; Adw shows first page (Privacy)
            app._prefs = prefs
            state["step"] = 5
            return True
        if s == 5:
            take_shot("prefs-privacy")
            state["step"] = 6
            return True
        if s == 6:
            prefs = app._prefs
            # Switch to Security page (pages added: Privacy, General, Security, ...)
            try:
                # Adw.PreferencesWindow.set_visible_page_name if pages have names
                # Fall back: recreate prefs and navigate via sidebar search
                for child in prefs:
                    # PreferencesWindow is not directly iterable; use set_visible_page
                    pass
                # Use set_visible_page with the Security PreferencesPage we stored
                if hasattr(prefs, "_security_page"):
                    prefs.set_visible_page(prefs._security_page)
            except Exception as e:
                print(f"Could not switch to Security page: {e}")
            state["step"] = 7
            return True
        if s == 7:
            take_shot("prefs-security")
            state["step"] = 8
            return True
        if s == 8:
            app.quit()
            return False
        return False

    GLib.timeout_add(600, step)
    app.run(None)
    print("Done. Screenshots in", OUT)


if __name__ == "__main__":
    main()
