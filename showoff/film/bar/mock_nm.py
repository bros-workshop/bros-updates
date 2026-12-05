#!/usr/bin/env python3
"""A stand-in for NetworkManager on a stage's PRIVATE bus: one Wi-Fi link, connected, at full strength.

    python3 -I -B mock_nm.py unix:path=SOCKET [--ssid BrOS] [--strength 100]

Started by stage_services.py; prints "ready" once it owns org.freedesktop.NetworkManager. It answers only what
Qoopa's NetworkManager backend reads (qoopa/src/dbus/network/network_manager_service.cpp, network_secret_agent.cpp).
There is no radio, no address and no packet behind any of it. Refuses a bus that is not a socket in the runtime
directory it was started with, or any runtime directory under /run (where the real session and system buses live).
"""
import argparse
import os
import re
import sys
import time
from pathlib import Path

from gi.repository import Gio, GLib

NM = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"
DEVICE, AP, ACTIVE, IP4 = (f"{ROOT}/{p}/1" for p in ("Devices", "AccessPoint", "ActiveConnection", "IP4Config"))
SETTINGS, SAVED, AGENTS = f"{ROOT}/Settings", f"{ROOT}/Settings/1", f"{ROOT}/AgentManager"
WIRELESS = f"{NM}.Device.Wireless"
IFACE, ADDRESS, MAC = "wlan0", "192.0.2.42", "02:00:00:00:00:01"     # documentation address, locally administered MAC
UUID = "00000000-0000-4000-8000-000000000001"


def refuse_unless_private(address: str) -> None:
    m = re.fullmatch(r"unix:path=(/[^,;]+)", address)
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" or not m or not runtime:
        sys.exit("mock_nm: refusing: not a private bus inside the film wrapper")
    real = Path(runtime).resolve()
    if str(real).startswith(("/run/", "/var/run/")) or Path(m[1]).parent.resolve() != real:
        sys.exit(f"mock_nm: refusing: {m[1]} is not in a private stage runtime directory")


def boot_ms() -> int:
    return int(time.clock_gettime(time.CLOCK_BOOTTIME) * 1000)


def tree(ssid: str, strength: int) -> dict:
    """{path: {interface: ({property: (signature, value)}, {method: (in signatures, out signature, result)})}}"""
    s = lambda v: GLib.Variant("s", v)  # noqa: E731
    wifi = {"connection": {"id": s(ssid), "uuid": s(UUID), "type": s("802-11-wireless")},
            "802-11-wireless": {"ssid": GLib.Variant("ay", ssid.encode()), "mode": s("infrastructure")}}
    nothing = ((), "", None)
    return {
        ROOT: {NM: ({
            "Version": ("s", "1.52.0"), "State": ("u", 70), "Connectivity": ("u", 4), "NetworkingEnabled": ("b", True),
            "WirelessEnabled": ("b", True), "WirelessHardwareEnabled": ("b", True), "PrimaryConnection": ("o", ACTIVE),
            "PrimaryConnectionType": ("s", "802-11-wireless"), "ActiveConnections": ("ao", [ACTIVE]),
            "Devices": ("ao", [DEVICE]),
        }, {"GetDevices": ((), "ao", [DEVICE]), "GetAllDevices": ((), "ao", [DEVICE])})},
        DEVICE: {
            f"{NM}.Device": ({
                "DeviceType": ("u", 2), "State": ("u", 100), "Interface": ("s", IFACE), "IpInterface": ("s", IFACE),
                "Managed": ("b", True), "HwAddress": ("s", MAC), "ActiveConnection": ("o", ACTIVE),
                "Ip4Config": ("o", IP4),
            }, {}),
            WIRELESS: ({
                "ActiveAccessPoint": ("o", AP), "AccessPoints": ("ao", [AP]), "Mode": ("u", 2),
                "LastScan": ("x", boot_ms()), "Bitrate": ("u", 866700), "HwAddress": ("s", MAC),
            }, {"GetAccessPoints": ((), "ao", [AP]), "GetAllAccessPoints": ((), "ao", [AP]),
                "RequestScan": (("a{sv}",), "", None)}),
        },
        AP: {f"{NM}.AccessPoint": ({
            "Ssid": ("ay", ssid.encode()), "Strength": ("y", strength), "Frequency": ("u", 5180), "Flags": ("u", 1),
            "WpaFlags": ("u", 0), "RsnFlags": ("u", 0x188), "HwAddress": ("s", MAC), "Mode": ("u", 2),
            "MaxBitrate": ("u", 866700), "LastSeen": ("i", int(time.clock_gettime(time.CLOCK_BOOTTIME))),
        }, {})},
        ACTIVE: {f"{NM}.Connection.Active": ({
            "Id": ("s", ssid), "Uuid": ("s", UUID), "Type": ("s", "802-11-wireless"), "State": ("u", 2),
            "Connection": ("o", SAVED), "SpecificObject": ("o", AP), "Devices": ("ao", [DEVICE]),
            "Default": ("b", True), "Default6": ("b", False), "Vpn": ("b", False), "Ip4Config": ("o", IP4),
        }, {})},
        IP4: {f"{NM}.IP4Config": ({
            "AddressData": ("aa{sv}", [{"address": s(ADDRESS), "prefix": GLib.Variant("u", 24)}]),
            "Gateway": ("s", "192.0.2.1"),
        }, {})},
        SETTINGS: {f"{NM}.Settings": ({}, {"ListConnections": ((), "ao", [SAVED])})},
        SAVED: {f"{NM}.Settings.Connection": (
            {"Unsaved": ("b", False), "Flags": ("u", 0), "Filename": ("s", "")},
            {"GetSettings": ((), "a{sa{sv}}", wifi)})},
        # the shell registers its password prompt here; nothing ever asks it for one
        AGENTS: {f"{NM}.AgentManager": ({}, {"Register": (("s",), "", None), "Unregister": nothing,
                                             "RegisterWithCapabilities": (("s", "u"), "", None)})},
    }


