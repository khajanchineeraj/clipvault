#!/usr/bin/env python3
"""Build ClipVault's bundled hicolor icon-theme overlay from data/icons/*.svg.

Used at package-build time (deb / flatpak / snap / debian). Runtime never
writes under the install tree — it only adds the prebuilt theme to the
Gtk.IconTheme search path (or, as a last resort, materializes a copy under
$XDG_CACHE_HOME/clipvault).

Only ClipVault-specific icons are installed into the overlay so Adwaita's
``*-symbolic`` glyphs (clear/pin/trash/…) keep GTK recoloring. Stock-name
SVGs remain under ``data/icons/`` as file fallbacks when a theme lacks them.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SRC = ROOT / "clipvault" / "data" / "icons"
DEFAULT_DEST = ROOT / "clipvault" / "data" / "icon-theme"

APP_ICON_NAME = "io.github.khajanchineeraj.ClipVault"
TRAY_ICON_NAME = "clipvault-symbolic"

# Fallbacks kept on disk for ensure_image_fallback / missing themes — NOT
# installed into the overlay (would shadow Adwaita's recolored symbolics).
BUNDLED_SYMBOLIC_FALLBACKS = (
    "edit-paste-symbolic",
    "edit-clear-all-symbolic",
    "open-menu-symbolic",
    "system-search-symbolic",
    "user-trash-symbolic",
    "view-pin-symbolic",
    "view-reveal-symbolic",
    "view-conceal-symbolic",
    "system-lock-screen-symbolic",
    "security-high-symbolic",
    "security-medium-symbolic",
    "network-offline-symbolic",
    "preferences-system-symbolic",
    "preferences-other-symbolic",
    "input-keyboard-symbolic",
    "help-about-symbolic",
    "dialog-warning-symbolic",
    "list-add-symbolic",
)

INDEX_THEME = """\
[Icon Theme]
Name=ClipVaultFallback
Comment=ClipVault app + tray icons (Adwaita supplies UI symbolics)
Directories=scalable/apps,scalable/status

[scalable/apps]
Size=128
Type=Scalable
MinSize=1
MaxSize=512

[scalable/status]
Size=16
Type=Scalable
MinSize=1
MaxSize=256
"""


def build_icon_theme(src: Path, dest: Path) -> Path:
    """Materialize a hicolor overlay under *dest* from SVG files in *src*."""
    if not src.is_dir():
        raise FileNotFoundError(f"icon source directory missing: {src}")

    hicolor = dest / "hicolor"
    apps = hicolor / "scalable" / "apps"
    status = hicolor / "scalable" / "status"
    apps.mkdir(parents=True, exist_ok=True)
    status.mkdir(parents=True, exist_ok=True)

    (hicolor / "index.theme").write_text(INDEX_THEME, encoding="utf-8")

    copied = 0
    tray = src / f"{TRAY_ICON_NAME}.svg"
    if tray.is_file():
        shutil.copy2(tray, apps / f"{TRAY_ICON_NAME}.svg")
        shutil.copy2(tray, status / f"{TRAY_ICON_NAME}.svg")
        copied += 1

    app = src / f"{APP_ICON_NAME}.svg"
    if app.is_file():
        shutil.copy2(app, apps / f"{APP_ICON_NAME}.svg")
        copied += 1

    if copied == 0:
        raise RuntimeError(f"no ClipVault app/tray SVG icons found under {src}")
    return dest


def install_into_hicolor_share(theme_root: Path, share_icons: Path) -> None:
    """Copy scalable SVGs into a system/share hicolor tree (e.g. /usr/share/icons)."""
    src_hicolor = theme_root / "hicolor"
    if not src_hicolor.is_dir():
        raise FileNotFoundError(theme_root)
    for svg in src_hicolor.rglob("*.svg"):
        rel = svg.relative_to(src_hicolor)
        dest = share_icons / "hicolor" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(svg, dest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument(
        "--also-hicolor",
        type=Path,
        default=None,
        help="Also copy SVGs into DIR/hicolor/... (e.g. deb DESTDIR/usr/share/icons)",
    )
    parser.add_argument("--clean", action="store_true", help="Remove dest before building")
    args = parser.parse_args(argv)

    if args.clean and args.dest.exists():
        shutil.rmtree(args.dest)

    root = build_icon_theme(args.src, args.dest)
    print(f"Built icon theme at {root}")
    if args.also_hicolor is not None:
        install_into_hicolor_share(root, args.also_hicolor)
        print(f"Installed scalable icons under {args.also_hicolor / 'hicolor'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
