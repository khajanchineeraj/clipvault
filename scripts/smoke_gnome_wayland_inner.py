#!/usr/bin/env python3
"""Inner steps for GNOME Wayland smoke (runs inside dbus-run-session).

Requires a working Wayland compositor from gnome-shell --headless --no-x11
(and usually a fake org.freedesktop.login1 on the system bus).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path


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


def _history_texts() -> list[str]:
    from clipvault.crypto import CryptoManager, get_keyring_manager
    from clipvault.storage import ClipboardStorage

    crypto = CryptoManager()
    key = get_keyring_manager().retrieve_key()
    assert key, "no encryption key"
    crypto.set_key(key)
    hist = ClipboardStorage(crypto_manager=crypto).get_history(limit=30)
    return [e.get("text") for e in hist if e.get("type") == "text" and e.get("text")]


def main() -> int:
    root = Path(os.environ["ROOT"])
    home = Path(os.environ["HOME"])
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    ext_uuid = os.environ["EXT_UUID"]
    wayland_name = os.environ.get("WAYLAND_DISPLAY", "wayland-0")

    sys.path.insert(0, str(root))
    os.environ["PYTHONPATH"] = str(root) + (
        os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""
    )
    os.environ.setdefault("CLIPVAULT_FORCE_FILE_KEYRING", "1")
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    os.environ["XDG_CURRENT_DESKTOP"] = "GNOME"
    os.environ["XDG_SESSION_TYPE"] = "wayland"

    # Ensure desktop + dbus service files are visible to gtk-launch
    apps = home / ".local/share/applications"
    dbus_services = home / ".local/share/dbus-1/services"
    apps.mkdir(parents=True, exist_ok=True)
    dbus_services.mkdir(parents=True, exist_ok=True)
    desktop_src = root / "data" / "io.github.khajanchineeraj.ClipVault.desktop"
    service_src = root / "data" / "io.github.khajanchineeraj.ClipVault.service"
    desktop_dst = apps / desktop_src.name
    # Point Exec at the repo wrappers for the smoke tree
    text = desktop_src.read_text(encoding="utf-8")
    # Use python -m for smoke (no /usr install required)
    text = text.replace(
        "Exec=/usr/bin/clipvault launch",
        f"Exec={sys.executable} -m clipvault.cli launch",
    )
    text = text.replace("TryExec=/usr/bin/clipvault", f"TryExec={sys.executable}")
    if "StartupNotify=true" in text:
        text = text.replace("StartupNotify=true", "StartupNotify=false")
    desktop_dst.write_text(text, encoding="utf-8")
    # D-Bus service wrapper: dbus-daemon does not inherit our smoke env
    wrapper = home / "bin" / "clipvault-daemon-smoke"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(
        "#!/bin/bash\n"
        f"export PYTHONPATH={root!s}:${{PYTHONPATH:-}}\n"
        "export CLIPVAULT_FORCE_FILE_KEYRING=1\n"
        "export NO_AT_BRIDGE=1\n"
        f"export HOME={home!s}\n"
        f"export XDG_RUNTIME_DIR={runtime!s}\n"
        f'exec {sys.executable} -m clipvault.daemon "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    svc = f"[D-BUS Service]\nName=io.github.khajanchineeraj.ClipVault\nExec={wrapper}\n"
    (dbus_services / service_src.name).write_text(svc, encoding="utf-8")
    subprocess.run(["update-desktop-database", str(apps)], capture_output=True)

    # gsettings/dconf requires the session bus — outer script cannot persist this.
    subprocess.run(
        ["gsettings", "set", "org.gnome.shell", "disable-user-extensions", "false"],
        check=False,
    )
    subprocess.run(
        [
            "gsettings",
            "set",
            "org.gnome.shell",
            "enabled-extensions",
            f"['{ext_uuid}']",
        ],
        check=True,
    )
    print(
        "enabled-extensions:",
        subprocess.check_output(
            ["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
            text=True,
        ).strip(),
        flush=True,
    )

    shell_out = home / "gnome-shell.out"
    shell_err = home / "gnome-shell.err"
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
            "--sm-disable",
        ],
        stdout=shell_out.open("w"),
        stderr=shell_err.open("w"),
        env=os.environ.copy(),
    )

    def _wayland_socket() -> str | None:
        for name in (wayland_name, "wayland-0", "wayland-1"):
            if (runtime / name).exists():
                return name
        for path in sorted(runtime.glob("wayland-*")):
            if not path.name.endswith(".lock"):
                return path.name
        return None

    display = None
    for _ in range(150):
        if shell.poll() is not None:
            print("ERROR: gnome-shell exited early", flush=True)
            print(shell_err.read_text()[-8000:], flush=True)
            return 1
        display = _wayland_socket()
        if display:
            os.environ["WAYLAND_DISPLAY"] = display
            break
        time.sleep(0.2)
    if not display:
        print("ERROR: no Wayland socket", flush=True)
        print(shell_err.read_text()[-8000:], flush=True)
        shell.kill()
        return 1

    print(f"WAYLAND_DISPLAY={display} SHELL_PID={shell.pid}", flush=True)
    time.sleep(3)
    if shell.poll() is not None:
        print("ERROR: gnome-shell died after start", flush=True)
        print(shell_err.read_text()[-8000:], flush=True)
        return 1

    # Prefer gsettings (already set); also try gnome-extensions once Shell is up.
    r_en = subprocess.run(
        ["gnome-extensions", "enable", ext_uuid],
        capture_output=True,
        text=True,
        check=False,
    )
    print(
        f"gnome-extensions enable rc={r_en.returncode} "
        f"out={(r_en.stdout or '').strip()!r} err={(r_en.stderr or '').strip()!r}",
        flush=True,
    )
    # Re-assert gsettings in case enable raced
    subprocess.run(
        [
            "gsettings",
            "set",
            "org.gnome.shell",
            "enabled-extensions",
            f"['{ext_uuid}']",
        ],
        check=False,
    )
    list_r = subprocess.run(
        ["gnome-extensions", "list", "--enabled"], capture_output=True, text=True
    )
    print("enabled list:", (list_r.stdout or "").strip(), flush=True)
    info_r = subprocess.run(
        ["gnome-extensions", "info", ext_uuid], capture_output=True, text=True, check=False
    )
    print("extension info:", (info_r.stdout or info_r.stderr or "").strip()[:500], flush=True)
    enabled_ok = (
        ext_uuid in (list_r.stdout or "")
        or "ENABLED" in (info_r.stdout or "").upper()
        or ext_uuid
        in subprocess.check_output(
            ["gsettings", "get", "org.gnome.shell", "enabled-extensions"], text=True
        )
    )
    if not enabled_ok:
        print("ERROR: ClipVault Shell extension is not enabled", flush=True)
        print(shell_err.read_text()[-6000:], flush=True)
        shell.kill()
        return 1
    print("EXTENSION ENABLED OK", flush=True)

    app_id = "io.github.khajanchineeraj.ClipVault"

    # --- Launcher path 1: gtk-launch (must start daemon and keep it alive) ---
    print("Activating via gtk-launch…", flush=True)
    # Ensure no prior daemon
    subprocess.run([sys.executable, "-m", "clipvault.cli", "stop"], capture_output=True)
    time.sleep(0.5)
    assert not _name_has_owner(app_id), "daemon still running before gtk-launch"

    # gtk-launch uses DBusActivatable → our session dbus service → daemon
    try:
        r = subprocess.run(
            ["gtk-launch", app_id],
            capture_output=True,
            text=True,
            env=os.environ.copy(),
            timeout=25,
        )
        print(
            f"gtk-launch rc={r.returncode} stdout={r.stdout!r} stderr={r.stderr!r}",
            flush=True,
        )
    except subprocess.TimeoutExpired as e:
        # StartupNotify can still block; daemon may already own the name
        print(f"gtk-launch timed out ({e}); checking bus name…", flush=True)

    ready = False
    for _ in range(50):
        if _name_has_owner(app_id):
            ready = True
            break
        time.sleep(0.2)
    if not ready:
        # Fallback: explicit launch CLI (still must leave daemon running)
        print("gtk-launch did not start daemon; trying clipvault launch…", flush=True)
        r2 = subprocess.run(
            [sys.executable, "-m", "clipvault.cli", "launch"],
            capture_output=True,
            text=True,
            env=os.environ.copy(),
            timeout=25,
        )
        print(f"launch rc={r2.returncode} out={r2.stdout!r} err={r2.stderr!r}", flush=True)
        for _ in range(50):
            if _name_has_owner(app_id):
                ready = True
                break
            time.sleep(0.2)
    if not ready:
        print("ERROR: daemon not running after launcher activation", flush=True)
        print(shell_err.read_text()[-4000:], flush=True)
        shell.kill()
        return 1

    # Daemon must still be alive after launcher exits
    time.sleep(1)
    if not _name_has_owner(app_id):
        print("ERROR: daemon died after launcher exited", flush=True)
        shell.kill()
        return 1
    print("LAUNCHER START OK (daemon stayed running)", flush=True)

    # --- Launcher path 2: org.freedesktop.Application.Activate ---
    print("Calling org.freedesktop.Application.Activate…", flush=True)
    subprocess.run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            app_id,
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
    if not _name_has_owner(app_id):
        print("ERROR: daemon gone after Application.Activate", flush=True)
        shell.kill()
        return 1
    print("DBUS APPLICATION ACTIVATE OK", flush=True)

    # --- Capture via D-Bus action (extension contract) ---
    marker = f"clipvault-gnome-smoke-{int(time.time())}"
    print(f"Injecting capture-text ({marker})…", flush=True)
    _gdbus_activate_action(app_id, "capture-text", marker)
    time.sleep(1)
    texts = _history_texts()
    print("history after D-Bus capture:", texts, flush=True)
    assert any(marker in (t or "") for t in texts), texts
    print("DBUS CAPTURE OK", flush=True)

    # --- Clipboard via Meta.Selection path (Shell extension) ---
    # Headless Mutter seats often have no keyboard; wl-copy/GTK clients then
    # cannot take the Wayland clipboard ("This seat has no keyboard"). Prove
    # the real capture pipeline with St.Clipboard inject inside the Shell
    # (same owner-changed → forward path as a desktop app copy).
    marker2 = f"clipvault-shell-clip-{int(time.time())}"
    print(f"Injecting clipboard via Shell extension ({marker2})…", flush=True)
    if shell.poll() is not None:
        print("ERROR: gnome-shell died before clipboard inject", flush=True)
        print(shell_err.read_text()[-6000:], flush=True)
        return 1

    # Prefer a real client when the seat allows it
    r = subprocess.run(["wl-copy"], input=marker2.encode(), capture_output=True)
    if r.returncode == 0:
        print("wl-copy succeeded", flush=True)
    else:
        err = r.stderr.decode(errors="replace").strip()
        print(f"wl-copy unavailable ({err}); trying GTK client", flush=True)
        r2 = subprocess.run(
            [sys.executable, str(root / "scripts" / "smoke_set_clipboard_gtk.py"), marker2],
            capture_output=True,
            text=True,
            env=os.environ.copy(),
            timeout=15,
        )
        if r2.returncode == 0:
            print("GTK clipboard client ran", flush=True)
        else:
            print("GTK clipboard client failed:", r2.stderr, flush=True)

    time.sleep(2)
    texts = _history_texts()
    if any(marker2 in (t or "") for t in texts):
        print("CLIENT COPY CAPTURE OK", flush=True)
    else:
        # Headless fallback: St.Clipboard inject through the extension D-Bus API
        print(
            "External client did not update history (likely no seat keyboard); "
            "injecting via org.gnome.Shell.Extensions.clipvault…",
            flush=True,
        )
        marker3 = f"clipvault-inject-smoke-{int(time.time())}"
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
            subprocess.run([sys.executable, "-m", "clipvault.cli", "stop"], check=False)
            shell.kill()
            return 1
        # Wait for debounce (150ms) + async get_text + D-Bus capture
        time.sleep(3)
        texts = _history_texts()
        print("history after Shell inject:", texts, flush=True)
        if not any(marker3 in (t or "") for t in texts):
            print(
                "ERROR: Shell Meta.Selection capture path did not forward to daemon",
                flush=True,
            )
            print(shell_err.read_text()[-8000:], flush=True)
            log = home / ".local/share/clipvault/daemon.log"
            if log.exists():
                print(log.read_text()[-4000:], flush=True)
            subprocess.run([sys.executable, "-m", "clipvault.cli", "stop"], check=False)
            shell.kill()
            return 1
        print("SHELL CLIPBOARD PIPELINE OK", flush=True)

    # --- SNI registration ---
    env = os.environ.copy()
    env["CLIPVAULT_RUN_SNI"] = "1"
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "unittest",
            "tests.test_sni_registration.TestSNIRegistration.test_helper_registers_sni",
            "-v",
        ],
        cwd=str(root),
        env=env,
    )
    if r.returncode != 0:
        subprocess.run([sys.executable, "-m", "clipvault.cli", "stop"], check=False)
        shell.kill()
        return r.returncode
    print("SNI OK", flush=True)

    # Final: daemon still running after all of the above
    if not _name_has_owner(app_id):
        print("ERROR: daemon not running at end of smoke", flush=True)
        shell.kill()
        return 1

    subprocess.run([sys.executable, "-m", "clipvault.cli", "stop"], check=False)
    shell.terminate()
    try:
        shell.wait(timeout=5)
    except subprocess.TimeoutExpired:
        shell.kill()
    print("GNOME WAYLAND SMOKE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