def introspection(interfaces: dict) -> str:
    out = ["<node>"]
    for name, (props, methods) in interfaces.items():
        out.append(f'<interface name="{name}">')
        out += [f'<property name="{p}" type="{sig}" access="read"/>' for p, (sig, _) in props.items()]
        for m, (ins, ret, _) in methods.items():
            args = [f'<arg type="{a}" direction="in"/>' for a in ins]
            args += [f'<arg type="{ret}" direction="out"/>'] if ret else []
            out.append(f'<method name="{m}">{"".join(args)}</method>')
        out.append("</interface>")
    return "".join(out) + "</node>"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("address")
    ap.add_argument("--ssid", default="BrOS")
    ap.add_argument("--strength", type=int, default=100, choices=range(101), metavar="0..100")
    a = ap.parse_args()
    refuse_unless_private(a.address)

    loop = GLib.MainLoop()
    bus = Gio.DBusConnection.new_for_address_sync(
        a.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    bus.set_exit_on_close(False)
    bus.connect("closed", lambda *_: loop.quit())
    objects = tree(a.ssid, a.strength)

    def scanned() -> bool:
        """A scan "finishes": LastScan moves on, which is what ends the shell's scanning state."""
        now = boot_ms()
        objects[DEVICE][WIRELESS][0]["LastScan"] = ("x", now)
        bus.emit_signal(None, DEVICE, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                        GLib.Variant("(sa{sv}as)", (WIRELESS, {"LastScan": GLib.Variant("x", now)}, [])))
        return False

    def call(_bus, _sender, path, interface, method, _args, invocation):
        _, ret, result = objects[path][interface][1][method]
        invocation.return_value(GLib.Variant(f"({ret})", (result,)) if ret else None)
        if method == "RequestScan":
            GLib.timeout_add(300, scanned)

    def get(_bus, _sender, path, interface, prop):
        sig, value = objects[path][interface][0][prop]
        return GLib.Variant(sig, value)

    for path, interfaces in objects.items():
        for info in Gio.DBusNodeInfo.new_for_xml(introspection(interfaces)).interfaces:
            bus.register_object(path, info, call, get, None)

    owned = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                          GLib.Variant("(su)", (NM, 4)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
    if owned != 1:
        sys.exit(f"mock_nm: {NM} is already owned on this bus")
    print("ready", flush=True)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
