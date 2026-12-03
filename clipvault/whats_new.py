"""Bundled What's new content (never fetched from the network)."""

from __future__ import annotations

from pathlib import Path

from . import __version__

DATA = Path(__file__).resolve().parent / "data" / "whats_new.md"
# Written only by ClipVault ≥0.3.8 What's new — older releases never created this.
INSTALL_MARKER_NAME = "whats_new_install_marker"


def bundled_path() -> Path:
    return DATA


def _marker_path(config) -> Path:
    if config is not None and getattr(config, "config_path", None) is not None:
        return Path(config.config_path).parent / INSTALL_MARKER_NAME
    from .paths import config_dir

    return config_dir() / INSTALL_MARKER_NAME


def _prior_clipvault_artifacts(config) -> bool:
    """True when this machine already had ClipVault state (upgrade / returning user).

    When ``config.config_path`` is set (including tests), only that directory is
    inspected so a custom temp config cannot be polluted by the host XDG tree.
    """
    cfg_path = Path(config.config_path) if config is not None else None
    if cfg_path is not None and cfg_path.is_file():
        return True
    roots: list[Path] = []
    if cfg_path is not None:
        roots.append(cfg_path.parent)
    else:
        try:
            from .paths import config_dir, data_dir

            roots.extend([config_dir(), data_dir()])
        except Exception:
            pass
    seen: set[Path] = set()
    for root in roots:
        try:
            root = root.resolve()
        except OSError:
            continue
        if root in seen or not root.is_dir():
            continue
        seen.add(root)
        try:
            for child in root.iterdir():
                name = child.name
                if name in (INSTALL_MARKER_NAME,):
                    continue
                # Ignore empty dirs; any file or non-empty tree counts.
                if child.is_file():
                    return True
                if child.is_dir() and any(child.iterdir()):
                    return True
        except OSError:
            continue
    return False


def _ensure_marker(config) -> None:
    path = _marker_path(config)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            path.write_text("1\n", encoding="utf-8")
    except OSError:
        pass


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

    Fresh install is detected with ``whats_new_install_marker`` (absent on older
    ClipVault releases), not merely by whether ``config.json`` exists — upgrades
    that never wrote settings still see the notice once.
    """
    ver = version or __version__
    if config is None:
        return False
    prev = str(config.get("whats_new_last_running_version", "") or "")
    seen = str(config.get("whats_new_seen_version", "") or "")
    marker = _marker_path(config)
    if not prev:
        if marker.is_file():
            # Marker present but keys empty (odd): treat as already baselined.
            config.set("whats_new_last_running_version", ver)
            config.set("whats_new_seen_version", ver)
            return False
        if _prior_clipvault_artifacts(config):
            # Upgrade / returning user into this feature: show until seen.
            _ensure_marker(config)
            config.set("whats_new_last_running_version", ver)
            return seen != ver
        # True fresh install: baseline both keys; never flash the banner.
        _ensure_marker(config)
        config.set("whats_new_last_running_version", ver)
        config.set("whats_new_seen_version", ver)
        return False
    _ensure_marker(config)
    if prev != ver:
        config.set("whats_new_last_running_version", ver)
        return seen != ver
    return seen != ver


def mark_notice_seen(config, version: str | None = None) -> None:
    if config is None:
        return
    ver = version or __version__
    _ensure_marker(config)
    config.set("whats_new_seen_version", ver)
    config.set("whats_new_last_running_version", ver)
