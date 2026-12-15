#!/usr/bin/env python3
"""A stand-in org.freedesktop.Notifications for a PRIVATE session bus (run it under dbus-run-session only).

    fake-notify-server.py LOG READY

Each Notify call is appended to LOG as one JSON line (app, replaces_id, icon, summary, body, actions, hints, timeout).
READY is created once the name is owned. Exits after 30 s so a broken test can never leave it running.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """<node><interface name="org.freedesktop.Notifications">
  <method name="Notify">
    <arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
    <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
    <arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/>
  </method>
  <method name="GetCapabilities"><arg type="as" direction="out"/></method>
  <method name="GetServerInformation">
    <arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/>
  </method>
</interface></node>"""

import os  # noqa: E402

bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
if not bus or bus.startswith(f"unix:path=/run/user/{os.getuid()}/bus"):
    sys.exit("fake-notify-server: refusing to run on the desktop's own session bus (use dbus-run-session)")
log_path, ready_path = sys.argv[1:3]
counter = [0]


def on_call(conn, sender, path, iface, method, params, invocation):
    if method == "Notify":
        app, rid, icon, summary, body, actions, hints, timeout = params.unpack()
        counter[0] += 1
        with open(log_path, "a") as log:
            log.write(json.dumps({"app": app, "replaces_id": rid, "icon": icon, "summary": summary, "body": body,
                                  "actions": actions, "hints": hints, "timeout": timeout}) + "\n")
        invocation.return_value(GLib.Variant("(u)", (counter[0],)))
    elif method == "GetCapabilities":
        invocation.return_value(GLib.Variant("(as)", (["actions", "body"],)))
    else:
        invocation.return_value(GLib.Variant("(ssss)", ("fake", "hyprbro-test", "0", "1.2")))


def on_bus(conn, name):
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    conn.register_object("/org/freedesktop/Notifications", node.interfaces[0], on_call, None, None)


def on_name(conn, name):
    open(ready_path, "w").close()


loop = GLib.MainLoop()
Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.Notifications", Gio.BusNameOwnerFlags.NONE,
                 on_bus, on_name, lambda *_: loop.quit())
GLib.timeout_add_seconds(30, loop.quit)
loop.run()
