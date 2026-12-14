"""XDG path helpers for ClipVault runtime state."""

from __future__ import annotations

import contextlib
import fcntl
import logging
import os
import stat
import tempfile
import threading
from pathlib import Path

_log = logging.getLogger(__name__)


def data_dir() -> Path:
    """Persistent data directory (~/.local/share/clipvault)."""
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share"
    path = root / "clipvault"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir() -> Path:
    """Config directory (~/.config/clipvault)."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    path = root / "clipvault"
    path.mkdir(parents=True, exist_ok=True)
    return path


def runtime_dir() -> Path:
    """Per-session runtime directory ($XDG_RUNTIME_DIR).

    Falls back to a private /tmp directory when XDG_RUNTIME_DIR is unset
    (unusual outside a proper login session).
    """
    env = os.environ.get("XDG_RUNTIME_DIR")
    if env:
        path = Path(env)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        return path
    fallback = Path(tempfile.gettempdir()) / f"clipvault-runtime-{os.getuid()}"
    fallback.mkdir(mode=0o700, parents=True, exist_ok=True)
    # /tmp is shared: another user could have created this name first (or as a
    # symlink). Use it only if it is a real directory that we own.
    st = os.lstat(fallback)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise RuntimeError(
            f"Unsafe runtime directory {fallback}: it is not a directory owned by you. "
            "Remove it or set XDG_RUNTIME_DIR."
        )
    with contextlib.suppress(OSError):
        os.chmod(fallback, 0o700)
    return fallback


def pid_file_path() -> Path:
    """Daemon PID file under $XDG_RUNTIME_DIR (mode 0600 when written)."""
    return runtime_dir() / "clipvault.pid"


def legacy_pid_file_path() -> Path:
    """Pre-0.2.6 PID location (data dir); cleaned up on start/stop."""
    return Path.home() / ".local" / "share" / "clipvault" / "daemon.pid"


def write_pid_file(path: Path | None = None, pid: int | None = None) -> Path:
    """Atomically write a PID file with mode 0600.

    Creates ``path.tmp`` then ``os.replace``s it into place so readers never
    see a partial write.
    """
    target = path or pid_file_path()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    value = os.getpid() if pid is None else pid
    tmp = target.with_name(target.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, f"{value}\n".encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, target)
    with contextlib.suppress(OSError):
        os.chmod(target, 0o600)
    return target


def read_pid_file(path: Path | None = None) -> int | None:
    """Read a PID from *path*, or None if missing/invalid."""
    target = path or pid_file_path()
    try:
        text = target.read_text(encoding="utf-8").strip()
        return int(text)
    except (OSError, ValueError):
        return None


def pid_is_alive(pid: int) -> bool:
    """Return True if *pid* exists (best-effort; ESRCH means gone)."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Exists but not signalable by us — treat as alive.
        return True
    except OSError:
        return False
    return True


# Per-thread depth of pid_file_lock. A daemon's SIGTERM handler removes the PID
# file on the main thread; if the signal lands while that thread holds the lock
# (during the claim), taking it again would deadlock, since flock locks taken
# through two descriptors conflict even inside one process.
_pid_lock_depth = threading.local()


@contextlib.contextmanager
def pid_file_lock(path: Path | None = None):
    """Hold the lock that guards the PID file (CV-18).

    Every read-then-write or read-then-delete of the PID file runs under it:
    the daemon's claim and its own cleanup, and the stale-file cleanup in
    ``clipvault stop`` and ``status``. Without it, a daemon starting between a
    read and a delete lost its PID file. The lock file sits next to the PID
    file and is never deleted, so every process locks the same file.
    Re-entrant within a thread.
    """
    depth = getattr(_pid_lock_depth, "value", 0)
    if depth:
        _pid_lock_depth.value = depth + 1
        try:
            yield
        finally:
            _pid_lock_depth.value = depth
        return
    target = path or pid_file_path()
    lock_path = target.with_name(target.name + ".lock")
    try:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        fd = None
        error = e
    if fd is None:
        # Never let the lock stop the daemon from starting or `clipvault stop`
        # from recovering: carry on unlocked, as before CV-18.
        _log.warning(
            "Could not open PID lock file %s (%s); continuing without it", lock_path, error
        )
        yield
        return
    with contextlib.suppress(OSError):
        os.fchmod(fd, 0o600)  # also tighten a lock file created before this change
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError as e:
        # Some filesystems refuse locks (ENOLCK): carry on unlocked, as above.
        os.close(fd)
        _log.warning("Could not lock PID lock file %s (%s); continuing without it", lock_path, e)
        yield
        return
    try:
        _pid_lock_depth.value = 1
        yield
    finally:
        _pid_lock_depth.value = 0
        os.close(fd)  # closing the descriptor releases the lock


