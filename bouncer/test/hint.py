#!/usr/bin/env python3
"""Play a busy logind on a private bus: it asks who sent SetLockedHint only when it gets to the message,
as the real one does. A locker that has already left is nobody, and the session would stay marked locked.
Run through `make hint-test`, which builds the sender and provides the private bus."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
import subprocess
import sys
import threading
import time

from gi.repository import Gio, GLib

assert os.environ.get("BOUNCER_HINT_PRIVATE_BUS") == "1", "run through make hint-test"
INTERFACE = "org.freedesktop.login1.Session"
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
heard = []


def locked_hint(connection, sender, *args):
    invocation = args[-1]
    time.sleep(.25)  # Busy with something else.
    try:
        connection.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                             "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)), None,
                             Gio.DBusCallFlags.NONE, 500, None)
    except GLib.Error:
        invocation.return_dbus_error("org.freedesktop.DBus.Error.NameHasNoOwner", "sender is gone")
        return
    heard.append(invocation.get_parameters().unpack()[0])
    invocation.return_value(None)


node = Gio.DBusNodeInfo.new_for_xml(f'''<node><interface name="{INTERFACE}">
    <method name="SetLockedHint"><arg type="b" direction="in"/></method></interface></node>''')
bus.register_object("/org/freedesktop/login1/session/auto", node.interfaces[0], locked_hint, None, None)
bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
              GLib.Variant("(su)", ("org.freedesktop.login1", 0)), None, Gio.DBusCallFlags.NONE, 500, None)
loop = GLib.MainLoop()
result = {}


def send():
    environment = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=os.environ["DBUS_SESSION_BUS_ADDRESS"])
    result["run"] = subprocess.run([sys.argv[1]], env=environment, capture_output=True, text=True, timeout=8)
    GLib.idle_add(loop.quit)


threading.Thread(target=send, daemon=True).start()
GLib.timeout_add_seconds(10, loop.quit)
loop.run()
run = result["run"]
assert run.returncode == 0 and heard == [False], (run.returncode, run.stderr, heard)
print("ok: LockedHint false reached a busy logind before the sender left")
