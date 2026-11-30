#!/usr/bin/env python3
"""Minimal org.freedesktop.login1 mock so headless gnome-shell can start without logind."""

from __future__ import annotations

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib

XML = """
<node>
  <interface name="org.freedesktop.login1.Manager">
    <method name="ListSessions">
      <arg type="a(susso)" name="sessions" direction="out"/>
    </method>
    <method name="ListUsers">
      <arg type="a(uso)" name="users" direction="out"/>
    </method>
    <method name="GetSession">
      <arg type="s" name="session_id" direction="in"/>
      <arg type="o" name="object_path" direction="out"/>
    </method>
    <method name="GetSessionByPID">
      <arg type="u" name="pid" direction="in"/>
      <arg type="o" name="object_path" direction="out"/>
    </method>
    <method name="GetUser">
      <arg type="u" name="uid" direction="in"/>
      <arg type="o" name="object_path" direction="out"/>
    </method>
    <method name="GetUserByPID">
      <arg type="u" name="pid" direction="in"/>
      <arg type="o" name="object_path" direction="out"/>
    </method>
    <method name="Inhibit">
      <arg type="s" name="what" direction="in"/>
      <arg type="s" name="who" direction="in"/>
      <arg type="s" name="why" direction="in"/>
      <arg type="s" name="mode" direction="in"/>
      <arg type="h" name="fd" direction="out"/>
    </method>
    <signal name="PrepareForSleep">
      <arg type="b" name="active"/>
    </signal>
    <property name="Docked" type="b" access="read"/>
    <property name="LidClosed" type="b" access="read"/>
    <property name="OnExternalPower" type="b" access="read"/>
  </interface>
</node>
"""


def main() -> int:
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    node = Gio.DBusNodeInfo.new_for_xml(XML)

    def on_method(connection, sender, object_path, interface_name, method_name, params, invocation):
        if method_name == "ListSessions":
            invocation.return_value(GLib.Variant("(a(susso))", ([],)))
        elif method_name == "ListUsers":
            invocation.return_value(GLib.Variant("(a(uso))", ([],)))
        elif method_name in ("GetSession", "GetSessionByPID"):
            invocation.return_value(GLib.Variant("(o)", ("/org/freedesktop/login1/session/self",)))
        elif method_name in ("GetUser", "GetUserByPID"):
            invocation.return_value(GLib.Variant("(o)", ("/org/freedesktop/login1/user/self",)))
        elif method_name == "Inhibit":
            # Return stdin as a dummy fd — open /dev/null
            import os

            fd = os.open("/dev/null", os.O_RDONLY)
            invocation.return_value(GLib.Variant("(h)", (fd,)))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method_name)

    def on_get_property(connection, sender, object_path, interface_name, property_name):
        if property_name in ("Docked", "LidClosed"):
            return GLib.Variant("b", False)
        if property_name == "OnExternalPower":
            return GLib.Variant("b", True)
        return None

    Gio.bus_own_name_on_connection(
        bus,
        "org.freedesktop.login1",
        Gio.BusNameOwnerFlags.REPLACE | Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT,
        None,
        None,
    )
    bus.register_object(
        "/org/freedesktop/login1",
        node.interfaces[0],
        on_method,
        on_get_property,
        None,
    )
    print("fake_logind: owning org.freedesktop.login1", flush=True)
    loop = GLib.MainLoop()
    loop.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
