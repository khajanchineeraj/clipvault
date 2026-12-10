"""Raise coverage for paths, panic, autostart, compositor, desktop_cleanup, config, tray_recent, image_preview."""

from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from clipvault import APP_ID, compositor, desktop_cleanup, paths
from clipvault import autostart as autostart_mod
from clipvault.config import Config
from clipvault.image_preview import (
    MAX_DECODE_DIMENSION,
    MAX_INPUT_BYTES,
    _scale_to_max,
    load_scaled_texture,
    make_picture,
)
from clipvault.panic import PanicWipe
from clipvault.secrets import MASK_OVERRIDE_ALWAYS_MASK, SecretDetector
from clipvault.tray_recent import (
    _entry_ref,
    _pixbuf_png_bytes,
    _thumb_b64_from_image,
    _truncate_one_line,
    build_tray_recent_payload,
    dumps_tray_recent,
)


def _png(width: int = 32, height: int = 16, rgb=(0x10, 0x20, 0x30)) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


class TestPathsCoverage(unittest.TestCase):
    def test_data_config_runtime_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            env = {
                "XDG_DATA_HOME": str(Path(td) / "data"),
                "XDG_CONFIG_HOME": str(Path(td) / "config"),
                "XDG_RUNTIME_DIR": str(Path(td) / "run"),
                "HOME": str(Path(td) / "home"),
            }
            Path(env["HOME"]).mkdir()
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertTrue(paths.data_dir().is_dir())
                self.assertTrue(paths.config_dir().is_dir())
                self.assertTrue(paths.runtime_dir().is_dir())
                self.assertEqual(paths.pid_file_path().name, "clipvault.pid")

        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            home.mkdir()
            env = {"HOME": str(home)}
            # Clear XDG vars
            cleared = {
                k: v
                for k, v in os.environ.items()
                if k not in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR")
            }
            cleared["HOME"] = str(home)
            with mock.patch.dict(os.environ, cleared, clear=True):
                os.environ.pop("XDG_RUNTIME_DIR", None)
                rd = paths.runtime_dir()
                self.assertTrue(rd.is_dir())
                self.assertIn("clipvault-runtime-", str(rd))

    def test_pid_is_alive_edges(self):
        self.assertFalse(paths.pid_is_alive(0))
        self.assertFalse(paths.pid_is_alive(-1))
        self.assertTrue(paths.pid_is_alive(os.getpid()))
        with mock.patch("os.kill", side_effect=ProcessLookupError):
            self.assertFalse(paths.pid_is_alive(12345))
        with mock.patch("os.kill", side_effect=PermissionError):
            self.assertTrue(paths.pid_is_alive(12345))
        with mock.patch("os.kill", side_effect=OSError("x")):
            self.assertFalse(paths.pid_is_alive(12345))

    def test_remove_pid_file_and_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "clipvault.pid"
            target.write_text("1")
            legacy = Path(td) / "legacy.pid"
            legacy.write_text("2")
            with mock.patch("clipvault.paths.legacy_pid_file_path", return_value=legacy):
                paths.remove_pid_file(target)
            self.assertFalse(target.exists())
            self.assertFalse(legacy.exists())

        # TypeError path for missing_ok
        with tempfile.TemporaryDirectory() as td2:
            target2 = mock.Mock()
            target2.unlink.side_effect = [TypeError("old"), None]
            target2.exists.return_value = True
            with mock.patch(
                "clipvault.paths.legacy_pid_file_path",
                return_value=Path(td2) / "nope",
            ):
                paths.remove_pid_file(target2)

    def test_claim_legacy_live_and_cleanup(self):
        with tempfile.TemporaryDirectory() as td:
            runtime = Path(td) / "run"
            runtime.mkdir()
            home = Path(td) / "home"
            home.mkdir()
            legacy_dir = home / ".local" / "share" / "clipvault"
            legacy_dir.mkdir(parents=True)
            legacy = legacy_dir / "daemon.pid"
            legacy.write_text("99999")
            env = {
                "XDG_RUNTIME_DIR": str(runtime),
                "HOME": str(home),
            }
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch("clipvault.paths.pid_is_alive", return_value=True),
                mock.patch("clipvault.paths.os.getpid", return_value=1),
            ):
                ok, msg = paths.claim_pid_file()
                self.assertFalse(ok)
                self.assertIn("legacy", msg)

            # Success path cleans legacy
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch("clipvault.paths.pid_is_alive", return_value=False),
            ):
                legacy.write_text("1")
                ok, msg = paths.claim_pid_file()
                self.assertTrue(ok)
                self.assertFalse(legacy.exists())

    def test_python_module_env_and_argv(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/other"}, clear=False):
            env = paths.python_module_env({"FOO": "bar"})
            self.assertIn("FOO", env)
            self.assertTrue(env["PYTHONPATH"].startswith(str(paths.package_parent_dir())))
        argv = paths.python_module_argv("clipvault.daemon")
        self.assertEqual(argv[1:], ["-m", "clipvault.daemon"])

    def test_read_pid_invalid(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.pid"
            p.write_text("not-a-pid")
            self.assertIsNone(paths.read_pid_file(p))
            self.assertIsNone(paths.read_pid_file(Path(td) / "missing.pid"))


class TestPanicCoverage(unittest.TestCase):
    def test_default_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            with mock.patch("pathlib.Path.home", return_value=home):
                p = PanicWipe()
                self.assertEqual(p.data_dir, home / ".local" / "share" / "clipvault")
                self.assertEqual(p.config_dir, home / ".config" / "clipvault")

    def test_wipe_step_exceptions(self):
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            cfg = Path(td) / "config"
            data.mkdir()
            cfg.mkdir()
            (data / "daemon.log").write_text("log")
            (data / ".keyfile").write_bytes(b"key")
            mem = mock.Mock()
            mem.clear.side_effect = RuntimeError("mem")
            crypto = mock.Mock()
            crypto.secure_clear.side_effect = RuntimeError("crypto")
            crypto.generate_key.side_effect = RuntimeError("gen")
            keyring = mock.Mock()
            keyring.delete_key.side_effect = RuntimeError("kr")

            def bad_clip():
                raise RuntimeError("clip")

            panic = PanicWipe(
                data_dir=data,
                config_dir=cfg,
                crypto_manager=crypto,
                keyring_manager=keyring,
                memory_store=mem,
                clear_clipboard=bad_clip,
            )
            pid = Path(td) / "clipvault.pid"
            legacy = Path(td) / "legacy.pid"
            pid.write_text("1")
            legacy.write_text("2")
            with (
                mock.patch.object(panic, "_wipe_db_files", side_effect=RuntimeError("db")),
                mock.patch("clipvault.paths.pid_file_path", return_value=pid),
                mock.patch("clipvault.paths.legacy_pid_file_path", return_value=legacy),
            ):
                results = panic.wipe()
            self.assertFalse(results["memory"])
            self.assertFalse(results["clipboard"])
            self.assertFalse(results["crypto_memory"])
            self.assertFalse(results["keyring"])
            self.assertFalse(results["database"])

    def test_wipe_caches_missing_dir_and_overwrite_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            cfg = Path(td) / "missing-config"
            data.mkdir()
            panic = PanicWipe(data_dir=data, config_dir=cfg)
            pid = Path(td) / "clipvault.pid"
            legacy = Path(td) / "legacy.pid"
            pid.write_text("1")
            legacy.write_text("2")
            with (
                mock.patch("clipvault.paths.pid_file_path", return_value=pid),
                mock.patch("clipvault.paths.legacy_pid_file_path", return_value=legacy),
            ):
                panic._wipe_caches()
            victim = data / "x.bin"
            victim.write_bytes(b"abc")
            with mock.patch("builtins.open", side_effect=OSError("nope")):
                PanicWipe._overwrite_and_unlink(victim)
            self.assertFalse(victim.exists())


class TestAutostartCoverage(unittest.TestCase):
    def test_systemd_unit_available(self):
        with mock.patch("clipvault.autostart.shutil.which", return_value=None):
            self.assertFalse(autostart_mod._systemd_unit_available())
        with (
            mock.patch("clipvault.autostart.shutil.which", return_value="/bin/systemctl"),
            mock.patch("clipvault.autostart.subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0)
            self.assertTrue(autostart_mod._systemd_unit_available())
            run.side_effect = OSError("x")
            self.assertFalse(autostart_mod._systemd_unit_available())

    def test_systemd_is_enabled(self):
        with mock.patch("clipvault.autostart.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="enabled\n")
            self.assertTrue(autostart_mod._systemd_is_enabled())
            run.return_value = mock.Mock(returncode=1, stdout="disabled\n")
            self.assertFalse(autostart_mod._systemd_is_enabled())
            run.side_effect = FileNotFoundError
            self.assertFalse(autostart_mod._systemd_is_enabled())

    def test_is_enabled_systemd_path(self):
        with (
            mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=True),
            mock.patch.object(autostart_mod, "_systemd_is_enabled", return_value=True),
        ):
            self.assertTrue(autostart_mod.is_enabled())

    def test_clipvault_bin(self):
        with mock.patch("clipvault.autostart.shutil.which", return_value="/opt/clipvault"):
            self.assertEqual(autostart_mod._clipvault_bin(), "/opt/clipvault")
        with (
            mock.patch("clipvault.autostart.shutil.which", return_value=None),
            mock.patch("pathlib.Path.is_file", return_value=True),
        ):
            self.assertEqual(autostart_mod._clipvault_bin(), "/usr/bin/clipvault")
        with (
            mock.patch("clipvault.autostart.shutil.which", return_value=None),
            mock.patch("pathlib.Path.is_file", return_value=False),
        ):
            self.assertEqual(autostart_mod._clipvault_bin(), "clipvault")

    def test_systemd_set_enabled_failures(self):
        with (
            mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=True),
            mock.patch("clipvault.autostart.subprocess.run", side_effect=OSError("x")),
        ):
            r = autostart_mod.set_enabled(False)
            self.assertFalse(r["ok"])
        with (
            mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=True),
            mock.patch("clipvault.autostart.subprocess.run") as run,
            mock.patch.object(autostart_mod, "_write_xdg_autostart"),
        ):
            run.return_value = mock.Mock(returncode=1, stdout="", stderr="fail")
            r = autostart_mod.set_enabled(True)
            self.assertFalse(r["ok"])

        with (
            mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=False),
            mock.patch.object(
                autostart_mod,
                "_write_xdg_autostart",
                side_effect=OSError("denied"),
            ),
        ):
            r = autostart_mod.set_enabled(True)
            self.assertFalse(r["ok"])
            self.assertEqual(r["method"], "xdg-autostart")

    def test_legacy_unlink_oserror(self):
        with tempfile.TemporaryDirectory() as td:
            config_home = Path(td) / "config"
            auto = config_home / "autostart"
            auto.mkdir(parents=True)
            legacy = auto / "clipvault.desktop"
            legacy.write_text("x")
            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                mock.patch.object(autostart_mod, "_systemd_unit_available", return_value=False),
                mock.patch.object(autostart_mod, "_clipvault_bin", return_value="clipvault"),
                mock.patch("pathlib.Path.unlink", side_effect=OSError("busy")),
            ):
                # Still writes new file despite legacy unlink failure
                result = autostart_mod.set_enabled(True)
                new_path = autostart_mod._xdg_autostart_path()
                text = new_path.read_text() if new_path.is_file() else ""
            self.assertTrue(result["ok"])
            self.assertEqual(result["method"], "xdg-autostart")
            self.assertEqual(result["detail"], "written")
            # Legacy file remains because unlink failed
            self.assertEqual(legacy.read_text(), "x")
            self.assertTrue(new_path.is_file())
            self.assertIn("X-GNOME-Autostart-enabled=true", text)
            self.assertIn("Exec=clipvault launch", text)


