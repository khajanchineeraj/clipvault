"""Tray integration for the GTK4 daemon.

GTK4 cannot host a GTK3 AppIndicator in the same process. We spawn the
GTK3 helper (``clipvault-tray`` or ``python -m clipvault.tray_helper`` with
the package on ``PYTHONPATH``) as a child. If the helper cannot start,
ClipVault continues without a tray and logs why.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .paths import package_parent_dir, python_module_argv, python_module_env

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


def resolve_tray_helper_cmd() -> tuple[list[str], dict[str, str]]:
    """Return (argv, env) to spawn the tray helper from an installed package.

    Prefers ``/usr/bin/clipvault-tray`` (sys.path baked in). Falls back to
    ``python -m clipvault.tray_helper`` with ``PYTHONPATH`` set to the
    package parent (``/usr/lib/clipvault`` for the .deb).
    """
    candidates = []
    which = shutil.which("clipvault-tray")
    if which:
        candidates.append(which)
    for p in ("/usr/bin/clipvault-tray", "/usr/local/bin/clipvault-tray"):
        if p not in candidates:
            candidates.append(p)
    for path in candidates:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return [path], os.environ.copy()
    env = python_module_env()
    return python_module_argv("clipvault.tray_helper"), env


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
        self._watch_thread: threading.Thread | None = None
        self._started = False
        self._last_exit_code: int | None = None
        self._last_error: str | None = None
        self._log_path = _tray_helper_log_path()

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

    def _watch_exit(self, proc: subprocess.Popen) -> None:
        """Log when the helper exits so a ModuleNotFoundError is not silent."""
        try:
            rc = proc.wait()
        except Exception as e:
            logger.warning("tray-helper wait failed: %s", e)
            return
        self._last_exit_code = rc
        if rc == 0:
            logger.info("Tray helper exited normally (rc=0)")
            return
        # Non-zero: surface loudly (journal + dedicated log)
        msg = (
            f"Tray helper exited with code {rc} "
            f"(see {self._log_path}). "
            f"Package path was {package_parent_dir()}."
        )
        self._last_error = msg
        logger.error(msg)
        try:
            with self._log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"ERROR: {msg}\n")
        except OSError:
            pass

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
            self._last_error = (
                "Tray helper unavailable (install gir1.2-ayatanaappindicator3-0.1 "
                "or gir1.2-appindicator3-0.1)"
            )
            logger.info("%s. Continuing without tray.", self._last_error)
            return

        if not shutil.which("gdbus"):
            self._last_error = "gdbus not found; tray helper disabled"
            logger.info(self._last_error)
            return

        argv, env = resolve_tray_helper_cmd()
        try:
            self._proc = subprocess.Popen(
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
                env=env,
            )
            self._stderr_thread = threading.Thread(
                target=self._drain_stderr,
                args=(self._proc, self._log_path),
                name="clipvault-tray-stderr",
                daemon=True,
            )
            self._stderr_thread.start()
            self._watch_thread = threading.Thread(
                target=self._watch_exit,
                args=(self._proc,),
                name="clipvault-tray-watch",
                daemon=True,
            )
            self._watch_thread.start()
            # Brief settle: catch immediate ModuleNotFoundError exits
            time.sleep(0.3)
            if self._proc.poll() is not None:
                rc = self._proc.returncode
                self._last_exit_code = rc
                self._last_error = (
                    f"Tray helper exited immediately (rc={rc}); "
                    f"check {self._log_path}"
                )
                logger.error(self._last_error)
                self._proc = None
                return
            logger.info(
                "Tray helper started (pid %s, cmd=%s); stderr → %s",
                self._proc.pid,
                argv,
                self._log_path,
            )
        except Exception as e:
            self._last_error = f"Could not start tray helper: {e}"
            logger.warning(self._last_error)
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

    def status_dict(self) -> dict:
        """Machine-readable tray status for ``clipvault status``."""
        alive = self.is_available()
        return {
            "alive": alive,
            "pid": self._proc.pid if alive and self._proc else None,
            "exit_code": self._last_exit_code,
            "error": self._last_error,
            "log": str(self._log_path),
            "package_path": str(package_parent_dir()),
        }

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
