"""Self-test for fake-bluez.py: a private bus, the mock on it, and a Gio client that acts like Qoopa.

    tools/testguard run python3 -IB topshelf/test/fake-bluez-test.py        (about 30 s)
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from gi.repository import Gio, GLib

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures" / "bluetooth"
BZ, CT, CP, CI = "org.bluez", "com.bros.MockBluez", "/com/bros/MockBluez", "com.bros.MockBluez1"
AD = "/org/bluez/hci0"
FLAGS = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
fails = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def pump(cond, timeout=6.0):
    ctx, end = GLib.MainContext.default(), time.time() + timeout
    while not cond():
        if time.time() > end:
            return False
        ctx.iteration(False)
        time.sleep(0.004)
    return True


def connect(addr):
    c = Gio.DBusConnection.new_for_address_sync(addr, FLAGS, None, None)
    c.set_exit_on_close(False)
    return c


def acall(c, dest, path, iface, method, args=None, sig=None):
    """Start a call; returns a dict that fills in with ok/err when the reply arrives."""
    box = {"done": False}

    def fin(conn, res, _):
        try:
            box["ok"] = conn.call_finish(res).unpack()
        except GLib.Error as e:
            box["err"] = Gio.DBusError.get_remote_error(e) or e.message
            m = e.message
            box["msg"] = m.split(": ", 1)[1] if m.startswith("GDBus.Error:") else m
        box["done"] = True
        box["t"] = time.time()
    c.call(dest, path, iface, method, GLib.Variant(sig, args) if sig else None, None, Gio.DBusCallFlags.NONE,
           30000, None, fin, None)
    box["t0"] = time.time()
    return box


def call(c, dest, path, iface, method, args=None, sig=None, timeout=15.0):
    b = acall(c, dest, path, iface, method, args, sig)
    if not pump(lambda: b["done"], timeout):
        b["err"], b["msg"] = "TIMEOUT", ""
    return b


def ctl(c, method, args=None, sig=None):
    b = call(c, CT, CP, CI, method, args, sig)
    assert "err" not in b, f"control {method}: {b}"
    return b["ok"]


def managed(c):
    b = call(c, BZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
    return b["ok"][0] if "ok" in b else None


def prop(c, path, iface, name):
    b = call(c, BZ, path, "org.freedesktop.DBus.Properties", "Get", (iface, name), "(ss)")
    return b["ok"][0] if "ok" in b else None


def setprop(c, path, iface, name, sig, val):
    return call(c, BZ, path, "org.freedesktop.DBus.Properties", "Set", (iface, name, GLib.Variant(sig, val)), "(ssv)")


def dpath(n):
    return f"{AD}/dev_00_1B_DC_0F_00_{n:02X}"


def has_owner(c, name):
    return call(c, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                (name,), "(s)")["ok"][0]


# a Python port of Qoopa's classifyIcon/classifyClass (bluetooth_service.cpp): the fixture's kinds must survive them
def qoopa_kind(props):
    icon = props.get("Icon", "")
    by_icon = {"audio-headset": "headset", "audio-headphones": "headphones", "audio-card": "speaker",
               "audio-speakers": "speaker", "input-mouse": "mouse", "input-keyboard": "keyboard",
               "input-gaming": "gamepad", "phone": "phone", "computer": "computer", "video-display": "tv"}
    if icon in by_icon:
        return by_icon[icon]
    cod = props.get("Class")
    if cod is None:
        return "unknown"
    major, minor = (cod >> 8) & 0x1F, (cod >> 2) & 0x3F
    if major == 1:
        return "computer"
    if major == 2:
        return "phone"
    if major == 4:
        return {1: "headset", 2: "headset", 6: "headphones", 5: "speaker", 7: "speaker", 4: "microphone",
                10: "tv", 11: "tv"}.get(minor, "headphones")
    if major == 5:
        return {1: "keyboard", 2: "mouse"}.get(minor & 15, "unknown")
    return {7: "watch", 8: "gamepad"}.get(major, "unknown")


class Agent:
    XML = """<node><interface name="org.bluez.Agent1">
 <method name="Release"/><method name="Cancel"/>
 <method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
 <method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
 <method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
 <method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
 <method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
 <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
 <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""

    def __init__(self, conn, path="/test/agent"):
        self.conn, self.path, self.calls, self.mode, self.held = conn, path, [], {}, []
        self.pin, self.passkey = "0000", 123456
        conn.register_object(path, Gio.DBusNodeInfo.new_for_xml(self.XML).interfaces[0], self.on_call, None, None)

    def on_call(self, conn, sender, path, iface, method, params, inv):
        args = params.unpack()
        self.calls.append((method, args))
        mode = self.mode.get(method, "accept")
        if method in ("Cancel", "Release", "DisplayPasskey"):
            inv.return_value(None)
            return
        if mode == "never":
            self.held.append(inv)
        elif mode == "reject":
            inv.return_dbus_error("org.bluez.Error.Rejected", "rejected")
        elif mode == "cancel":
            inv.return_dbus_error("org.bluez.Error.Canceled", "canceled")
        elif method == "RequestPinCode":
            inv.return_value(GLib.Variant("(s)", (self.pin,)))
        elif method == "RequestPasskey":
            inv.return_value(GLib.Variant("(u)", (self.passkey,)))
        else:
            inv.return_value(None)

    def names(self):
        return [m for m, _ in self.calls]


