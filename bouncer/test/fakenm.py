#!/usr/bin/env python3
# testguard: not-an-entry-point  (homebase.py and Home Base's pictures start it, both guarded)
# SPDX-License-Identifier: MIT
"""A stand-in for NetworkManager on a private bus: the part Home Base reads, answered from a plain dict.

    python3 -IB fakenm.py BUS_ADDRESS WORLD.json     owns the name until it is killed; prints "ready"

As a module, NetworkManager(address, net_dir) runs it in a thread and `world` can be changed at any time. It refuses
the real system bus. There is no radio, no address and no password behind any of it.
"""
import json
import sys
import threading
import time
from pathlib import Path

import dbus
import dbus.bus
import dbus.lowlevel
import dbus.mainloop.glib
from gi.repository import GLib

NM = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"
ERROR = "org.freedesktop.DBus.Error."
LOCKS = {"psk": (0, 0x188), "wpa1": (0x188, 0), "sae": (0, 0x488), "both": (0, 0x588), "open": (0, 0), "wep": (0, 0), "eap": (0, 0x288)}


def boot():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def profile(uuid, name, key="wpa-psk", **more):
    return {"uuid": uuid, "id": name, "ssid": name, "key": key, "mode": "infrastructure", "seen": [], "flags": 0} | more


def radio(ssid, bssid, lock="psk", at=None, mode=2):
    return {"ssid": ssid, "bssid": bssid, "lock": lock, "at": boot() if at is None else at, "mode": mode}


def quiet_world(**more):
    """Switched on, connected to nothing, nothing saved, nothing in range."""
    return {"state": 70, "networking": True, "wireless": True, "hardware": True, "profiles": [], "aps": [],
            "active": None, "device": 30, "scan_after": 0.4, "scan_finds": None, "last_scan": 0, "refuse_scan": False,
            "hang": (), "applied": None} | more


class Missing(Exception):
    pass


