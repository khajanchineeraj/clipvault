#!/usr/bin/env python3
"""Atheris fuzz target: AES-GCM decrypt + corrupted history row handling."""

from __future__ import annotations

import contextlib
import sqlite3
import sys
import tempfile
from pathlib import Path

import atheris

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

with atheris.instrument_imports():
    from clipvault.crypto import CryptoManager
    from clipvault.storage import ClipboardStorage

_KEY = b"\x11" * 32


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    crypto = CryptoManager()
    crypto.set_key(_KEY)

    blob = fdp.ConsumeBytes(min(8192, max(0, fdp.remaining_bytes())))
    # Direct decrypt paths must raise ValueError (or never hang), never crash.
    with contextlib.suppress(ValueError):
        crypto.decrypt(blob)
    with contextlib.suppress(ValueError):
        crypto.decrypt_text(blob)

    # Valid ciphertext then truncate / flip
    plain = fdp.ConsumeBytes(min(256, max(1, fdp.remaining_bytes() or 1)))
    try:
        good = crypto.encrypt(plain)
    except Exception:
        return
    mut = bytearray(good)
    if mut:
        idx = fdp.ConsumeUInt(len(mut))
        mut[idx] ^= 0xFF
    with contextlib.suppress(ValueError):
        crypto.decrypt(bytes(mut))
    if len(good) > 4:
        with contextlib.suppress(ValueError):
            crypto.decrypt(good[: fdp.ConsumeUInt(len(good))])

    # Bad DB rows: insert garbage encrypted_content; get_history must skip, not crash.
    with tempfile.TemporaryDirectory(prefix="clipvault-fuzz-store-") as tmp:
        db = Path(tmp) / "history.db"
        storage = ClipboardStorage(db_path=db, crypto_manager=crypto, max_history=50)
        # Legitimate row
        storage.add_text("seed-ok")
        conn = sqlite3.connect(str(db))
        try:
            conn.execute(
                """
                INSERT INTO clipboard_history
                  (content_type, encrypted_content, content_hash, timestamp)
                VALUES (?, ?, ?, datetime('now'))
                """,
                (
                    "text" if fdp.ConsumeBool() else "image/png",
                    blob if blob else b"\x00" * 3,
                    f"fuzz-{fdp.ConsumeUInt(10**9)}",
                ),
            )
            conn.commit()
        finally:
            conn.close()
        hist = storage.get_history(limit=20)
        assert isinstance(hist, list)
        # Corrupted row skipped; at least the good seed may remain
        for entry in hist:
            assert "id" in entry
            assert "type" in entry


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
