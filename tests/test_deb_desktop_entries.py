"""Assert the built .deb ships exactly one visible /usr/share/applications entry."""

from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_ID = "io.github.khajanchineeraj.ClipVault"


@unittest.skipUnless(
    os.environ.get("CLIPVAULT_RUN_DEB_DESKTOP") == "1"
    or (ROOT / "dist").exists()
    and any((ROOT / "dist").glob("clipvault_*_all.deb")),
    "EXPLICIT: build .deb first (ci runs scripts/check_deb_desktop_entries.sh)",
)
class TestDebDesktopEntries(unittest.TestCase):
    def test_exactly_one_visible_applications_desktop(self):
        env = os.environ.copy()
        # Prefer inspecting an existing dist/*.deb without rebuilding
        env["SKIP_BUILD"] = "1" if any((ROOT / "dist").glob("clipvault_*_all.deb")) else ""
        env["OUT_DIR"] = str(ROOT / "dist")
        script = ROOT / "scripts" / "check_deb_desktop_entries.sh"
        r = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            env=env,
            timeout=180,
        )
        if r.returncode != 0 and "no clipvault_" in r.stdout + r.stderr:
            # Build once then re-check
            env.pop("SKIP_BUILD", None)
            r = subprocess.run(
                ["bash", str(script)],
                capture_output=True,
                text=True,
                cwd=str(ROOT),
                env=env,
                timeout=180,
            )
        self.assertEqual(
            r.returncode,
            0,
            f"desktop entry check failed:\n{r.stdout}\n{r.stderr}",
        )
        self.assertIn("DEB DESKTOP ENTRIES OK", r.stdout)


class TestDebBuildScriptNoLegacySymlink(unittest.TestCase):
    """Static guard: build_deb must not create clipvault.desktop."""

    def test_build_deb_ships_only_app_id_desktop(self):
        script = (ROOT / "scripts" / "build_deb.sh").read_text(encoding="utf-8")
        # Before postinst heredoc — no install/ln of the short name
        head, _, _ = script.partition("postinst")
        self.assertIn("applications/${APP_ID}.desktop", head)
        self.assertNotIn("ln -sfn", head)
        self.assertNotIn("applications/clipvault.desktop", head)

    def test_debian_install_lists_only_canonical(self):
        text = (ROOT / "debian" / "clipvault.install").read_text(encoding="utf-8")
        apps = [
            line
            for line in text.splitlines()
            if "usr/share/applications" in line and not line.strip().startswith("#")
        ]
        self.assertEqual(len(apps), 1, apps)
        self.assertIn(f"{APP_ID}.desktop", apps[0])
        self.assertNotIn("clipvault.desktop", text)

    def test_flatpak_and_snap_install_only_canonical(self):
        for path in (
            ROOT / "packaging" / "flatpak" / f"{APP_ID}.yml",
            ROOT / "flathub" / f"{APP_ID}.yml",
            ROOT / "snap" / "snapcraft.yaml",
        ):
            text = path.read_text(encoding="utf-8")
            self.assertIn(f"{APP_ID}.desktop", text)
            # Must not install a second short-name desktop
            self.assertNotRegex(
                text,
                r"applications/clipvault\.desktop",
                msg=f"{path} must not ship clipvault.desktop",
            )


if __name__ == "__main__":
    unittest.main()
