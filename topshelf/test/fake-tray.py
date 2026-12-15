#!/usr/bin/env python3
"""fake-tray.py [N [FIRST]] - N StatusNotifierItems on the session bus (the test bed's PRIVATE bus), registered with the
StatusNotifierWatcher (Noctalia's), so the bar's tray is populated like a busy machine. Icons from the theme.
Run inside the test bed only (test/testbed.sh bg python3 test/fake-tray.py 4); Ctrl-C / kill ends it."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <signal name="NewIcon"/>
  </interface>
</node>"""
ICONS = [("steam", "Steam"), ("discord", "Discord"), ("network-wireless", "Network"), ("mail-unread", "Mail"),
         ("bluetooth", "Bluetooth"), ("keepassxc", "Passwords"), ("syncthing", "Sync"), ("audio-volume-high", "Audio")]


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    # Noctalia's watcher keeps one item per process: N items = N processes (this one + N-1 children)
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    if len(sys.argv) <= 2:
        import subprocess
        for k in range(1, n):
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "1", str(k)])
        n = 1
    ICONS[:] = ICONS[first:] + ICONS[:first]
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    iface = node.interfaces[0]
    loop = GLib.MainLoop()
    keep = []
    for i in range(n):
        icon, title = ICONS[i % len(ICONS)]
        props = {"Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", f"fake-{i}"),
                 "Title": GLib.Variant("s", title), "Status": GLib.Variant("s", "Active"),
                 "IconName": GLib.Variant("s", icon), "ItemIsMenu": GLib.Variant("b", False),
                 "ToolTip": GLib.Variant("(sa(iiay)ss)", (icon, [], title, "test bed tray item"))}
        # one connection per item (bus_get_sync returns a shared one: a second object on the same path fails)
        conn = Gio.DBusConnection.new_for_address_sync(
            Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        name = f"org.kde.StatusNotifierItem-{os.getpid()}-{i + 1}"

        def get_prop(c, sender, path, iface_name, prop, p=props):
            return p.get(prop)

        def call(c, sender, path, iface_name, method, params, inv):
            inv.return_value(None)

        conn.register_object("/StatusNotifierItem", iface, call, get_prop, None)
        # own the name before registering (the async helper raced the watcher's lookup: 1 of 4 registered)
        conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                       GLib.Variant("(su)", (name, 0)), None, Gio.DBusCallFlags.NONE, 2000, None)
        conn.call_sync("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
                       "RegisterStatusNotifierItem", GLib.Variant("(s)", (name,)), None, Gio.DBusCallFlags.NONE, 2000, None)
        keep.append(conn)
    print(f"{n} tray items registered", flush=True)
    loop.run()


if __name__ == "__main__":
    main()
