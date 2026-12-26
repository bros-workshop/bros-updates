"""Invented sysfs and owner snapshots. No real radios, input sources, camera or streams."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import docks, equipment, inventory, printing, readings


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.sys = self.home / "sys"
        self.udev = self.home / "udev"
        self.udev.mkdir()
        self.book = inventory.Inventory()
        self.calls, self.replies = [], {}

    def place(self, device, **files):
        path = self.sys / device
        path.mkdir(parents=True, exist_ok=True)
        for key, value in files.items():
            target = path / key
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(value)
        return path

    def interface(self, name, wifi=False, carrier="1", speed="1000"):
        node = self.place(f"class/net/{name}", carrier=carrier, type="1", speed=speed)
        target = self.place("devices/pci/" + name)
        (node / "device").symlink_to(target)
        if wifi:
            (node / "wireless").mkdir()
        return node

    def answer(self, *args):
        self.calls.append(args)
        return self.replies.get(" ".join(args), "")

    def read(self, **kwargs):
        return readings.collect(self.book, sys_root=self.sys, udev=self.udev, run=self.answer, **kwargs)

    def test_no_owners_does_not_guess(self):
        self.assertFalse(self.read())
        self.interface("eth1", carrier="")
        self.interface("wlan1", True)
        result = {d.kind: d for d in self.read()}
        self.assertEqual(result["ethernet"].state, "Link unknown")
        self.assertEqual(result["wifi"].state, "Detected")
        self.assertEqual(self.calls[:3], [
            ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status"),
            ("noctalia", "msg", "bluetooth-devices"), ("bro", "mixer", "state", "--json")])

    def test_ethernet_physical_link_is_not_internet(self):
        p = self.interface("enp0s1")
        self.place("class/net/ethfake", carrier="1", type="1")
        query = "nmcli -t -f DEVICE,TYPE,STATE device status"
        self.replies[query] = "enp0s1:ethernet:disconnected"
        link, = self.read()
        self.assertEqual(link.state, "Link up, no active network")
        self.assertTrue(link.attention)
        self.assertIn("1,000 Mb/s", link.facts)
        self.replies[query] = "enp0s1:ethernet:connected"
        online, = self.read()
        self.assertEqual(online.state, "Network connected")
        self.assertEqual(online.handle, link.handle)
        (p / "carrier").write_text("0")
        unplugged, = self.read()
        self.assertEqual(unplugged.state, "No link")
        self.assertFalse(unplugged.active)
        self.assertFalse(any("Mb/s" in fact for fact in unplugged.facts))
        self.assertNotIn("internet", str((online, link, unplugged)).lower())

    def test_wifi_off_discards_old_status(self):
        self.interface("w0", True)
        radio = "nmcli -t -f WIFI radio"
        self.replies.update({"nmcli -t -f DEVICE,TYPE,STATE device status": "w0:wifi:connected",
                             radio: "disabled"})
        off, = self.read()
        self.assertEqual(off.state, "Radio off")
        self.assertFalse(off.active)
        self.assertFalse(any("list" in args for args in self.calls))
        self.replies[radio] = "enabled"
        cache = "nmcli -t -f DEVICE,IN-USE,SSID,SIGNAL device wifi list --rescan no"
        self.replies[cache] = "w1:*:Different:30\nw0: :Nearby:80\nw0:*:Cafe\\:West:68"
        active, = self.read()
        self.assertEqual(active.facts, ("w0", "Cafe:West", "Signal 68%"))
        self.replies[cache] += "\nw0:*:Old:60"
        ambiguous, = self.read()
        self.assertEqual(ambiguous.facts, ("w0",))
        self.assertTrue(all(a[-2:] == ("--rescan", "no") for a in self.calls if "list" in a))

    def test_no_bluetooth_scan_or_addresses(self):
        address = "01:23:45:67:89:AB"
        data = {"adapter": {"powered": True, "address": address}, "devices": [
            {"address": address, "name": address, "connected": True, "battery": 80},
            {"address": "23:34:45:56:67:89", "name": "Desk", "paired": True, "connected": False, "battery": 30},
            {"name": "Uninvited", "group": "nearby", "connected": False}]}
        verb = "noctalia msg bluetooth-devices"
        self.replies[verb] = json.dumps(data)
        rows = self.read()
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0].active)
        self.assertNotIn(address, str(rows))
        self.assertIn("Battery 80%", rows[0].facts)
        self.assertNotIn("30%", str(rows))
        self.assertNotIn("Uninvited", str(rows))
        self.assertEqual(next(d for d in rows if d.name == "Desk").state, "Paired, disconnected")
        data["adapter"]["powered"] = False
        self.replies[verb] = json.dumps(data)
        self.assertFalse(any(d.active for d in self.read()))
        self.assertTrue(all(a[-1] == "bluetooth-devices" for a in self.calls if a[0] == "noctalia"))
        self.replies[verb] = '{"service":"unavailable","devices":[]}'
        self.assertEqual(self.read()[0].state, "Service unavailable")

    def test_a_wireless_controller_is_one_row_with_its_battery(self):
        node = self.place("devices/virtual/misc/uhid/0005:045E:0B13.0007/input/input7", name="Xbox Wireless Controller",
                          uniq="01:23:45:67:89:ab", **{"id/bustype": "0005"})
        (self.place("class/input/event7", dev="13:7") / "device").symlink_to(node)
        (self.udev / "c13:7").write_text("E:ID_INPUT_JOYSTICK=1\n")
        pad = {"address": "01:23:45:67:89:AB", "name": "Xbox Wireless Controller", "connected": True, "battery": 80}
        phone = {"address": "23:34:45:56:67:89", "name": "Headset", "connected": True}
        self.replies["noctalia msg bluetooth-devices"] = json.dumps({"adapter": {"powered": True}, "devices": [pad, phone]})
        rows = {d.name: d for d in self.read()}
        self.assertEqual(sorted(rows), ["Bluetooth", "Headset", "Xbox Wireless Controller"])
        one = rows["Xbox Wireless Controller"]
        self.assertEqual((one.kind, one.state, one.facts, one.destination),
                         ("controller", "Connected", ("Bluetooth", "Battery 80%"), "bluetooth"))
        self.assertNotIn("01:23", str(rows))

    def test_only_effective_audio_route_in_use(self):
        self.replies["bro mixer state --json"] = json.dumps({
            "default": {"output": {"chosen": "missing", "effective": "usb:headset"}},
            "devices": [{"kind": "output", "name": "usb:headset", "label": "Headset", "volume": 61, "mute": False},
                        {"kind": "input", "name": "mic:serial", "label": "Built-in mic", "bus": "pci", "mute": True}],
            "streams": [{"title": "confidential"}]})
        speaker, mic = self.read()
        self.assertEqual(speaker.state, "Default output")
        self.assertEqual(speaker.facts, ("Unmuted", "61%"))
        self.assertTrue(mic.built_in)
        self.assertFalse(mic.active)
        self.assertEqual(mic.facts, ("Muted",))
        self.assertNotIn("serial", str(mic))
        self.assertNotIn("confidential", str(speaker))

    def test_duplicate_owners_do_not_allow_specific_action(self):
        data = {"devices": [{"kind": "output", "name": "conflict", "label": "Headset"}] * 2}
        pair = self.book.refresh(audio=data)
        self.assertNotEqual(pair[0].handle, pair[1].handle)
        self.assertTrue(all(d.attention and not d.destination for d in pair))
        self.assertEqual(len(self.book.refresh()), 0)

    def test_one_card_per_input_interface_and_no_event_reads(self):
        node = self.place("devices/pci/usb1/1-2/input/input5", name="Mouse", serial="private")
        for i in range(2):
            path = self.place(f"class/input/event{i}", dev=f"13:{i}")
            (path / "device").symlink_to(node)
            (self.udev / f"c13:{i}").write_text("E:ID_BUS=usb\nE:ID_INPUT_MOUSE=1\nE:ID_SERIAL=private\n")
        self.place("class/input/event9", dev="13:88")
        self.place("class/input/event2", dev="2/../../outside")
        seen = []
        opener = Path.open
        def record(p, *args, **kwargs):
            seen.append(p)
            return opener(p, *args, **kwargs)
        with patch.object(Path, "open", record):
            mouse, = self.read()
        self.assertEqual(mouse.name, "Mouse")
        self.assertEqual(mouse.facts, ("USB",))
        self.assertIsNone(mouse.destination)
        self.assertNotIn("private", str(mouse))
        self.assertNotIn(node / "serial", seen)
        self.assertTrue(all(path.name in ("dev", "name", "c13:0", "c13:1", "c13:88") for path in seen))

    def test_only_a_displaylink_screen_says_so(self):
        rows = self.book.refresh(system={"monitors": [
            {"connector": "HDMI-A-1", "displaylink": False}, {"connector": "DVI-I-1", "displaylink": True}]})
        self.assertEqual({d.name: "DisplayLink" in d.facts for d in rows}, {"HDMI-A-1": False, "DVI-I-1": True})

    def test_one_thing_with_several_input_nodes_is_one_row(self):
        parts = {
            "devices/pci/i2c-1/i2c-MSFT0001:01/0018:06CB:CD98.0004": (
                "E:ID_BUS=i2c\nE:ID_INTEGRATION=internal\n", ("MSFT0001:01 06CB:CD98 Mouse", "MOUSE"),
                ("MSFT0001:01 06CB:CD98 Touchpad", "TOUCHPAD")),
            "devices/pci/usb1/1-3/1-3:1.3/0003:054C:0CE6.0005": (
                "E:ID_BUS=usb\n", ("DualSense Wireless Controller", "JOYSTICK"),
                ("DualSense Wireless Controller Touchpad", "TOUCHPAD")),
            "devices/pci/usb1/1-4/1-4:1.0/0003:046D:C077.0006": ("E:ID_BUS=usb\n", ("Desk mouse", "MOUSE"))}
        at = 0
        for device, (props, *nodes) in parts.items():
            for name, kind in nodes:
                node = self.place(f"{device}/input/input{at}", name=name)
                (self.place(f"class/input/event{at}", dev=f"13:{at}") / "device").symlink_to(node)
                (self.udev / f"c13:{at}").write_text(f"{props}E:ID_INPUT_{kind}=1\n")
                at += 1
        self.assertEqual({(d.kind, d.name, d.built_in) for d in self.read()},
                         {("touchpad", "Touchpad", True), ("controller", "DualSense Wireless Controller", False),
                          ("mouse", "Desk mouse", False)})

    def test_camera_and_sparse_metadata(self):
        self.assertFalse(self.read())
        node = self.place("devices/pci/usb1/1-3")
        for number, role in enumerate(("capture", "metadata")):
            path = self.place(f"class/video4linux/video{number}", dev=f"81:{number}", name="USB camera")
            (path / "device").symlink_to(node)
            (self.udev / f"c81:{number}").write_text(f"E:ID_V4L_CAPABILITIES=:{role}:\n")
        camera, = self.read()
        self.assertEqual(camera.state, "Detected")
        self.assertTrue(camera.recent)
        also, = self.read()
        self.assertFalse(also.recent)
        self.assertFalse(also.active)
        (self.sys / "class/video4linux/video0/device").unlink()
        self.assertFalse(self.read())
        (self.sys / "class/video4linux/video0/device").symlink_to(node)
        self.assertTrue(self.read()[0].recent)

    def test_small_and_missing_drive_capacity(self):
        drive = self.place("class/block/sdd", removable="1")
        (drive / "device").symlink_to(self.place("devices/reader"))
        for sectors, label in (("1", "512 bytes"), ("128", "65.5 kB"), ("65536", "33.6 MB"),
                               ("3906250000", "2.0 TB"), ("unknown", ""), ("9" * 128, "")):
            with self.subTest(sectors=sectors):
                (drive / "size").write_text(sectors)
                row, = self.read()
                self.assertEqual(row.facts, (label,) if label else ())
        (drive / "size").write_text("0")
        self.assertFalse(self.read())

    def test_storage_and_platform(self):
        block = self.place("class/block/sdb", size="120000000", removable="0")
        (block / "device").symlink_to(self.place("devices/pci/usb3/media", model="Desk drive"))
        self.place("class/power_supply/BAT0", type="Battery", capacity="72", status="Charging")
        self.place("class/power_supply/MOUSE", type="Battery", scope="Device", capacity="85")
        self.place("class/power_supply/AC", type="Mains", online="1")
        report = {"monitors": [{"connector": "DP-2", "preferred_mode": "1920x1080", "active": True,
                               "refresh_hz": 59.94, "description": "private"}],
                  "memory": {"total_mib": 8192}, "cpu": {"model": "Processor", "threads": 2},
                  "remembered_monitors": ["Detached"], "gpus": [{"vendor": "test", "card": "card0"}]}
        rows = self.read(spot=report)
        self.assertEqual(rows[0].kind, "display")
        self.assertEqual(rows[0].facts, ("Preferred 1920x1080", "59.94 Hz"))
        self.assertNotIn("Detached", str(rows))
        self.assertNotIn("private", str(rows))
        by_kind = {r.kind: r for r in rows}
        self.assertEqual(by_kind["battery"].facts, ("72%",))
        self.assertEqual(by_kind["drive"].facts, ("61.4 GB",))
        self.assertEqual(by_kind["power"].state, "Supplying power")
        self.assertEqual(len(rows), 7)

    def test_unknown_dock_and_no_document_names(self):
        snap = docks.Snapshot("local-private", "attachment-private", (), (), (), None, None)
        q = printing.Queue("Office", "Stopped", True, "Load paper", True, (), ())
        rows = self.book.refresh(docks=(snap,), queues=(q,), dock_names={"local-private": "Workshop"})
        self.assertEqual(rows[0].kind, "printer")
        self.assertIsNone(rows[0].attached)
        self.assertTrue(rows[0].attention)
        self.assertEqual(rows[1].name, "Workshop")
        self.assertNotIn("private", str([asdict(d) for d in rows]))

    def test_containment_and_timeout(self):
        (self.home / "outside").write_text("Secret")
        node = self.place("class/power_supply/BAT0", type="Battery")
        (node / "capacity").symlink_to(self.home / "outside")
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("nmcli", 3)):
            battery, = readings.collect(self.book, sys_root=self.sys, udev=self.udev)
        self.assertNotIn("Secret", str(battery))
        self.assertEqual(battery.facts, ())
        self.assertEqual(inventory._display(None, "Unknown"), "Unknown")
        self.assertNotIn("\u202e", inventory._display("Cable\u202e", "Unknown"))

    def test_handles_do_not_publish_or_correlate_device_paths(self):
        self.interface("w0", True)
        left, = self.read()
        right, = readings.collect(inventory.Inventory(), sys_root=self.sys, udev=self.udev, run=self.answer)
        self.assertNotEqual(left.handle, right.handle)
        self.assertNotIn("pci", left.handle)


if __name__ == "__main__":
    unittest.main()
