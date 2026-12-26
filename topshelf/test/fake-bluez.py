#!/usr/bin/env python3
# testguard: not-an-entry-point  (a helper started by fake-bluez-test.py / bluetooth-check.sh, both guarded)
"""A stand-in for BlueZ 5.88 on a PRIVATE D-Bus, for the Bluetooth lane's tests.

    python3 -IB fake-bluez.py --address unix:path=SOCKET [--scenario FILE] [--log FILE] [--agent-timeout 60]

Owns org.bluez on that bus (ObjectManager on /, AgentManager1 on /org/bluez, Adapter1 on /org/bluez/hci0, Device1 and
Battery1 below it) and, always, com.bros.MockBluez with the control interface com.bros.MockBluez1 at /com/bros/MockBluez.
No radio, no address and no packet is behind any of it. Prints "ready" once both names are owned.

It refuses any bus that is not a socket file of its own: the real system bus (/run/dbus, /var/run/dbus,
system_bus_socket, /run/user/UID/bus), and it refuses to start outside a test-guard sandbox. If org.bluez already has an
owner on the bus it was given (the real bluetoothd does), it exits.

What it answers is what Qoopa's BlueZ client reads (qoopa/src/dbus/bluetooth/bluetooth_service.cpp, bluetooth_agent.cpp)
plus the rest of the BlueZ 5.88 surface a panel needs. Scenario format: see topshelf/test/fixtures/bluetooth/*.json.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import testguard_check
del sys.path[0]

from gi.repository import Gio, GLib

BLUEZ = "org.bluez"
CTRL = "com.bros.MockBluez"
CTRL_PATH = "/com/bros/MockBluez"
CTRL_IFACE = "com.bros.MockBluez1"
ADAPTER = "/org/bluez/hci0"
A1, D1, B1 = "org.bluez.Adapter1", "org.bluez.Device1", "org.bluez.Battery1"
AGM, OM, PROPS, AGENT = ("org.bluez.AgentManager1", "org.freedesktop.DBus.ObjectManager",
                         "org.freedesktop.DBus.Properties", "org.bluez.Agent1")

SIGS = {
    A1: {"Address": "s", "AddressType": "s", "Name": "s", "Alias": "s", "Class": "u", "Powered": "b",
         "PowerState": "s", "Discoverable": "b", "DiscoverableTimeout": "u", "Pairable": "b",
         "PairableTimeout": "u", "Discovering": "b", "UUIDs": "as", "Modalias": "s", "Roles": "as"},
    D1: {"Address": "s", "AddressType": "s", "Name": "s", "Icon": "s", "Class": "u", "Appearance": "q",
         "UUIDs": "as", "Paired": "b", "Bonded": "b", "Connected": "b", "Trusted": "b", "Blocked": "b",
         "WakeAllowed": "b", "Alias": "s", "Adapter": "o", "LegacyPairing": "b", "RSSI": "n", "Modalias": "s",
         "ServicesResolved": "b"},
    B1: {"Percentage": "y", "Source": "s"},
}
WRITABLE = {A1: {"Alias", "Powered", "Discoverable", "Pairable", "DiscoverableTimeout", "PairableTimeout"},
            D1: {"Alias", "Trusted", "Blocked", "WakeAllowed"}, B1: set()}

# method -> (in signature, out signature)
METHODS = {
    A1: {"StartDiscovery": ("", ""), "StopDiscovery": ("", ""), "RemoveDevice": ("o", ""),
         "SetDiscoveryFilter": ("a{sv}", ""), "GetDiscoveryFilters": ("", "as")},
    D1: {"Connect": ("", ""), "Disconnect": ("", ""), "ConnectProfile": ("s", ""), "DisconnectProfile": ("s", ""),
         "Pair": ("", ""), "CancelPairing": ("", "")},
    B1: {},
    AGM: {"RegisterAgent": ("os", ""), "UnregisterAgent": ("o", ""), "RequestDefaultAgent": ("o", "")},
    OM: {"GetManagedObjects": ("", "a{oa{sa{sv}}}")},
    CTRL_IFACE: {"LoadScenario": ("s", ""), "AddDevice": ("s", ""), "RemoveDevice": ("s", ""),
                 "SetDeviceProperty": ("ssv", ""), "SetAdapterPresent": ("b", ""), "SetPowered": ("b", ""),
                 "SetRfkill": ("s", ""), "SetServiceRunning": ("b", ""), "GetCallLog": ("", "s"),
                 "ClearCallLog": ("", ""), "GetAgents": ("", "s")},
}

# device kind -> (Icon, Class, Appearance); chosen so Qoopa's classifyIcon/classifyClass give the same kind back
KINDS = {
    "gamepad": ("input-gaming", 0x002508, 0x03C4), "headphones": ("audio-headphones", 0x240418, None),
    "headset": ("audio-headset", 0x240404, None), "earbuds": ("audio-headset", 0x240404, None),
    "speaker": ("audio-speakers", 0x240414, None), "microphone": (None, 0x240410, None),
    "keyboard": ("input-keyboard", 0x002540, 0x03C1), "mouse": ("input-mouse", 0x002580, 0x03C2),
    "phone": ("phone", 0x5A020C, 0x0040), "computer": ("computer", 0x6C010C, 0x0080),
    "tv": ("video-display", 0x240428, None), "watch": (None, 0x000704, 0x00C0), "unknown": (None, None, None),
}
HID, A2DP = "00001124-0000-1000-8000-00805f9b34fb", "0000110b-0000-1000-8000-00805f9b34fb"
PHONE = [f"0000{n}-0000-1000-8000-00805f9b34fb" for n in ("110a", "110c", "111f", "112f", "1132")]   # music, its remote, calls
AUDIO = {"headphones", "headset", "earbuds", "speaker", "microphone", "tv"}
DEFER = object()
CANCELS = ("RequestConfirmation", "RequestAuthorization", "AuthorizeService")


class BzError(Exception):
    def __init__(self, name, msg):
        super().__init__(msg)
        self.name, self.msg = (name if "." in name else f"org.bluez.Error.{name}"), msg


def refuse_unless_private(address):
    m = re.fullmatch(r"unix:path=(/[^,;]+)", address)
    if not m:
        sys.exit("fake-bluez: refusing: the bus must be unix:path=/absolute/socket")
    path = os.path.realpath(m[1])
    uid = os.getuid()
    real = {"/run/dbus", "/var/run/dbus", f"/run/user/{uid}/bus", f"/var/run/user/{uid}/bus"}
    if (os.path.basename(path) == "system_bus_socket" or "/run/dbus" in path or "/var/run/dbus" in path
            or "/run/dbus" in m[1] or path in real or os.path.dirname(path) in ("/run", "/var/run")):
        sys.exit(f"fake-bluez: refusing: {m[1]} looks like a real bus")
    if not Path(path).is_relative_to(Path(os.environ["HYPRBRO_TEST_RUNTIME"]).resolve()):
        sys.exit("fake-bluez: refusing: expected a private socket in the guarded runtime")
    if not os.path.exists(path) or not os.stat(path).st_mode & 0o140000 == 0o140000:
        sys.exit(f"fake-bluez: refusing: {m[1]} is not a socket")


def jsonable(v):
    return json.loads(json.dumps(v, default=str))


class Mock:
    def __init__(self, conn, loop, log_path, agent_timeout, rfkill_root=None):
        self.conn, self.loop, self.agent_timeout = conn, loop, agent_timeout
        self.rfkill_root = rfkill_root
        self.log, self.log_file = [], (open(log_path, "a", buffering=1) if log_path else None)
        self.running = True
        self.adapter_present = True
        self.rfkill, self.was_powered = "none", True
        self.props = {}              # path -> {iface: {name: Variant}}
        self.exposed = set()         # paths that are exported while the service runs
        self.regs = {}               # (path, iface) -> registration id
        self.devs = {}               # address -> dict(def, path, battery, sessions...)
        self.hidden = []             # nearby defs not yet seen by a scan
        self.agents = []             # {"sender","path","capability"}
        self.default_queue = []      # [(sender, path)], head = default agent (BlueZ agent.c keeps a queue)
        self.disc_clients = set()
        self.watches = {}
        self.timers = set()
        self.disc_timers = []
        self.sessions = {}           # address -> pairing session
        self._sched = []
        self.handlers = self.build_handlers()

    # ------------------------------------------------------------------ call log
    def record(self, sender, path, iface, method, args, direction="in", **extra):
        e = {"t": round(time.time(), 3), "dir": direction, "sender": sender, "path": path, "iface": iface,
             "method": method, "args": jsonable(args)}
        e.update(extra)
        self.log.append(e)
        if self.log_file:
            self.log_file.write(json.dumps(e) + "\n")

    # ------------------------------------------------------------------ timers
    def after(self, ms, fn, bucket=None):
        box = []

        def run():
            self.timers.discard(box[0])
            if bucket is not None and box[0] in bucket:
                bucket.remove(box[0])
            fn()
            return False
        box.append(GLib.timeout_add(max(1, int(ms)), run))
        self.timers.add(box[0])
        if bucket is not None:
            bucket.append(box[0])
        return box[0]

    def cancel_timers(self, bucket):
        for t in list(bucket):
            if t in self.timers:
                GLib.source_remove(t)
                self.timers.discard(t)
        bucket.clear()

    # ------------------------------------------------------------------ export plumbing
    def xml(self, iface, props):
        out = [f'<node><interface name="{iface}">']
        for n in props:
            acc = "readwrite" if n in WRITABLE.get(iface, ()) else "read"
            out.append(f'<property name="{n}" type="{SIGS[iface][n]}" access="{acc}"/>')
        for m, (i, o) in METHODS.get(iface, {}).items():
            args = "".join(f'<arg type="{t}" direction="in"/>' for t in self.split_sig(i))
            args += "".join(f'<arg type="{t}" direction="out"/>' for t in self.split_sig(o))
            out.append(f'<method name="{m}">{args}</method>')
        out.append("</interface></node>")
        return "".join(out)

    @staticmethod
    def split_sig(sig):
        out, i = [], 0
        while i < len(sig):
            j = i
            while sig[j] == "a":
                j += 1
            if sig[j] in "({":
                close, depth = {"(": ")", "{": "}"}[sig[j]], 0
                for k in range(j, len(sig)):
                    depth += sig[k] in "({"
                    depth -= sig[k] in ")}"
                    if depth == 0:
                        j = k
                        break
            out.append(sig[i:j + 1])
            i = j + 1
        return out

    def export(self, path, iface):
        self.unexport(path, iface)
        props = self.props.get(path, {}).get(iface, {}) if iface in SIGS else {}
        info = Gio.DBusNodeInfo.new_for_xml(self.xml(iface, props)).interfaces[0]
        self.regs[(path, iface)] = self.conn.register_object(path, info, self.on_method, self.on_get, self.on_set)

    def unexport(self, path, iface):
        rid = self.regs.pop((path, iface), None)
        if rid is not None:
            self.conn.unregister_object(rid)

    def emit(self, path, iface, name, variant):
        self.conn.emit_signal(None, path, iface, name, variant)

    def live(self, path):
        return self.running and path in self.exposed

    def expose(self, path, signal):
        for iface in self.props[path]:
            self.export(path, iface)
        self.exposed.add(path)
        if signal and self.running:
            self.emit("/", OM, "InterfacesAdded", GLib.Variant("(oa{sa{sv}})", (path, self.props[path])))

    def hide(self, path, signal):
        if path not in self.exposed:
            return
        if signal and self.running:
            self.emit("/", OM, "InterfacesRemoved", GLib.Variant("(oas)", (path, list(self.props[path]))))
        for iface in list(self.props[path]):
            self.unexport(path, iface)
        self.exposed.discard(path)

    def setp(self, path, iface, name, value):
        d = self.props[path][iface]
        v = value if isinstance(value, GLib.Variant) else GLib.Variant(SIGS[iface][name], value)
        old = d.get(name)
        if old is not None and old.equal(v):
            return
        d[name] = v
        if self.live(path):
            if old is None:
                self.export(path, iface)
            self.emit(path, PROPS, "PropertiesChanged", GLib.Variant("(sa{sv}as)", (iface, {name: v}, [])))

    def delp(self, path, iface, name):
        d = self.props[path][iface]
        if name not in d:
            return
        del d[name]
        if self.live(path):
            self.export(path, iface)
            self.emit(path, PROPS, "PropertiesChanged", GLib.Variant("(sa{sv}as)", (iface, {}, [name])))

    def getp(self, path, iface, name, default=None):
        v = self.props.get(path, {}).get(iface, {}).get(name)
        return v.unpack() if v is not None else default

    @staticmethod
    def variants(iface, values):
        return {k: GLib.Variant(SIGS[iface][k], v) for k, v in values.items()}

    # ------------------------------------------------------------------ D-Bus callbacks
    def on_get(self, conn, sender, path, iface, prop):
        return self.props.get(path, {}).get(iface, {}).get(prop)

    def on_set(self, conn, sender, path, iface, prop, value):
        self.record(sender, path, PROPS, "Set", [iface, prop, value.unpack()])
        try:
            if iface == A1 and prop == "Powered":
                return self.set_powered(bool(value.unpack()), from_client=True)
            if prop in WRITABLE.get(iface, ()):
                self.setp(path, iface, prop, value)
                return True
        except BzError:
            return False
        return False

    def on_method(self, conn, sender, path, iface, method, params, inv):
        args = params.unpack()
        if iface != CTRL_IFACE:
            self.record(sender, path, iface, method, args)
        try:
            h = self.handlers[(iface, method)]
            res = h(inv, sender, path, *args)
            if res is DEFER:
                return
            out = METHODS[iface][method][1]
            inv.return_value(GLib.Variant(f"({out})", (res,)) if out else None)
        except BzError as e:
            inv.return_dbus_error(e.name, e.msg)
        except Exception as e:  # a bug in the fixture must be loud, not a hang
            print(f"fake-bluez: internal error in {iface}.{method}: {e!r}", file=sys.stderr, flush=True)
            inv.return_dbus_error("org.bluez.Error.Failed", f"fake-bluez internal error: {e}")

    def build_handlers(self):
        h = {}
        for iface, ms in METHODS.items():
            for m in ms:
                name = f"{ {A1: 'a', D1: 'd', B1: 'b', AGM: 'g', OM: 'o', CTRL_IFACE: 'c'}[iface] }_{m}"
                h[(iface, m)] = getattr(self, name)
        return h

    # ------------------------------------------------------------------ bus-name watching (per-client state)
    def watch(self, sender):
        if sender in self.watches or sender == self.conn.get_unique_name():
            return
        self.watches[sender] = Gio.bus_watch_name_on_connection(
            self.conn, sender, Gio.BusNameWatcherFlags.NONE, None, lambda c, n: self.client_gone(n))

    def client_gone(self, sender):
        wid = self.watches.pop(sender, None)
        if wid is not None:
            Gio.bus_unwatch_name(wid)
        self.agents = [a for a in self.agents if a["sender"] != sender]
        self.default_queue = [k for k in self.default_queue if k[0] != sender]
        if sender in self.disc_clients:
            self.disc_clients.discard(sender)
            self.discovery_changed()

    # ------------------------------------------------------------------ AgentManager1
    def g_RegisterAgent(self, inv, sender, path, agent_path, capability):
        if any(a["sender"] == sender and a["path"] == agent_path for a in self.agents):
            raise BzError("AlreadyExists", "Already Exists")
        if capability not in ("", "DisplayOnly", "DisplayYesNo", "KeyboardOnly", "NoInputNoOutput", "KeyboardDisplay"):
            raise BzError("InvalidArguments", "Invalid Arguments")
        self.agents.append({"sender": sender, "path": agent_path, "capability": capability or "KeyboardDisplay"})
        self.watch(sender)
        if not self.default_queue:   # RegisterAgent alone makes an agent default only when there is none
            self.default_queue.append((sender, agent_path))

    def g_UnregisterAgent(self, inv, sender, path, agent_path):
        before = len(self.agents)
        self.agents = [a for a in self.agents if not (a["sender"] == sender and a["path"] == agent_path)]
        if len(self.agents) == before:
            raise BzError("DoesNotExist", "Does Not Exist")
        self.default_queue = [k for k in self.default_queue if k != (sender, agent_path)]
        # no Agent1.Release is sent on UnregisterAgent

    def g_RequestDefaultAgent(self, inv, sender, path, agent_path):
        if not any(a["sender"] == sender and a["path"] == agent_path for a in self.agents):
            raise BzError("DoesNotExist", "Does Not Exist")
        self.default_queue = [k for k in self.default_queue if k != (sender, agent_path)]
        self.default_queue.insert(0, (sender, agent_path))   # the caller moves to the head

    def pick_agent(self, sender):
        """Device1.Pair uses the caller's own registered agent if it has one, else the default (queue head)."""
        own = next((a for a in self.agents if a["sender"] == sender), None)
        if own:
            return own
        for a in self.agents:
            if self.default_queue and (a["sender"], a["path"]) == self.default_queue[0]:
                return a
        return None

    # ------------------------------------------------------------------ ObjectManager
    def o_GetManagedObjects(self, inv, sender, path):
        return {p: ifs for p, ifs in self.props.items() if p in self.exposed}

    # ------------------------------------------------------------------ Adapter1
    def need_adapter(self):
        if not self.adapter_present:
            raise BzError("NotReady", "Resource Not Ready")

    def a_StartDiscovery(self, inv, sender, path):
        if not self.getp(ADAPTER, A1, "Powered"):
            raise BzError("NotReady", "Resource Not Ready")
        self.disc_clients.add(sender)
        self.watch(sender)
        self.discovery_changed()

    def a_StopDiscovery(self, inv, sender, path):
        if sender not in self.disc_clients:
            raise BzError("Failed", "No discovery started")
        self.disc_clients.discard(sender)
        self.discovery_changed()

    def a_SetDiscoveryFilter(self, inv, sender, path, filt):
        pass

    def a_GetDiscoveryFilters(self, inv, sender, path):
        return ["UUIDs", "RSSI", "Pathloss", "Transport", "DuplicateData", "Discoverable", "Pattern"]

    def a_RemoveDevice(self, inv, sender, path, dev_path):
        dev = next((d for d in self.devs.values() if d["path"] == dev_path), None)
        if dev is None:
            raise BzError("DoesNotExist", "Does Not Exist")
        self.forget(dev)

    def discovery_changed(self):
        want = bool(self.disc_clients) and bool(self.getp(ADAPTER, A1, "Powered"))
        if want == bool(self.getp(ADAPTER, A1, "Discovering")):
            if want:
                self.schedule_hidden()
            return
        self.setp(ADAPTER, A1, "Discovering", want)
        if want:
            self.schedule_hidden()
        else:
            self.cancel_timers(self.disc_timers)

    def schedule_hidden(self):
        scheduled = {id(x) for x in self._sched}
        for d in list(self.hidden):
            if id(d) in scheduled:
                continue
            self._sched = self._sched + [d]
            self.after(d.get("appear_ms", 1500), lambda d=d: self.appear(d), self.disc_timers)

    def appear(self, d):
        self._sched = [x for x in self._sched if x is not d]
        if d in self.hidden and self.getp(ADAPTER, A1, "Discovering"):
            self.hidden.remove(d)
            self.add_device(d)

    # ------------------------------------------------------------------ devices
    @staticmethod
    def dev_path(addr):
        return f"{ADAPTER}/dev_{addr.replace(':', '_')}"

    def add_device(self, d):
        addr = d["address"].upper()
        if addr in self.devs:
            raise BzError("AlreadyExists", "Already Exists")
        state, kind = d.get("state", "nearby"), d.get("kind", "unknown")
        icon, cls, appearance = KINDS[kind]
        path = self.dev_path(addr)
        named_later = d.get("name") and d.get("name_after_ms") is not None
        name = d.get("name") if not named_later else None
        powered = bool(self.getp(ADAPTER, A1, "Powered")) if ADAPTER in self.props else True
        paired = state in ("connected", "remembered")
        v = {"Address": addr, "AddressType": d.get("address_type", "public"), "Alias": name or addr.replace(":", "-"),
             "Paired": paired, "Bonded": paired, "Trusted": paired and d.get("trusted", True),
             "Blocked": False, "Connected": state == "connected" and powered, "WakeAllowed": False,
             "LegacyPairing": bool(d.get("legacy", False)), "Adapter": ADAPTER,
             "UUIDs": PHONE if kind == "phone" else [A2DP if kind in AUDIO else HID], "ServicesResolved": state == "connected" and powered}
        if name:
            v["Name"] = name
        if icon:
            v["Icon"] = icon
        if kind == "phone" and "iPhone" in (name or ""):
            v["Modalias"] = "bluetooth:v004Cp7B05d1A00"
        if cls is not None:
            v["Class"] = cls
        if appearance is not None:
            v["Appearance"] = appearance
        if state == "nearby" or d.get("rssi") is not None:
            v["RSSI"] = int(d.get("rssi", -70))
        self.props[path] = {D1: self.variants(D1, v)}
        dev = {"def": d, "path": path, "addr": addr, "timers": [], "connecting": None, "disconnecting": False}
        self.devs[addr] = dev
        if v["Connected"] and d.get("battery") is not None:
            self.props[path][B1] = self.variants(B1, {"Percentage": int(d["battery"]), "Source": "gatt"})
        if self.adapter_present:
            self.expose(path, True)
        if named_later:
            self.after(d["name_after_ms"], lambda: self.reveal_name(dev), dev["timers"])
        return dev

    def reveal_name(self, dev):
        if dev["addr"] not in self.devs:
            return
        n = dev["def"]["name"]
        self.setp(dev["path"], D1, "Name", n)
        if self.getp(dev["path"], D1, "Alias") == dev["addr"].replace(":", "-"):
            self.setp(dev["path"], D1, "Alias", n)

    def forget(self, dev):
        s = self.sessions.get(dev["addr"])
        if s:
            self.session_fail(s, "AuthenticationCanceled", "Authentication Canceled")
        self.cancel_timers(dev["timers"])
        if dev["connecting"]:
            dev["connecting"].return_dbus_error("org.bluez.Error.Failed", "Operation canceled")
            dev["connecting"] = None
        self.hide(dev["path"], True)
        del self.props[dev["path"]]
        del self.devs[dev["addr"]]
        d = dev["def"]
        if d.get("reappear") and d not in self.hidden:
            fresh = dict(d, state="nearby")
            self.hidden.append(fresh)

    def set_connected(self, dev, on):
        path = dev["path"]
        if on:
            self.setp(path, D1, "Connected", True)
            self.setp(path, D1, "ServicesResolved", True)
            b = dev["def"].get("battery")
            if b is not None and B1 not in self.props[path]:
                self.add_iface(path, B1, self.variants(B1, {"Percentage": int(b), "Source": "gatt"}))
        else:
            if B1 in self.props[path]:
                self.remove_iface(path, B1)
            self.setp(path, D1, "ServicesResolved", False)
            self.setp(path, D1, "Connected", False)

    def add_iface(self, path, iface, props):
        self.props[path][iface] = props
        if self.live(path):
            self.export(path, iface)
            self.emit("/", OM, "InterfacesAdded", GLib.Variant("(oa{sa{sv}})", (path, {iface: props})))

    def remove_iface(self, path, iface):
        if self.live(path):
            self.emit("/", OM, "InterfacesRemoved", GLib.Variant("(oas)", (path, [iface])))
            self.unexport(path, iface)
        self.props[path].pop(iface, None)

    def dev_for(self, path):
        for d in self.devs.values():
            if d["path"] == path:
                return d
        raise BzError("DoesNotExist", "Does Not Exist")

    def d_Connect(self, inv, sender, path):
        dev = self.dev_for(path)
        if not self.getp(ADAPTER, A1, "Powered"):
            raise BzError("NotReady", "Resource Not Ready")
        if self.getp(path, D1, "Connected"):
            raise BzError("AlreadyConnected", "Already Connected")
        if dev["connecting"]:
            raise BzError("InProgress", "Operation already in progress")
        d = dev["def"]
        mode = d.get("connect", "ok")
        dev["connecting"] = inv

        def done():
            if dev["connecting"] is not inv:
                return
            dev["connecting"] = None
            if mode == "ok":
                self.set_connected(dev, True)
                inv.return_value(None)
            elif mode == "unsupported":
                inv.return_dbus_error("org.bluez.Error.NotAvailable", "br-connection-profile-unavailable")
            else:
                inv.return_dbus_error("org.bluez.Error.Failed", "Page Timeout")
        self.after(d.get("connect_ms", 300), done, dev["timers"])
        return DEFER

    def d_Disconnect(self, inv, sender, path):
        dev = self.dev_for(path)
        if not self.getp(path, D1, "Connected"):
            raise BzError("NotConnected", "Not Connected")

        def done():
            if self.getp(path, D1, "Connected"):
                self.set_connected(dev, False)
            inv.return_value(None)
        self.after(dev["def"].get("disconnect_ms", 150), done, dev["timers"])
        return DEFER

    def d_ConnectProfile(self, inv, sender, path, uuid):
        if uuid not in self.getp(path, D1, "UUIDs"):
            raise BzError("NotAvailable", "br-connection-profile-unavailable")
        if self.getp(path, D1, "Connected"):
            return None
        return self.d_Connect(inv, sender, path)

    def d_DisconnectProfile(self, inv, sender, path, uuid):
        if uuid not in self.getp(path, D1, "UUIDs"):
            raise BzError("NotSupported", "Operation is not supported")
        return None

    def d_CancelPairing(self, inv, sender, path):
        dev = self.dev_for(path)
        s = self.sessions.get(dev["addr"])
        if not s:
            raise BzError("DoesNotExist", "Does Not Exist")
        self.session_fail(s, "AuthenticationCanceled", "Authentication Canceled")

    # ------------------------------------------------------------------ pairing
    def d_Pair(self, inv, sender, path):
        dev = self.dev_for(path)
        if not self.getp(ADAPTER, A1, "Powered"):
            raise BzError("NotReady", "Resource Not Ready")
        if self.getp(path, D1, "Paired"):
            raise BzError("AlreadyExists", "Already Exists")
        if dev["addr"] in self.sessions:
            raise BzError("InProgress", "Operation already in progress")
        d = dev["def"]
        kind = d.get("pairing", "just-works")
        s = {"dev": dev, "inv": inv, "done": False, "cancellable": None, "timer": None, "awaiting": None,
             "timers": [], "kind": kind}
        self.sessions[dev["addr"]] = s
        if kind == "just-works":
            self.after(d.get("pair_ms", 300), lambda: self.session_ok(s), s["timers"])
            return DEFER
        agent = self.pick_agent(sender)
        if agent is None:
            self.after(100, lambda: self.session_fail(s, "AuthenticationFailed", "Authentication Failed"),
                       s["timers"])
            return DEFER
        s["agent"] = agent
        passkey = int(d.get("passkey", 123456))
        if kind == "confirm":
            self.ask(s, "RequestConfirmation", GLib.Variant("(ou)", (path, passkey)), "", lambda r: self.session_ok(s))
        elif kind == "authorize":
            self.ask(s, "RequestAuthorization", GLib.Variant("(o)", (path,)), "", lambda r: self.session_ok(s))
        elif kind == "authorize-service":
            self.ask(s, "AuthorizeService", GLib.Variant("(os)", (path, d.get("uuid", HID))), "",
                     lambda r: self.session_ok(s))
        elif kind == "passkey-entry":
            def got(r):
                want = d.get("expect")
                if want is not None and int(want) != r[0]:
                    self.session_fail(s, "AuthenticationFailed", "Authentication Failed")
                else:
                    self.session_ok(s)
            self.ask(s, "RequestPasskey", GLib.Variant("(o)", (path,)), "u", got)
        elif kind == "pin-entry":
            def got_pin(r):
                want = d.get("expect")
                if want is not None and str(want) != r[0]:
                    self.session_fail(s, "AuthenticationFailed", "Authentication Failed")
                else:
                    self.session_ok(s)
            self.ask(s, "RequestPinCode", GLib.Variant("(o)", (path,)), "s", got_pin)
        elif kind == "display-passkey":
            self.display_passkey(s, passkey, 0)
        elif kind == "display-pin":
            # unlike DisplayPasskey this one waits for the agent's reply (bluez agent.c); Qoopa answers when the
            # person is done, so the prompt stays up until then
            self.ask(s, "DisplayPinCode", GLib.Variant("(os)", (path, str(d.get("pin", "0000")))), "",
                     lambda r: self.after(d.get("display_hold_ms", 300), lambda: self.session_ok(s), s["timers"]))
        else:
            self.session_fail(s, "AuthenticationFailed", "Authentication Failed")
        return DEFER

    def send_agent(self, s, method, params, reply_sig=None, cb=None):
        a = s["agent"]
        self.record(a["sender"], a["path"], AGENT, method, params.unpack(), direction="out")
        cancellable = Gio.Cancellable()

        def fin(conn, res, _u):
            try:
                r = conn.call_finish(res)
                err = None
            except GLib.Error as e:
                if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    return
                r, err = None, (Gio.DBusError.get_remote_error(e) or "org.bluez.Error.Failed")
            self.record(a["sender"], a["path"], AGENT, method, [], direction="reply",
                        result=jsonable(r.unpack()) if r is not None else None, error=err)
            if cb and not s["done"]:
                cb(r.unpack() if r is not None else None, err)
        self.conn.call(a["sender"], a["path"], AGENT, method, params, GLib.VariantType(f"({reply_sig})") if reply_sig is not None else None,
                       Gio.DBusCallFlags.NONE, int((self.agent_timeout + 15) * 1000), cancellable, fin, None)
        return cancellable

    def ask(self, s, method, params, reply_sig, on_answer):
        def cb(result, err):
            s["awaiting"] = None
            if err is None:
                on_answer(result if reply_sig else ())
            elif err == "org.bluez.Error.Rejected":
                self.session_fail(s, "AuthenticationRejected", "Authentication Rejected")
            elif err == "org.bluez.Error.Canceled":
                self.session_fail(s, "AuthenticationCanceled", "Authentication Canceled")
            else:
                self.session_fail(s, "AuthenticationFailed", "Authentication Failed")
        s["awaiting_method"] = method
        s["awaiting"] = self.send_agent(s, method, params, reply_sig, cb)
        s["timer"] = GLib.timeout_add(int(self.agent_timeout * 1000), lambda: self.session_timeout(s))

    def session_timeout(self, s):
        s["timer"] = None
        if not s["done"]:
            self.session_fail(s, "AuthenticationTimeout", "Authentication Timeout")
        return False

    def display_passkey(self, s, passkey, entered):
        if s["done"]:
            return
        self.send_agent(s, "DisplayPasskey", GLib.Variant("(ouq)", (s["dev"]["path"], passkey, entered)))
        step = s["dev"]["def"].get("display_step_ms", 600)
        if entered >= 6:
            self.after(step, lambda: self.session_ok(s), s["timers"])
        else:
            self.after(step, lambda: self.display_passkey(s, passkey, entered + 1), s["timers"])

    def session_end(self, s):
        s["done"] = True
        if s["timer"] is not None:
            GLib.source_remove(s["timer"])
            s["timer"] = None
        self.cancel_timers(s["timers"])
        self.sessions.pop(s["dev"]["addr"], None)

    def session_ok(self, s):
        if s["done"]:
            return
        self.session_end(s)
        p = s["dev"]["path"]
        self.setp(p, D1, "Paired", True)
        self.setp(p, D1, "Bonded", True)
        s["inv"].return_value(None)

    def session_fail(self, s, name, msg):
        if s["done"]:
            return
        outstanding, method = s["awaiting"], s.get("awaiting_method")
        self.session_end(s)
        if outstanding is not None:
            outstanding.cancel()
            if method in CANCELS:   # bluez src/agent.c: Agent1.Cancel only follows these three requests
                a = s["agent"]
                self.record(a["sender"], a["path"], AGENT, "Cancel", [], direction="out")
                self.conn.call(a["sender"], a["path"], AGENT, "Cancel", None, None,
                               Gio.DBusCallFlags.NO_AUTO_START, 5000, None, None, None)
        s["inv"].return_dbus_error(f"org.bluez.Error.{name}", msg)

    # ------------------------------------------------------------------ adapter state
    def set_powered(self, on, from_client=False):
        if on and self.rfkill_root:
            self.rfkill = self.read_rfkill()   # the tree is the truth: Qoopa's own unblock lands there
        if on and self.rfkill != "none":
            if self.rfkill_root or self.rfkill == "hard" or not from_client:
                raise BzError("Failed", "Blocked through rfkill")
            # a soft block: Qoopa asks /dev/rfkill to unblock first (that never reaches this mock), so a client's
            # Powered=true while soft-blocked stands in for "the unblock worked"
            self.rfkill = "none"
        self.was_powered = on
        if on:
            self.setp(ADAPTER, A1, "Powered", True)
            self.setp(ADAPTER, A1, "PowerState", "on")
            return True
        self.power_down("off")
        return True

    def power_down(self, state):
        self.disc_clients.clear()
        self.cancel_timers(self.disc_timers)
        self._sched = []
        for s in list(self.sessions.values()):
            self.session_fail(s, "AuthenticationCanceled", "Authentication Canceled")
        for dev in self.devs.values():
            if dev["connecting"]:
                dev["connecting"].return_dbus_error("org.bluez.Error.Failed", "Operation canceled")
                dev["connecting"] = None
            if self.getp(dev["path"], D1, "Connected"):
                self.set_connected(dev, False)
        self.setp(ADAPTER, A1, "Discovering", False)
        self.setp(ADAPTER, A1, "Powered", False)
        self.setp(ADAPTER, A1, "PowerState", state)

    def adapter_props(self, a):
        v = {"Address": a.get("address", "00:1B:DC:0F:AA:01"), "AddressType": "public", "Name": a.get("name", "BrOS test"),
             "Alias": a.get("alias", a.get("name", "BrOS test")), "Class": 0x00010C, "Powered": bool(a.get("powered", True)),
             "PowerState": "on" if a.get("powered", True) else "off", "Discoverable": False, "DiscoverableTimeout": 180,
             "Pairable": True, "PairableTimeout": 0, "Discovering": False,
             "UUIDs": ["0000110e-0000-1000-8000-00805f9b34fb"], "Modalias": "usb:v1D6Bp0246d0548",
             "Roles": ["central", "peripheral"]}
        return {A1: self.variants(A1, v)}

    # ------------------------------------------------------------------ service / scenario
    def start_service(self):
        if self.running:
            return
        self.running = True
        self.export("/", OM)
        self.export("/org/bluez", AGM)
        for p in self.exposed:
            for iface in self.props[p]:
                self.export(p, iface)
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                                GLib.Variant("(su)", (BLUEZ, 4)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        if r != 1:
            sys.exit(f"fake-bluez: {BLUEZ} is already owned on this bus")
        if ADAPTER in self.props and self.exposed:
            self.setp_quiet(ADAPTER, A1, "Discovering", False)

    def setp_quiet(self, path, iface, name, val):
        self.props[path][iface][name] = GLib.Variant(SIGS[iface][name], val)

    def stop_service(self):
        if not self.running:
            return
        self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReleaseName",
                            GLib.Variant("(s)", (BLUEZ,)), None, Gio.DBusCallFlags.NONE, 3000, None)
        self.running = False
        for s in list(self.sessions.values()):
            s["done"] = True
            self.session_end(s)
            s["inv"].return_dbus_error("org.freedesktop.DBus.Error.NoReply", "bluetoothd went away")
        for dev in self.devs.values():
            self.cancel_timers(dev["timers"])
            if dev["connecting"]:
                dev["connecting"].return_dbus_error("org.freedesktop.DBus.Error.NoReply", "bluetoothd went away")
                dev["connecting"] = None
        self.cancel_timers(self.disc_timers)
        self._sched = []
        self.agents, self.default_queue = [], []
        self.disc_clients.clear()
        for (p, i) in list(self.regs):
            if p != CTRL_PATH:
                self.unexport(p, i)
        if ADAPTER in self.props:
            self.setp_quiet(ADAPTER, A1, "Discovering", False)

    def clear_all(self):
        for s in list(self.sessions.values()):
            self.session_fail(s, "AuthenticationCanceled", "Authentication Canceled")
        for dev in list(self.devs.values()):
            d = dev["def"]
            d["reappear"] = False
            self.forget(dev)
        self.hidden.clear()
        self.disc_clients.clear()
        self.cancel_timers(self.disc_timers)
        self._sched = []
        if ADAPTER in self.props:
            self.hide(ADAPTER, True)
            del self.props[ADAPTER]
        self.adapter_present = False

    def load(self, sc):
        self.clear_all()
        if self.running and not sc.get("service_running", True):
            self.stop_service()
        self.rfkill = sc.get("rfkill", "none")
        adapter = sc.get("adapter", {})
        self.adapter_present = adapter is not None
        if adapter is not None:
            adapter = dict(adapter)
            if self.rfkill != "none":
                adapter["powered"] = False
            self.props[ADAPTER] = self.adapter_props(adapter)
            if self.rfkill != "none":
                self.props[ADAPTER][A1]["PowerState"] = GLib.Variant("s", "off-blocked")
            self.was_powered = bool(adapter.get("powered", True))
            self.expose(ADAPTER, True)
        for d in sc.get("devices", []):
            d = dict(d)
            d.setdefault("state", "nearby")
            if d["state"] == "nearby" and not d.get("present_at_start"):
                self.hidden.append(d)
            else:
                self.add_device(d)
        if not self.running and sc.get("service_running", True):
            self.start_service()

    # ------------------------------------------------------------------ control interface
    def c_LoadScenario(self, inv, sender, path, text):
        try:
            sc = json.loads(text)
        except ValueError as e:
            raise BzError("org.freedesktop.DBus.Error.InvalidArgs", f"bad scenario JSON: {e}")
        self.load(sc)

    def c_AddDevice(self, inv, sender, path, text):
        try:
            d = json.loads(text)
            d.setdefault("state", "nearby")
            self.add_device(d)
        except (ValueError, KeyError) as e:
            raise BzError("org.freedesktop.DBus.Error.InvalidArgs", f"bad device: {e}")

    def c_RemoveDevice(self, inv, sender, path, addr):
        addr = addr.upper()
        dev = self.devs.get(addr)
        if dev is None:
            self.hidden = [d for d in self.hidden if d["address"].upper() != addr]
            return
        dev["def"]["reappear"] = False
        self.forget(dev)

    def c_SetDeviceProperty(self, inv, sender, path, addr, name, value):
        dev = self.devs.get(addr.upper())
        if dev is None:
            raise BzError("org.freedesktop.DBus.Error.InvalidArgs", f"no device {addr}")
        raw = inv.get_parameters().get_child_value(2).get_variant()
        py = raw.unpack()
        if name == "Connected":
            self.set_connected(dev, bool(py))
        elif name == "Percentage":
            dev["def"]["battery"] = int(py)
            if B1 in self.props[dev["path"]]:
                self.setp(dev["path"], B1, "Percentage", int(py))
        elif name in SIGS[D1]:
            self.setp(dev["path"], D1, name, GLib.Variant(SIGS[D1][name], py))
        else:
            raise BzError("org.freedesktop.DBus.Error.InvalidArgs", f"unknown property {name}")

    def c_SetAdapterPresent(self, inv, sender, path, present):
        if present == self.adapter_present:
            return
        if not present:
            self.disc_clients.clear()
            self.cancel_timers(self.disc_timers)
            self._sched = []
            for s in list(self.sessions.values()):
                self.session_fail(s, "AuthenticationCanceled", "Authentication Canceled")
            for dev in self.devs.values():
                if self.getp(dev["path"], D1, "Connected"):
                    self.set_connected(dev, False)
                self.hide(dev["path"], True)
            self.setp_quiet(ADAPTER, A1, "Discovering", False)
            self.hide(ADAPTER, True)
            self.adapter_present = False
        else:
            if ADAPTER not in self.props:
                self.props[ADAPTER] = self.adapter_props({})
            self.adapter_present = True
            self.expose(ADAPTER, True)
            for dev in self.devs.values():
                self.expose(dev["path"], True)

    def c_SetPowered(self, inv, sender, path, on):
        if not self.adapter_present:
            raise BzError("NotReady", "Resource Not Ready")
        self.set_powered(on, from_client=True)

    def c_SetRfkill(self, inv, sender, path, mode):
        if mode not in ("none", "soft", "hard"):
            raise BzError("org.freedesktop.DBus.Error.InvalidArgs", "rfkill is none, soft or hard")
        self.record(sender, path, CTRL_IFACE, "SetRfkill", [mode], note="Qoopa reads rfkill from /sys/class/rfkill, "
                    "which this mock cannot change; only the adapter PowerState 'off-blocked' is emulated")
        if self.rfkill_root:
            self.write_rfkill(mode)
        self.apply_rfkill(mode)

    # rfkill tree (--rfkill-root DIR): DIR/class/rfkill/rfkillN/{soft,hard}, the layout Qoopa reads with
    # NOCTALIA_RFKILL_ROOT. The shell edits `soft` itself when it unblocks; poll_rfkill follows it.
    def rfkill_entry(self):
        base = os.path.join(self.rfkill_root, "class", "rfkill")
        names = sorted(n for n in os.listdir(base) if n.startswith("rfkill"))
        return os.path.join(base, names[0])

    def write_rfkill(self, mode):
        e = self.rfkill_entry()
        for name, val in (("soft", mode == "soft"), ("hard", mode == "hard")):
            with open(os.path.join(e, name), "w") as f:
                f.write("1\n" if val else "0\n")

    def read_rfkill(self):
        e = self.rfkill_entry()
        flag = lambda n: open(os.path.join(e, n)).read().strip() == "1"  # noqa: E731
        return "hard" if flag("hard") else "soft" if flag("soft") else "none"

    def poll_rfkill(self):
        try:
            mode = self.read_rfkill()
            if mode != self.rfkill:
                self.apply_rfkill(mode)
        except OSError:
            pass
        return True

    def apply_rfkill(self, mode):
        self.rfkill = mode
        if not self.adapter_present:
            return
        if mode == "none":
            if self.getp(ADAPTER, A1, "PowerState") == "off-blocked":
                self.setp(ADAPTER, A1, "PowerState", "off")
                if self.was_powered:
                    self.set_powered(True)
        else:
            if self.getp(ADAPTER, A1, "Powered"):
                self.was_powered = True
            self.power_down("off-blocked")

    def c_SetServiceRunning(self, inv, sender, path, on):
        (self.start_service if on else self.stop_service)()

    def c_GetCallLog(self, inv, sender, path):
        return json.dumps(self.log)

    def c_ClearCallLog(self, inv, sender, path):
        self.log.clear()
        if self.log_file:
            self.log_file.truncate(0)

    def c_GetAgents(self, inv, sender, path):
        return json.dumps([dict(a, default=bool(self.default_queue) and self.default_queue[0] == (a["sender"], a["path"])) for a in self.agents])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--address", required=True)
    ap.add_argument("--scenario")
    ap.add_argument("--log")
    ap.add_argument("--agent-timeout", type=float, default=60.0)
    ap.add_argument("--rfkill-root", help="fake rfkill tree (the bed's NOCTALIA_RFKILL_ROOT); SetRfkill writes it")
    a = ap.parse_args()
    testguard_check.guard()
    if a.rfkill_root and not Path(a.rfkill_root).resolve().is_relative_to(Path(os.environ["HYPRBRO_TEST_RUNTIME"]).resolve()):
        sys.exit("fake-bluez: refusing: expected a private radio tree in the guarded runtime")
    refuse_unless_private(a.address)
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    conn.set_exit_on_close(False)
    conn.connect("closed", lambda *_: loop.quit())

    def request(name):
        return conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                              GLib.Variant("(su)", (name, 4)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
    if request(CTRL) != 1:
        sys.exit(f"fake-bluez: {CTRL} is already owned on this bus")
    owner = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                           GLib.Variant("(s)", (BLUEZ,)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
    if owner:
        sys.exit(f"fake-bluez: refusing: {BLUEZ} already has an owner on this bus (is this the real system bus?)")
    m = Mock(conn, loop, a.log, a.agent_timeout, os.path.realpath(a.rfkill_root) if a.rfkill_root else None)
    if m.rfkill_root:
        GLib.timeout_add(300, m.poll_rfkill)
    m.running = False
    m.export(CTRL_PATH, CTRL_IFACE)
    sc = {}
    if a.scenario:
        with open(a.scenario) as f:
            sc = json.load(f)
    m.load(sc)
    print("ready", flush=True)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
