"""Artificial sysfs, udev and joydev. Never open a real device."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib import equipment, gamepads


class Tree:
    def __init__(self, folder):
        self.root = Path(folder) / "sys"
        self.udev = Path(folder) / "udev"
        self.udev.mkdir()
        self.paths = dict(sys_root=self.root, udev=self.udev)

    def make(self, rel, **values):
        folder = self.root / rel
        folder.mkdir(parents=True, exist_ok=True)
        for name, value in values.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(value))
        return folder

    def pad(self, index=0, *, bluetooth=False, name="Cobalt", flags="JOYSTICK", js=True, virtual=False):
        parent = "virtual/input" if virtual else "virtual/misc/uhid" if bluetooth else "pci/usb1"
        base = self.make(f"devices/{parent}/pad{index}")
        node = self.make(base / f"input/input{index}", name=name, **{"id/bustype": "0005" if bluetooth else "0003"})
        event = self.make(f"class/input/event{index}", dev=f"13:{64+index}")
        (event / "device").symlink_to(node)
        (self.udev / f"c13:{64+index}").write_text("".join(f"E:ID_INPUT_{flag}=1\n" for flag in flags.split()))
        if js:
            port = self.make(f"class/input/js{index}", dev=f"13:{index}")
            (port / "device").symlink_to(node)
        return base

    def charge(self, base, amount, number=0, scope="Device"):
        path = self.make(f"class/power_supply/bat{number}", type="Battery", capacity=amount, scope=scope)
        (path / "device").symlink_to(base)
        return path

    def read(self):
        return gamepads.read(**self.paths)


def event(kind=1, value=1):
    return struct.pack("=IhBB", 14, value, kind, 2)


class Input:
    """Exercise the actual nonblocking descriptor, fstat check, parser and close using a pipe."""
    def __init__(self, case, index=0):
        self.index = index
        self.now = 0
        self.incoming, self.outgoing = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.opens = 0
        case.addCleanup(self.cleanup)
        fake = patch.object(gamepads, "os", wraps=os)
        self.os = fake.start()
        case.addCleanup(fake.stop)
        for key in ("O_RDONLY", "O_NONBLOCK", "O_NOFOLLOW", "O_CLOEXEC", "O_NOCTTY", "R_OK"):
            setattr(self.os, key, getattr(os, key))
        self.os.path = os.path
        self.os.open.side_effect = self.open
        self.os.access.return_value = True
        self.os.fstat.side_effect = os.fstat
        self.os.lstat.return_value = self.metadata()
        self.os.makedev.side_effect = os.makedev

    def metadata(self, *, rev=0, mode=stat.S_IFCHR, minor=None):
        meta = os.fstat(self.incoming)
        return type("Node", (), dict(st_mode=mode, st_ino=meta.st_ino + rev, st_dev=meta.st_dev,
                                     st_rdev=os.makedev(13, self.index if minor is None else minor)))

    def open(self, path, flags):
        assert str(path) == f"/dev/input/js{self.index}"
        assert flags & os.O_ACCMODE == os.O_RDONLY
        assert flags & os.O_NOFOLLOW and flags & os.O_CLOEXEC and flags & os.O_NONBLOCK
        self.opens += 1
        return os.dup(self.incoming)

    def connect(self, pad, read):
        return gamepads.Press(pad, read, lambda: self.now)

    def write(self, data):
        os.write(self.outgoing, data)

    def cleanup(self):
        os.close(self.incoming)
        os.close(self.outgoing)


class Pads(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tree = Tree(temp.name)
        self.first = self.tree.pad(bluetooth=True)
        self.input = Input(self)

    def test_wireless_uhid_usb_and_unrelated_batteries(self):
        second = self.tree.pad(3)
        self.tree.pad(2, flags="KEYBOARD")
        self.tree.pad(4, virtual=True)
        self.tree.charge(self.first, 0)
        self.tree.charge(second, 73, 1)
        self.tree.charge(self.first, 80, 2, scope="System")
        a, b = self.tree.read()
        self.assertEqual([(a.bus, a.charge), (b.bus, b.charge)], [("Bluetooth", 0), ("USB", 73)])
        self.assertEqual((a.port.index, b.port.index), (0, 3))
        self.tree.charge(second, 67, 3)
        self.assertIsNone(self.tree.read()[1].charge)
        self.assertEqual(len([d for d in equipment.read(**self.tree.paths) if d.kind == "controller"]), 2)
        self.assertFalse(self.input.opens)

    def test_no_keyboard_mouse_generic_event_or_mismatched_endpoint(self):
        self.tree.pad(1, name="01:02:03:04:05:06", flags="JOYSTICK KEYBOARD")
        self.tree.pad(2, flags="JOYSTICK MOUSE")
        self.tree.pad(3, js=False)
        self.tree.pad(4, flags="MOUSE")
        self.tree.make("class/input/js0", dev="99:0")
        pads = self.tree.read()
        self.assertEqual(len(pads), 4)
        self.assertNotIn("01:02:03", repr(pads))
        for pad in pads:
            self.assertIsNone(pad.port)
            with self.assertRaises(OSError):
                self.input.connect(pad, self.tree.read)
        self.assertFalse(self.input.opens)

    def test_only_fresh_press_is_reported_and_closed(self):
        press = self.input.connect(self.tree.read()[0], self.tree.read)
        descriptor = press.fd
        self.input.write(event(129) + event(2) + event(value=0) + event(130))
        self.assertIsNone(press.check(True))
        self.assertIsNone(press.check(True))
        self.input.write(event() + event())
        self.assertEqual(press.check(True), "pressed")
        self.assertIsNone(press.fd)
        with self.assertRaises(OSError):
            os.fstat(descriptor)

    def test_stale_or_substituted_node_never_opens(self):
        pad, = self.tree.read()
        for metadata in (self.input.metadata(mode=stat.S_IFREG), self.input.metadata(minor=43)):
            self.input.os.lstat.return_value = metadata
            with self.assertRaises(OSError):
                self.input.connect(pad, self.tree.read)
        (self.tree.udev / "c13:64").write_text("E:ID_INPUT_KEYBOARD=1")
        with self.assertRaises(OSError):
            self.input.connect(pad, self.tree.read)
        self.assertEqual(self.input.opens, 0)

    def test_open_race_rechecks_the_descriptor_and_inventory(self):
        pad, = self.tree.read()
        self.input.os.lstat.return_value = self.input.metadata(rev=1)
        with self.assertRaises(OSError):
            self.input.connect(pad, self.tree.read)
        self.input.os.lstat.return_value = self.input.metadata()
        old = iter(([pad], []))
        with self.assertRaises(OSError):
            self.input.connect(pad, lambda: next(old))
        self.assertEqual(self.input.os.close.call_count, 2)

    def test_timeout_access_loss_and_replacement_discard_press(self):
        pad, = self.tree.read()
        self.input.write(event())
        press = self.input.connect(pad, self.tree.read)
        self.input.now = gamepads.SECONDS
        self.assertEqual(press.check(True), "timeout")
        press = self.input.connect(pad, self.tree.read)
        self.input.os.access.return_value = False
        self.assertEqual(press.check(False), "lost")
        self.input.os.access.return_value = True
        press = self.input.connect(pad, self.tree.read)
        self.input.os.lstat.return_value = self.input.metadata(rev=1)
        self.assertEqual(press.check(True), "lost")
        self.input.os.read.assert_not_called()
        self.input.os.lstat.return_value = self.input.metadata()
        press = self.input.connect(pad, self.tree.read)
        (self.tree.root / "class/input/js0/device").unlink()
        self.assertEqual(press.check(True), "lost")
        self.assertEqual(self.input.os.close.call_count, 4)


if __name__ == "__main__":
    unittest.main()
