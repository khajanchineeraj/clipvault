"""Bundled What's new content (never fetched from the network)."""

from __future__ import annotations

import re
from pathlib import Path

from . import __version__

DATA = Path(__file__).resolve().parent / "data" / "whats_new.md"

# Written only by What's-new-aware ClipVault on a true fresh install.
# Older versions never created this file — its absence marks an upgrade.
# It holds the version that was installed (0.3.8 wrote just "1").
INSTALL_MARKER_NAME = "whats_new_install_marker"
_VERSION_RE = re.compile(r"^\d+(?:\.\d+)+$")


def bundled_path() -> Path:
    return DATA


def install_marker_path(config) -> Path:
    """Path to the fresh-install marker beside config.json."""
    return Path(config.config_path).parent / INSTALL_MARKER_NAME


def _write_install_marker(config, version: str) -> None:
    path = install_marker_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{version}\n", encoding="utf-8")


def _installed_version(marker: Path) -> str | None:
    """Version recorded in the install marker; None for an old "1" marker."""
    try:
        text = marker.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if _VERSION_RE.match(text) else None


def load_whats_new_markdown(version: str | None = None) -> str:
    """Return markdown for the current (or given) app version from the bundle."""
    ver = version or __version__
    if not DATA.is_file():
        return (
            f"# What's new in ClipVault {ver}\n\nRelease notes were not bundled with this build.\n"
        )
    text = DATA.read_text(encoding="utf-8")
    # Guard: refuse to show notes that clearly belong to another version header.
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if ver not in first and f"ClipVault {ver}" not in text[:200]:
        return (
            f"# What's new in ClipVault {ver}\n\n"
            "Bundled notes do not match this version. "
            "Rebuild with scripts/bundle_whats_new.py.\n"
        )
    return text


def markdown_to_pango_markup(md: str) -> str:
    """Very small offline markdown→Pango mapping for the What's new page."""
    import html as html_mod

    lines_out: list[str] = []
    for raw in md.splitlines():
        line = raw.rstrip()
        if not line:
            lines_out.append("")
            continue
        if line.startswith("# "):
            lines_out.append(
                f"<span size='x-large' weight='bold'>{html_mod.escape(line[2:])}</span>"
            )
        elif line.startswith("### "):
            lines_out.append(f"<span size='large' weight='bold'>{html_mod.escape(line[4:])}</span>")
        elif line.startswith("## "):
            lines_out.append(f"<span size='large' weight='bold'>{html_mod.escape(line[3:])}</span>")
        elif line.startswith("- "):
            body = html_mod.escape(line[2:])
            body = body.replace("`", "")
            lines_out.append(f"• {body}")
        else:
            lines_out.append(html_mod.escape(line))
    return "\n".join(lines_out)


def should_show_notice(config, version: str | None = None) -> bool:
    """Show the upgrade banner only after a real version change — never on fresh install.

    Fresh install: new config directory → write install marker + baseline versions, stay quiet.
    Fresh install, but the window first opens after an upgrade (e.g. only the daemon or
    CLI ran before): the marker holds the installed version, so the newer version shows.
    Upgrade (including no config.json): config dir already existed and no marker (older
    ClipVault never created it) → show once.
    After dismiss/open: ``whats_new_seen_version`` matches current → hidden.
    """
    ver = version or __version__
    if config is None:
        return False
    prev = str(config.get("whats_new_last_running_version", "") or "")
    seen = str(config.get("whats_new_seen_version", "") or "")
    if not prev:
        marker = install_marker_path(config)
        if marker.is_file():
            # Fresh-install marker already present: the installed version is the
            # baseline. Quiet unless the app was upgraded before the window opened.
            installed = _installed_version(marker) or ver
            config.set("whats_new_last_running_version", ver)
            if installed == ver:
                config.set("whats_new_seen_version", ver)
                return False
            return seen != ver
        # No marker: older ClipVault never created it. New config dir → fresh;
        # existing config dir (even without config.json) → upgrade into this feature.
        dir_existed = bool(getattr(config, "config_dir_existed_on_load", True))
        if not dir_existed:
            _write_install_marker(config, ver)
            config.set("whats_new_last_running_version", ver)
            config.set("whats_new_seen_version", ver)
            return False
        config.set("whats_new_last_running_version", ver)
        return seen != ver
    if prev != ver:
        # Version bumped since last run
        config.set("whats_new_last_running_version", ver)
        return seen != ver
    return seen != ver


def mark_notice_seen(config, version: str | None = None) -> None:
    if config is None:
        return
    ver = version or __version__
    config.set("whats_new_seen_version", ver)
    config.set("whats_new_last_running_version", ver)
