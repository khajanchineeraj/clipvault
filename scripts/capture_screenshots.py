#!/usr/bin/env python3
"""Capture ClipVault UI screenshots under a virtual display.

xvfb-run -a -s '-screen 0 1280x800x24' python3 scripts/capture_screenshots.py
ADW_COLOR_SCHEME=prefer-dark xvfb-run ...  # dark variant for popup-dark.png
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("GDK_BACKEND", "x11")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
import contextlib

from gi.repository import Adw, GLib

from clipvault.autoclear import AutoClearManager
from clipvault.config import Config
from clipvault.crypto import CryptoManager
from clipvault.gui import ClipVaultApp
from clipvault.lock import LockManager
from clipvault.memory_store import MemorySensitiveStore
from clipvault.preferences import PreferencesWindow
from clipvault.secrets import SecretDetector
from clipvault.storage import ClipboardStorage

OUT = ROOT / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)

SCHEME = os.environ.get("ADW_COLOR_SCHEME", "prefer-light")
SUFFIX = "-dark" if "dark" in SCHEME else ""


class FakeMonitor:
    def set_clipboard_text(self, text):
        pass

    def set_clipboard_image(self, data):
        pass

    def set_paused(self, paused):
        pass


def take_shot(name: str) -> Path:
    path = OUT / f"{name}{SUFFIX}.png" if name == "popup" else OUT / f"{name}.png"
    if name == "popup" and SUFFIX:
        path = OUT / f"popup{SUFFIX}.png"
    # Prefer scrot; fall back to ImageMagick import (common on headless VMs).
    if shutil.which("scrot"):
        subprocess.run(["scrot", "-o", str(path)], check=True)
    elif shutil.which("import"):
        subprocess.run(["import", "-window", "root", str(path)], check=True)
    else:
        raise RuntimeError("Need scrot or ImageMagick import to capture screenshots")
    print(f"Saved {path} ({path.stat().st_size} bytes)")
    return path


def main() -> None:
    Adw.init()
    style = Adw.StyleManager.get_default()
    if "dark" in SCHEME:
        style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    else:
        style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)

    tmp = Path(tempfile.mkdtemp())
    crypto = CryptoManager()
    crypto.set_key(crypto.generate_key())
    storage = ClipboardStorage(db_path=tmp / "history.db", crypto_manager=crypto)
    storage.add_text("Pathik NEET batch registration link")
    hist = storage.get_history(limit=1)
    if hist:
        storage.toggle_pin(hist[0]["id"])
    storage.add_text("Meeting at 5 pm with the team.")
    storage.add_text("sk-1234567890abcdefghijklmnop")
    storage.add_text("https://pathik.in")

    mem = MemorySensitiveStore()
    mem.add_text(
        "SuperSecretPassword123!",
        AutoClearManager.hash_text("SuperSecretPassword123!"),
    )

    config = Config(config_path=tmp / "config.json")
    lock_mgr = LockManager(config_dir=tmp)
    app = ClipVaultApp(
        storage=storage,
        monitor=FakeMonitor(),
        secret_detector=SecretDetector(),
        lock_mgr=lock_mgr,
        memory_store=mem,
        config=config,
    )

    state = {"step": 0, "error": None}

    def step():
        try:
            s = state["step"]
            if s == 0:
                app.activate()
                app.window.set_default_size(520, 560)
                app.window.present()
                state["step"] = 1
                return True
            if s == 1:
                take_shot("popup")
                if SUFFIX:
                    # Dark pass only needs popup
                    app.quit()
                    return False
                state["step"] = 2
                return True
            if s == 2:
                lock_mgr.enable_lock(use_system_auth=False, pin="1234")
                app.window._update_lock_visibility()
                state["step"] = 3
                return True
            if s == 3:
                take_shot("unlock")
                lock_mgr.unlock("1234")
                app.window._update_lock_visibility()
                state["step"] = 4
                return True
            if s == 4:
                prefs = PreferencesWindow(
                    app.window, config, storage.get_stats(), lock_mgr=lock_mgr
                )
                prefs.present()
                app._prefs = prefs
                state["step"] = 5
                return True
            if s == 5:
                take_shot("prefs-privacy")
                state["step"] = 6
                return True
            if s == 6:
                if hasattr(app._prefs, "_security_page"):
                    app._prefs.set_visible_page(app._prefs._security_page)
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
        except Exception as e:
            state["error"] = e
            with contextlib.suppress(Exception):
                app.quit()
            return False

    app.props.application_id = "io.github.khajanchineeraj.ClipVault.Screenshot"
    app.hold()
    GLib.timeout_add(900, step)
    app.run(None)
    if state["error"] is not None:
        print(f"Screenshot capture failed: {state['error']}", file=sys.stderr)
        raise SystemExit(1)
    print("Done:", OUT)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"Screenshot capture failed: {e}", file=sys.stderr)
        raise SystemExit(1) from e
