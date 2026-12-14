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


USER_UNITS = ("clipvault.service", "debian/clipvault.user.service")
# Directives that change the capability bounding/ambient set. A systemd user
# manager cannot do that; systemd 259 refuses to start the unit with
# 218/CAPABILITIES (CV-16). Checked with `systemd-run --user -p ... /bin/true`.
USER_MANAGER_CAPABILITY_DIRECTIVES = (
    "AmbientCapabilities",
    "CapabilityBoundingSet",
    "PrivateDevices",
    "ProtectClock",
    "ProtectKernelLogs",
    "ProtectKernelModules",
)


def _unit_directives(text: str) -> dict[str, list[str]]:
    directives: dict[str, list[str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        directives.setdefault(key.strip(), []).append(value.strip())
    return directives


class TestSystemdUserUnit(unittest.TestCase):
    def test_already_running_exit_is_not_a_crash(self):
        """A second instance must not restart-loop the unit into its start limit."""
        # Literal 3, not the constant: this must fail (not error) on a tree
        # without EXIT_ALREADY_RUNNING. test_already_running_status_matches_units
        # ties the constant to this value.
        for rel in USER_UNITS:
            directives = _unit_directives((ROOT / rel).read_text(encoding="utf-8"))
            codes = {c for line in directives.get("SuccessExitStatus", []) for c in line.split()}
            self.assertIn("3", codes, msg=rel)
            self.assertEqual(directives.get("Restart"), ["on-failure"], msg=rel)

    def test_already_running_status_matches_units(self):
        from clipvault import paths

        self.assertEqual(getattr(paths, "EXIT_ALREADY_RUNNING", None), 3)

    def test_no_capability_directives_a_user_manager_cannot_apply(self):
        for rel in USER_UNITS:
            directives = _unit_directives((ROOT / rel).read_text(encoding="utf-8"))
            for key in USER_MANAGER_CAPABILITY_DIRECTIVES:
                self.assertNotIn(
                    key,
                    directives,
                    msg=f"{rel}: {key}= changes capabilities; user units fail (CV-16)",
                )

    def test_keeps_hardening_and_no_network(self):
        for rel in USER_UNITS:
            directives = _unit_directives((ROOT / rel).read_text(encoding="utf-8"))
            self.assertEqual(directives.get("IPAddressDeny"), ["any"], msg=rel)
            self.assertEqual(directives.get("RestrictAddressFamilies"), ["AF_UNIX"], msg=rel)
            # What ProtectKernelModules= did, minus the capability drop.
            self.assertIn("~@module", directives.get("SystemCallFilter", []), msg=rel)
            self.assertIn("-/usr/lib/modules", directives.get("InaccessiblePaths", []), msg=rel)
            self.assertEqual(directives.get("NoNewPrivileges"), ["true"], msg=rel)

    def test_start_limit_stops_a_crash_loop(self):
        for rel in USER_UNITS:
            directives = _unit_directives((ROOT / rel).read_text(encoding="utf-8"))
            self.assertIn("StartLimitBurst", directives, msg=rel)
            self.assertIn("StartLimitIntervalSec", directives, msg=rel)
            burst = int(directives["StartLimitBurst"][-1])
            interval = int(directives["StartLimitIntervalSec"][-1])
            restart_sec = int(directives["RestartSec"][-1])
            # The limit must be reachable: `burst` restarts fit inside the interval.
            self.assertGreater(burst, 0, msg=rel)
            self.assertLess(burst * restart_sec, interval, msg=rel)

    def test_no_memory_deny_write_execute(self):
        for rel in USER_UNITS:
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


class TestUnitStartsInAFreshHome(unittest.TestCase):
    """A missing ReadWritePaths= entry fails the start with 226/NAMESPACE.

    After the user deleted ClipVault's folders (README uninstall step 4) and
    reinstalled, or on a first install before the app ever ran, the unit failed
    at every login, so nothing was captured.
    """

    APP_DIRS = ("%h/.local/share/clipvault", "%h/.config/clipvault", "%h/.cache/clipvault")

    def test_home_paths_are_optional(self):
        for rel in USER_UNITS:
            directives = _unit_directives((ROOT / rel).read_text(encoding="utf-8"))
            paths = [p for line in directives.get("ReadWritePaths", []) for p in line.split()]
            home_paths = [p for p in paths if "%h" in p]
            self.assertTrue(home_paths, msg=rel)
            for path in home_paths:
                self.assertTrue(
                    path.startswith("-%h/"),
                    msg=f"{rel}: {path} must start with '-' so a missing folder is skipped",
                )

    def test_app_folders_created_outside_the_sandbox(self):
        for rel in USER_UNITS:
            directives = _unit_directives((ROOT / rel).read_text(encoding="utf-8"))
            mkdirs = [
                line.split()
                for line in directives.get("ExecStartPre", [])
                if line.split()[0] in ("+/bin/mkdir", "+/usr/bin/mkdir")
            ]
            self.assertEqual(len(mkdirs), 1, msg=f"{rel}: needs one ExecStartPre=+mkdir")
            args = mkdirs[0][1:]
            self.assertIn("-p", args, msg=rel)
            for path in self.APP_DIRS:
                self.assertIn(path, args, msg=f"{rel}: {path} is not created before start")
                self.assertIn(f"-{path}", directives["ReadWritePaths"][0].split(), msg=rel)
