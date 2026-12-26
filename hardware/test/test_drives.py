"""Ejecting a USB drive against a stand-in UDisks on its own bus. No real drive or system bus is reachable."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

from gi.repository import Gio, GLib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hardware.lib import drives  # noqa: E402

U = drives.NAME
XML = "<node>" + "".join(f'<interface name="{name}">' + "".join(
    f'<method name="{m}"><arg type="a{{sv}}" direction="in"/></method>' for m in methods) + "</interface>"
    for name, methods in ((drives.DRIVE, ("Eject", "PowerOff")), (drives.FILES, ("Unmount",)),
                          (drives.CRYPT, ("Lock",)))) + """
<interface name="org.freedesktop.DBus.ObjectManager"><method name="GetManagedObjects">
<arg type="a{oa{sa{sv}}}" direction="out"/></method></interface></node>"""


def raw(text):
    return GLib.Variant("ay", text.encode() + b"\0")


def stick(name, number="b", *, label="SANDISK", mounts=("/run/media/me/SANDISK",), media=True, power=True, size=16 * 10**9, bus="usb"):
    drive = f"{drives.TOP}/drives/{name}"
    return {
        drive: {drives.DRIVE: dict(Vendor="SanDisk", Model="Ultra", Size=GLib.Variant("t", size), ConnectionBus=bus, Optical=False,
                                   Removable=bus == "usb", MediaRemovable=media, CanPowerOff=power)},
        f"{drives.TOP}/block_devices/sd{number}": {drives.BLOCK: dict(Device=raw(f"/dev/sd{number}"), IdLabel="", HintIgnore=False,
            Drive=GLib.Variant("o", drive), CryptoBackingDevice=GLib.Variant("o", "/"))},
        f"{drives.TOP}/block_devices/sd{number}1": {
            drives.BLOCK: dict(Device=raw(f"/dev/sd{number}1"), IdLabel=label, HintIgnore=False,
                               Drive=GLib.Variant("o", drive), CryptoBackingDevice=GLib.Variant("o", "/")),
            drives.FILES: dict(MountPoints=GLib.Variant("aay", [m.encode() + b"\0" for m in mounts]))}}


def variant(value):
    return value if isinstance(value, GLib.Variant) else GLib.Variant("b" if isinstance(value, bool) else "s", value)


class Drives(unittest.TestCase):
    def setUp(self):
        self.bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        self.bus.up()
        self.addCleanup(self.bus.down)
        self.address = self.bus.get_bus_address()
        self.calls, self.error, self.objects = [], {}, {}
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        service = Gio.DBusConnection.new_for_address_sync(self.address, flags, None, None)
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        tree = {i.name: i for i in info.interfaces}
        service.register_object(drives.TOP, tree["org.freedesktop.DBus.ObjectManager"], self.answer, None, None)
        self.service, self.tree = service, tree
        service.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                          GLib.Variant("(su)", (U, 0)), None, 0, -1, None)
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.proc = Path(box.name)

    def plug(self, *sticks):
        for objects in sticks:
            for path, item in objects.items():
                self.objects[path] = item
                for name in item:
                    if name in self.tree:
                        self.service.register_object(path, self.tree[name], self.answer, None, None)

    def answer(self, _, sender, path, interface, method, args, invocation):
        if method == "GetManagedObjects":
            whole = {p: {i: {k: variant(v) for k, v in fields.items()} for i, fields in item.items()} for p, item in self.objects.items()}
            return invocation.return_value(GLib.Variant("(a{oa{sa{sv}}})", (whole,)))
        self.calls.append((path.rsplit("/", 1)[1], method))
        if error := self.error.get(method):
            return invocation.return_dbus_error(f"{U}.Error.{error}", "no")
        if method == "Unmount":
            self.objects[path][drives.FILES]["MountPoints"] = GLib.Variant("aay", [])
        invocation.return_value(None)

    def eject(self, *words, command=(ROOT / "core/libexec/bro-eject",)):
        """The real command, while this process answers as UDisks."""
        env = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=self.address)
        child = subprocess.Popen([*command, *words], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True)
        while child.poll() is None:
            GLib.MainContext.default().iteration(False)
            time.sleep(.002)
        with child.stdout:
            return child.returncode, child.stdout.read().strip()

    def test_big_bros_own_process_ejects_by_path(self):
        self.plug(stick("one"))
        worker = (sys.executable, "-IB", ROOT / "bigbro/eject_drive.py")
        self.assertEqual(json.loads(self.eject("find", "my usb drive", command=worker)[1]),
                         [True, [[f"{drives.TOP}/drives/one", "SANDISK"]]])
        self.assertEqual(json.loads(self.eject("eject", f"{drives.TOP}/drives/one", "60", command=worker)[1]), [True, "SANDISK is safe to unplug."])
        self.assertEqual(self.calls, [("sdb1", "Unmount"), ("one", "Eject")])
        self.assertEqual(json.loads(self.eject("eject", "/gone", "60", command=worker)[1])[0], False)

    def test_hardwares_buttons_find_the_drive_by_its_kernel_name(self):
        self.plug(stick("one"), stick("two", "c", label="PHOTOS", mounts=()))
        ran = []

        class Here:
            def objects(_):
                return {p: {i: {k: variant(v).unpack() for k, v in fields.items()} for i, fields in item.items()}
                        for p, item in self.objects.items()}

            def call(_, path, interface, method):
                self.calls.append((path.rsplit("/", 1)[1], method))
                if method == "Unmount":
                    self.objects[path][drives.FILES]["MountPoints"] = GLib.Variant("aay", [])
        with unittest.mock.patch.object(drives, "connect", Here):
            self.assertEqual(drives.act("files", "sdb", launch=ran.append), drives.Answer(True, ""))
            self.assertEqual(ran[-1][-2:], ["--new-window", "/run/media/me/SANDISK"])
            answer = drives.act("files", "sdc", launch=ran.append)
            self.assertIn("Choose PHOTOS", answer.text)
            self.assertEqual((ran[-1][-1], self.calls), ("--new-window", []))
            self.assertEqual(drives.act("eject", "sdb"), drives.Answer(True, "SANDISK is safe to unplug."))
            self.assertEqual(self.calls, [("sdb1", "Unmount"), ("one", "Eject")])
            self.assertIn("isn’t ready", drives.act("eject", "sdz").text)

    def program(self, pid, name, target, command="x"):
        folder = self.proc / str(pid)
        (folder / "fd").mkdir(parents=True)
        (folder / "cwd").symlink_to("/")
        (folder / "exe").symlink_to("/usr/bin/" + name)
        (folder / "fd/3").symlink_to(target)
        (folder / "maps").write_text("55d0-55d1 r--p 00000000 00:1f 1 /usr/lib/libc.so.6\n")
        (folder / "comm").write_text(name + "\n")
        (folder / "cmdline").write_text(command)

    def test_the_only_stick_is_closed_and_let_go(self):
        self.plug(stick("one"))
        self.assertEqual(self.eject("my", "backup", "drive"), (0, "SANDISK is safe to unplug."))
        self.assertEqual(self.calls, [("sdb1", "Unmount"), ("one", "Eject")])

    def test_a_disk_is_switched_off_and_a_refusal_after_closing_still_leaves_it_safe(self):
        self.plug(stick("disk", media=False))
        self.error["PowerOff"] = "Failed"
        self.assertEqual(self.eject(), (0, "SANDISK is safe to unplug."))
        self.assertEqual(self.calls[-1], ("disk", "PowerOff"))

    def test_two_drives_are_told_apart_by_name(self):
        self.plug(stick("one"), stick("two", "c", label="PHOTOS", mounts=("/run/media/me/PHOTOS",)))
        code, said = self.eject()
        self.assertEqual((code, self.calls), (1, []))
        self.assertIn("bro eject PHOTOS or bro eject SANDISK", said)
        self.assertEqual(self.eject("my", "photos", "drive")[0], 0)
        self.assertEqual(self.calls, [("sdc1", "Unmount"), ("two", "Eject")])
        self.assertIn("No drive with that name", self.eject("holiday")[1])

    def test_nothing_plugged_in_and_an_internal_disk(self):
        self.plug(stick("inside", bus="", media=False))
        self.assertEqual(self.eject(), (1, "No USB drive is plugged in."))

    def test_a_drive_the_system_runs_from_stays(self):
        self.plug(stick("one", mounts=("/boot",)))
        code, said = self.eject()
        self.assertEqual((code, self.calls), (1, []))
        self.assertIn("The running system uses SANDISK (/boot)", said)

    def test_an_open_file_keeps_it_plugged_in(self):
        self.plug(stick("one"))
        self.error["Unmount"] = "DeviceBusy"
        code, said = self.eject()
        self.assertEqual((code, self.calls), (1, [("sdb1", "Unmount")]))
        self.assertIn("still open", said)
        self.assertIn("Then say: bro eject SANDISK", said)

    def test_what_is_using_it_is_named(self):
        self.program(10, "mpv", "/run/media/me/SANDISK/film.mkv")
        self.program(11, "zsh", "/run/media/me/SANDISK")
        self.program(12, "python3", "/run/media/me/SANDISK/x", "python3\0/x/bigbro/backpack_screen.py")
        self.program(13, "firefox", "/run/media/me/SANDISK 2/page")
        names = drives.users(("/run/media/me/SANDISK",), self.proc)
        self.assertEqual(sorted(names), ["Backpack", "a terminal that’s in one of its folders", "mpv"])

        class Busy:
            def call(self, path, interface, method):
                raise drives.Failed(U + ".Error.DeviceBusy")
        drive = drives.Drive("d", "SANDISK", "", frozenset(), frozenset(),
                             (drives.Volume("v", "SANDISK", ("/run/media/me/SANDISK",)),), True, True)
        answer = drives.eject(Busy(), drive, proc=self.proc)
        self.assertFalse(answer.done)
        self.assertRegex(answer.text, "still in use by .*mpv.* Close them first")


if __name__ == "__main__":
    unittest.main(warnings="ignore")  # PyGObject calls an asyncio name that Python 3.14 deprecates