class TestCompositorCoverage(unittest.TestCase):
    def test_dbus_name_has_owner(self):
        with mock.patch("clipvault.compositor.shutil.which", return_value=None):
            self.assertFalse(compositor._dbus_name_has_owner("org.gnome.Shell"))
        with (
            mock.patch("clipvault.compositor.shutil.which", return_value="/usr/bin/gdbus"),
            mock.patch("clipvault.compositor.subprocess.run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout="(true,)\n")
            self.assertTrue(compositor._dbus_name_has_owner("org.gnome.Shell"))
            run.side_effect = OSError("x")
            self.assertFalse(compositor._dbus_name_has_owner("org.gnome.Shell"))

    def test_is_gnome_shell_variants(self):
        with (
            mock.patch.dict(
                os.environ,
                {
                    "XDG_CURRENT_DESKTOP": "GNOME",
                    "DESKTOP_SESSION": "gnome",
                    "GDMSESSION": "gnome",
                    "WAYLAND_DISPLAY": "wayland-0",
                    "XDG_SESSION_TYPE": "wayland",
                },
                clear=False,
            ),
            mock.patch.object(compositor, "_dbus_name_has_owner", return_value=True),
        ):
            self.assertTrue(compositor.is_gnome_shell())
        with (
            mock.patch.dict(
                os.environ,
                {
                    "XDG_CURRENT_DESKTOP": "GNOME",
                    "WAYLAND_DISPLAY": "wayland-0",
                    "XDG_SESSION_TYPE": "wayland",
                },
                clear=False,
            ),
            mock.patch.object(compositor, "_dbus_name_has_owner", return_value=False),
        ):
            # Still True when desktop says gnome even if bus not ready
            self.assertTrue(compositor.is_gnome_shell())
        with (
            mock.patch.dict(
                os.environ,
                {
                    "XDG_CURRENT_DESKTOP": "sway",
                    "DESKTOP_SESSION": "sway",
                    "GDMSESSION": "",
                    "WAYLAND_DISPLAY": "wayland-0",
                },
                clear=False,
            ),
            mock.patch.object(compositor, "_dbus_name_has_owner", return_value=False),
        ):
            self.assertFalse(compositor.is_gnome_shell())

    def test_data_control_available(self):
        with mock.patch.object(compositor, "is_gnome_shell", return_value=True):
            self.assertFalse(compositor.data_control_available())
        with (
            mock.patch.object(compositor, "is_gnome_shell", return_value=False),
            mock.patch("clipvault.compositor.shutil.which", return_value=None),
        ):
            self.assertFalse(compositor.data_control_available())
        with (
            mock.patch.object(compositor, "is_gnome_shell", return_value=False),
            mock.patch("clipvault.compositor.shutil.which", return_value="/usr/bin/wl-paste"),
            mock.patch.object(compositor, "_dbus_name_has_owner", return_value=False),
        ):
            self.assertTrue(compositor.data_control_available())

    def test_choose_monitor_fallback_gtk(self):
        with (
            mock.patch.object(compositor, "is_wayland", return_value=True),
            mock.patch.object(compositor, "is_gnome_shell", return_value=False),
            mock.patch.object(compositor, "data_control_available", return_value=False),
            mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "sway"}, clear=False),
        ):
            self.assertEqual(compositor.choose_monitor_backend(), "gtk")


