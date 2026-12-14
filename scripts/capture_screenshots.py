#!/usr/bin/env python3
"""Capture ClipVault UI screenshots under a virtual display.

dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' python3 scripts/capture_screenshots.py
ADW_COLOR_SCHEME=prefer-dark dbus-run-session -- xvfb-run ...  # dark popup-dark.png

Needs ImageMagick (import/convert): each shot is trimmed to the window. Uses made-up
sample data only, never your real clipboard history.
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
import io
import sqlite3
from datetime import datetime, timedelta

from gi.repository import Adw, GLib

from clipvault.autoclear import AutoClearManager
from clipvault.config import Config
from clipvault.crypto import CryptoManager
from clipvault.gui import ClipVaultApp
from clipvault.memory_store import MemorySensitiveStore
from clipvault.preferences import PreferencesWindow
from clipvault.secrets import SecretDetector
from clipvault.storage import ClipboardStorage
from clipvault.whats_new import mark_notice_seen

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


def _sample_image_png() -> bytes:
    """A small made-up bar chart, so the popup shows an image row."""
    import cairo

    w, h = 360, 220
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    cr = cairo.Context(surf)
    cr.set_source_rgb(0.97, 0.97, 0.98)
    cr.paint()
    bars = [0.45, 0.62, 0.38, 0.78, 0.9]
    for i, frac in enumerate(bars):
        cr.set_source_rgb(0.21, 0.52, 0.89)
        bh = frac * (h - 50)
        cr.rectangle(30 + i * 64, h - 25 - bh, 40, bh)
        cr.fill()
    cr.set_source_rgb(0.6, 0.6, 0.65)
    cr.rectangle(20, h - 25, w - 40, 2)
    cr.fill()
    buf = io.BytesIO()
    surf.write_to_png(buf)
    return buf.getvalue()


def _age_history(storage: ClipboardStorage, ages: list[str]) -> None:
    """Spread sample rows over the last few hours, oldest first, like real use."""
    rows = sorted(storage.get_history(limit=len(ages)), key=lambda e: e["id"])
    now = datetime.now()
    with contextlib.closing(sqlite3.connect(str(storage.db_path))) as conn, conn:
        for entry, age in zip(rows, ages, strict=False):
            unit = {"m": "minutes", "h": "hours"}[age[-1]]
            ts = now - timedelta(**{unit: int(age[:-1])})
            conn.execute(
                "UPDATE clipboard_history SET timestamp = ? WHERE id = ?",
                (ts.isoformat(), entry["id"]),
            )


def _crop_to_window(path: Path) -> None:
    """Trim the black virtual-screen background so only the window is left."""
    subprocess.run(["convert", str(path), "-trim", "+repage", str(path)], check=True)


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
    _crop_to_window(path)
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
    # Neutral, made-up sample data only (never a real clipboard). Oldest first.
    storage.add_text("Team standup: weekdays at 10:00 AM, Room 3")
    storage.add_text("Order #48213 ships on Thursday")
    storage.add_text("sk-1234567890abcdefghijklmnop")
    storage.add_text("https://github.com/khajanchineeraj/clipvault")
    storage.add_image(_sample_image_png())
    storage.add_text("Thanks, I'll send the slides before lunch.")
    _age_history(storage, ["3h", "52m", "26m", "11m", "4m", "1m"])
    pinned = [e for e in storage.get_history(limit=20) if "standup" in str(e.get("text", ""))]
    if pinned:
        storage.toggle_pin(pinned[0]["id"])

    mem = MemorySensitiveStore()
    mem.add_text(
        "SuperSecretPassword123!",
        AutoClearManager.hash_text("SuperSecretPassword123!"),
    )

    config = Config(config_path=tmp / "config.json")
    # A fresh install shows no upgrade banner; screenshots should match that.
    mark_notice_seen(config)
    app = ClipVaultApp(
        storage=storage,
        monitor=FakeMonitor(),
        secret_detector=SecretDetector(),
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
                prefs = PreferencesWindow(app.window, config, storage.get_stats())
                prefs.present()
                app._prefs = prefs
                state["step"] = 3
                return True
            if s == 3:
                take_shot("prefs-privacy")
                state["step"] = 4
                return True
            if s == 4:
                if hasattr(app._prefs, "_security_page"):
                    app._prefs.set_visible_page(app._prefs._security_page)
                state["step"] = 5
                return True
            if s == 5:
                take_shot("prefs-security")
                state["step"] = 6
                return True
            if s == 6:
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
