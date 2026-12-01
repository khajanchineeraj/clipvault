#!/usr/bin/env python3
"""Atheris fuzz target: config.json / preferences parsing."""

from __future__ import annotations

import json
import logging
import sys
import tempfile
from pathlib import Path

import atheris

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

with atheris.instrument_imports():
    from clipvault.config import Config

logging.getLogger("clipvault.config").setLevel(logging.CRITICAL)


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    # Either raw bytes written as file, or structured JSON-ish object
    with tempfile.TemporaryDirectory(prefix="clipvault-fuzz-cfg-") as tmp:
        path = Path(tmp) / "config.json"
        if fdp.ConsumeBool():
            path.write_bytes(fdp.ConsumeBytes(min(8192, max(0, fdp.remaining_bytes()))))
        else:
            obj = {
                "max_history": fdp.ConsumeIntInRange(-10, 10_000_000)
                if fdp.ConsumeBool()
                else fdp.ConsumeUnicodeNoSurrogates(32),
                "auto_mask_secrets": fdp.ConsumeBool()
                if fdp.ConsumeBool()
                else fdp.ConsumeUnicodeNoSurrogates(8),
                "show_everything": fdp.ConsumeBool(),
                "incognito_duration_minutes": fdp.ConsumeUnicodeNoSurrogates(16)
                if fdp.ConsumeBool()
                else fdp.ConsumeIntInRange(-5, 120),
                "auto_clear_seconds": fdp.ConsumeUnicodeNoSurrogates(8)
                if fdp.ConsumeBool()
                else fdp.ConsumeIntInRange(-1, 3600),
                "ignored_apps": fdp.ConsumeUnicodeNoSurrogates(64)
                if fdp.ConsumeBool()
                else ["App", 123, None],
                "keyboard_shortcut": fdp.ConsumeUnicodeNoSurrogates(64),
                "not_a_real_key": fdp.ConsumeBytes(32).decode("latin-1", errors="replace"),
            }
            path.write_text(json.dumps(obj), encoding="utf-8")

        cfg = Config(config_path=path)
        # Property accessors must not crash
        _ = cfg.max_history
        _ = cfg.auto_mask_secrets
        _ = cfg.show_everything
        _ = cfg.incognito_mode
        _ = cfg.incognito_duration_minutes
        _ = cfg.ignored_apps
        _ = cfg.keyboard_shortcut
        _ = cfg.enable_tray_icon
        _ = cfg.memory_only_sensitive
        _ = cfg.auto_clear_seconds
        _ = cfg.skip_password_managers
        assert isinstance(cfg.max_history, int)
        assert isinstance(cfg.ignored_apps, list)
        assert isinstance(cfg.keyboard_shortcut, str)
        assert isinstance(cfg.auto_clear_seconds, int)


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
