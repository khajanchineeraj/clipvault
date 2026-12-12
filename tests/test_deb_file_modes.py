"""The .deb must not depend on the builder's umask (CV-24).

build_deb.sh copies the package from the checkout. A checkout made under
umask 002 has group-writable files (0664); those modes must not leak into the
.deb, or a verifier's rebuild gets a different SHA-256 than the release.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Inputs build_deb.sh reads from the source tree.
BUILD_INPUTS = (
    "pyproject.toml",
    "clipvault.service",
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "clipvault",
    "data",
    "debian",
    "gnome-shell-extension",
    "scripts/build_deb.sh",
    "scripts/build_icon_theme.py",
)

EXECUTABLES = {
    "./usr/bin/clipvault",
    "./usr/bin/clipvault-daemon",
    "./usr/bin/clipvault-tray",
}


def _copy_inputs(dest: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info")
    for rel in BUILD_INPUTS:
        src = ROOT / rel
        dst = dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=ignore)
        else:
            shutil.copy2(src, dst)


def _make_group_writable(tree: Path) -> None:
    """Give the tree the modes a umask-002 checkout has (dirs 0775, files 0664)."""
    for dirpath, _dirnames, filenames in os.walk(tree):
        os.chmod(dirpath, 0o775)
        for name in filenames:
            path = Path(dirpath) / name
            mode = path.stat().st_mode
            exe = mode & stat.S_IXUSR
            os.chmod(path, 0o775 if exe else 0o664)


class TestDebFileModes(unittest.TestCase):
    def test_group_writable_checkout_gives_0644_and_0755_only(self):
        with tempfile.TemporaryDirectory(prefix="clipvault-debmodes-") as td:
            src = Path(td) / "src"
            out = Path(td) / "out"
            _copy_inputs(src)
            _make_group_writable(src)
            env = os.environ.copy()
            env.update(OUT_DIR=str(out), SOURCE_DATE_EPOCH="1700000000", TZ="UTC")
            subprocess.run(
                ["bash", str(src / "scripts" / "build_deb.sh")],
                cwd=src,
                env=env,
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
            debs = list(out.glob("clipvault_*_all.deb"))
            self.assertEqual(len(debs), 1, debs)
            listing = subprocess.run(
                ["dpkg-deb", "--contents", str(debs[0])],
                check=True,
                capture_output=True,
                text=True,
            ).stdout

        bad = []
        for line in listing.splitlines():
            fields = line.split()
            perms, path = fields[0], fields[-1]
            if perms.startswith("d"):
                want = "drwxr-xr-x"
            elif perms.startswith("l"):
                continue
            elif path in EXECUTABLES:
                want = "-rwxr-xr-x"
            else:
                want = "-rw-r--r--"
            if perms != want:
                bad.append(f"{perms} {path} (want {want})")
        self.assertEqual(bad, [], "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
