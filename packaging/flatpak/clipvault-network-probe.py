#!/usr/bin/env python3
"""Prove the Flatpak sandbox has no IP network.

Exit 0 if a TCP connect fails (expected). Exit 1 if it succeeds.
"""

from __future__ import annotations

import socket
import sys


def main() -> int:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2.0)
        sock.connect(("1.1.1.1", 443))
        sock.close()
        print("UNEXPECTED: TCP connect to 1.1.1.1:443 succeeded (network not blocked)")
        return 1
    except OSError as exc:
        print(f"OK: network blocked ({type(exc).__name__}: {exc})")
        return 0


if __name__ == "__main__":
    sys.exit(main())
