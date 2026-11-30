#!/usr/bin/env python3
"""Flatpak entry point for the ClipVault daemon."""

from clipvault.daemon import main

if __name__ == "__main__":
    raise SystemExit(main())
