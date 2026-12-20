import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
"""Move In's drive helper and the real-drive adapter, without a real drive.

A KVM run with a real NTFS partition exercises mounting (see installer/migrate/README.md).
"""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "migrate"))
import move_in_drive as drive
import move_in_setup as setup

BASIC = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"


def hive(hiberboot=1, clean=True, control=1):
    """A tiny SYSTEM hive: Select\\Current and ControlSet00N\\Control\\Session Manager\\Power."""
    cells = bytearray()

    def add(data):
        offset = 32 + len(cells)
        size = (len(data) + 4 + 7) & ~7
        cells.extend(struct.pack("<i", -size) + data + bytes(size - 4 - len(data)))
        return offset

    def vk(name, value):
        raw = name.encode()
        return add(b"vk" + struct.pack("<HIIIHH", len(raw), 0x80000004, value, 4, 1, 0) + raw)

    def nk(name, children=(), values=()):
        raw = name.encode()
        listing = (add(b"lf" + struct.pack("<H", len(children)) + b"".join(struct.pack("<II", c, 0) for c in children))
                   if children else 0xFFFFFFFF)
        table = add(b"".join(struct.pack("<I", v) for v in values)) if values else 0xFFFFFFFF
        return add(b"nk" + struct.pack("<H", 0x20) + bytes(12) + struct.pack("<I", 0)
                   + struct.pack("<IIII", len(children), 0, listing, 0xFFFFFFFF)
                   + struct.pack("<II", len(values), table) + struct.pack("<II", 0xFFFFFFFF, 0xFFFFFFFF)
                   + bytes(20) + struct.pack("<HH", len(raw), 0) + raw)

    power = nk("Power", values=[vk("HiberbootEnabled", hiberboot)] if hiberboot is not None else [])
    manager = nk("Session Manager", [power])
    control_key = nk("Control", [manager])
    control_set = nk(f"ControlSet{control:03d}", [control_key])
    select = nk("Select", values=[vk("Current", control)])
    root = nk("ROOT", [select, control_set])
    size = (32 + len(cells) + 4095) // 4096 * 4096
    base = b"regf" + struct.pack("<II", 7, 7 if clean else 6) + bytes(24) + struct.pack("<I", root)
    hbin = b"hbin" + struct.pack("<II", 0, size) + bytes(20) + bytes(cells)
    return base.ljust(4096, b"\0") + hbin.ljust(size, b"\0")


