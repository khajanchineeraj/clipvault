"""Assert tray helper registers a StatusNotifierItem with a mock watcher.

Runs under dbus-run-session when DISPLAY/session bus are available; otherwise
skips the integration portion but still validates helper icon-path helpers.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestTrayIconPaths(unittest.TestCase):
    def test_absolute_icon_path_resolves(self):
        from clipvault.tray_helper import _absolute_icon_path, _icon_theme_path

        # Packaged SVG or icon-theme should exist in the source tree after build,
        # or at least the icons/ source SVGs.
        abs_icon = _absolute_icon_path()
        theme = _icon_theme_path()
        # At least one path must resolve from source tree icons/
        self.assertTrue(
            abs_icon is not None or theme is not None,
            "expected packaged SVG or icon-theme path",
        )
        if abs_icon:
            self.assertTrue(Path(abs_icon).is_file(), abs_icon)


@unittest.skipUnless(shutil.which("dbus-run-session"), "dbus-run-session required")
class TestSNIRegistration(unittest.TestCase):
    """Mock org.kde.StatusNotifierWatcher and ensure RegisterStatusNotifierItem."""

    def test_helper_registers_sni(self):
        # Needs a display for Gtk; use xvfb when available
        xvfb = shutil.which("xvfb-run")
        inner = r'''
import os, sys, time, threading
from pathlib import Path

# Mock StatusNotifierWatcher on the session bus before starting the helper.
import gi
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib

registered = []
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
    def __init__(self):
        self._reg = []
    def RegisterStatusNotifierItem(self, service):
        self._reg.append(service)
        registered.append(service)
        print(f"SNI_REGISTERED:{service}", flush=True)
    def RegisterStatusNotifierHost(self, service):
        pass
    @property
    def ProtocolVersion(self):
        return 0
    @property
    def IsStatusNotifierHostRegistered(self):
        return True
    @property
    def RegisteredStatusNotifierItems(self):
        return self._reg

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

owner_id = Gio.bus_own_name_on_connection(
    bus,
    "org.kde.StatusNotifierWatcher",
    Gio.BusNameOwnerFlags.NONE,
    None,
    None,
)
reg_id = bus.register_object(
    "/StatusNotifierWatcher",
    node.interfaces[0],
    on_method,
    on_get_property,
    None,
)

# Start tray helper in a subprocess
import subprocess
env = os.environ.copy()
env["PYTHONPATH"] = os.environ.get("PYTHONPATH", "")
proc = subprocess.Popen(
    [sys.executable, "-m", "clipvault.tray_helper"],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.PIPE,
    env=env,
)

loop = GLib.MainLoop()
deadline = time.time() + 8
ok = False

def check():
    global ok
    if registered:
        ok = True
        loop.quit()
        return False
    if time.time() > deadline:
        loop.quit()
        return False
    return True

GLib.timeout_add(100, check)
# Also pump a bit from thread in case indicator registers sync
threading.Thread(target=lambda: (time.sleep(0.5), None), daemon=True).start()
loop.run()

proc.terminate()
try:
    proc.wait(timeout=2)
except Exception:
    proc.kill()
err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")
if not ok:
    # Ayatana may be missing in CI — treat as soft skip via exit 77
    if "no AppIndicator" in err or "indicator unavailable" in err or "Ayatana" in err:
        print("SKIP: AppIndicator typelib not available")
        print(err)
        raise SystemExit(77)
    print("FAIL: no RegisterStatusNotifierItem call")
    print("stderr:", err)
    raise SystemExit(1)
print("SNI OK:", registered)
raise SystemExit(0)
'''
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{env.get('PYTHONPATH', '')}"
        env["CLIPVAULT_FORCE_FILE_KEYRING"] = "1"
        env["NO_AT_BRIDGE"] = "1"
        env["GDK_BACKEND"] = "x11"

        cmd = [
            "dbus-run-session",
            "--",
            sys.executable,
            "-c",
            inner,
        ]
        if xvfb:
            cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24", "--"] + cmd

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            cwd=str(ROOT),
        )
        if result.returncode == 77:
            self.skipTest(result.stdout + result.stderr)
        if result.returncode != 0:
            self.fail(
                f"SNI registration failed rc={result.returncode}\n"
                f"stdout={result.stdout}\nstderr={result.stderr}"
            )
        self.assertIn("SNI OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