class NetworkManager:
    def __init__(self, address, net_dir):
        if "/run/dbus" in address or "system_bus_socket" in address and "hbt-" not in address:
            raise SystemExit("fakenm: that is a real system bus")
        dbus.mainloop.glib.threads_init()
        self.lock = threading.RLock()
        self.world = quiet_world()
        self.calls = []
        self.net = Path(net_dir) / "wlan0"
        self.net.mkdir(parents=True, exist_ok=True)
        self.link("up")
        self.bus = dbus.bus.BusConnection(address, mainloop=dbus.mainloop.glib.DBusGMainLoop())
        self.bus.add_message_filter(self.answer)
        self.present(True)
        self.loop = GLib.MainLoop()
        threading.Thread(target=self.loop.run, daemon=True).start()

    def present(self, on):
        if on:
            self.bus.request_name(NM, dbus.bus.NAME_FLAG_DO_NOT_QUEUE)
        else:
            self.bus.release_name(NM)

    def link(self, state):
        (self.net / "operstate").write_text(state + "\n")

    # -- what the objects say -------------------------------------------------------------------------------------
    def profile_at(self, path):
        for p in self.world["profiles"]:
            if path == self.profile_path(p):
                return p
        raise Missing(path)

    @staticmethod
    def profile_path(p):
        return dbus.ObjectPath(f"{ROOT}/Settings/{int(p['uuid'][:8], 16)}")

    @staticmethod
    def ap_path(a):
        return dbus.ObjectPath(f"{ROOT}/AccessPoint/{int(a['bssid'].replace(':', ''), 16)}")

    @staticmethod
    def settings(p):
        ssid = dbus.ByteArray(p["ssid"].encode())
        wifi = {"ssid": ssid, "mode": p["mode"], "seen-bssids": dbus.Array(p["seen"], signature="s"),
                "hidden": dbus.Boolean(False), "mtu": dbus.UInt32(0)}
        out = {"connection": {"id": p["id"], "uuid": p["uuid"], "type": p.get("type", "802-11-wireless"),
                              "permissions": dbus.Array([], signature="s"), "autoconnect-priority": dbus.Int32(0)},
               "802-11-wireless": wifi,
               "ipv4": {"address-data": dbus.Array([], signature="a{sv}"), "method": "auto"}}
        if p["key"]:
            out["802-11-wireless-security"] = {"key-mgmt": p["key"], "group": dbus.Array(["ccmp"], signature="s")}
        return dbus.Dictionary({k: dbus.Dictionary(v, signature="sv") for k, v in out.items()}, signature="sa{sv}")

    def value(self, path, iface, name):
        w = self.world
        on = w["active"]
        active, device = ROOT + "/ActiveConnection/1", ROOT + "/Devices/2"
        o, ao = dbus.ObjectPath, lambda items: dbus.Array(items, signature="o")
        if path == ROOT:
            table = {"State": dbus.UInt32(w["state"]), "NetworkingEnabled": dbus.Boolean(w["networking"]),
                     "WirelessEnabled": dbus.Boolean(w["wireless"]), "WirelessHardwareEnabled": dbus.Boolean(w["hardware"]),
                     "ActiveConnections": ao([o(active)] if on else []), "Devices": ao([o(ROOT + "/Devices/1"), o(device)])}
        elif path == active and on:
            p = next(p for p in w["profiles"] + [on.get("profile_gone")] if p and p["uuid"] == on["uuid"])
            table = {"Type": p.get("type", "802-11-wireless"), "Uuid": on["uuid"], "Id": p["id"], "State": dbus.UInt32(on["state"]),
                     "Connection": self.profile_path(p), "Devices": ao([o(device)])}
        elif path == ROOT + "/Devices/1":
            table = {"DeviceType": dbus.UInt32(14), "State": dbus.UInt32(10)}
        elif path == device:
            ap = next((a for a in w["aps"] if on and a["bssid"] == on["ap"]), None)
            table = {"DeviceType": dbus.UInt32(2), "State": dbus.UInt32(on["device"] if on else w["device"]), "Interface": "wlan0",
                     "ActiveConnection": o(active if on else "/"), "Mode": dbus.UInt32(2), "LastScan": dbus.Int64(w["last_scan"]),
                     "ActiveAccessPoint": self.ap_path(ap) if ap else o("/"), "AccessPoints": ao([self.ap_path(a) for a in w["aps"]])}
        elif path.startswith(ROOT + "/Settings/"):
            table = {"Flags": dbus.UInt32(self.profile_at(path)["flags"])}
        else:
            a = next((a for a in w["aps"] if self.ap_path(a) == path), None)
            if not a:
                raise Missing(path)
            wpa, rsn = LOCKS[a["lock"]]
            table = {"HwAddress": a["bssid"], "WpaFlags": dbus.UInt32(wpa), "RsnFlags": dbus.UInt32(rsn), "Mode": dbus.UInt32(a["mode"]),
                     "LastSeen": dbus.Int32(int(a["at"])), "Ssid": dbus.ByteArray(a["ssid"].encode())}
        if name not in table:
            raise Missing(name)
        return table[name]

    def scan(self):
        with self.lock:
            w = self.world
            w["last_scan"] = int(boot() * 1000)
            if w["scan_finds"] is not None:
                w["aps"] = [a | {"at": boot()} for a in w["scan_finds"]]
        return False

    # -- the bus --------------------------------------------------------------------------------------------------
    def answer(self, bus, message):
        if not isinstance(message, dbus.lowlevel.MethodCallMessage) or not (message.get_path() or "").startswith(ROOT):
            return dbus.lowlevel.HANDLER_RESULT_NOT_YET_HANDLED
        path, member, args = str(message.get_path()), str(message.get_member()), message.get_args_list(byte_arrays=True)
        with self.lock:
            self.calls.append(member)
            if member in self.world["hang"] or "*" in self.world["hang"]:
                return dbus.lowlevel.HANDLER_RESULT_HANDLED
            try:
                out = self.method(path, member, args)
            except Missing as gone:
                bus.send_message(dbus.lowlevel.ErrorMessage(message, ERROR + "UnknownObject", str(gone)))
                return dbus.lowlevel.HANDLER_RESULT_HANDLED
        reply = dbus.lowlevel.MethodReturnMessage(message)
        if out:
            values = out[1] if out[0].endswith("t") else (out[1],)
            reply.append(*values, signature=out[0])
        bus.send_message(reply)
        return dbus.lowlevel.HANDLER_RESULT_HANDLED

    def method(self, path, member, args):
        w = self.world
        if member == "Get":
            return "v", self.value(path, str(args[0]), str(args[1]))
        if member == "ListConnections":
            return "ao", dbus.Array([self.profile_path(p) for p in w["profiles"]], signature="o")
        if member == "GetConnectionByUuid":
            for p in w["profiles"]:
                if p["uuid"] == args[0]:
                    return "o", self.profile_path(p)
            raise Missing("no such profile")
        if member == "GetSettings":
            return "a{sa{sv}}", self.settings(self.profile_at(path))
        if member == "GetAppliedConnection" and w["active"]:
            p = w["applied"] or next(p for p in w["profiles"] if p["uuid"] == w["active"]["uuid"])
            return "a{sa{sv}}t", (self.settings(p), dbus.UInt64(1))
        if member == "RequestScan" and not w["refuse_scan"]:
            GLib.timeout_add(int(w["scan_after"] * 1000), self.scan)
            return None
        raise Missing(member)


if __name__ == "__main__":
    fake = NetworkManager(sys.argv[1], sys.argv[3] if len(sys.argv) > 3 else Path(sys.argv[2]).parent / "net")
    fake.world |= json.loads(Path(sys.argv[2]).read_text())
    for a in fake.world["aps"]:
        a["at"] = boot()
    print("ready", flush=True)
    threading.Event().wait()