class Registry(unittest.TestCase):
    def test_reads_fast_startup(self):
        self.assertEqual(drive.Hive(hive(1)).fast_startup()[1], 1)
        self.assertEqual(drive.Hive(hive(0)).fast_startup()[1], 0)
        self.assertIsNone(drive.Hive(hive(None)).fast_startup())
        self.assertEqual(drive.Hive(hive(1, control=2)).fast_startup()[1], 1)

    def test_offset_points_at_the_value(self):
        data = bytearray(hive(1))
        offset, _ = drive.Hive(bytes(data)).fast_startup()
        data[offset:offset + 4] = struct.pack("<I", 0)
        self.assertEqual(drive.Hive(bytes(data)).fast_startup()[1], 0)

    def test_unsettled_registry_is_never_written(self):
        self.assertFalse(drive.Hive(hive(1, clean=False)).clean)
        self.assertRaises(ValueError, drive.Hive, b"junk" * 4096)

    def test_session_needs_fast_startup_on_to_be_discarded(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertFalse(drive.session(root))
            (root / "hiberfil.sys").write_bytes(b"HIBR" + bytes(100))
            self.assertTrue(drive.session(root))
            self.assertIsNone(drive.fast_startup(root))  # unknown means a full sleep: never discarded
            config = root / "Windows/System32/config"
            config.mkdir(parents=True)
            (config / "SYSTEM").write_bytes(hive(1))
            self.assertTrue(drive.fast_startup(root))
            (config / "SYSTEM").write_bytes(hive(0))
            self.assertFalse(drive.fast_startup(root))


def lsblk(*parts, disk=None):
    disk = dict({"type": "disk", "rm": False, "tran": "nvme"}, **(disk or {}))
    return {"blockdevices": [dict(disk, children=list(parts))]}


def part(**fields):
    return dict({"type": "part", "path": "/dev/nvme0n1p3", "parttype": BASIC, "partuuid": "5c1d0a2e-0000-4000-8000-000000000003",
                 "fstype": "ntfs", "rm": False, "mountpoints": [None], "size": 1 << 30}, **fields)


class Drives(unittest.TestCase):
    def test_only_internal_basic_data_partitions(self):
        self.assertEqual(len(drive.partitions(lsblk(part()))), 1)
        self.assertEqual(len(drive.partitions(lsblk(part(fstype="BitLocker")))), 1)
        for bad in (part(parttype="c12a7328-f81f-11d2-ba4b-00a0c93ec93b"), part(fstype="ext4"),
                    part(fstype="btrfs"), part(partuuid=None), part(parttype="0f0fc63d-af84-4483-8e8f-dc4b6ab7c79b")):
            self.assertEqual(drive.partitions(lsblk(bad)), [], bad)
        self.assertEqual(drive.partitions(lsblk(part(), disk={"tran": "usb"})), [])
        self.assertEqual(drive.partitions(lsblk(part(), disk={"rm": True})), [])
        self.assertEqual(len(drive.partitions(lsblk(part(parttype="0x7", partuuid="1234abcd-02")))), 1)

    def test_people_skips_shared_and_system_profiles(self):
        with tempfile.TemporaryDirectory() as temp:
            users = Path(temp) / "Users"
            for name, inside in (("Sam", "Documents"), ("Alex", "NTUSER.DAT"), ("Public", "Documents"),
                                 ("Default", "Desktop"), ("All Users", "Desktop"), ("Empty", None)):
                (users / name).mkdir(parents=True)
                if inside:
                    (users / name / inside).mkdir()
            (users / "desktop.ini").write_text("x")
            self.assertEqual(drive.people(Path(temp)), ["Alex", "Sam"])

    def test_choices_and_steps(self):
        steps = {"bitlocker": "B", "open": "O", "check": "C", "hibernated": "H"}
        ready = {"partuuid": "a", "people": ["Sam", "Alex"], "state": "ready", "serial": "00AA"}
        locked = {"partuuid": "b", "people": [], "state": "bitlocker"}
        self.assertEqual(setup.choices([ready, locked]), [(ready, "Sam"), (ready, "Alex")])
        saved = {"profile": "Alex", "source": [["00AA"]]}
        self.assertEqual(setup.choices([ready], saved), [(ready, "Alex")])
        self.assertEqual(setup.choices([ready], dict(saved, source=[["FFFF"]])), [])
        self.assertEqual(setup.choices([locked]), [])
        step = setup.blocked_step([locked], steps)
        self.assertEqual((str(step), step.restart), ("B", True))
        opened = setup.blocked_step([{"state": "open", "people": []}], steps)
        self.assertEqual((str(opened), opened.restart), ("O", False))
        self.assertIsNone(setup.blocked_step([], steps))

    def test_plain_steps_never_mention_a_terminal(self):
        for text in drive.STEPS.values():
            self.assertNotRegex(text.casefold(), "terminal|command|sudo|chkdsk|’")

    def test_helper_refuses_without_a_person(self):
        with patch.dict(os.environ, {"PKEXEC_UID": "0"}), self.assertRaises(SystemExit):
            drive.owner()
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(SystemExit):
            drive.owner()
        with redirect_stderr(io.StringIO()):
            self.assertEqual(drive.main(["hold", "x", "../etc"]), 2)
            self.assertEqual(drive.main(["mount", "/dev/sda1"]), 2)


class CheckFlag(unittest.TestCase):
    """Windows' check flag on small NTFS images: cleared only after read-only checks pass."""

    def volume(self, temp, name, *files):
        path = Path(temp) / name
        with open(path, "wb") as f:
            f.truncate(256 << 20)
        subprocess.run(["mkntfs", "-q", "-F", "-f", str(path)], check=True, capture_output=True)
        for target, data in files:
            (Path(temp) / "payload").write_bytes(data)
            subprocess.run(["ntfscp", "-q", str(path), str(Path(temp) / "payload"), target], check=True)
        subprocess.run(["ntfsfix", str(path)], capture_output=True)  # sets the flag, even when it refuses
        self.assertTrue(winshare_probe(path)["dirty"])
        return path

    def test_clears_only_a_clean_volume(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temp:
            clean = self.volume(temp, "clean.img", ("note.txt", b"keep me"))
            self.assertTrue(drive.clear_check_flag(str(clean)))
            self.assertFalse(winshare_probe(clean)["dirty"])

            broken = self.volume(temp, "broken.img")
            info = subprocess.run(["ntfsinfo", "--force", "-v", "-i", "6", str(broken)],
                                  capture_output=True, text=True).stdout
            lcn = int(info.split("Runlist:")[1].split("\n")[1].split()[1], 16)
            with open(broken, "r+b") as f:  # free every cluster the first $Bitmap block covers
                sector, per_cluster = struct.unpack_from("<HB", f.read(512), 11)
                f.seek(lcn * sector * per_cluster)
                f.write(bytes(4096))
            asleep = self.volume(temp, "asleep.img", ("hiberfil.sys", b"HIBR" + bytes(4096)))
            for path in (broken, asleep):
                before = path.read_bytes()
                self.assertFalse(drive.clear_check_flag(str(path)), path.name)
                self.assertEqual(path.read_bytes(), before, path.name)


def winshare_probe(path):
    return drive.winshare.probe_ntfs(str(path))


class Adapter(unittest.TestCase):
    def test_real_view_rejects_bad_setup(self):
        root = Path("/nonexistent/move-in")
        good = {"synthetic": False, "owner": os.getuid(), "profile": "Sam", "uuids": ["0123456789ABCDEF"],
                "letters": {"C": "Windows"}, "steam_account": None, "readonly": False}
        for bad in ({"owner": os.getuid() + 1}, {"profile": "Public"}, {"profile": "AppData"},
                    {"uuids": ["nope"]}, {"letters": {"D": "/"}}, {"steam_account": "42"}, {"readonly": "no"}):
            with self.assertRaises(ValueError, msg=bad):
                setup.real(root, dict(good, **bad), os.getuid())
        with self.assertRaises(ValueError):
            setup.real(root, good, os.getuid())  # not mounted

    def test_client_reads_the_helper_reply(self):
        with tempfile.TemporaryDirectory() as temp:
            fake = Path(temp) / "helper"
            fake.write_text("#!/bin/sh\nread line\necho \"$line\" > \"$(dirname \"$0\")/said\"\n")
            fake.chmod(0o755)
            held = setup.WindowsDrive(fake)
            reply = json.dumps({"state": "bitlocker", "step": "Turn it off"})
            with patch.object(setup.subprocess, "Popen") as popen:
                popen.return_value.stdout.readline.return_value = reply + "\n"
                popen.return_value.poll.return_value = 0
                with self.assertRaises(setup.Blocked) as caught:
                    held.hold({"partuuid": "a"}, "Sam")
                self.assertEqual(str(caught.exception), "Turn it off")
                self.assertEqual(popen.call_args[0][0][:2], ["pkexec", str(fake)])


if __name__ == "__main__":
    unittest.main()
