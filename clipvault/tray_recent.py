"""Build the last-N clipboard snapshot for the tray helper menu.

Labels are already masked when needed. Image thumbnails are tiny PNG bytes
(base64) decoded from history in memory — never written to disk.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

from .image_preview import load_scaled_texture
from .secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_AUTO,
    SecretDetector,
)

logger = logging.getLogger(__name__)

TRAY_RECENT_LIMIT = 5
TRAY_THUMB_MAX = 32
TEXT_LABEL_MAX = 48


def _truncate_one_line(text: str, max_len: int = TEXT_LABEL_MAX) -> str:
    line = (text or "").replace("\n", " ").replace("\r", " ").strip()
    if len(line) > max_len:
        return line[: max_len - 1] + "…"
    return line or "(empty)"


def _entry_ref(entry: dict) -> str:
    if entry.get("in_memory"):
        return f"m:{entry.get('id')}"
    return f"d:{entry.get('id')}"


def _pixbuf_png_bytes(pixbuf) -> bytes | None:
    try:
        ok, buf = pixbuf.save_to_bufferv("png", [], [])
        if ok and buf:
            return bytes(buf)
    except Exception:
        try:
            # Older GI signature
            buf = pixbuf.save_to_buffer("png")
            return bytes(buf) if buf else None
        except Exception as e:
            logger.debug("pixbuf→png failed: %s", e)
    return None


def _thumb_b64_from_image(data: bytes) -> tuple[str | None, int, int]:
    """Return (base64 png or None, full_w, full_h)."""
    loaded = load_scaled_texture(data, TRAY_THUMB_MAX)
    if loaded is None:
        return None, 0, 0
    full_w, full_h = loaded.full_width, loaded.full_height
    try:
        from gi.repository import (
            Gdk,  # noqa: F401
            GdkPixbuf,
        )

        # Re-decode at tray size into a pixbuf we can serialize (Texture→PNG
        # is awkward; load again with PixbufLoader for the small thumb).
        loader = GdkPixbuf.PixbufLoader()

        def on_size(loader, w, h):
            longest = max(int(w), int(h))
            if longest > TRAY_THUMB_MAX:
                scale = TRAY_THUMB_MAX / float(longest)
                loader.set_size(max(1, int(w * scale)), max(1, int(h * scale)))

        loader.connect("size-prepared", on_size)
        loader.write(data)
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return None, full_w, full_h
        raw = _pixbuf_png_bytes(pixbuf)
        if not raw:
            return None, full_w, full_h
        return base64.b64encode(raw).decode("ascii"), full_w, full_h
    except Exception as e:
        logger.debug("tray thumb encode failed: %s", e)
        return None, full_w, full_h


def paste_allowed(lock_mgr) -> bool:
    """Return True when a tray paste may touch the clipboard (CV-25).

    Applies any auto-lock that is due first, so an idle app that has not
    ticked yet still refuses. With no lock manager or the lock off, pasting
    is allowed.
    """
    if lock_mgr is None:
        return True
    lock_mgr.check_auto_lock()
    return not (lock_mgr.lock_enabled and lock_mgr.is_locked)


def build_tray_recent_payload(
    *,
    storage,
    memory_store,
    secret_detector: SecretDetector,
    config,
    lock_mgr=None,
    limit: int = TRAY_RECENT_LIMIT,
) -> dict[str, Any]:
    """Return a JSON-serializable tray menu snapshot."""
    show_everything = bool(config and getattr(config, "show_everything", False))
    enable_masking = bool(config.auto_mask_secrets) if config else True
    incognito = bool(config and config.incognito_mode)
    locked = False
    if lock_mgr is not None:
        locked_attr = getattr(lock_mgr, "is_locked", False)
        locked = bool(locked_attr() if callable(locked_attr) else locked_attr)

    payload: dict[str, Any] = {
        "incognito": incognito,
        "show_everything": show_everything,
        "locked": locked,
        "items": [],
        "thumb_mode": "icon-data",  # preferred; tray may fall back to label
    }
    if locked:
        return payload

    entries: list[dict] = []
    if memory_store:
        entries.extend(memory_store.get_all())
    if storage:
        entries.extend(storage.get_history(limit=limit * 2))

    # Most recent first (memory store + disk already roughly so; re-sort)
    def _ts(e: dict) -> str:
        return str(e.get("timestamp") or "")

    entries.sort(key=_ts, reverse=True)

    items: list[dict] = []
    for entry in entries:
        if len(items) >= limit:
            break
        etype = str(entry.get("type", ""))
        ref = _entry_ref(entry)
        override = entry.get("mask_override", MASK_OVERRIDE_AUTO)
        marked = bool(entry.get("marked_sensitive"))

        if etype == "text":
            text = entry.get("text") or ""
            # Tray/D-Bus export never honors Always-show: session readers must
            # not receive unmasked secret previews, whatever auto-mask says.
            # History-window reveal stays UI-only; only show_everything may
            # export readable labels (same rule as the image branch below).
            if show_everything:
                masked = False
            elif override != MASK_OVERRIDE_AUTO:
                masked = True
            else:
                masked = secret_detector.should_mask_in_ui(
                    text,
                    marked,
                    enable_masking,
                    password_manager_hint=bool(entry.get("password_manager_hint")),
                )
            label = secret_detector.get_masked_preview(text) if masked else _truncate_one_line(text)
            items.append(
                {
                    "id": ref,
                    "kind": "text",
                    "label": label,
                    "masked": masked,
                }
            )
            continue

        if etype.startswith("image"):
            data = entry.get("data") or b""
            # Tray never exports image thumbnails for Always-show / sensitive
            # entries — only show_everything may include thumb bytes.
            if show_everything:
                img_masked = False
            elif override == MASK_OVERRIDE_ALWAYS_MASK or marked:
                img_masked = True
            elif override != MASK_OVERRIDE_AUTO:
                # Always-show (and any non-auto override): keep tray masked.
                img_masked = True
            else:
                img_masked = False
            thumb_b64 = None
            full_w = full_h = 0
            if not img_masked and data:
                thumb_b64, full_w, full_h = _thumb_b64_from_image(data)
            if full_w <= 0 and data:
                # Best-effort dims from scaled texture even when masked label-only
                loaded = load_scaled_texture(data, TRAY_THUMB_MAX)
                if loaded:
                    full_w, full_h = loaded.full_width, loaded.full_height
            if img_masked:
                label = "•••• Hidden image"
            elif full_w and full_h:
                label = f"[Image {full_w}×{full_h}]"
            else:
                label = "[Image]"
            item: dict[str, Any] = {
                "id": ref,
                "kind": "image",
                "label": label,
                "masked": img_masked,
                "width": full_w,
                "height": full_h,
            }
            if thumb_b64 and not img_masked:
                item["thumb_b64"] = thumb_b64
            items.append(item)

    payload["items"] = items
    return payload


def dumps_tray_recent(payload: dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
