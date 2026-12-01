#!/usr/bin/env python3
"""Register a mock StatusNotifierWatcher and spawn clipvault.tray_helper.

Exit 0 on RegisterStatusNotifierItem, 77 if AppIndicator/display unavailable, 1 otherwise.
Used by scripts/smoke_sni.sh / tests under CLIPVAULT_RUN_SNI=1.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

registered: list[str] = []

WATCHER_XML = """
<node>
  <interface name="org.kde.StatusNotifierWatcher">
    <method name="RegisterStatusNotifierItem">
      <arg type="s" name="service" direction="in"/>
    </method>
    <method name="RegisterStatusNotifierHost">
      <arg type="s" name="service" direction="in"/>
    </method>
    <property name="ProtocolVersion" type="i" access="read"/>
    <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
    <property name="RegisteredStatusNotifierItems" type="as" access="read"/>
  </interface>
</node>
"""


class Watcher:
    def __init__(self) -> None:
        self._reg: list[str] = []

    def RegisterStatusNotifierItem(self, service: str) -> None:
        self._reg.append(service)
        registered.append(service)
        print(f"SNI_REGISTERED:{service}", flush=True)

    def RegisterStatusNotifierHost(self, service: str) -> None:
        return None

    @property
    def ProtocolVersion(self) -> int:
        return 0

    @property
    def IsStatusNotifierHostRegistered(self) -> bool:
        return True

    @property
    def RegisteredStatusNotifierItems(self) -> list[str]:
        return self._reg


def main() -> int:
    watcher = Watcher()
    node = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def on_method(connection, sender, object_path, interface_name, method_name, params, invocation):
        if method_name == "RegisterStatusNotifierItem":
            service = params.unpack()[0]
            watcher.RegisterStatusNotifierItem(service)
            invocation.return_value(None)
        elif method_name == "RegisterStatusNotifierHost":
            invocation.return_value(None)
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method_name)

    def on_get_property(connection, sender, object_path, interface_name, property_name):
        if property_name == "ProtocolVersion":
            return GLib.Variant("i", 0)
        if property_name == "IsStatusNotifierHostRegistered":
            return GLib.Variant("b", True)
        if property_name == "RegisteredStatusNotifierItems":
            return GLib.Variant("as", list(watcher._reg))
        return None

    Gio.bus_own_name_on_connection(
        bus, "org.kde.StatusNotifierWatcher", Gio.BusNameOwnerFlags.NONE, None, None
    )
    bus.register_object(
        "/StatusNotifierWatcher",
        node.interfaces[0],
        on_method,
        on_get_property,
        None,
    )

    # Prefer installed clipvault-tray / PYTHONPATH-aware spawn (same as daemon).
    sys.path.insert(0, os.environ.get("PYTHONPATH", "").split(os.pathsep)[0] or ".")
    try:
        from clipvault.tray import resolve_tray_helper_cmd

        argv, env = resolve_tray_helper_cmd()
    except Exception:
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        env = os.environ.copy()
        env["PYTHONPATH"] = str(root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        argv = [sys.executable, "-m", "clipvault.tray_helper"]
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
    )

    loop = GLib.MainLoop()
    deadline = time.time() + 8
    ok = False

    def check():
        nonlocal ok
        if registered:
            ok = True
            loop.quit()
            return False
        if time.time() > deadline:
            loop.quit()
            return False
        return True

    GLib.timeout_add(100, check)
    loop.run()

    proc.terminate()
    try:
        proc.wait(timeout=2)
    except Exception:
        proc.kill()
    err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")
    if not ok:
        if "no AppIndicator" in err or "indicator unavailable" in err:
            print("SKIP: AppIndicator typelib not available", file=sys.stderr)
            print(err, file=sys.stderr)
            return 77
        if "without a display" in err or "GDK_IS_SCREEN" in err:
            print("SKIP: no display for Gtk", file=sys.stderr)
            print(err, file=sys.stderr)
            return 77
        print("FAIL: no RegisterStatusNotifierItem call", file=sys.stderr)
        print("stderr:", err, file=sys.stderr)
        return 1
    print("SNI OK:", registered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
