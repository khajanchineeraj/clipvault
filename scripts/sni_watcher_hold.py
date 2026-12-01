#!/usr/bin/env python3
"""Own org.kde.StatusNotifierWatcher and record RegisterStatusNotifierItem calls.

Writes each service name to CLIPVAULT_SNI_LOG (one per line). Holds until
SIGTERM/SIGINT. Used by installed-.deb smoke so the tray helper has a real
watcher to register with (not just a mock that exits).
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

LOG = Path(os.environ.get("CLIPVAULT_SNI_LOG", "/tmp/clipvault-sni.log"))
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


def main() -> int:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", encoding="utf-8")
    node = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def on_method(connection, sender, object_path, interface_name, method_name, params, invocation):
        if method_name == "RegisterStatusNotifierItem":
            service = params.unpack()[0]
            registered.append(service)
            with LOG.open("a", encoding="utf-8") as fh:
                fh.write(service + "\n")
            print(f"SNI_REGISTERED:{service}", flush=True)
            invocation.return_value(None)
        elif method_name == "RegisterStatusNotifierHost":
            invocation.return_value(None)
        else:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", method_name
            )

    def on_get_property(connection, sender, object_path, interface_name, property_name):
        if property_name == "ProtocolVersion":
            return GLib.Variant("i", 0)
        if property_name == "IsStatusNotifierHostRegistered":
            return GLib.Variant("b", True)
        if property_name == "RegisteredStatusNotifierItems":
            return GLib.Variant("as", list(registered))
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
    print("SNI_WATCHER_READY", flush=True)

    loop = GLib.MainLoop()

    def _stop(*_a):
        loop.quit()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    loop.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
