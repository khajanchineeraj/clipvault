"""Tray integration for the GTK4 daemon.

GTK4 cannot host a GTK3 AppIndicator in the same process. We spawn
``python3 -m clipvault.tray_helper`` (GTK3 + Ayatana/AppIndicator3) as a
child process. If the helper cannot start (no display, no library), ClipVault
continues without a tray.

Verified in this environment: helper imports/library detection and spawn path.
Real panel appearance needs Ubuntu GNOME + AppIndicator/Ayatana extension.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)


def _tray_helper_log_path() -> Path:
    # Prefer share/clipvault (already ReadWritePaths in the systemd unit).
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share"
    path = root / "clipvault"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        cache = os.environ.get("XDG_CACHE_HOME")
        path = (Path(cache) if cache else Path.home() / ".cache") / "clipvault"
        path.mkdir(parents=True, exist_ok=True)
    return path / "tray-helper.log"


class TrayIndicator:
    """Spawn and supervise the GTK3 tray helper process."""

    def __init__(
        self,
        app=None,
        on_toggle_pause: Callable | None = None,
        on_show_window: Callable | None = None,
        on_clear_history: Callable | None = None,
        on_show_preferences: Callable | None = None,
        on_quit: Callable | None = None,
        on_panic: Callable | None = None,
        lock_mgr=None,
    ):
        # Callbacks kept for API compatibility; actions go through D-Bus from helper.
        self.app = app
        self.on_toggle_pause = on_toggle_pause
        self.on_show_window = on_show_window
        self.on_clear_history = on_clear_history
        self.on_show_preferences = on_show_preferences
        self.on_quit = on_quit
        self.on_panic = on_panic
        self.lock_mgr = lock_mgr
        self.paused = False
        self._proc: subprocess.Popen | None = None
        self._stderr_thread: threading.Thread | None = None
        self._started = False

    def _indicator_libs_available(self) -> bool:
        """True if a GTK3 AppIndicator typelib can be loaded in a subprocess."""
        probe = (
            "import gi\n"
            "ok=False\n"
            "for ns in ('AyatanaAppIndicator3','AppIndicator3'):\n"
            "  try:\n"
            "    gi.require_version(ns,'0.1')\n"
            "    __import__('gi.repository.'+ns)\n"
            "    ok=True\n"
            "    break\n"
            "  except Exception:\n"
            "    pass\n"
            "raise SystemExit(0 if ok else 1)\n"
        )
        try:
            r = subprocess.run(
                [sys.executable, "-c", probe],
                capture_output=True,
                timeout=5,
                env={**os.environ, "GDK_BACKEND": os.environ.get("GDK_BACKEND", "x11")},
            )
            return r.returncode == 0
        except Exception as e:
            logger.debug("Tray probe failed: %s", e)
            return False

    def _drain_stderr(self, proc: subprocess.Popen, log_path: Path) -> None:
        """Forward helper stderr to the daemon log and a dedicated file."""
        assert proc.stderr is not None
        try:
            with log_path.open("a", encoding="utf-8") as fh:
                for raw in iter(proc.stderr.readline, b""):
                    line = raw.decode("utf-8", errors="replace").rstrip()
                    if not line:
                        continue
                    fh.write(line + "\n")
                    fh.flush()
                    logger.warning("tray-helper: %s", line)
        except Exception as e:
            logger.debug("tray-helper stderr drain ended: %s", e)

    def _start_helper(self) -> None:
        from .sandbox import detect_sandbox

        sandbox = detect_sandbox()
        if sandbox.is_sandboxed:
            logger.info(
                "Tray under %s: needs StatusNotifier talk-name + host panel "
                "extension; degrades to no tray if unavailable",
                sandbox.kind,
            )

        if not self._indicator_libs_available():
            logger.info(
                "Tray helper unavailable (install gir1.2-ayatanaappindicator3-0.1 "
                "or gir1.2-appindicator3-0.1). Continuing without tray."
            )
            return

        if not shutil.which("gdbus"):
            logger.info("gdbus not found; tray helper disabled")
            return

        log_path = _tray_helper_log_path()
        try:
            self._proc = subprocess.Popen(
                [sys.executable, "-m", "clipvault.tray_helper"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            self._stderr_thread = threading.Thread(
                target=self._drain_stderr,
                args=(self._proc, log_path),
                name="clipvault-tray-stderr",
                daemon=True,
            )
            self._stderr_thread.start()
            logger.info(
                "Tray helper started (pid %s); stderr → %s",
                self._proc.pid,
                log_path,
            )
        except Exception as e:
            logger.warning("Could not start tray helper: %s", e)
            self._proc = None

    def start(self) -> None:
        """Spawn the helper once we own the single-instance lock."""
        if self._started:
            return
        self._started = True
        self._start_helper()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def is_available(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
