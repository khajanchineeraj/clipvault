"""Raise clipvault.tray.py coverage: probe, drain, watch, start/stop edges."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from clipvault.tray import TrayIndicator, _tray_helper_log_path, resolve_tray_helper_cmd


class TestTrayLogPath(unittest.TestCase):
    def test_falls_back_to_cache_on_mkdir_error(self):
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td) / "cache"
            with mock.patch.dict(
                os.environ,
                {
                    "XDG_DATA_HOME": "/proc/does-not-allow-mkdir-clipvault-xyz",
                    "XDG_CACHE_HOME": str(cache),
                },
                clear=False,
            ):
                # Force OSError on data path mkdir
                real_mkdir = Path.mkdir

                def flaky(self, *a, **k):
                    if (
                        "share" in str(self)
                        or "clipvault" in str(self)
                        and "cache" not in str(self)
                    ):
                        if str(self).startswith("/proc"):
                            raise OSError("ro")
                    return real_mkdir(self, *a, **k)

                with mock.patch.object(Path, "mkdir", flaky):
                    path = _tray_helper_log_path()
            self.assertTrue(str(path).endswith("tray-helper.log"))
            self.assertIn("clipvault", str(path))


class TestIndicatorLibsProbe(unittest.TestCase):
    def test_probe_runs_subprocess(self):
        tray = TrayIndicator()
        # Real probe — Ayatana is installed in this env
        with mock.patch("clipvault.tray.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0)
            self.assertTrue(tray._indicator_libs_available())
            run.assert_called_once()
            args = run.call_args
            self.assertEqual(args.args[0][0], sys.executable)
            self.assertEqual(args.kwargs.get("timeout"), 5)
            self.assertIn("capture_output", args.kwargs)

    def test_probe_handles_exception(self):
        tray = TrayIndicator()
        with mock.patch("clipvault.tray.subprocess.run", side_effect=OSError("fail")):
            self.assertFalse(tray._indicator_libs_available())


class TestDrainAndWatch(unittest.TestCase):
    def test_drain_stderr_writes_log(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "tray.log"
            proc = mock.Mock()
            proc.stderr = BytesIO(b"line one\n\nline two\n")
            tray = TrayIndicator()
            tray._drain_stderr(proc, log)
            text = log.read_text()
            self.assertIn("line one", text)
            self.assertIn("line two", text)

    def test_drain_stderr_swallows_errors(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "unused-tray.log"
            proc = mock.Mock()
            proc.stderr = mock.Mock()
            proc.stderr.readline.side_effect = OSError("closed")
            tray = TrayIndicator()
            tray._drain_stderr(proc, log)  # must not raise
            # File may be created by open("a") before readline fails; no lines written
            if log.exists():
                self.assertEqual(log.read_text(), "")
            else:
                self.assertFalse(log.exists())

    def test_watch_exit_zero(self):
        proc = mock.Mock()
        proc.wait.return_value = 0
        tray = TrayIndicator()
        tray._watch_exit(proc)
        self.assertEqual(tray._last_exit_code, 0)

    def test_watch_exit_nonzero_logs(self):
        with tempfile.TemporaryDirectory() as td:
            tray = TrayIndicator()
            tray._log_path = Path(td) / "t.log"
            proc = mock.Mock()
            proc.wait.return_value = 3
            tray._watch_exit(proc)
            self.assertEqual(tray._last_exit_code, 3)
            self.assertIn("exited with code 3", tray._last_error or "")
            self.assertTrue(tray._log_path.is_file())

    def test_watch_exit_wait_fails(self):
        proc = mock.Mock()
        proc.wait.side_effect = OSError("gone")
        tray = TrayIndicator()
        tray._last_exit_code = None
        tray._last_error = None
        tray._watch_exit(proc)
        # Early return before assigning exit code / error
        self.assertIsNone(tray._last_exit_code)
        self.assertIsNone(tray._last_error)

    def test_watch_exit_log_write_fails(self):
        tray = TrayIndicator()
        tray._log_path = Path("/proc/cannot-write-here/tray.log")
        proc = mock.Mock()
        proc.wait.return_value = 9
        tray._watch_exit(proc)
        self.assertEqual(tray._last_exit_code, 9)


class TestStartHelperEdges(unittest.TestCase):
    def test_sandboxed_log_and_immediate_exit(self):
        fake = mock.Mock()
        fake.pid = 1
        fake.poll.return_value = 2
        fake.returncode = 2
        fake.stderr = BytesIO(b"ModuleNotFoundError\n")
        sandbox = mock.Mock(is_sandboxed=True, kind="flatpak")
        with (
            mock.patch("clipvault.sandbox.detect_sandbox", return_value=sandbox),
            mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=True),
            mock.patch("clipvault.tray.shutil.which", return_value="/usr/bin/gdbus"),
            mock.patch(
                "clipvault.tray.resolve_tray_helper_cmd",
                return_value=(["true"], os.environ.copy()),
            ),
            mock.patch("clipvault.tray.subprocess.Popen", return_value=fake),
            mock.patch("clipvault.tray.time.sleep"),
            tempfile.TemporaryDirectory() as td,
        ):
            tray = TrayIndicator()
            tray._log_path = Path(td) / "t.log"
            tray.start()
            # start() pumps stderr / watches exit on daemon threads that append
            # to the log; let them finish before the temp dir is removed.
            for t in (tray._stderr_thread, tray._watch_thread):
                if t is not None:
                    t.join(timeout=5)
                    self.assertFalse(t.is_alive(), "tray log thread did not finish")
        self.assertFalse(tray.is_available())
        err = tray._last_error or ""
        self.assertTrue(
            "exited immediately" in err or "Tray helper exited" in err,
            err,
        )

    def test_popen_exception(self):
        with (
            mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=True),
            mock.patch("clipvault.tray.shutil.which", return_value="/usr/bin/gdbus"),
            mock.patch(
                "clipvault.tray.resolve_tray_helper_cmd",
                return_value=(["clipvault-tray"], {}),
            ),
            mock.patch("clipvault.tray.subprocess.Popen", side_effect=OSError("exec")),
        ):
            tray = TrayIndicator()
            tray.start()
        self.assertIn("Could not start", tray._last_error or "")

    def test_start_idempotent(self):
        with mock.patch.object(TrayIndicator, "_start_helper") as start:
            tray = TrayIndicator()
            tray.start()
            tray.start()
        start.assert_called_once()

    def test_status_dict_and_stop_kill(self):
        fake = mock.Mock()
        fake.pid = 55
        fake.poll.side_effect = [None, None, None]
        fake.wait.side_effect = subprocess.TimeoutExpired(cmd="x", timeout=2)
        tray = TrayIndicator()
        tray._proc = fake
        tray._last_exit_code = None
        tray._last_error = None
        st = tray.status_dict()
        self.assertTrue(st["alive"])
        self.assertEqual(st["pid"], 55)
        tray.stop()
        fake.terminate.assert_called()
        fake.kill.assert_called()
        self.assertIsNone(tray._proc)

    def test_stop_when_already_dead(self):
        tray = TrayIndicator()
        tray._proc = mock.Mock(poll=mock.Mock(return_value=0))
        tray.stop()
        self.assertIsNone(tray._proc)


class TestResolveExtra(unittest.TestCase):
    def test_local_bin_candidate(self):
        with (
            mock.patch("clipvault.tray.shutil.which", return_value=None),
            mock.patch(
                "clipvault.tray.os.path.isfile",
                side_effect=lambda p: p == "/usr/local/bin/clipvault-tray",
            ),
            mock.patch("clipvault.tray.os.access", return_value=True),
        ):
            argv, _env = resolve_tray_helper_cmd()
        self.assertEqual(argv, ["/usr/local/bin/clipvault-tray"])

    def test_which_dedupes_candidates(self):
        with (
            mock.patch("clipvault.tray.shutil.which", return_value="/usr/bin/clipvault-tray"),
            mock.patch("clipvault.tray.os.path.isfile", return_value=True),
            mock.patch("clipvault.tray.os.access", return_value=True),
        ):
            argv, _env = resolve_tray_helper_cmd()
        self.assertEqual(argv, ["/usr/bin/clipvault-tray"])


class TestStartWithoutGdbus(unittest.TestCase):
    def test_missing_gdbus_after_libs_ok(self):
        with (
            mock.patch.object(TrayIndicator, "_indicator_libs_available", return_value=True),
            mock.patch("clipvault.tray.shutil.which", return_value=None),
            mock.patch(
                "clipvault.sandbox.detect_sandbox",
                return_value=mock.Mock(is_sandboxed=False, kind="host"),
            ),
        ):
            tray = TrayIndicator()
            tray.start()
        self.assertIn("gdbus", (tray._last_error or "").lower())


if __name__ == "__main__":
    unittest.main()