class TestDesktopCleanupCoverage(unittest.TestCase):
    def test_looks_like_ours_not_file_and_oserror(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "dir"
            d.mkdir()
            self.assertFalse(desktop_cleanup._looks_like_ours(d))
            path = Path(td) / "x.desktop"
            with mock.patch.object(Path, "read_text", side_effect=OSError("x")):
                # path isn't symlink; is_file True then read fails
                path.write_text("x")
                with mock.patch.object(Path, "is_symlink", return_value=False):
                    with mock.patch.object(Path, "is_file", return_value=True):
                        with mock.patch(
                            "clipvault.desktop_cleanup.Path.read_text",
                            side_effect=OSError("x"),
                        ):
                            self.assertFalse(desktop_cleanup._looks_like_ours(path))

        # Symlink whose target is unrelated
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "clipvault.desktop"
            path.symlink_to("totally-other.desktop")
            self.assertFalse(desktop_cleanup._looks_like_ours(path))

    def test_cleanup_autostart_visible_and_unlink_fail(self):
        with tempfile.TemporaryDirectory() as td:
            data_home = Path(td) / "data"
            config_home = Path(td) / "config"
            apps = data_home / "applications"
            auto = config_home / "autostart"
            apps.mkdir(parents=True)
            auto.mkdir(parents=True)
            content = (
                "[Desktop Entry]\nName=ClipVault\nExec=clipvault show\n"
                "Icon=io.github.khajanchineeraj.ClipVault\n"
            )
            legacy = apps / "clipvault.desktop"
            legacy.write_text(content)
            auto_legacy = auto / "clipvault.desktop"
            auto_legacy.write_text(content)  # visible, no NoDisplay
            auto_nodisplay = auto / f"{APP_ID}.desktop"
            auto_nodisplay.write_text(content + "NoDisplay=true\n")
            with mock.patch.dict(
                os.environ,
                {"XDG_DATA_HOME": str(data_home), "XDG_CONFIG_HOME": str(config_home)},
            ):
                removed = desktop_cleanup.cleanup_legacy_desktop_files()
            self.assertIn(str(legacy), removed)
            self.assertIn(str(auto_legacy), removed)
            self.assertTrue(auto_nodisplay.exists())

        with tempfile.TemporaryDirectory() as td:
            data_home = Path(td) / "data"
            apps = data_home / "applications"
            apps.mkdir(parents=True)
            legacy = apps / "clipvault.desktop"
            legacy.write_text("[Desktop Entry]\nName=ClipVault\nExec=clipvault show\n")
            with (
                mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home)}),
                mock.patch("pathlib.Path.unlink", side_effect=OSError("busy")),
            ):
                removed = desktop_cleanup.cleanup_legacy_desktop_files()
            self.assertEqual(removed, [])


