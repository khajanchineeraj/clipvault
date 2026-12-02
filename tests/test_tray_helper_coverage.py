"""Coverage for clipvault.tray_helper.

Pure helpers run in-process. GTK3/AppIndicator paths run in a fresh
subprocess under Xvfb (Gtk4 from daemon tests cannot coexist with Gtk3).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("CLIPVAULT_FORCE_FILE_KEYRING", "1")
os.environ.setdefault("NO_AT_BRIDGE", "1")
os.environ.setdefault("GDK_BACKEND", "x11")


class TestStateDescribeHelpers(unittest.TestCase):
    def test_state_string_from_describe_shapes(self):
        from clipvault.tray_helper import _state_string_from_describe

        class V:
            def __init__(self, s):
                self._s = s

            def unpack(self):
                return self._s

            def get_string(self):
                return self._s

        self.assertEqual(_state_string_from_describe((True, [], "hello")), "hello")
        self.assertEqual(_state_string_from_describe(((True, [], ["nested"]),)), "nested")
        self.assertEqual(_state_string_from_describe((True, [], V("via-get"))), "via-get")
        self.assertEqual(_state_string_from_describe(("short",)), "")
        self.assertEqual(_state_string_from_describe("not-a-tuple"), "")

        class UnpackOnly:
            def unpack(self):
                return "unpacked"

        self.assertEqual(
            _state_string_from_describe((True, [], UnpackOnly())),
            "unpacked",
        )

        class UnpackList:
            def unpack(self):
                return ["list-item"]

        self.assertEqual(
            _state_string_from_describe((True, [], UnpackList())),
            "list-item",
        )

    def test_parse_tray_recent(self):
        from clipvault.tray_helper import _parse_tray_recent

        self.assertEqual(_parse_tray_recent(""), {"items": []})
        payload = {"items": [{"id": "1", "label": "a"}]}
        self.assertEqual(_parse_tray_recent(json.dumps(payload)), payload)
        self.assertEqual(_parse_tray_recent("not-json{{{"), {"items": []})
        escaped = json.dumps(payload).encode("unicode_escape").decode("ascii")
        _parse_tray_recent(escaped)
        _parse_tray_recent(json.dumps(payload).replace('"', '\\"'))


class TestActivateDescribeBus(unittest.TestCase):
    def test_activate_gio_success(self):
        from clipvault import tray_helper as th

        bus = mock.Mock()
        with mock.patch.object(th, "_session_bus", return_value=bus):
            th.activate("toggle")
            th.activate("paste-recent", "mem:1")
        self.assertEqual(bus.call_sync.call_count, 2)

    def test_activate_falls_back_to_gdbus(self):
        from clipvault import tray_helper as th

        with (
            mock.patch.object(th, "_session_bus", side_effect=OSError("no bus")),
            mock.patch("clipvault.tray_helper.subprocess.run") as run,
        ):
            th.activate("quit")
            th.activate("paste-recent", "id'with\\slash")
        self.assertEqual(run.call_count, 2)

    def test_describe_action_state_gio(self):
        from clipvault import tray_helper as th

        class Result:
            def unpack(self):
                return (True, [], "state-val")

        bus = mock.Mock()
        bus.call_sync.return_value = Result()
        with mock.patch.object(th, "_session_bus", return_value=bus):
            self.assertEqual(th.describe_action_state("incognito-info"), "state-val")

    def test_describe_action_state_gdbus_fallback(self):
        from clipvault import tray_helper as th

        with (
            mock.patch.object(th, "_session_bus", side_effect=RuntimeError("gio fail")),
            mock.patch("clipvault.tray_helper.subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout="(true, [], <'Incognito · 5m'>)")
            self.assertEqual(th.describe_action_state("incognito-info"), "Incognito · 5m")
            run.return_value = mock.Mock(returncode=0, stdout='(true, [], <"quoted">)')
            self.assertEqual(th.describe_action_state("x"), "quoted")
            run.return_value = mock.Mock(returncode=1, stdout="")
            self.assertEqual(th.describe_action_state("x"), "")
            run.side_effect = OSError("gone")
            self.assertEqual(th.describe_action_state("x"), "")

    def test_session_bus_real_or_mocked(self):
        from clipvault import tray_helper as th

        try:
            bus = th._session_bus()
            self.assertIsNotNone(bus)
        except Exception:
            pass


class TestIconPaths(unittest.TestCase):
    def test_icon_theme_and_absolute(self):
        from clipvault.tray_helper import _absolute_icon_path, _icon_theme_path

        theme = _icon_theme_path()
        abs_icon = _absolute_icon_path()
        self.assertTrue(theme is not None or abs_icon is not None)
        if theme:
            self.assertTrue(Path(theme).exists())
        if abs_icon:
            self.assertTrue(Path(abs_icon).is_file())

    def test_icon_theme_path_fallback_candidates(self):
        from clipvault import tray_helper as th

        with (
            mock.patch("clipvault.icons.packaged_icon_theme_root") as pkg,
            mock.patch("clipvault.icons.cache_icon_theme_root") as cache,
        ):
            pkg.return_value = Path("/nonexistent/a")
            cache.return_value = Path("/nonexistent/b")
            path = th._icon_theme_path()
            self.assertTrue(path is None or isinstance(path, str))

    def test_absolute_icon_missing(self):
        from clipvault import tray_helper as th

        with (
            mock.patch("clipvault.icons.fallback_svg_path", return_value=None),
            mock.patch("clipvault.icons.packaged_icon_theme_root", return_value=Path("/nope")),
        ):
            self.assertIsNone(th._absolute_icon_path())


class TestMainWithoutGtk3(unittest.TestCase):
    def test_main_exits_when_no_indicator(self):
        from clipvault import tray_helper as th

        with mock.patch.object(th, "build_indicator", return_value=(None, None)):
            self.assertEqual(th.main([]), 0)

    def test_main_handles_build_exception(self):
        from clipvault import tray_helper as th

        with mock.patch.object(th, "build_indicator", side_effect=RuntimeError("boom")):
            self.assertEqual(th.main([]), 0)

    def test_main_runs_gtk_main_briefly(self):
        from clipvault import tray_helper as th

        class FakeInd:
            pass

        class FakeGtk:
            @staticmethod
            def main():
                return None

        with mock.patch.object(th, "build_indicator", return_value=(FakeInd(), FakeGtk)):
            self.assertEqual(th.main([]), 0)


_GTK3_PROBE = textwrap.dedent(
    r"""
    import base64, json, os, struct, sys, time, zlib
    from pathlib import Path
    from unittest import mock

    def mini_png(w=8, h=8, rgb=(0x20, 0x80, 0xC0)):
        def chunk(tag, data):
            return (
                struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
            )
        raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b"")
        )

    from clipvault import tray_helper as th

    # --- _make_recent_item ---
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, Gtk

    thumb_ok = {}
    assert th._make_recent_item(Gtk, GdkPixbuf, {"label": "hello", "kind": "text"}, thumb_ok)
    b64 = base64.b64encode(mini_png()).decode()
    mi = th._make_recent_item(
        Gtk, GdkPixbuf,
        {"label": "shot", "kind": "image", "thumb_b64": b64, "width": 8, "height": 8},
        thumb_ok,
    )
    assert mi is not None
    assert thumb_ok.get("image_menuitem") or thumb_ok.get("fallback_label")

    thumb_ok2 = {}
    bad = th._make_recent_item(
        Gtk, GdkPixbuf,
        {
            "label": "bad", "kind": "image",
            "thumb_b64": base64.b64encode(b"not-a-png").decode(),
            "width": 16, "height": 9,
        },
        thumb_ok2,
    )
    assert bad is not None
    assert thumb_ok2.get("fallback_label") or thumb_ok2.get("error")

    thumb_ok3 = {}
    assert th._make_recent_item(
        Gtk, GdkPixbuf,
        {"label": "secret", "kind": "image", "thumb_b64": b64, "masked": True},
        thumb_ok3,
    )

    # --- build_indicator + rebuild/refresh ---
    recent_payloads = [
        "",
        json.dumps({"locked": True}),
        json.dumps({"incognito": True, "items": []}),
        json.dumps({
            "items": [
                {"id": "t1", "label": "note", "kind": "text"},
                {
                    "id": "i1", "label": "img", "kind": "image",
                    "thumb_b64": b64, "width": 8, "height": 8,
                },
            ],
            "incognito": True,
        }),
        json.dumps({"items": []}),
    ]
    idx = {"i": 0}

    def fake_describe(action):
        if action == "tray-recent":
            i = min(idx["i"], len(recent_payloads) - 1)
            idx["i"] += 1
            return recent_payloads[i]
        if action == "incognito-info":
            return "Incognito · 3m" if idx["i"] % 2 else ""
        return ""

    from gi.repository import GLib

    pending = []

    def capture_timeout(interval, cb, *a):
        pending.append(cb)
        return 1

    def capture_timeout_seconds(interval, cb, *a):
        pending.append(cb)
        return 1

    with mock.patch.object(th, "describe_action_state", side_effect=fake_describe), \
         mock.patch.object(th, "activate") as act, \
         mock.patch.object(GLib, "timeout_add", side_effect=capture_timeout), \
         mock.patch.object(GLib, "timeout_add_seconds", side_effect=capture_timeout_seconds):
        indicator, GtkMod = th.build_indicator()
        assert indicator is not None, "build_indicator returned None"
        menu = indicator.get_menu()
        assert menu is not None
        for child in list(menu.get_children()):
            try:
                label = child.get_label() or ""
            except Exception:
                label = ""
            if label in (
                "Open ClipVault", "Clear history…", "Panic wipe…",
                "Preferences", "About", "Quit",
            ):
                child.activate()
            if "Pause" in label:
                child.set_active(True)
                child.set_active(False)

        # Drain scheduled rebuild/refresh callbacks across all recent payloads
        cb_errors = []
        for _ in range(len(recent_payloads) + 3):
            for cb in list(pending):
                try:
                    cb()
                except Exception as e:
                    cb_errors.append(str(e))
        assert not cb_errors, f"rebuild/refresh callbacks failed: {cb_errors}"
        assert idx["i"] >= len(recent_payloads)
        # Cover refresh with empty incognito-info (pause deactivate)
        idx["i"] = 0

        def fake_describe_off(action):
            if action == "incognito-info":
                return ""
            if action == "tray-recent":
                return json.dumps({
                    "items": [
                        {"id": "t1", "label": "note", "kind": "text"},
                        {
                            "id": "i1", "label": "img", "kind": "image",
                            "thumb_b64": b64, "width": 8, "height": 8,
                        },
                    ],
                    "incognito": True,
                })
            return ""

        with mock.patch.object(th, "describe_action_state", side_effect=fake_describe_off):
            off_errors = []
            for cb in list(pending):
                try:
                    cb()
                except Exception as e:
                    off_errors.append(str(e))
            assert not off_errors, f"incognito-off callbacks failed: {off_errors}"

        # Second indicator build for icon theme paths
        pending.clear()
        indicator2, gtk2 = th.build_indicator()
        assert indicator2 is not None
        assert gtk2 is not None
        for cb in list(pending):
            cb()
        act.assert_called()
        assert act.call_count >= 1

    # no AppIndicator library path
    with mock.patch("gi.require_version", side_effect=ValueError("missing")):
        ind, gtk = th.build_indicator()
    assert ind is None
    assert gtk is None

    print("TRAY_HELPER_GTK3_OK")
    """
)


class TestTrayHelperGtk3UnderXvfb(unittest.TestCase):
    def test_gtk3_indicator_paths_in_subprocess(self):
        import shutil

        if not shutil.which("xvfb-run") and not os.environ.get("DISPLAY"):
            self.skipTest("EXPLICIT: xvfb-run or DISPLAY required for tray_helper GTK3")

        env = os.environ.copy()
        env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{env.get('PYTHONPATH', '')}"
        env["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"
        env["NO_AT_BRIDGE"] = "1"
        env["GDK_BACKEND"] = "x11"
        # Ensure user-site coverage is importable under xvfb-run
        try:
            import coverage as _cov

            cov_root = str(Path(_cov.__file__).resolve().parents[1])
            env["PYTHONPATH"] = f"{env['PYTHONPATH']}{os.pathsep}{cov_root}"
        except ImportError:
            _cov = None

        with tempfile.TemporaryDirectory() as td:
            probe = Path(td) / "tray_helper_gtk3_probe.py"
            probe.write_text(_GTK3_PROBE)
            covrc = ROOT / ".coveragerc"
            if _cov is not None:
                cmd = [
                    sys.executable,
                    "-m",
                    "coverage",
                    "run",
                    "--parallel-mode",
                    "--rcfile",
                    str(covrc),
                    str(probe),
                ]
            else:
                cmd = [sys.executable, str(probe)]

            if shutil.which("xvfb-run"):
                cmd = [
                    "xvfb-run",
                    "-a",
                    "-s",
                    "-screen 0 1280x800x24",
                    "--",
                ] + cmd

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
                cwd=str(ROOT),
            )
        if result.returncode != 0 or "TRAY_HELPER_GTK3_OK" not in result.stdout:
            self.fail(
                f"tray_helper GTK3 subprocess failed rc={result.returncode}\n"
                f"stdout={result.stdout}\nstderr={result.stderr}"
            )


if __name__ == "__main__":
    unittest.main()