def main():
    base = Path(tempfile.mkdtemp(prefix="fbz.", dir=os.environ["XDG_RUNTIME_DIR"]))
    sock, logf = base / "bus", base / "calls.jsonl"
    conf = base / "bus.conf"
    conf.write_text(f"""<busconfig><type>session</type><listen>unix:path={sock}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>""")
    addr = f"unix:path={sock}"
    procs = []
    try:
        # 0. refusals happen before anything connects
        for bad in ("unix:path=/run/dbus/system_bus_socket", f"unix:path=/run/user/{os.getuid()}/bus",
                    "unix:path=/var/run/dbus/system_bus_socket", "tcp:host=localhost,port=1"):
            r = subprocess.run([sys.executable, "-IB", str(HERE / "fake-bluez.py"), "--address", bad],
                               capture_output=True, text=True, timeout=10)
            check(r.returncode != 0 and "refusing" in r.stderr, f"refuses {bad}")
        env = {k: v for k, v in os.environ.items() if k != "DBUS_SYSTEM_BUS_ADDRESS"}
        procs.append(subprocess.Popen(["dbus-daemon", "--config-file", str(conf), "--nofork"], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)
        rk = base / "rfkill" / "class" / "rfkill" / "rfkill0"
        rk.mkdir(parents=True)
        for n, v in (("index", "0"), ("type", "bluetooth"), ("soft", "0"), ("hard", "0")):
            (rk / n).write_text(v + "\n")
        fb = subprocess.Popen([sys.executable, "-IB", str(HERE / "fake-bluez.py"), "--address", addr, "--scenario",
                               str(FIX / "prompts.json"), "--log", str(logf), "--agent-timeout", "2",
                               "--rfkill-root", str(base / "rfkill")],
                              stdout=subprocess.PIPE, text=True, env=env)
        procs.append(fb)
        check(fb.stdout.readline().strip() == "ready", "fake-bluez prints ready")
        # a second fake-bluez on the same bus must refuse (org.bluez / control name already owned)
        r2 = subprocess.run([sys.executable, "-IB", str(HERE / "fake-bluez.py"), "--address", addr],
                            capture_output=True, text=True, timeout=10, env=env)
        check(r2.returncode != 0, "a second mock on a bus that already has org.bluez refuses")

        c = connect(addr)
        agent = Agent(c)
        check(has_owner(c, BZ), "org.bluez is owned")
        objs = managed(c)
        check(AD in objs and "org.bluez.Adapter1" in objs[AD] and len(objs) == 1, "GetManagedObjects: adapter only before a scan")
        check(prop(c, AD, "org.bluez.Adapter1", "Powered") is True, "adapter Powered")

        # agent registration
        check("err" not in call(c, BZ, "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", (agent.path, "KeyboardDisplay"), "(os)"), "RegisterAgent")
        check("err" not in call(c, BZ, "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", (agent.path,), "(o)"), "RequestDefaultAgent")
        ag = json.loads(ctl(c, "GetAgents")[0])
        check(len(ag) == 1 and ag[0]["default"] and ag[0]["capability"] == "KeyboardDisplay", "GetAgents shows the default agent")

        # signals as Qoopa subscribes to them
        added, removed, changed = [], [], []
        c.signal_subscribe(BZ, "org.freedesktop.DBus.ObjectManager", "InterfacesAdded", "/", None, 0, lambda *a: added.append(a[5].unpack()))
        c.signal_subscribe(BZ, "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved", "/", None, 0, lambda *a: removed.append(a[5].unpack()))
        c.signal_subscribe(BZ, "org.freedesktop.DBus.Properties", "PropertiesChanged", None, None, 0, lambda *a: changed.append((a[2], a[5].unpack())))

        # discovery
        check("err" not in call(c, BZ, AD, "org.bluez.Adapter1", "StartDiscovery"), "StartDiscovery")
        check(prop(c, AD, "org.bluez.Adapter1", "Discovering") is True, "Discovering true")
        check(pump(lambda: len(added) >= 8, 8), "prompts.json: eight nearby devices appear over time")
        wanted = {d["address"]: d for d in json.load(open(FIX / "prompts.json"))["devices"]}
        for p, ifs in [(x[0], x[1]) for x in added]:
            pr = {k: v for k, v in ifs["org.bluez.Device1"].items()}
            d = wanted[pr["Address"]]
            exp = {"earbuds": "headset"}.get(d["kind"], d["kind"])
            check(qoopa_kind(pr) == exp, f"{d['name']}: kind {d['kind']} classifies as {exp} in Qoopa")

        def pair(n, **modes):
            agent.mode = {"Cancel": "accept", **modes}
            mark = len(agent.calls)
            t = time.time()
            r = call(c, BZ, dpath(n), "org.bluez.Device1", "Pair")
            return r, agent.calls[mark:], time.time() - t

        r, calls, _ = pair(0x10)
        check("err" not in r and calls and calls[0][0] == "RequestConfirmation" and calls[0][1] == (dpath(0x10), 123456), "confirm: accepted, agent got RequestConfirmation(o,u)")
        check(prop(c, dpath(0x10), "org.bluez.Device1", "Paired") is True and prop(c, dpath(0x10), "org.bluez.Device1", "Bonded") is True, "confirm: Paired and Bonded")
        r, calls, _ = pair(0x11, RequestAuthorization="reject")
        check(r.get("err") == "org.bluez.Error.AuthenticationRejected" and calls[0][0] == "RequestAuthorization", "authorize: rejected -> AuthenticationRejected")
        check(prop(c, dpath(0x11), "org.bluez.Device1", "Paired") is False, "authorize: not paired after reject")
        r, calls, _ = pair(0x12)
        check("err" not in r and calls[0][0] == "RequestPasskey", "passkey-entry: typed code accepted")
        agent.passkey = 111111
        r, calls, _ = pair(0x12 + 0)  # already paired now
        check(r.get("err") == "org.bluez.Error.AlreadyExists", "pairing a paired device -> AlreadyExists")
        agent.passkey = 123456
        r, calls, _ = pair(0x13, RequestPinCode="cancel")
        check(r.get("err") == "org.bluez.Error.AuthenticationCanceled" and calls[0][0] == "RequestPinCode", "pin-entry: canceled -> AuthenticationCanceled")
        agent.pin = "9999"
        r, calls, _ = pair(0x13)
        check(r.get("err") == "org.bluez.Error.AuthenticationFailed", "pin-entry: wrong PIN -> AuthenticationFailed")
        agent.pin = "0000"
        r, calls, _ = pair(0x13)
        check("err" not in r, "pin-entry: right PIN pairs after earlier failures (new request works)")
        r, calls, _ = pair(0x14)
        ents = [a[2] for m, a in calls if m == "DisplayPasskey"]
        check("err" not in r and ents == list(range(7)) and calls[0][1][1] == 123456, "display-passkey: DisplayPasskey with entered 0..6, then paired")
        r, calls, _ = pair(0x15)
        check("err" not in r and calls[0][0] == "DisplayPinCode" and calls[0][1][1] == "0000", "display-pin: DisplayPinCode then paired")
        r, calls, _ = pair(0x20)
        check("err" not in r and calls == [], "just-works: paired with no agent call")

        # an agent that never answers: Agent1.Cancel after --agent-timeout, AuthenticationTimeout
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:41", "name": "Silent Wait", "kind": "speaker", "pairing": "confirm"}),), "(s)")
        r, calls, dt = pair(0x41, RequestConfirmation="never")
        check(r.get("err") == "org.bluez.Error.AuthenticationTimeout" and 1.8 < dt < 4.5, f"never answered: AuthenticationTimeout after {dt:.1f}s (timeout 2s)")
        check(calls[-1][0] == "Cancel", "never answered: BlueZ called Agent1.Cancel")
        # CancelPairing while a request is open
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:42", "name": "Cancel Me", "kind": "speaker", "pairing": "confirm"}),), "(s)")
        agent.mode = {"RequestConfirmation": "never"}
        mark = len(agent.calls)
        pb = acall(c, BZ, dpath(0x42), "org.bluez.Device1", "Pair")
        check(pump(lambda: len(agent.calls) > mark, 3), "pending Pair has asked the agent")
        cp = call(c, BZ, dpath(0x42), "org.bluez.Device1", "CancelPairing")
        pump(lambda: pb["done"], 3)
        check("err" not in cp and pb.get("err") == "org.bluez.Error.AuthenticationCanceled" and agent.names()[-1] == "Cancel", "CancelPairing: Pair fails AuthenticationCanceled and the agent is canceled")
        agent.mode = {}

        # BlueZ 5.88 agent.c: Agent1.Cancel only follows RequestConfirmation/RequestAuthorization/AuthorizeService
        for n, kind, meth in ((0x45, "pin-entry", "RequestPinCode"), (0x46, "passkey-entry", "RequestPasskey"),
                              (0x47, "display-pin", "DisplayPinCode")):
            ctl(c, "AddDevice", (json.dumps({"address": f"00:1B:DC:0F:00:{n:02X}", "name": kind, "kind": "keyboard",
                                             "pairing": kind}),), "(s)")
            r, calls, dt = pair(n, **{meth: "never"})
            want = meth != "DisplayPinCode"
            check(r.get("err") == "org.bluez.Error.AuthenticationTimeout" and 1.8 < dt < 4.5, f"{kind}: no answer in 2 s -> AuthenticationTimeout")
            check("Cancel" not in [m for m, _ in calls] and calls[0][0] == meth, f"{kind}: no Agent1.Cancel after {meth} times out")
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:48", "name": "auth", "kind": "speaker", "pairing": "authorize"}),), "(s)")
        r, calls, dt = pair(0x48, RequestAuthorization="never")
        check(r.get("err") == "org.bluez.Error.AuthenticationTimeout" and calls[-1][0] == "Cancel", "RequestAuthorization timeout: Agent1.Cancel sent")
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:49", "name": "svc", "kind": "keyboard", "pairing": "authorize-service"}),), "(s)")
        r, calls, dt = pair(0x49, AuthorizeService="never")
        check(r.get("err") == "org.bluez.Error.AuthenticationTimeout" and calls[-1][0] == "Cancel", "AuthorizeService timeout: Agent1.Cancel sent")
        agent.mode = {}

        # default-agent queue
        def agents_now():
            return {(a["sender"], a["path"]): a["default"] for a in json.loads(ctl(c, "GetAgents")[0])}
        c3 = connect(addr)
        agent_b = Agent(c3, "/test/agentb")
        ka, kb = (c.get_unique_name(), agent.path), (c3.get_unique_name(), agent_b.path)
        call(c3, BZ, "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", (agent_b.path, "DisplayYesNo"), "(os)")
        check(agents_now() == {ka: True, kb: False}, "RegisterAgent alone does not take the default when one exists")
        call(c3, BZ, "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", (agent_b.path,), "(o)")
        check(agents_now() == {ka: False, kb: True}, "RequestDefaultAgent moves the caller to the head")
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:4A", "name": "q1", "kind": "speaker", "pairing": "confirm"}),), "(s)")
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:4B", "name": "q2", "kind": "speaker", "pairing": "confirm"}),), "(s)")
        mark_a, mark_b = len(agent.calls), len(agent_b.calls)
        check("err" not in call(c, BZ, dpath(0x4A), "org.bluez.Device1", "Pair") and len(agent.calls) == mark_a + 1 and len(agent_b.calls) == mark_b, "Pair uses the caller's own registered agent, not the default")
        c4 = connect(addr)   # no agent of its own
        mark_a, mark_b = len(agent.calls), len(agent_b.calls)
        check("err" not in call(c4, BZ, dpath(0x4B), "org.bluez.Device1", "Pair") and len(agent_b.calls) == mark_b + 1 and len(agent.calls) == mark_a, "a caller without an agent gets the default one")
        c4.close_sync(None)
        call(c3, BZ, "/org/bluez", "org.bluez.AgentManager1", "UnregisterAgent", (agent_b.path,), "(o)")
        check(agents_now() == {ka: True} and "Release" not in agent_b.names(), "UnregisterAgent of the head: the previous default returns, no Release sent")
        call(c3, BZ, "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", (agent_b.path, "DisplayYesNo"), "(os)")
        call(c3, BZ, "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", (agent_b.path,), "(o)")
        c3.close_sync(None)
        check(pump(lambda: agents_now() == {ka: True}, 3), "the head's owner leaves the bus: the previous default returns")

        # connect / disconnect
        check("err" not in call(c, BZ, dpath(0x10), "org.bluez.Device1", "Connect") and prop(c, dpath(0x10), "org.bluez.Device1", "Connected") is True, "Connect succeeds, Connected true")
        check(call(c, BZ, dpath(0x10), "org.bluez.Device1", "Connect").get("err") == "org.bluez.Error.AlreadyConnected", "Connect twice -> AlreadyConnected")
        check("err" not in call(c, BZ, dpath(0x10), "org.bluez.Device1", "Disconnect") and prop(c, dpath(0x10), "org.bluez.Device1", "Connected") is False, "Disconnect works")
        check(call(c, BZ, dpath(0x10), "org.bluez.Device1", "Disconnect").get("err") == "org.bluez.Error.NotConnected", "Disconnect when not connected -> NotConnected")
        check("err" not in pair(0x21)[0], "pair the unsupported device")
        r = call(c, BZ, dpath(0x21), "org.bluez.Device1", "Connect")
        check(r.get("err") == "org.bluez.Error.NotAvailable" and r.get("msg") == "br-connection-profile-unavailable", "unsupported device: NotAvailable br-connection-profile-unavailable")
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:43", "name": "Sleeping Pad", "kind": "gamepad", "state": "remembered", "connect": "fail", "connect_ms": 100}),), "(s)")
        r = call(c, BZ, dpath(0x43), "org.bluez.Device1", "Connect")
        check(r.get("err") == "org.bluez.Error.Failed" and r.get("msg") == "Page Timeout", "failing device: Failed 'Page Timeout'")

        # battery
        del added[:], removed[:]
        ctl(c, "AddDevice", (json.dumps({"address": "00:1B:DC:0F:00:44", "name": "Batt Pad", "kind": "gamepad", "state": "connected", "battery": 82}),), "(s)")
        o = managed(c)[dpath(0x44)]
        check(o["org.bluez.Battery1"]["Percentage"] == 82 and o["org.bluez.Device1"]["Connected"] is True, "connected gamepad has Battery1 Percentage 82")
        check("org.bluez.Battery1" not in managed(c)[dpath(0x20)], "devices without a battery have no Battery1")
        call(c, BZ, dpath(0x44), "org.bluez.Device1", "Disconnect")
        check(any(dpath(0x44) == x[0] and "org.bluez.Battery1" in x[1] for x in removed), "disconnect removes Battery1 (InterfacesRemoved)")
        ctl(c, "SetDeviceProperty", ("00:1B:DC:0F:00:44", "Connected", GLib.Variant("b", True)), "(ssv)")
        check(managed(c)[dpath(0x44)]["org.bluez.Battery1"]["Percentage"] == 82, "SetDeviceProperty Connected brings the battery back")

        # trusted, remove
        check("err" not in setprop(c, dpath(0x20), "org.bluez.Device1", "Trusted", "b", True) and prop(c, dpath(0x20), "org.bluez.Device1", "Trusted") is True, "Set Trusted")
        check("err" not in call(c, BZ, AD, "org.bluez.Adapter1", "RemoveDevice", (dpath(0x20),), "(o)") and any(x[0] == dpath(0x20) for x in removed), "RemoveDevice emits InterfacesRemoved")
        check(call(c, BZ, AD, "org.bluez.Adapter1", "RemoveDevice", (dpath(0x20),), "(o)").get("err") == "org.bluez.Error.DoesNotExist", "RemoveDevice twice -> DoesNotExist")

        # stop discovery, and per-client discovery
        check("err" not in call(c, BZ, AD, "org.bluez.Adapter1", "StopDiscovery") and prop(c, AD, "org.bluez.Adapter1", "Discovering") is False, "StopDiscovery -> Discovering false")
        check(call(c, BZ, AD, "org.bluez.Adapter1", "StopDiscovery").get("err") == "org.bluez.Error.Failed", "StopDiscovery without a scan -> Failed")
        c2 = connect(addr)
        call(c2, BZ, AD, "org.bluez.Adapter1", "StartDiscovery")
        check(prop(c, AD, "org.bluez.Adapter1", "Discovering") is True, "second client's scan shows Discovering")
        c2.close_sync(None)
        check(pump(lambda: prop(c, AD, "org.bluez.Adapter1", "Discovering") is False, 3), "the scanning client leaves the bus: discovery stops")

        # rfkill, through the fake tree Qoopa reads with NOCTALIA_RFKILL_ROOT
        rd = lambda n: (rk / n).read_text().strip()  # noqa: E731
        ctl(c, "SetRfkill", ("soft",), "(s)")
        check(rd("soft") == "1" and rd("hard") == "0", "SetRfkill soft writes soft=1 hard=0 into the tree")
        check(prop(c, AD, "org.bluez.Adapter1", "Powered") is False and prop(c, AD, "org.bluez.Adapter1", "PowerState") == "off-blocked", "soft block: Powered false, PowerState off-blocked")
        check("err" in setprop(c, AD, "org.bluez.Adapter1", "Powered", "b", True), "soft block: Powered=true fails until the shell unblocks")
        (rk / "soft").write_text("0\n")   # what Qoopa does when it unblocks
        check(pump(lambda: prop(c, AD, "org.bluez.Adapter1", "PowerState") == "on" and prop(c, AD, "org.bluez.Adapter1", "Powered") is True, 3), "the shell clears soft in the tree: adapter follows and powers back on")
        ctl(c, "SetRfkill", ("hard",), "(s)")
        check(rd("hard") == "1" and prop(c, AD, "org.bluez.Adapter1", "PowerState") == "off-blocked", "SetRfkill hard writes hard=1, off-blocked")
        (rk / "soft").write_text("0\n")
        time.sleep(0.8)
        check("err" in setprop(c, AD, "org.bluez.Adapter1", "Powered", "b", True) and prop(c, AD, "org.bluez.Adapter1", "Powered") is False, "hard block: Powered=true fails whatever soft says")
        ctl(c, "SetRfkill", ("none",), "(s)")
        check(rd("soft") == "0" and rd("hard") == "0" and pump(lambda: prop(c, AD, "org.bluez.Adapter1", "Powered") is True, 3), "rfkill cleared: tree zeroed, adapter back on")

        # three-groups: names arriving later, power, adapter, service
        ctl(c, "LoadScenario", (open(FIX / "three-groups.json").read(),), "(s)")
        o = managed(c)
        devs = {p: i["org.bluez.Device1"] for p, i in o.items() if "org.bluez.Device1" in i}
        check(len(devs) == 4, "three-groups: two connected + two remembered at start")
        check(sum(1 for d in devs.values() if d["Connected"]) == 2 and sum(1 for d in devs.values() if d["Paired"] and not d["Connected"]) == 2, "three-groups: groups are 2 connected, 2 remembered")
        check(o[dpath(1)]["org.bluez.Battery1"]["Percentage"] == 82 and "org.bluez.Battery1" not in o[dpath(2)], "three-groups: Xbox has 82 percent, headphones none")
        for p, d in devs.items():
            check(qoopa_kind(d) in ("gamepad", "headphones", "keyboard"), f"three-groups: {d['Alias']} classifies as {qoopa_kind(d)}")
        del added[:], changed[:]
        call(c, BZ, AD, "org.bluez.Adapter1", "StartDiscovery")
        check(pump(lambda: len(added) >= 3, 8), "three-groups: three nearby devices appear")
        ad = {x[0]: x[1]["org.bluez.Device1"] for x in added}
        check("Name" not in ad[dpath(5)] and ad[dpath(5)]["Alias"] == "00-1B-DC-0F-00-05", "8BitDo appears without Name, Alias is the address")
        check("Name" in ad[dpath(6)], "JBL Flip 6 appears with its Name")
        check(pump(lambda: any(p == dpath(5) and "Name" in v[1] for p, v in changed) and any(p == dpath(5) and "Alias" in v[1] for p, v in changed), 5), "8BitDo gains Name and Alias (PropertiesChanged)")
        check(prop(c, dpath(7), "org.bluez.Device1", "Alias") == "00-1B-DC-0F-00-07" and "Name" not in managed(c)[dpath(7)]["org.bluez.Device1"], "the unnamed device never gets a name")
        # power off
        check("err" not in setprop(c, AD, "org.bluez.Adapter1", "Powered", "b", False), "Set Powered false")
        o = managed(c)
        check(not any(i["org.bluez.Device1"]["Connected"] for i in o.values() if "org.bluez.Device1" in i) and not any("org.bluez.Battery1" in i for i in o.values()), "power off disconnects everything")
        check(prop(c, AD, "org.bluez.Adapter1", "Discovering") is False, "power off stops discovery")
        check(call(c, BZ, AD, "org.bluez.Adapter1", "StartDiscovery").get("err") == "org.bluez.Error.NotReady", "StartDiscovery while off -> NotReady")
        check(call(c, BZ, dpath(3), "org.bluez.Device1", "Connect").get("err") == "org.bluez.Error.NotReady", "Connect while off -> NotReady")
        ctl(c, "SetPowered", (True,), "(b)")
        # adapter gone and back
        del removed[:]
        ctl(c, "SetAdapterPresent", (False,), "(b)")
        check(managed(c) == {} and any(x[0] == AD for x in removed), "adapter removed: no objects, InterfacesRemoved for the adapter")
        ctl(c, "SetAdapterPresent", (True,), "(b)")
        check(AD in managed(c) and len(managed(c)) >= 5, "adapter back with its devices")
        # empty scan / no adapter / radio off scenarios load
        ctl(c, "LoadScenario", (open(FIX / "empty-scan.json").read(),), "(s)")
        n0 = len(managed(c))
        call(c, BZ, AD, "org.bluez.Adapter1", "StartDiscovery")
        time.sleep(3.5)
        check(len(managed(c)) == n0 and n0 == 5, "empty-scan: nothing appears during a scan")
        ctl(c, "LoadScenario", (open(FIX / "no-adapter.json").read(),), "(s)")
        check(managed(c) == {}, "no-adapter: GetManagedObjects is empty (service still up)")
        ctl(c, "LoadScenario", (open(FIX / "radio-off.json").read(),), "(s)")
        o = managed(c)
        check(o[AD]["org.bluez.Adapter1"]["Powered"] is False and len(o) == 3, "radio-off: adapter off, two remembered devices")
        ctl(c, "LoadScenario", (open(FIX / "long-names.json").read(),), "(s)")
        check(len(managed(c)) == 5, "long-names: loads")
        # service down and up
        ctl(c, "LoadScenario", (open(FIX / "three-groups.json").read(),), "(s)")
        ctl(c, "SetServiceRunning", (False,), "(b)")
        check(not has_owner(c, BZ) and has_owner(c, CT), "service down: org.bluez released, control stays")
        check("err" in call(c, BZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"), "service down: calls fail")
        ctl(c, "SetServiceRunning", (True,), "(b)")
        check(has_owner(c, BZ) and len(managed(c)) == 5, "service up again: objects are back")
        check(json.loads(ctl(c, "GetAgents")[0]) == [], "service restart forgets agents (as bluetoothd does)")
        ctl(c, "LoadScenario", (open(FIX / "service-down.json").read(),), "(s)")
        check(not has_owner(c, BZ), "service-down.json: org.bluez has no owner")
        ctl(c, "SetServiceRunning", (True,), "(b)")
        check(has_owner(c, BZ), "service-down.json then up")
        ctl(c, "LoadScenario", (open(FIX / "three-groups.json").read(),), "(s)")

        # call log
        log = json.loads(ctl(c, "GetCallLog")[0])
        mem_pairs = [e for e in log if e["method"] == "Pair" and e["dir"] == "in"]
        file_lines = [json.loads(x) for x in logf.read_text().splitlines()]
        check(len(mem_pairs) >= 10 and all({"t", "sender", "path", "iface", "method", "args"} <= set(e) for e in log), "call log: Pair calls recorded with sender, path, iface, method, args")
        check(len(file_lines) == len(log), "call log: file and GetCallLog agree")
        check(any(e["dir"] == "out" and e["method"] == "Cancel" for e in log), "call log: records Agent1.Cancel")
        check(any(e["iface"] == "org.freedesktop.DBus.Properties" and e["method"] == "Set" for e in log), "call log: records property writes")
        ctl(c, "ClearCallLog")
        check(json.loads(ctl(c, "GetCallLog")[0]) == [] and logf.read_text() == "", "ClearCallLog empties both")
    finally:
        for p in procs[::-1]:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        shutil.rmtree(base, ignore_errors=True)   # our own mkdtemp folder
    print(f"\n{'FAIL' if fails else 'PASS'}: {len(fails)} failed" if fails else "\nPASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