class TestConfigCoverage(unittest.TestCase):
    def test_default_path_and_non_object_root(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            cfg_dir = home / ".config" / "clipvault"
            with mock.patch("pathlib.Path.home", return_value=home):
                cfg = Config()
                self.assertTrue(cfg_dir.is_dir())
                self.assertEqual(cfg.config_path, cfg_dir / "config.json")

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "c.json"
            path.write_text(json.dumps([1, 2, 3]))
            cfg = Config(config_path=path)
            self.assertEqual(cfg.max_history, 1000)

    def test_coerce_edges_and_properties(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "c.json"
            path.write_text(
                json.dumps(
                    {
                        "max_history": "0",
                        "auto_expire_days": "7",
                        "auto_mask_secrets": 1,
                        "show_everything": "off",
                        "incognito_duration_minutes": "15",
                        "auto_clear_seconds": -5,
                        "ignored_apps": {"bad": True},
                        "keyboard_shortcut": None,
                        "bogus_bool": "maybe",
                    }
                )
            )
            cfg = Config(config_path=path)
            self.assertEqual(cfg.max_history, 1)  # max(1, 0)
            self.assertEqual(cfg.auto_expire_days, 7)
            self.assertTrue(cfg.auto_mask_secrets)
            self.assertFalse(cfg.show_everything)
            self.assertEqual(cfg.incognito_duration_minutes, 15)
            self.assertEqual(cfg.auto_clear_seconds, 0)
            self.assertIsInstance(cfg.ignored_apps, list)
            self.assertEqual(cfg.keyboard_shortcut, "<Control><Alt>v")

            # Property fallbacks when config corrupted in-memory
            cfg.config["max_history"] = "nope"
            self.assertEqual(cfg.max_history, 1000)
            cfg.config["auto_expire_days"] = "x"
            self.assertIsNone(cfg.auto_expire_days)
            cfg.config["incognito_duration_minutes"] = "x"
            self.assertIsNone(cfg.incognito_duration_minutes)
            cfg.config["ignored_apps"] = "Solo"
            self.assertEqual(cfg.ignored_apps, ["Solo"])
            cfg.config["ignored_apps"] = 123
            self.assertEqual(cfg.ignored_apps, [])
            cfg.config["auto_clear_seconds"] = "bad"
            self.assertEqual(cfg.auto_clear_seconds, 30)
            cfg.config["keyboard_shortcut"] = None
            self.assertEqual(cfg.keyboard_shortcut, "<Control><Alt>v")

    def test_save_failure(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "c.json"
            cfg = Config(config_path=path)
            cfg.config["max_history"] = 42
            with mock.patch("builtins.open", side_effect=OSError("ro")):
                cfg.save()  # logs, no raise
            self.assertEqual(cfg.config["max_history"], 42)
            # Failed write must not create/update the on-disk file
            self.assertFalse(path.exists())

    def test_auto_expire_invalid_in_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "c.json"
            path.write_text(json.dumps({"auto_expire_days": "nope"}))
            cfg = Config(config_path=path)
            self.assertIsNone(cfg.auto_expire_days)


class TestImagePreviewCoverage(unittest.TestCase):
    def test_scale_zero_dims(self):
        self.assertEqual(_scale_to_max(0, 10, 50), (1, 1))
        self.assertEqual(_scale_to_max(10, 0, 50), (1, 1))

    def test_reject_too_large_input(self):
        self.assertIsNone(load_scaled_texture(b"x" * (MAX_INPUT_BYTES + 1)))

    def test_reject_invalid_bytes(self):
        self.assertIsNone(load_scaled_texture(b"not-an-image"))

    def _require_gdk_display(self):
        """Skip only when the optional GTK/Gdk display is missing."""
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk

            ok = Gtk.init_check()
            if isinstance(ok, tuple):
                ok = ok[0]
            # init_check() is True without a display on GTK >= 4.14; Texture /
            # Picture construction then segfaults headless, so require both.
            if not ok or Gdk.Display.get_default() is None:
                self.skipTest("EXPLICIT: no Gdk display for Texture")
        except unittest.SkipTest:
            raise
        except Exception as e:
            self.skipTest(f"EXPLICIT: GTK/Gdk unavailable: {e}")

    def test_make_picture(self):
        self._require_gdk_display()
        loaded = load_scaled_texture(_png(80, 40), max_edge=40)
        # A valid PNG must decode once the display is there; never skip here.
        self.assertIsNotNone(loaded)
        pic = make_picture(loaded.texture, width=40, height=20, css_class="thumb")
        self.assertIsNotNone(pic)
        pic2 = make_picture(loaded.texture, width=40, height=20)
        self.assertIsNotNone(pic2)

    def test_dims_ok_limits_via_loader(self):
        self._require_gdk_display()
        png = _png(64, 32)
        loaded = load_scaled_texture(png, max_edge=16)
        self.assertIsNotNone(loaded)
        self.assertLessEqual(max(loaded.width, loaded.height), 16)
        self.assertEqual(loaded.full_width, 64)

    def test_size_prepared_rejects_huge_and_zero(self):
        """Drive on_size_prepared reject / retry branches via a fake loader."""

        class L:
            def __init__(self):
                self.cb = None
                self.size = None
                self.mode = "huge"
                self.close_fail = False
                self.ignore_set_size = False

            def connect(self, _s, cb):
                self.cb = cb

            def set_size(self, w, h):
                self.size = (w, h)

            def write(self, _data):
                if self.mode == "huge":
                    self.cb(self, MAX_DECODE_DIMENSION + 1, 20)
                elif self.mode == "zero":
                    self.cb(self, 0, 10)
                elif self.mode == "pixels":
                    self.cb(self, 5000, 5000)
                elif self.mode == "fail":
                    raise RuntimeError("incremental fail")
                elif self.mode == "scale":
                    self.cb(self, 200, 100)
                elif self.mode == "none_pixbuf":
                    self.cb(self, 40, 20)
                elif self.mode == "retry_reject":
                    self.cb(self, MAX_DECODE_DIMENSION + 2, 10)
                else:
                    self.cb(self, 40, 20)

            def close(self):
                if self.close_fail:
                    raise RuntimeError("close")

            def get_pixbuf(self):
                if self.mode == "none_pixbuf":
                    return None
                pb = mock.Mock()
                if self.ignore_set_size:
                    pb.get_width.return_value = 200
                    pb.get_height.return_value = 100
                else:
                    w, h = self.size or (40, 20)
                    pb.get_width.return_value = w
                    pb.get_height.return_value = h
                pb.scale_simple.return_value = pb
                return pb

        def run_with(ctor):
            with (
                mock.patch("gi.require_version"),
                mock.patch("gi.repository.GdkPixbuf.PixbufLoader", side_effect=ctor),
                mock.patch(
                    "gi.repository.Gdk.Texture.new_for_pixbuf",
                    return_value=mock.Mock(),
                ),
                mock.patch("gi.repository.GdkPixbuf.InterpType") as it,
            ):
                it.BILINEAR = 2
                return load_scaled_texture(b"\x89PNG\r\n\x1a\nfake", max_edge=50)

        def ctor_mode(mode, **kw):
            def ctor():
                x = L()
                x.mode = mode
                for k, v in kw.items():
                    setattr(x, k, v)
                return x

            return ctor

        self.assertIsNone(run_with(ctor_mode("huge")))
        self.assertIsNone(run_with(ctor_mode("zero")))
        self.assertIsNone(run_with(ctor_mode("pixels")))
        self.assertIsNone(run_with(ctor_mode("none_pixbuf")))

        # First loader fails → retry loader succeeds and scales
        seq = []

        def ctor_retry():
            x = L()
            if not seq:
                x.mode = "fail"
                x.close_fail = True
                seq.append(1)
            else:
                x.mode = "scale"
                x.ignore_set_size = True
                seq.append(2)
            return x

        self.assertIsNotNone(run_with(ctor_retry))

        # First fails, retry rejects via size-prepared (covers retry reject branch)
        seq2 = []

        def ctor_retry_reject():
            x = L()
            if not seq2:
                x.mode = "fail"
                seq2.append(1)
            else:
                x.mode = "retry_reject"
                seq2.append(2)
            return x

        self.assertIsNone(run_with(ctor_retry_reject))

        with mock.patch("gi.require_version", side_effect=RuntimeError("no gi")):
            self.assertIsNone(load_scaled_texture(b"\x89PNG\r\n\x1a\nfake"))

        def ctor_both_fail():
            x = L()
            x.mode = "fail"
            return x

        self.assertIsNone(run_with(ctor_both_fail))


class TestTrayRecentCoverage(unittest.TestCase):
    def test_helpers(self):
        self.assertEqual(_truncate_one_line(""), "(empty)")
        self.assertTrue(_truncate_one_line("a" * 100).endswith("…"))
        self.assertEqual(_entry_ref({"in_memory": True, "id": 3}), "m:3")
        self.assertEqual(_entry_ref({"id": 9}), "d:9")
        self.assertEqual(dumps_tray_recent({"items": []}), '{"items":[]}')

    def test_pixbuf_png_bytes_fallbacks(self):
        pixbuf = mock.Mock()
        pixbuf.save_to_bufferv.return_value = (True, b"PNGDATA")
        self.assertEqual(_pixbuf_png_bytes(pixbuf), b"PNGDATA")
        pixbuf.save_to_bufferv.side_effect = Exception("old")
        pixbuf.save_to_buffer.return_value = b"OLD"
        self.assertEqual(_pixbuf_png_bytes(pixbuf), b"OLD")
        pixbuf.save_to_buffer.side_effect = Exception("nope")
        self.assertIsNone(_pixbuf_png_bytes(pixbuf))

    def test_locked_and_memory_and_masked_image(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(config_path=Path(td) / "c.json")
            lock = mock.Mock()
            lock.is_locked = True
            payload = build_tray_recent_payload(
                storage=None,
                memory_store=None,
                secret_detector=SecretDetector(),
                config=cfg,
                lock_mgr=lock,
            )
            self.assertTrue(payload["locked"])
            self.assertEqual(payload["items"], [])

            mem = mock.Mock()
            mem.get_all.return_value = [
                {
                    "id": 1,
                    "type": "text",
                    "text": "hello from mem",
                    "timestamp": "2020-01-01T00:00:00",
                    "in_memory": True,
                },
                {
                    "id": 2,
                    "type": "image/png",
                    "data": _png(),
                    "timestamp": "2020-01-02T00:00:00",
                    "marked_sensitive": True,
                    "mask_override": MASK_OVERRIDE_ALWAYS_MASK,
                    "in_memory": True,
                },
                {
                    "id": 3,
                    "type": "image/png",
                    "data": b"",
                    "timestamp": "2020-01-03T00:00:00",
                },
            ]
            lock.is_locked = lambda: False
            payload = build_tray_recent_payload(
                storage=None,
                memory_store=mem,
                secret_detector=SecretDetector(),
                config=cfg,
                lock_mgr=lock,
                limit=5,
            )
            kinds = [i["kind"] for i in payload["items"]]
            self.assertIn("text", kinds)
            self.assertIn("image", kinds)
            masked_imgs = [i for i in payload["items"] if i["kind"] == "image" and i["masked"]]
            self.assertTrue(masked_imgs)
            self.assertIn("Hidden image", masked_imgs[0]["label"])

    def test_thumb_b64_from_image(self):
        b64, w, h = _thumb_b64_from_image(_png(40, 20))
        # Gdk may be unavailable in headless CI — both outcomes are defined
        if b64 is None:
            # Texture load fail → (0,0); serialize fail → fixture dims
            self.assertIn((w, h), {(0, 0), (40, 20)})
        else:
            self.assertIsInstance(b64, str)
            self.assertGreater(len(b64), 0)
            self.assertGreater(w, 0)
            self.assertGreater(h, 0)
        bad_b64, bad_w, bad_h = _thumb_b64_from_image(b"bad")
        self.assertIsNone(bad_b64)
        self.assertEqual((bad_w, bad_h), (0, 0))

    def test_image_unmasked_label_without_dims(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(config_path=Path(td) / "c.json")
            mem = mock.Mock()
            mem.get_all.return_value = [
                {
                    "id": 1,
                    "type": "image/png",
                    "data": b"not-png",
                    "timestamp": "t",
                }
            ]
            payload = build_tray_recent_payload(
                storage=None,
                memory_store=mem,
                secret_detector=SecretDetector(),
                config=cfg,
            )
            self.assertEqual(payload["items"][0]["label"], "[Image]")


if __name__ == "__main__":
    unittest.main()
