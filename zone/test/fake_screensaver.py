#!/usr/bin/env python3
"""Test helper on a PRIVATE session bus (DBUS_SESSION_BUS_ADDRESS from the nested test):
  serve          own org.freedesktop.ScreenSaver like Noctalia does (Inhibit returns a cookie)
  client FILE    call Inhibit, wait until FILE exists, call UnInhibit, stay connected until killed
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import sys
import time

from gi.repository import Gio, GLib

XML = """<node><interface name="org.freedesktop.ScreenSaver">
<method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="out"/></method>
<method name="UnInhibit"><arg type="u" direction="in"/></method>
</interface></node>"""


def serve():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    state = {"next": 100}

    def call(conn, sender, path, iface, method, params, inv):
        if method == "Inhibit":
            state["next"] += 1
            print("Inhibit", sender, params.unpack(), flush=True)
            inv.return_value(GLib.Variant("(u)", (state["next"],)))
        else:
            print("UnInhibit", sender, params.unpack(), flush=True)
            inv.return_value(None)

    bus.register_object("/org/freedesktop/ScreenSaver", node.interfaces[0], call, None, None)
    Gio.bus_own_name_on_connection(bus, "org.freedesktop.ScreenSaver", Gio.BusNameOwnerFlags.NONE, None, None)
    GLib.MainLoop().run()


def client(flag):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    r = bus.call_sync("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver",
                      "Inhibit", GLib.Variant("(ss)", ("zone-test", "playing a video")), GLib.VariantType("(u)"),
                      Gio.DBusCallFlags.NONE, -1, None)
    cookie = r.unpack()[0]
    print("inhibited, cookie", cookie, flush=True)
    while not os.path.exists(flag):
        time.sleep(0.05)
    bus.call_sync("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver",
                  "UnInhibit", GLib.Variant("(u)", (cookie,)), None, Gio.DBusCallFlags.NONE, -1, None)
    print("uninhibited", flush=True)
    while True:
        time.sleep(1)


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve()
    else:
        client(sys.argv[2])
