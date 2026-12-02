"""Bundled What's new content (never fetched from the network)."""

from __future__ import annotations

from pathlib import Path

from . import __version__

DATA = Path(__file__).resolve().parent / "data" / "whats_new.md"


def bundled_path() -> Path:
    return DATA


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
    ver = version or __version__
    seen = ""
    if config is not None:
        seen = str(config.get("whats_new_seen_version", "") or "")
    return seen != ver


def mark_notice_seen(config, version: str | None = None) -> None:
    if config is None:
        return
    config.set("whats_new_seen_version", version or __version__)
