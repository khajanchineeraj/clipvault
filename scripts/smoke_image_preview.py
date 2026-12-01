#!/usr/bin/env python3
"""Real GTK smoke: image history rows show in-memory Gtk.Picture thumbnails.

Loads encrypted history (or injects a PNG), opens ClipboardHistoryWindow under
Xvfb, asserts non-empty Picture/texture dimensions, screenshots light+dark,
and verifies no plaintext image files were written under ~/.cache or /tmp.
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import zlib
from pathlib import Path


def _png(width: int, height: int, rgb=(0xE2, 0x5A, 0x3C)) -> bytes:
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


def _list_image_files(root: Path) -> set[str]:
    if not root.exists():
        return set()
    out: set[str] = set()
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        suf = p.suffix.lower()
        if suf in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff"}:
            out.add(str(p.resolve()))
        # Also flag suspiciously large raw dumps without extension under clipvault cache
        if "clipvault" in str(p).lower() and suf == "" and p.stat().st_size > 64:
            head = p.read_bytes()[:8]
            if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff"):
                out.add(str(p.resolve()))
    return out


def _screenshot_window(win, path: Path) -> None:
    surface = win.get_surface()
    if surface is None:
        raise AssertionError("window has no surface")
    import subprocess

    from gi.repository import GdkX11  # type: ignore

    if not isinstance(surface, GdkX11.X11Surface):
        raise AssertionError("need X11 surface for screenshot")
    xid = surface.get_xid()
    r = subprocess.run(
        ["import", "-window", str(xid), str(path)],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0 or not path.is_file():
        raise AssertionError(r.stderr or r.stdout or "import failed")


def main() -> int:
    home = Path(os.environ.get("HOME") or tempfile.mkdtemp(prefix="clipvault-img-home-"))
    runtime = Path(
        os.environ.get("XDG_RUNTIME_DIR") or tempfile.mkdtemp(prefix="clipvault-img-run-")
    )
    if not os.environ.get("XDG_RUNTIME_DIR"):
        os.chmod(runtime, 0o700)
        os.environ["XDG_RUNTIME_DIR"] = str(runtime)
    os.environ.setdefault("HOME", str(home))
    os.environ.setdefault("XDG_CONFIG_HOME", str(home / ".config"))
    os.environ.setdefault("XDG_DATA_HOME", str(home / ".local" / "share"))
    os.environ.setdefault("XDG_CACHE_HOME", str(home / ".cache"))
    os.environ.setdefault("GDK_BACKEND", "x11")
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    os.environ["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"

    # Prefer installed package when CLIPVAULT_USE_INSTALLED=1 (GNOME / .deb smokes).
    # Otherwise keep repo PYTHONPATH first so local/ci edits are what we test.
    if os.environ.get("CLIPVAULT_USE_INSTALLED") == "1" and Path("/usr/lib/clipvault").is_dir():
        sys.path = [p for p in sys.path if p != "/usr/lib/clipvault"]
        sys.path.insert(0, "/usr/lib/clipvault")

    out_dir = Path(os.environ.get("CLIPVAULT_IMAGE_PREVIEW_OUT", "/tmp/clipvault-image-preview"))
    out_dir.mkdir(parents=True, exist_ok=True)

    cache_root = Path(os.environ["XDG_CACHE_HOME"])
    tmp_root = Path("/tmp")
    before_cache = _list_image_files(cache_root)
    before_tmp = _list_image_files(tmp_root)

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib, Gtk

    from clipvault.config import Config
    from clipvault.crypto import CryptoManager, get_keyring_manager
    from clipvault.gui import ClipboardHistoryRow, ClipVaultApp
    from clipvault.lock import LockManager
    from clipvault.memory_store import MemorySensitiveStore
    from clipvault.secrets import SecretDetector
    from clipvault.storage import ClipboardStorage

    class FakeMonitor:
        last_image = None

        def set_clipboard_text(self, text: str):
            pass

        def set_clipboard_image(self, data: bytes):
            self.last_image = data

        def set_paused(self, paused: bool):
            pass

        def start(self):
            pass

        def stop(self):
            pass

    crypto = CryptoManager()
    key = get_keyring_manager().retrieve_key()
    if key:
        crypto.set_key(key)
    else:
        key = crypto.generate_key()
        crypto.set_key(key)
        get_keyring_manager().store_key(key)

    storage = ClipboardStorage(crypto_manager=crypto, max_history=50)
    hist = storage.get_history(limit=50)
    images = [e for e in hist if str(e.get("type", "")).startswith("image/")]
    src_w, src_h = 160, 80
    # Always add a known non-square PNG so dimensions are assertable
    png = _png(src_w, src_h)
    assert storage.add_image(png, "png")
    hist = storage.get_history(limit=50)
    images = [e for e in hist if str(e.get("type", "")).startswith("image/")]
    assert images, "expected an image history entry"
    entry = images[0]
    data = entry.get("data") or b""
    assert data.startswith(b"\x89PNG"), "decrypted image must be PNG bytes in memory"
    # Prefer the entry we just added (matching size when decoded)
    for e in images:
        if e.get("data") == png:
            entry = e
            data = png
            break

    monitor = FakeMonitor()
    app = ClipVaultApp(
        storage=storage,
        monitor=monitor,
        secret_detector=SecretDetector(),
        lock_mgr=LockManager(),
        memory_store=MemorySensitiveStore(),
        config=Config(),
        auto_clear=None,
        daemon=None,
    )
    app.props.application_id = "io.github.khajanchineeraj.ClipVault.ImagePreviewSmoke"
    app.hold()
    errors: list[str] = []

    def assert_row(win, scheme_name: str) -> None:
        win.refresh_history()
        win.set_visible(True)
        win.present()
        for _ in range(40):
            GLib.MainContext.default().iteration(False)

        row = None
        i = 0
        while True:
            r = win.history_list.get_row_at_index(i)
            if r is None:
                break
            if isinstance(r, ClipboardHistoryRow) and str(r.entry.get("type", "")).startswith(
                "image"
            ):
                row = r
                break
            i += 1
        if row is None:
            errors.append(f"{scheme_name}: no image ClipboardHistoryRow")
            return
        pic = row.thumb_picture
        if pic is None:
            errors.append(f"{scheme_name}: thumb_picture missing (masked?)")
            return
        if not isinstance(pic, Gtk.Picture):
            errors.append(f"{scheme_name}: expected Gtk.Picture, got {type(pic)}")
            return
        paintable = pic.get_paintable()
        if paintable is None:
            errors.append(f"{scheme_name}: Picture has no paintable/texture")
            return
        iw = int(paintable.get_intrinsic_width())
        ih = int(paintable.get_intrinsic_height())
        if iw <= 0 or ih <= 0:
            errors.append(f"{scheme_name}: empty texture dims {iw}x{ih}")
            return
        # Scaled down from source; aspect roughly preserved
        if max(iw, ih) > 72 + 2:
            errors.append(f"{scheme_name}: thumb edge {max(iw, ih)} exceeds cap")
        if row._image_full_size[0] > 0:
            exp_ratio = row._image_full_size[0] / row._image_full_size[1]
            got_ratio = iw / ih
            if abs(exp_ratio - got_ratio) > 0.15:
                errors.append(f"{scheme_name}: aspect {got_ratio:.3f} != full {exp_ratio:.3f}")
        print(
            f"{scheme_name}: Picture {iw}x{ih} full={row._image_full_size}",
            flush=True,
        )

        shot = out_dir / f"image-rows-{scheme_name}.png"
        try:
            _screenshot_window(win, shot)
            print(f"wrote {shot}", flush=True)
            arts = Path("/opt/cursor/artifacts")
            if arts.is_dir():
                dest = arts / f"clipvault-image-rows-{scheme_name}.png"
                dest.write_bytes(shot.read_bytes())
                print(f"wrote {dest}", flush=True)
        except Exception as e:
            errors.append(f"{scheme_name}: screenshot failed: {e}")

        # Paste path still uses original bytes (after screenshot)
        win._on_row_activated(win.history_list, row)
        if not (monitor.last_image and monitor.last_image.startswith(b"\x89PNG")):
            errors.append(f"{scheme_name}: paste did not set original PNG on clipboard")
        elif monitor.last_image != data:
            errors.append(f"{scheme_name}: paste bytes differ from stored original")
        win.set_visible(True)

    def step():
        try:
            app.activate()
            win = app.window
            assert win is not None
            if hasattr(win, "unlock_box"):
                win.unlock_box.set_visible(False)
            if hasattr(win, "main_box"):
                win.main_box.set_visible(True)
            sm = Adw.StyleManager.get_default()
            sm.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
            assert_row(win, "light")
            sm.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            assert_row(win, "dark")

            after_cache = _list_image_files(cache_root)
            after_tmp = _list_image_files(tmp_root)
            # Allow our intentional screenshot outputs under out_dir / artifacts only
            new_cache = after_cache - before_cache
            new_tmp = {
                p
                for p in (after_tmp - before_tmp)
                if not p.startswith(str(out_dir.resolve())) and "/opt/cursor/artifacts" not in p
            }
            if new_cache:
                errors.append(
                    f"plaintext image files appeared under cache: {sorted(new_cache)[:5]}"
                )
            if new_tmp:
                errors.append(f"plaintext image files appeared under /tmp: {sorted(new_tmp)[:5]}")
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
        print("IMAGE PREVIEW SMOKE FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("IMAGE PREVIEW SMOKE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
