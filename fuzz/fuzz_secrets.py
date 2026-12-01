#!/usr/bin/env python3
"""Atheris fuzz target: secret detector + masking heuristics."""

from __future__ import annotations

import sys
from pathlib import Path

import atheris

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

with atheris.instrument_imports():
    from clipvault.secrets import (
        MASK_OVERRIDE_ALWAYS_MASK,
        MASK_OVERRIDE_ALWAYS_SHOW,
        MASK_OVERRIDE_AUTO,
        SecretDetector,
    )

_DETECTOR = SecretDetector(
    enable_heuristics=True, dictionary_words=frozenset(), path_names=frozenset()
)
_OVERRIDES = (
    MASK_OVERRIDE_AUTO,
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    "bogus",
    "",
)


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    # Mix unicode and raw bytes decoded lossily
    if fdp.ConsumeBool():
        text = fdp.ConsumeUnicodeNoSurrogates(min(4096, fdp.remaining_bytes() or 1))
    else:
        raw = fdp.ConsumeBytes(min(4096, fdp.remaining_bytes() or 1))
        text = raw.decode("utf-8", errors="replace")

    override = _OVERRIDES[fdp.ConsumeUInt(len(_OVERRIDES))]
    marked = fdp.ConsumeBool()
    enable = fdp.ConsumeBool()
    pm_hint = fdp.ConsumeBool()
    show_all = fdp.ConsumeBool()

    is_sens, reason = _DETECTOR.is_sensitive(text, password_manager_hint=pm_hint)
    assert isinstance(is_sens, bool)
    assert isinstance(reason, str)

    masked = _DETECTOR.should_mask_in_ui(
        text,
        marked,
        enable,
        mask_override=override,
        password_manager_hint=pm_hint,
        show_everything=show_all,
    )
    assert isinstance(masked, bool)
    if show_all:
        assert masked is False

    preview = _DETECTOR.get_masked_preview(text)
    assert isinstance(preview, str) and preview

    note = _DETECTOR.get_safe_notification_text(text, is_sensitive=is_sens)
    assert isinstance(note, str)


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
