"""Private UPower and login1 services for the Zone watcher."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from configparser import ConfigParser
from pathlib import Path
import os
import subprocess
import sys
import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

policy = ConfigParser()
policy.read(Path(__file__).resolve().parents[2] / "peaceout/root/bros-lid.conf")
assert policy["Login"]["HandleLidSwitch"] == "suspend"
assert policy["Login"]["HandleLidSwitchExternalPower"] == "ignore"
assert policy["Login"]["HandleLidSwitchDocked"] == "ignore"
assert policy["Login"].getboolean("LidSwitchIgnoreInhibited")

DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
power = "org.freedesktop.UPower"
props = "org.freedesktop.DBus.Properties"


class Power(dbus.service.Object):
    state = {"LidIsClosed": False, "OnBattery": False}

    @dbus.service.method(props, in_signature="ss", out_signature="v")
    def Get(self, interface, key):
        assert interface == power
        return dbus.Boolean(self.state[key])

    @dbus.service.signal(props, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changes, invalidated):
        pass

    @dbus.service.method("test.Zone", in_signature="bb")
    def Set(self, closed, battery):
        new = dict(LidIsClosed=closed, OnBattery=battery)
        changes = {k: v for k, v in new.items() if self.state[k] != v}
        self.state = new
        self.PropertiesChanged(power, changes, [])


class Login(dbus.service.Object):
    reads = suspends = 0

    @dbus.service.method(props, in_signature="ss", out_signature="v")
    def Get(self, interface, key):
        assert interface == "org.freedesktop.login1.Manager" and key == "BlockInhibited"
        self.reads += 1
        return "sleep" if self.reads == 1 else ""

    @dbus.service.method("org.freedesktop.login1.Manager", out_signature="a(ssssuu)")
    def ListInhibitors(self):
        return [("sleep", "T3 Code", "Agents are working", "block", dbus.UInt32(os.getuid()), dbus.UInt32(1)),
                ("sleep", "UPower", "Pause device polling", "delay", dbus.UInt32(0), dbus.UInt32(1))]

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="b")
    def Suspend(self, interactive):
        self.suspends += 1


up = Power(dbus.service.BusName(power, bus), "/org/freedesktop/UPower")
login = Login(dbus.service.BusName("org.freedesktop.login1", bus), "/org/freedesktop/login1")
loop = GLib.MainLoop()
child = subprocess.Popen([sys.argv[1]], env=dict(os.environ, BRO_ON_AC="1", ZONE_TEST="1",
                                               DBUS_SYSTEM_BUS_ADDRESS=os.environ["DBUS_SESSION_BUS_ADDRESS"]))


def finished(pid, status):
    child.returncode = os.waitstatus_to_exitcode(status)
    loop.quit()


GLib.child_watch_add(GLib.PRIORITY_DEFAULT, child.pid, finished)
loop.run()
assert child.returncode == 0 and login.reads == 2 and login.suspends == 1
print("PASS lid edges, power changes, dock, idle, late and failed lock, logind read only")
