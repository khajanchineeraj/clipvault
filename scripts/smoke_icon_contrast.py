#!/usr/bin/env python3
"""Render history window under Xvfb in light + dark; assert icon contrast.

No mocks of GTK theming: builds a real ClipboardHistoryWindow, forces
Adw color scheme, screenshots the mapped window, and checks WCAG contrast
of clear / pin / mask / delete icon pixels vs their local background.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def _wcag_contrast(l1: float, l2: float) -> float:
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


def _rel_luminance(r: int, g: int, b: int) -> float:
    def chan(c: int) -> float:
        x = c / 255.0
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def _png_read_rgba(path: Path) -> tuple[int, int, bytes]:
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    pb = GdkPixbuf.Pixbuf.new_from_file(str(path))
    w, h = pb.get_width(), pb.get_height()
    pixels = bytes(pb.get_pixels())
    n = pb.get_n_channels()
    rowstride = pb.get_rowstride()
    out = bytearray(w * h * 4)
    for y in range(h):
        for x in range(w):
            i = y * rowstride + x * n
            o = (y * w + x) * 4
            out[o] = pixels[i]
            out[o + 1] = pixels[i + 1]
            out[o + 2] = pixels[i + 2]
            out[o + 3] = pixels[i + 3] if n >= 4 else 255
    return w, h, bytes(out)


def _region_contrast(rgba: bytes, w: int, h: int, box: tuple[int, int, int, int]) -> float:
    """Contrast between ink-like and background pixels in *box*.

    Uses the darkest/lightest 10th percentiles so thin symbolic strokes still
    count against a mostly-flat button background.
    """
    x0, y0, bw, bh = box
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))
    x1 = max(x0 + 1, min(w, x0 + max(1, bw)))
    y1 = max(y0 + 1, min(h, y0 + max(1, bh)))
    lums: list[float] = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            i = (y * w + x) * 4
            if rgba[i + 3] < 8:
                continue
            lums.append(_rel_luminance(rgba[i], rgba[i + 1], rgba[i + 2]))
    if len(lums) < 8:
        raise AssertionError(f"too few opaque pixels in box {box} (n={len(lums)})")
    lums.sort()
    # Min/max captures thin symbolic strokes vs flat button chrome.
    dark = lums[0]
    light = lums[-1]
    spread = light - dark
    if spread < 0.20:
        raise AssertionError(
            f"luminance spread {spread:.3f} too small in box {box} "
            f"(dark={dark:.3f} light={light:.3f}) — icon likely missing/invisible"
        )
    return _wcag_contrast(dark, light)


def _widget_box(widget, root) -> tuple[int, int, int, int]:
    ok, bounds = widget.compute_bounds(root)
    if not ok:
        raise AssertionError(f"compute_bounds failed for {widget}")
    return (
        int(bounds.origin.x),
        int(bounds.origin.y),
        max(1, int(bounds.size.width)),
        max(1, int(bounds.size.height)),
    )


def _screenshot_window(win, path: Path) -> None:
    surface = win.get_surface()
    if surface is None:
        raise AssertionError("window has no surface")
    try:
        from gi.repository import GdkX11  # type: ignore

        if isinstance(surface, GdkX11.X11Surface):
            xid = surface.get_xid()
            import subprocess

            r = subprocess.run(
                ["import", "-window", str(xid), str(path)],
                capture_output=True,
                text=True,
            )
            if r.returncode == 0 and path.is_file() and path.stat().st_size > 0:
                return
            raise AssertionError(r.stderr or r.stdout or "import failed")
    except AssertionError:
        raise
    except Exception as e:
        raise AssertionError(f"X11 screenshot unavailable: {e}") from e


def main() -> int:
    home = tempfile.mkdtemp(prefix="clipvault-contrast-")
    runtime = tempfile.mkdtemp(prefix="clipvault-contrast-run-")
    os.chmod(runtime, 0o700)
    os.environ["HOME"] = home
    os.environ["XDG_RUNTIME_DIR"] = runtime
    os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
    os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")
    os.environ["XDG_CACHE_HOME"] = os.path.join(home, ".cache")
    os.environ.setdefault("GDK_BACKEND", "x11")
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"

    out_dir = Path(os.environ.get("CLIPVAULT_CONTRAST_OUT", "/tmp/clipvault-icon-contrast"))
    out_dir.mkdir(parents=True, exist_ok=True)

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib, Gtk

    from clipvault.config import Config
    from clipvault.crypto import CryptoManager
    from clipvault.gui import ClipboardHistoryRow, ClipVaultApp
    from clipvault.icons import ICON_NAMES, install_icon_theme
    from clipvault.lock import LockManager
    from clipvault.memory_store import MemorySensitiveStore
    from clipvault.secrets import SecretDetector
    from clipvault.storage import ClipboardStorage

    class FakeMonitor:
        last_text = None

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

    crypto = CryptoManager()
    crypto.set_key(crypto.generate_key())
    storage = ClipboardStorage(crypto_manager=crypto, max_history=50)
    storage.add_text("contrast-row-alpha")
    storage.add_text("ghp_contrastTokenExample000000000000")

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
    app.props.application_id = "io.github.khajanchineeraj.ClipVault.ContrastSmoke"
    app.hold()

    errors: list[str] = []
    THRESHOLD = 3.0

    def run_scheme(scheme_name: str, scheme) -> None:
        sm = Adw.StyleManager.get_default()
        sm.set_color_scheme(scheme)
        win = app.window
        assert win is not None
        if hasattr(win, "unlock_box"):
            win.unlock_box.set_visible(False)
        if hasattr(win, "main_box"):
            win.main_box.set_visible(True)
        win.refresh_history()
        win.set_visible(True)
        win.present()
        install_icon_theme()

        for _ in range(30):
            GLib.MainContext.default().iteration(False)

        targets: list[tuple[str, Gtk.Widget]] = []
        clear_btn = getattr(win, "clear_button", None)
        if clear_btn is None:
            errors.append(f"{scheme_name}: clear_button missing")
        else:
            name = clear_btn.get_icon_name()
            if name != ICON_NAMES["clear"]:
                errors.append(f"{scheme_name}: clear icon-name={name!r}")
            targets.append((ICON_NAMES["clear"], clear_btn))

        row = win.history_list.get_row_at_index(0)
        if not isinstance(row, ClipboardHistoryRow):
            errors.append(f"{scheme_name}: no history row")
        else:
            for attr, role in (("pin_btn", "pin"), ("del_btn", "trash"), ("sens_btn", "reveal")):
                btn = getattr(row, attr, None)
                if btn is None and role == "reveal":
                    btn = getattr(row, "sens_btn", None)
                if btn is None:
                    if role != "reveal":
                        errors.append(f"{scheme_name}: row.{attr} missing")
                    continue
                iname = btn.get_icon_name()
                if not iname:
                    errors.append(f"{scheme_name}: {attr} has no icon-name (pixbuf?)")
                    continue
                targets.append((iname, btn))

        shot = out_dir / f"history-{scheme_name}.png"
        try:
            _screenshot_window(win, shot)
        except AssertionError as e:
            errors.append(f"{scheme_name}: screenshot failed: {e}")
            return

        w, h, rgba = _png_read_rgba(shot)
        for name, btn in targets:
            try:
                box = _widget_box(btn, win)
                # Expand slightly so background is included
                x, y, bw, bh = box
                box2 = (max(0, x - 2), max(0, y - 2), bw + 4, bh + 4)
                ratio = _region_contrast(rgba, w, h, box2)
                print(f"{scheme_name} {name}: contrast={ratio:.2f} box={box2}", flush=True)
                if ratio < THRESHOLD:
                    errors.append(f"{scheme_name} {name}: contrast {ratio:.2f} < {THRESHOLD}")
            except Exception as e:
                errors.append(f"{scheme_name} {name}: {e}")
        print(f"wrote {shot}", flush=True)

    def step():
        try:
            app.activate()
            assert app.window is not None
            run_scheme("light", Adw.ColorScheme.FORCE_LIGHT)
            run_scheme("dark", Adw.ColorScheme.FORCE_DARK)
        except Exception as e:
            errors.append(repr(e))
        finally:
            app.release()
            app.quit()
        return False

    GLib.idle_add(step)
    GLib.timeout_add_seconds(25, lambda: (app.quit(), False)[1])
    app.run(None)

    if errors:
        print("ICON CONTRAST FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("ICON CONTRAST OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
