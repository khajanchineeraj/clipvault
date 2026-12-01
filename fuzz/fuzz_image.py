#!/usr/bin/env python3
"""Atheris fuzz target: malformed / huge clipboard image bytes."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import atheris

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Gdk needs a display for Texture in some paths; Xvfb is provided by run_fuzz.sh
os.environ.setdefault("GDK_BACKEND", "x11")
os.environ.setdefault("NO_AT_BRIDGE", "1")
os.environ.setdefault("GTK_A11Y", "none")

with atheris.instrument_imports():
    from clipvault.image_preview import load_scaled_texture


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    raw = fdp.ConsumeBytes(min(65536, max(0, fdp.remaining_bytes())))
    # Must return None or ImageTexture; never raise / hang.
    result = load_scaled_texture(raw, max_edge=fdp.ConsumeIntInRange(1, 512))
    if result is not None:
        assert result.width >= 1 and result.height >= 1
        assert result.full_width >= 1 and result.full_height >= 1


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