def _pid_file_removable(path: Path) -> bool:
    """True if *path* holds this process's PID, no PID, or a dead process."""
    pid = read_pid_file(path)
    return pid is None or pid == os.getpid() or not pid_is_alive(pid)


def remove_pid_file(path: Path | None = None) -> None:
    """Remove this process's PID file and a stale legacy one.

    A file that names another live process is kept: it belongs to a daemon
    that started since, and deleting it would hide that daemon from
    ``clipvault status`` and ``stop`` (CV-18).
    """
    target = path or pid_file_path()
    with pid_file_lock(target):
        for candidate in (target, legacy_pid_file_path()):
            if _pid_file_removable(candidate):
                with contextlib.suppress(OSError):
                    candidate.unlink(missing_ok=True)


# Exit status of a second daemon that finds one already running. The user units
# list it in SuccessExitStatus= so systemd does not count it as a crash and
# restart-loop (then hit the start limit) while another instance is running.
EXIT_ALREADY_RUNNING = 3


def claim_pid_file(path: Path | None = None) -> tuple[bool, str]:
    """Try to own the PID file.

    Returns ``(True, message)`` on success, or ``(False, reason)`` if another
    live ClipVault daemon already holds it. Stale files are replaced. The
    check and the write run under ``pid_file_lock`` (CV-18).
    """
    target = path or pid_file_path()
    with pid_file_lock(target):
        return _claim_pid_file_locked(target)


def _claim_pid_file_locked(target: Path) -> tuple[bool, str]:
    existing = read_pid_file(target)
    if existing is not None and pid_is_alive(existing) and existing != os.getpid():
        return False, f"ClipVault daemon already running (PID {existing})"
    # Also refuse if a legacy PID points at a live process
    legacy = legacy_pid_file_path()
    legacy_pid = read_pid_file(legacy)
    if (
        legacy_pid is not None
        and pid_is_alive(legacy_pid)
        and legacy_pid != os.getpid()
        and legacy_pid != existing
    ):
        return False, f"ClipVault daemon already running (legacy PID {legacy_pid})"
    write_pid_file(target)
    # Drop stale legacy path so stop/status don't get confused
    if legacy.exists():
        with contextlib.suppress(OSError):
            legacy.unlink()
    return True, f"Wrote PID file {target}"


def package_parent_dir() -> Path:
    """Directory that should be on ``sys.path`` to import ``clipvault``.

    For the .deb layout this is ``/usr/lib/clipvault`` (parent of the
    ``clipvault/`` package). For an editable/source checkout it is the
    repository root. Dist-packages installs already have the parent on
    ``sys.path``; returning it is still harmless.
    """
    # clipvault/paths.py → package dir → parent
    return Path(__file__).resolve().parent.parent


def python_module_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for spawning ``python -m clipvault.*`` subprocesses."""
    env = os.environ.copy()
    parent = str(package_parent_dir())
    existing = env.get("PYTHONPATH", "")
    parts = [p for p in existing.split(os.pathsep) if p]
    if parent not in parts:
        env["PYTHONPATH"] = parent + (os.pathsep + existing if existing else "")
    if extra:
        env.update(extra)
    return env


def python_module_argv(module: str) -> list[str]:
    """Argv to run a clipvault module with the current interpreter."""
    import sys

    return [sys.executable, "-m", module]
