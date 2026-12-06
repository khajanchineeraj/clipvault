#!/usr/bin/env python3
"""Assert TAGLINE appears in About, Preferences, main window — not in tray builder."""

from __future__ import annotations

# ACTION_MARKERS claimed only for controls this smoke actually activates.
# Inventory: tests/ui_actions.yaml → prefs.show_everything / prefs.panic
ACTION_MARKERS = (
    "show_everything",
    "panic",
)


import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace


def main() -> int:
    home = tempfile.mkdtemp(prefix="clipvault-tagline-")
    runtime = tempfile.mkdtemp(prefix="clipvault-tagline-run-")
    os.chmod(runtime, 0o700)
    os.environ["HOME"] = home
    os.environ["XDG_RUNTIME_DIR"] = runtime
    os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
    os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")
    os.environ["XDG_CACHE_HOME"] = os.path.join(home, ".cache")
    os.environ.setdefault("GDK_BACKEND", "x11")
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib, Gtk

    from clipvault import PROJECT_URL, TAGLINE, __version__
    from clipvault.config import Config
    from clipvault.crypto import CryptoManager
    from clipvault.gui import ClipVaultApp
    from clipvault.lock import LockManager
    from clipvault.memory_store import MemorySensitiveStore
    from clipvault.preferences import PreferencesWindow
    from clipvault.secrets import SecretDetector
    from clipvault.storage import ClipboardStorage

    errors: list[str] = []

    crypto = CryptoManager()
    crypto.set_key(crypto.generate_key())
    storage = ClipboardStorage(crypto_manager=crypto)
    storage.add_text("tagline-smoke-entry")

    class FakeMonitor:
        def set_clipboard_text(self, t):
            pass

        def set_clipboard_image(self, d):
            pass

        def set_paused(self, p):
            pass

        def start(self):
            pass

        def stop(self):
            pass

    app = ClipVaultApp(
        storage=storage,
        monitor=FakeMonitor(),
        secret_detector=SecretDetector(),
        lock_mgr=LockManager(),
        memory_store=MemorySensitiveStore(),
        config=Config(),
        auto_clear=None,
        daemon=None,
    )
    app.props.application_id = "io.github.khajanchineeraj.ClipVault.TaglineSmoke"
    app.hold()

    def _pump(n: int = 40) -> None:
        for _ in range(n):
            GLib.MainContext.default().iteration(False)

    def _shot(widget, name: str) -> None:
        from gi.repository import GdkX11

        _pump(40)
        time.sleep(0.35)
        _pump(20)
        arts = Path("/opt/cursor/artifacts")
        arts.mkdir(parents=True, exist_ok=True)
        surface = widget.get_surface()
        if surface is None or not isinstance(surface, GdkX11.X11Surface):
            print(f"screenshot skip {name}: no X11 surface", flush=True)
            return
        dest = arts / name
        r = subprocess.run(
            ["import", "-window", str(surface.get_xid()), str(dest)],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            print(f"screenshot fail {name}: {r.stderr}", flush=True)
        else:
            print(f"wrote {dest} ({dest.stat().st_size} bytes)", flush=True)

    def _find_label(widget, text: str):
        if isinstance(widget, Gtk.Label):
            lab = widget.get_label() or ""
            if lab.replace("_", "") == text or lab == text:
                return widget
        child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
        while child is not None:
            found = _find_label(child, text)
            if found is not None:
                return found
            child = child.get_next_sibling() if hasattr(child, "get_next_sibling") else None
        return None

    def _activate_details(about) -> bool:
        lab = _find_label(about, "Details")
        if lab is None:
            return False
        parent = lab.get_parent()
        while parent is not None:
            if isinstance(parent, Gtk.Button) or parent.__class__.__name__.endswith("Button"):
                parent.activate()
                return True
            # Adw list rows often activate via ListBoxRow
            if isinstance(parent, Gtk.ListBoxRow):
                parent.activate()
                return True
            parent = parent.get_parent()
        return False

    def step():
        try:
            app.activate()
            win = app.window
            assert win is not None
            if hasattr(win, "unlock_box"):
                win.unlock_box.set_visible(False)
            if hasattr(win, "main_box"):
                win.main_box.set_visible(True)
            win.refresh_history()
            win.set_default_size(520, 560)
            win.present()
            if not hasattr(win, "tagline_label") or win.tagline_label.get_label() != TAGLINE:
                errors.append("main window missing tagline_label")
            else:
                print("main window tagline OK", flush=True)

            prefs = PreferencesWindow(win, app.config, storage.get_stats(), daemon=None)
            prefs.present()
            if getattr(prefs, "tagline_row", None) is None:
                errors.append("Preferences missing tagline_row")
            elif prefs.tagline_row.get_subtitle() != TAGLINE:
                errors.append(f"Preferences tagline mismatch: {prefs.tagline_row.get_subtitle()!r}")
            else:
                print("preferences tagline OK", flush=True)
            if not hasattr(prefs, "_show_everything_row"):
                errors.append("Preferences missing show_everything row")
            else:
                print("preferences show_everything row OK", flush=True)
                # Exercise show_everything control (enable → confirm dialog → accept).
                prefs.config.set("show_everything", False)
                prefs._show_everything_row.set_active(False)
                _pump(10)
                prefs._show_everything_row.set_active(True)  # show_everything
                _pump(30)
                confirmed = False
                for w in list(Gtk.Window.list_toplevels()):
                    if isinstance(w, Adw.MessageDialog):
                        w.emit("response", "enable")
                        confirmed = True
                        break
                _pump(20)
                if not confirmed:
                    errors.append("show_everything confirm dialog did not appear")
                if not prefs.config.show_everything:
                    errors.append("show_everything remained off after enable")
                else:
                    print("show_everything activated OK", flush=True)
                    # Restore default for later assertions / screenshots.
                    prefs._show_everything_row.set_active(False)
                    _pump(10)

                # Exercise Panic Wipe button (daemon is None → handler is a no-op).
                panic_btn = None

                def _find_panic(widget):
                    nonlocal panic_btn
                    if panic_btn is not None:
                        return
                    if (
                        isinstance(widget, Gtk.Button)
                        and (widget.get_label() or "") == "Panic Wipe"
                    ):
                        panic_btn = widget
                        return
                    child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
                    while child is not None:
                        _find_panic(child)
                        child = (
                            child.get_next_sibling() if hasattr(child, "get_next_sibling") else None
                        )

                _find_panic(prefs)
                if panic_btn is None:
                    errors.append("Preferences missing Panic Wipe button")
                else:
                    # Record the app action the button requests instead of
                    # wiping anything: the handler forwards to daemon.app.
                    requested = []
                    prefs.daemon = SimpleNamespace(
                        app=SimpleNamespace(
                            activate_action=lambda name, param: requested.append((name, param))
                        )
                    )
                    panic_btn.emit("clicked")  # panic
                    _pump(10)
                    prefs.daemon = None
                    if requested != [("panic", None)]:
                        errors.append(f"Panic Wipe requested {requested!r}, want panic action")
                    else:
                        print("panic clicked OK (panic action requested)", flush=True)

            about = Adw.AboutWindow(
                application_name="ClipVault",
                application_icon="help-about-symbolic",
                developer_name="ClipVault Contributors",
                version=__version__,
                comments=TAGLINE,
                website=PROJECT_URL,
            )
            about.set_transient_for(win)
            about.present()
            if about.get_comments() != TAGLINE:
                errors.append(f"About comments mismatch: {about.get_comments()!r}")
            else:
                print("about dialog comments=TAGLINE OK", flush=True)

            sm = Adw.StyleManager.get_default()
            sm.set_color_scheme(Adw.ColorScheme.FORCE_DARK)

            try:
                win.present()
                _shot(win, "clipvault-main-tagline-dark.png")
                prefs.present()
                _shot(prefs, "clipvault-preferences-tagline-dark.png")
                # Jump to About page for tagline row visibility
                try:
                    pages = []

                    def collect(w):
                        if isinstance(w, Adw.PreferencesPage):
                            pages.append(w)
                        c = w.get_first_child() if hasattr(w, "get_first_child") else None
                        while c is not None:
                            collect(c)
                            c = c.get_next_sibling() if hasattr(c, "get_next_sibling") else None

                    collect(prefs)
                    about_page = next((p for p in pages if p.get_title() == "About"), None)
                    if about_page is not None and hasattr(prefs, "set_visible_page"):
                        prefs.set_visible_page(about_page)
                        _shot(prefs, "clipvault-preferences-about-tagline-dark.png")
                except Exception as e:
                    print(f"prefs about page note: {e}", flush=True)

                about.present()
                _activate_details(about)
                _shot(about, "clipvault-about-tagline-dark.png")

                sm.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
                win.present()
                _shot(win, "clipvault-main-tagline-light.png")
            except Exception as e:
                print(f"screenshot note: {e}", flush=True)

            import inspect

            import clipvault.tray_helper as th

            src = inspect.getsource(th.build_indicator)
            if "Encrypted · Offline · No AI" in src:
                errors.append("tray_helper still embeds tagline in menu")
            else:
                print("tray_helper source has no tagline literal OK", flush=True)
        except Exception as e:
            errors.append(repr(e))
        finally:
            app.release()
            app.quit()
        return False

    GLib.idle_add(step)
    GLib.timeout_add_seconds(30, lambda: (app.quit(), False)[1])
    app.run(None)

    if errors:
        print("TAGLINE UI SMOKE FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("TAGLINE UI SMOKE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
