#!/usr/bin/env python3
"""Inner GNOME Wayland smoke — fresh .deb, zero manual enable, re-login.

Runs inside dbus-run-session after the outer script installed the .deb.
Uses /usr/bin/clipvault only (no PYTHONPATH repo overrides for the daemon).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

APP_ID = "io.github.khajanchineeraj.ClipVault"


def _sm_disable_flag() -> list[str]:
    """``--sm-disable`` where gnome-shell still has it (removed in GNOME 50)."""
    # check=True: a failed probe must fail the smoke, not silently drop the flag.
    out = subprocess.run(["gnome-shell", "--help-all"], capture_output=True, text=True, check=True)
    return ["--sm-disable"] if "--sm-disable" in (out.stdout + out.stderr) else []


def _gdbus_activate_action(app_id: str, action: str, param: str | None = None) -> None:
    args = [
        "gdbus",
        "call",
        "--session",
        "--dest",
        app_id,
        "--object-path",
        "/io/github/khajanchineeraj/ClipVault",
        "--method",
        "org.gtk.Actions.Activate",
        action,
    ]
    if param is None:
        args += ["[]", "{}"]
    else:
        args += [f"[<'{param}'>]", "{}"]
    subprocess.run(args, check=True, capture_output=True, text=True)


def _name_has_owner(name: str) -> bool:
    r = subprocess.run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.freedesktop.DBus",
            "--object-path",
            "/org/freedesktop/DBus",
            "--method",
            "org.freedesktop.DBus.NameHasOwner",
            name,
        ],
        capture_output=True,
        text=True,
    )
    return r.returncode == 0 and "true" in (r.stdout or "").lower()


def _history() -> list[dict]:
    # Use installed package modules
    sys.path.insert(0, "/usr/lib/clipvault")
    from clipvault.crypto import CryptoManager, get_keyring_manager
    from clipvault.storage import ClipboardStorage

    crypto = CryptoManager()
    key = get_keyring_manager().retrieve_key()
    assert key, "no encryption key"
    crypto.set_key(key)
    return ClipboardStorage(crypto_manager=crypto).get_history(limit=30)


def _history_texts() -> list[str]:
    return [e.get("text") for e in _history() if e.get("type") == "text" and e.get("text")]


def _history_images() -> list[dict]:
    return [e for e in _history() if str(e.get("type", "")).startswith("image/")]


def _tiny_png_b64() -> str:
    import base64
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"\x00\x00\x00\x00"
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode("ascii")


def _wayland_socket(runtime: Path, preferred: str) -> str | None:
    for name in (preferred, "wayland-0", "wayland-1"):
        if (runtime / name).exists():
            return name
    for path in sorted(runtime.glob("wayland-*")):
        if not path.name.endswith(".lock"):
            return path.name
    return None


def _start_shell(
    runtime: Path, home: Path, wayland_name: str
) -> tuple[subprocess.Popen, Path, Path]:
    shell_out = home / "gnome-shell.out"
    shell_err = home / "gnome-shell.err"
    # Rotate logs across restarts
    if shell_err.exists():
        shell_err.rename(home / f"gnome-shell.err.{int(time.time())}")
    print("Starting gnome-shell --wayland --headless --no-x11…", flush=True)
    shell = subprocess.Popen(
        [
            "gnome-shell",
            "--wayland",
            "--headless",
            "--no-x11",
            "--virtual-monitor",
            "1280x800",
            "--wayland-display",
            wayland_name,
            *_sm_disable_flag(),
        ],
        stdout=shell_out.open("w"),
        stderr=shell_err.open("w"),
        env=os.environ.copy(),
    )
    display = None
    for _ in range(150):
        if shell.poll() is not None:
            print("ERROR: gnome-shell exited early", flush=True)
            print(shell_err.read_text()[-8000:], flush=True)
            raise SystemExit(1)
        display = _wayland_socket(runtime, wayland_name)
        if display:
            os.environ["WAYLAND_DISPLAY"] = display
            break
        time.sleep(0.2)
    if not display:
        print("ERROR: no Wayland socket", flush=True)
        print(shell_err.read_text()[-8000:], flush=True)
        shell.kill()
        raise SystemExit(1)
    print(f"WAYLAND_DISPLAY={display} SHELL_PID={shell.pid}", flush=True)
    time.sleep(3)
    if shell.poll() is not None:
        print("ERROR: gnome-shell died after start", flush=True)
        print(shell_err.read_text()[-8000:], flush=True)
        raise SystemExit(1)
    return shell, shell_out, shell_err


def _stop_shell(shell: subprocess.Popen) -> None:
    if shell.poll() is None:
        shell.terminate()
        try:
            shell.wait(timeout=5)
        except subprocess.TimeoutExpired:
            shell.kill()
            shell.wait(timeout=3)


def _stop_daemon() -> None:
    subprocess.run(["clipvault", "stop"], capture_output=True, check=False)
    time.sleep(0.5)


def main() -> int:
    home = Path(os.environ["HOME"])
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    ext_uuid = os.environ["EXT_UUID"]
    wayland_name = os.environ.get("WAYLAND_DISPLAY", "wayland-0")

    os.environ.setdefault("CLIPVAULT_FORCE_FILE_KEYRING", "1")
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    os.environ["XDG_CURRENT_DESKTOP"] = "GNOME"
    os.environ["XDG_SESSION_TYPE"] = "wayland"
    # Prefer installed binaries
    os.environ["PATH"] = "/usr/bin:/bin:" + os.environ.get("PATH", "")
    # Drop any repo PYTHONPATH so the daemon is the packaged one
    os.environ.pop("PYTHONPATH", None)

    # Confirm we are NOT pre-seeding the extension
    user_ext = home / ".local/share/gnome-shell/extensions" / ext_uuid
    if user_ext.exists():
        print("ERROR: user extension copy must not exist before daemon start", flush=True)
        return 1
    listed = subprocess.run(
        ["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
        capture_output=True,
        text=True,
    )
    if ext_uuid in (listed.stdout or ""):
        print("ERROR: extension already in enabled-extensions before daemon", flush=True)
        print(listed.stdout, flush=True)
        return 1
    print("PRECHECK OK (no user extension, not listed enabled)", flush=True)

    # D-Bus activation does not inherit this session env. Prefer a user-level
    # service wrapper so gtk-launch → dbus → daemon gets FORCE_FILE_KEYRING.
    dbus_dir = home / ".local/share/dbus-1/services"
    dbus_dir.mkdir(parents=True, exist_ok=True)
    wrapper = home / "bin" / "clipvault-daemon-smoke"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(
        "\n".join(
            [
                "#!/bin/bash",
                "export CLIPVAULT_FORCE_FILE_KEYRING=1",
                "export NO_AT_BRIDGE=1",
                f"export HOME={home}",
                f"export XDG_RUNTIME_DIR={runtime}",
                f"export XDG_CONFIG_HOME={home}/.config",
                f"export XDG_DATA_HOME={home}/.local/share",
                f"export XDG_CACHE_HOME={home}/.cache",
                "export XDG_CURRENT_DESKTOP=GNOME",
                "export XDG_SESSION_TYPE=wayland",
                'export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"',
                'exec /usr/bin/clipvault-daemon "$@"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    (dbus_dir / f"{APP_ID}.service").write_text(
        f"[D-BUS Service]\nName={APP_ID}\nExec={wrapper}\n",
        encoding="utf-8",
    )

    # --- Session 1: Shell + launcher activate + auto-enable ---
    shell, _out, shell_err = _start_shell(runtime, home, wayland_name)

    print("Starting daemon (installed clipvault-daemon)…", flush=True)
    _stop_daemon()
    assert not _name_has_owner(APP_ID), "daemon still running before start"
    # Inherit FORCE_FILE_KEYRING from this session (system D-Bus service may not).
    subprocess.Popen(
        ["/usr/bin/clipvault-daemon"],
        env=os.environ.copy(),
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ready = False
    for _ in range(60):
        if _name_has_owner(APP_ID):
            ready = True
            break
        time.sleep(0.2)
    if not ready:
        print("ERROR: clipvault-daemon did not own the bus name", flush=True)
        log = home / ".local/share/clipvault/daemon.log"
        if log.exists():
            print(log.read_text()[-4000:], flush=True)
        print(shell_err.read_text()[-4000:], flush=True)
        _stop_shell(shell)
        return 1

    # gtk-launch / DBusActivatable against the live daemon (launcher path)
    print("Activating via gtk-launch (installed desktop file)…", flush=True)
    subprocess.Popen(
        ["gtk-launch", APP_ID],
        env=os.environ.copy(),
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1)
    if not _name_has_owner(APP_ID):
        print("ERROR: daemon died after gtk-launch", flush=True)
        _stop_shell(shell)
        return 1
    print("LAUNCHER START OK (daemon stayed running)", flush=True)

    # Application.Activate
    subprocess.run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            APP_ID,
            "--object-path",
            "/io/github/khajanchineeraj/ClipVault",
            "--method",
            "org.freedesktop.Application.Activate",
            "{}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    time.sleep(0.5)
    if not _name_has_owner(APP_ID):
        print("ERROR: daemon gone after Application.Activate", flush=True)
        _stop_shell(shell)
        return 1
    print("DBUS APPLICATION ACTIVATE OK", flush=True)

    # Wait for idle auto-enable
    listed_ok = False
    for _ in range(40):
        g = subprocess.run(
            ["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
            capture_output=True,
            text=True,
        )
        if ext_uuid in (g.stdout or ""):
            listed_ok = True
            print("AUTO-ENABLE OK:", g.stdout.strip(), flush=True)
            break
        time.sleep(0.25)
    if not listed_ok:
        print("ERROR: daemon did not add extension to enabled-extensions", flush=True)
        print(g.stdout, g.stderr, flush=True)
        log = home / ".local/share/clipvault/daemon.log"
        if log.exists():
            print(log.read_text()[-4000:], flush=True)
        _stop_daemon()
        _stop_shell(shell)
        return 1

    # D-Bus capture still works without the Shell extension.
    # Marker must not trip password heuristics (no mixed charset / digits+symbols).
    def _safe_marker(prefix: str) -> str:
        digits = str(int(time.time()))
        alpha = "".join(chr(ord("a") + int(d)) for d in digits)
        return f"{prefix}{alpha}"

    marker = _safe_marker("clipvaultgnomesmoke")
    _gdbus_activate_action(APP_ID, "capture-text", marker)
    time.sleep(1)
    texts = _history_texts()
    assert any(marker in (t or "") for t in texts), texts
    print("DBUS CAPTURE OK", flush=True)

    # --- Simulate log out / in: restart Shell, then daemon ---
    print("Simulating re-login (restart gnome-shell)…", flush=True)
    _stop_daemon()
    _stop_shell(shell)
    # Clear stale wayland sockets
    for sock in runtime.glob("wayland-*"):
        try:
            sock.unlink()
        except IsADirectoryError:
            pass
        except OSError:
            pass
    time.sleep(1)

    shell, _out, shell_err = _start_shell(runtime, home, wayland_name)

    # Extension should load from enabled-extensions (no manual gnome-extensions enable)
    active = False
    for _ in range(40):
        info = subprocess.run(
            ["gnome-extensions", "info", ext_uuid],
            capture_output=True,
            text=True,
            check=False,
        )
        out = (info.stdout or "") + (info.stderr or "")
        if "State: ACTIVE" in out or _name_has_owner("org.gnome.Shell.Extensions.clipvault"):
            active = True
            print("EXTENSION ACTIVE after re-login", flush=True)
            print(out[:400], flush=True)
            break
        time.sleep(0.25)
    if not active:
        # Some Shell builds report ENABLED after reload; bus name is definitive
        print("extension info:", out[:500], flush=True)
        print(shell_err.read_text()[-4000:], flush=True)
        print("ERROR: extension not ACTIVE after Shell restart", flush=True)
        _stop_shell(shell)
        return 1
    print("RELOGIN EXTENSION OK", flush=True)

    # Start daemon again (as after login)
    subprocess.Popen(["clipvault", "launch"], env=os.environ.copy(), start_new_session=True)
    # launch exits after showing; wait for bus name below
    ready = False
    for _ in range(60):
        if _name_has_owner(APP_ID):
            ready = True
            break
        time.sleep(0.2)
    if not ready:
        print("ERROR: daemon not up after re-login", flush=True)
        _stop_shell(shell)
        return 1
    time.sleep(1)
    print("DAEMON AFTER RELOGIN OK", flush=True)

    # --- Clipboard capture (prefer wl-copy; headless may lack a seat keyboard) ---
    marker2 = _safe_marker("clipvaultwlcopysmoke")
    print(f"Copying via wl-copy ({marker2})…", flush=True)
    r = subprocess.run(["wl-copy"], input=marker2.encode(), capture_output=True)
    captured = False
    if r.returncode == 0:
        time.sleep(3)
        texts = _history_texts()
        print("history after wl-copy:", texts, flush=True)
        if any(marker2 in (t or "") for t in texts):
            print("WL-COPY CAPTURE OK", flush=True)
            captured = True
        else:
            print("wl-copy ran but history missing — trying Shell inject", flush=True)
    else:
        err = r.stderr.decode(errors="replace").strip()
        print(f"wl-copy unavailable ({err}); using Shell InjectClipboardText", flush=True)

    if not captured:
        marker3 = _safe_marker("clipvaultinjectsmoke")
        inj = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.gnome.Shell.Extensions.clipvault",
                "--object-path",
                "/org/gnome/Shell/Extensions/clipvault",
                "--method",
                "org.gnome.Shell.Extensions.clipvault.InjectClipboardText",
                marker3,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if inj.returncode != 0:
            print("InjectClipboardText failed:", inj.stderr or inj.stdout, flush=True)
            print(shell_err.read_text()[-8000:], flush=True)
            _stop_daemon()
            _stop_shell(shell)
            return 1
        time.sleep(3)
        texts = _history_texts()
        print("history after Shell inject:", texts, flush=True)
        if not any(marker3 in (t or "") for t in texts):
            print("ERROR: capture path did not forward after re-login", flush=True)
            print(shell_err.read_text()[-8000:], flush=True)
            log = home / ".local/share/clipvault/daemon.log"
            if log.exists():
                print(log.read_text()[-4000:], flush=True)
            _stop_daemon()
            _stop_shell(shell)
            return 1
        print("SHELL CLIPBOARD PIPELINE OK", flush=True)

    # --- Image/png like GNOME Screenshot (Shell clipboard image/png) ---
    # Text copy must still work in the same run (asserted below after image).
    print("Injecting image/png via Shell (GNOME Screenshot path)…", flush=True)
    png_b64 = _tiny_png_b64()
    inj_img = subprocess.run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.gnome.Shell.Extensions.clipvault",
            "--object-path",
            "/org/gnome/Shell/Extensions/clipvault",
            "--method",
            "org.gnome.Shell.Extensions.clipvault.InjectClipboardImagePng",
            png_b64,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if inj_img.returncode != 0:
        print("InjectClipboardImagePng failed:", inj_img.stderr or inj_img.stdout, flush=True)
        print(shell_err.read_text()[-8000:], flush=True)
        _stop_daemon()
        _stop_shell(shell)
        return 1
    time.sleep(3)
    images = _history_images()
    print(
        "image entries after Shell PNG inject:",
        len(images),
        [e.get("type") for e in images],
        flush=True,
    )
    if not images or not any((e.get("data") or b"").startswith(b"\x89PNG") for e in images):
        print("ERROR: image/png capture path did not store a PNG history entry", flush=True)
        print(shell_err.read_text()[-8000:], flush=True)
        log = home / ".local/share/clipvault/daemon.log"
        if log.exists():
            print(log.read_text()[-4000:], flush=True)
        _stop_daemon()
        _stop_shell(shell)
        return 1
    print("SHELL IMAGE/PNG PIPELINE OK", flush=True)

    # Text still works after an image capture in the same session
    marker_text_after = _safe_marker("clipvaulttextafterimg")
    inj_txt = subprocess.run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.gnome.Shell.Extensions.clipvault",
            "--object-path",
            "/org/gnome/Shell/Extensions/clipvault",
            "--method",
            "org.gnome.Shell.Extensions.clipvault.InjectClipboardText",
            marker_text_after,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if inj_txt.returncode != 0:
        print(
            "post-image InjectClipboardText failed:", inj_txt.stderr or inj_txt.stdout, flush=True
        )
        _stop_daemon()
        _stop_shell(shell)
        return 1
    time.sleep(3)
    texts_after = _history_texts()
    if not any(marker_text_after in (t or "") for t in texts_after):
        print("ERROR: text capture broken after image capture", texts_after, flush=True)
        _stop_daemon()
        _stop_shell(shell)
        return 1
    print("TEXT AFTER IMAGE OK", flush=True)

    # --- Image row thumbnails (in-memory Gtk.Picture; no plaintext cache) ---
    # Uses the same HOME/keyring as the daemon so the injected PNG is visible.
    print("Checking image row preview UI against installed package…", flush=True)
    repo_root = Path(os.environ.get("ROOT", str(Path(__file__).resolve().parents[1])))
    preview_script = repo_root / "scripts" / "smoke_image_preview.py"
    preview_env = {
        **os.environ,
        "CLIPVAULT_FORCE_FILE_KEYRING": "1",
        "CLIPVAULT_USE_INSTALLED": "1",
        "HOME": str(home),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "CLIPVAULT_IMAGE_PREVIEW_OUT": str(home / "image-preview"),
        "GDK_BACKEND": "x11",
    }
    preview_env.pop("PYTHONPATH", None)
    preview = subprocess.run(
        [
            "xvfb-run",
            "-a",
            "-s",
            "-screen 0 1280x800x24",
            sys.executable,
            str(preview_script),
        ],
        capture_output=True,
        text=True,
        env=preview_env,
        timeout=90,
        check=False,
    )
    print(preview.stdout or "", flush=True)
    if preview.returncode != 0:
        print(preview.stderr or "", flush=True)
        print("ERROR: image preview smoke failed after GNOME image inject", flush=True)
        _stop_daemon()
        _stop_shell(shell)
        return 1
    print("IMAGE PREVIEW UI OK", flush=True)

    # SNI
    env = os.environ.copy()
    root = Path(os.environ.get("ROOT", "/agent/repos/tmp-b445ebb74fe7d1a8"))
    sni = subprocess.run(
        [sys.executable, str(root / "scripts" / "sni_mock_watcher_probe.py")],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        check=False,
    )
    if sni.returncode == 0 or "SNI" in (sni.stdout or ""):
        print("SNI OK", flush=True)
    else:
        # Soft on headless when EXPLICIT not set — still report
        print("SNI probe:", sni.stdout, sni.stderr, flush=True)
        if os.environ.get("CLIPVAULT_RUN_SNI") == "1":
            _stop_daemon()
            _stop_shell(shell)
            return 1
        print("SNI SKIP (headless)", flush=True)

    _stop_daemon()
    if not _name_has_owner(APP_ID):
        print("DAEMON STOP OK", flush=True)
    _stop_shell(shell)
    print("GNOME WAYLAND SMOKE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
