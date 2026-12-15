#!/usr/bin/env python3
"""Minimal MPRIS player for the Top Shelf test bed (run inside the PRIVATE test D-Bus only).

    fake-mpris.py ART.png        plays "track 1"; SIGUSR1 = next track (emits PropertiesChanged), SIGTERM = quit

Exposes org.mpris.MediaPlayer2.topshelftest with Metadata/PlaybackStatus/Position so Noctalia's media widget
and noctalia.mediaPlayer() see a playing track. Needs PyGObject (gi).
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import signal
import sys

from gi.repository import Gio, GLib

TRACKS = [
    ("Midnight City", ["M83"], "Hurry Up, We're Dreaming"),
    ("Strobe", ["deadmau5"], "For Lack of a Better Name"),
    ("Genesis", ["Justice"], "Cross"),
]
XML = """
<node>
 <interface name="org.mpris.MediaPlayer2">
  <property name="Identity" type="s" access="read"/>
  <property name="DesktopEntry" type="s" access="read"/>
  <property name="CanQuit" type="b" access="read"/>
  <property name="CanRaise" type="b" access="read"/>
  <property name="HasTrackList" type="b" access="read"/>
  <property name="SupportedUriSchemes" type="as" access="read"/>
  <property name="SupportedMimeTypes" type="as" access="read"/>
  <method name="Raise"/><method name="Quit"/>
 </interface>
 <interface name="org.mpris.MediaPlayer2.Player">
  <property name="PlaybackStatus" type="s" access="read"/>
  <property name="Metadata" type="a{sv}" access="read"/>
  <property name="Position" type="x" access="read"/>
  <property name="Rate" type="d" access="read"/>
  <property name="Volume" type="d" access="read"/>
  <property name="CanPlay" type="b" access="read"/><property name="CanPause" type="b" access="read"/>
  <property name="CanGoNext" type="b" access="read"/><property name="CanGoPrevious" type="b" access="read"/>
  <property name="CanSeek" type="b" access="read"/><property name="CanControl" type="b" access="read"/>
  <method name="Play"/><method name="Pause"/><method name="PlayPause"/><method name="Next"/>
  <method name="Previous"/><method name="Stop"/>
 </interface>
</node>"""

art = sys.argv[1] if len(sys.argv) > 1 else ""
idx = 0
started = GLib.get_monotonic_time()
conn = None


def metadata():
    t, a, al = TRACKS[idx % len(TRACKS)]
    md = {
        "mpris:trackid": GLib.Variant("o", f"/org/topshelf/track/{idx}"),
        "xesam:title": GLib.Variant("s", t),
        "xesam:artist": GLib.Variant("as", a),
        "xesam:album": GLib.Variant("s", al),
        "mpris:length": GLib.Variant("x", 243_000_000),
    }
    if art:
        md["mpris:artUrl"] = GLib.Variant("s", "file://" + art)
    return GLib.Variant("a{sv}", md)


def get_prop(_c, _s, _p, iface, prop):
    if iface == "org.mpris.MediaPlayer2":
        return {"Identity": GLib.Variant("s", "Spotify"), "DesktopEntry": GLib.Variant("s", "spotify"),
                "CanQuit": GLib.Variant("b", False), "CanRaise": GLib.Variant("b", False),
                "HasTrackList": GLib.Variant("b", False), "SupportedUriSchemes": GLib.Variant("as", []),
                "SupportedMimeTypes": GLib.Variant("as", [])}.get(prop)
    pos = (GLib.get_monotonic_time() - started) + 61_000_000
    return {"PlaybackStatus": GLib.Variant("s", "Playing"), "Metadata": metadata(),
            "Position": GLib.Variant("x", pos), "Rate": GLib.Variant("d", 1.0), "Volume": GLib.Variant("d", 1.0),
            "CanPlay": GLib.Variant("b", True), "CanPause": GLib.Variant("b", True),
            "CanGoNext": GLib.Variant("b", True), "CanGoPrevious": GLib.Variant("b", True),
            "CanSeek": GLib.Variant("b", False), "CanControl": GLib.Variant("b", True)}.get(prop)


def call(_c, _s, _p, _i, method, _params, inv):
    if method == "Next":
        next_track()
    inv.return_value(None)


def next_track(*_):
    global idx, started
    idx += 1
    started = GLib.get_monotonic_time()
    changed = GLib.Variant("(sa{sv}as)", ("org.mpris.MediaPlayer2.Player",
                                          {"Metadata": metadata(), "PlaybackStatus": GLib.Variant("s", "Playing")}, []))
    conn.emit_signal(None, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "PropertiesChanged", changed)
    return True


def on_bus(c, _name):
    global conn
    conn = c
    info = Gio.DBusNodeInfo.new_for_xml(XML)
    for iface in info.interfaces:
        c.register_object("/org/mpris/MediaPlayer2", iface, call, get_prop, None)


loop = GLib.MainLoop()
Gio.bus_own_name(Gio.BusType.SESSION, "org.mpris.MediaPlayer2.topshelftest", Gio.BusNameOwnerFlags.NONE,
                 on_bus, None, None)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, next_track)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda *_: loop.quit() or False)
loop.run()
