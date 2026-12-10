"""Static checks for Flatpak finish-args and Snap plugs (no network)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLATPAK_MANIFEST = ROOT / "packaging" / "flatpak" / "io.github.khajanchineeraj.ClipVault.yml"
FLATHUB_MANIFEST = ROOT / "flathub" / "io.github.khajanchineeraj.ClipVault.yml"
SNAPCRAFT = ROOT / "snap" / "snapcraft.yaml"

NETWORK_FINISH_ARG_RE = re.compile(
    r"--share=network|--socket=system-bus|--device=all|"
    r"--allow=devel|--filesystem=host"
)
NETWORK_PLUG_RE = re.compile(
    r"\b(network|network-bind|network-control|network-manager|"
    r"network-observe|firewall-control|netlink-connector)\b"
)


def _finish_args_block(text: str) -> str:
    lines: list[str] = []
    in_block = False
    for line in text.splitlines(keepends=True):
        if line.startswith("finish-args:"):
            in_block = True
            continue
        if in_block:
            if line.startswith("  ") or line.strip() == "":
                lines.append(line)
                continue
            break
    block = "".join(lines)
    if "- --" not in block:
        raise AssertionError("finish-args block not found")
    return block


def _snap_plugs(text: str) -> list[str]:
    plugs: list[str] = []
    in_plugs = False
    for line in text.splitlines():
        if re.match(r"^\s+plugs:\s*$", line):
            in_plugs = True
            continue
        if in_plugs:
            m = re.match(r"^\s+-\s+(\S+)\s*$", line)
            if m:
                plugs.append(m.group(1))
                continue
            if line.strip() and not line.strip().startswith("#"):
                in_plugs = False
    return plugs


class TestFlatpakManifest(unittest.TestCase):
    def test_no_network_finish_args(self):
        for path in (FLATPAK_MANIFEST, FLATHUB_MANIFEST):
            text = path.read_text(encoding="utf-8")
            block = _finish_args_block(text)
            args = [
                line.strip()[2:].strip()
                for line in block.splitlines()
                if line.strip().startswith("- ")
            ]
            joined = "\n".join(args)
            self.assertNotIn("--share=network", args)
            self.assertIsNone(NETWORK_FINISH_ARG_RE.search(joined))
            for required in (
                "--socket=wayland",
                "--socket=fallback-x11",
                "--share=ipc",
                "--talk-name=org.freedesktop.secrets",
                "--talk-name=org.kde.StatusNotifierWatcher",
            ):
                self.assertIn(required, args, msg=f"{path.name} missing {required}")
            # Flatpak grants app-id own-name and portal talk-names automatically;
            # listing them fails flatpak-builder-lint.
            for forbidden in (
                "--own-name=io.github.khajanchineeraj.ClipVault",
                "--talk-name=org.freedesktop.portal.Desktop",
            ):
                self.assertNotIn(forbidden, args, msg=f"{path.name} must omit {forbidden}")

    def test_runtime_gnome_stable(self):
        text = FLATPAK_MANIFEST.read_text(encoding="utf-8")
        self.assertIn("org.gnome.Platform", text)
        self.assertIn('runtime-version: "51"', text)


class TestSnapcraft(unittest.TestCase):
    def test_strict_and_no_network_plugs(self):
        text = SNAPCRAFT.read_text(encoding="utf-8")
        self.assertIn("confinement: strict", text)
        plugs = _snap_plugs(text)
        self.assertTrue(plugs, "expected at least one plugs list")
        for plug in plugs:
            self.assertIsNone(
                NETWORK_PLUG_RE.fullmatch(plug),
                msg=f"network-related plug not allowed: {plug}",
            )
        for required in ("wayland", "x11", "desktop", "password-manager-service"):
            self.assertIn(required, plugs)


class TestSystemdUserUnit(unittest.TestCase):
    def test_already_running_exit_is_not_a_crash(self):
        """A second instance must not restart-loop the unit into its start limit."""
        from clipvault.paths import EXIT_ALREADY_RUNNING

        for rel in ("clipvault.service", "debian/clipvault.user.service"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            statuses = re.findall(r"^SuccessExitStatus=(.+)$", text, re.MULTILINE)
            codes = {c for line in statuses for c in line.split()}
            self.assertIn(str(EXIT_ALREADY_RUNNING), codes, msg=rel)
            self.assertIn("Restart=on-failure", text, msg=rel)

    def test_no_memory_deny_write_execute(self):
        for rel in ("clipvault.service", "debian/clipvault.user.service"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn(
                "MemoryDenyWriteExecute=true",
                text,
                msg=f"{rel} must not set MDWE (breaks CPython)",
            )
            self.assertIn("ReadWritePaths=", text)
            self.assertIn("%t", text, msg=f"{rel} must allow XDG_RUNTIME_DIR (%t)")
            self.assertIn(
                "%h/.cache/clipvault",
                text,
                msg=f"{rel} must allow icon-theme cache fallback",
            )
