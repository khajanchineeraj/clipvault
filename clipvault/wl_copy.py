"""Paste text with ``wl-copy`` and keep the process that serves it (CV-28).

``wl-copy --foreground`` serves the clipboard until another app copies, then
exits. Keeping the process lets auto-clear tell whether our paste is still on
the clipboard, and remove only that paste: stopping the process withdraws our
selection, while a newer copy by another app (the process has exited) is left
alone. A plain clear after a separate read could wipe a copy made in between.
"""

from __future__ import annotations

import logging
import subprocess

from .autoclear import OWNED_LOST, OWNED_RELEASED

logger = logging.getLogger(__name__)

_WAIT_SECONDS = 2


class WlCopyPaster:
    """Starts ``wl-copy --foreground`` per paste and releases it on request."""

    def __init__(self, popen=None):
        self._popen = popen
        self._procs: list = []

    def paste_text(self, text: str):
        """Put ``text`` on the clipboard; return the serving process (None on failure)."""
        self._reap()
        try:
            proc = (self._popen or subprocess.Popen)(
                ["wl-copy", "--foreground"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            logger.error(f"Failed to set clipboard text: {e}")
            return None
        try:
            proc.stdin.write(text.encode())
            proc.stdin.close()
        except Exception as e:
            logger.error(f"Failed to set clipboard text: {e}")
            # The child may still be alive: stop it so it cannot publish untracked.
            self._procs.append(proc)
            try:
                self.release(proc)
            except Exception as stop_error:
                logger.error(f"Could not stop wl-copy after a failed paste: {stop_error}")
            return None
        self._procs.append(proc)
        return proc

    def owns(self, proc) -> bool:
        """Whether our ``wl-copy`` still serves the clipboard (it exits once another app copies)."""
        return proc.poll() is None

    def release(self, proc) -> str:
        """Withdraw our paste if it still owns the clipboard.

        Returns OWNED_LOST when ``wl-copy`` already exited (another app copied,
        or the paste never took), else stops it and returns OWNED_RELEASED.
        """
        if proc.poll() is not None:
            self._forget(proc)
            return OWNED_LOST
        proc.terminate()
        try:
            proc.wait(timeout=_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=_WAIT_SECONDS)
        self._forget(proc)
        return OWNED_RELEASED

    def release_all(self) -> None:
        """Stop every paste we still run, so none can publish after a Panic Wipe.

        Every paste is tried even if one fails, and the failure is raised at the end
        so the caller does not report the clipboard as safe.
        """
        failed = []
        for proc in list(self._procs):
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=_WAIT_SECONDS)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=_WAIT_SECONDS)
            except Exception as e:  # keep going: the other pastes must still stop
                failed.append((proc, e))
        self._procs = [proc for proc, _ in failed]
        if failed:
            raise RuntimeError(f"could not stop {len(failed)} clipboard paste(s): {failed[0][1]}")

    def _forget(self, proc) -> None:
        if proc in self._procs:
            self._procs.remove(proc)

    def _reap(self) -> None:
        """Drop finished processes so they do not linger as zombies."""
        self._procs = [p for p in self._procs if p.poll() is None]
