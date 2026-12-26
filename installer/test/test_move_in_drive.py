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
import threading
import time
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
            self.assertEqual(drive.main(["hold", "x", "Sam"]), 2)
            self.assertEqual(drive.main(["mount", "/dev/sda1"]), 2)

    def test_one_run_answers_every_line(self):
        with patch.object(drive, "owner", return_value=(1000, 1000)), patch.object(drive, "scan", return_value=[]), \
                patch.object(drive, "hold") as hold, patch.object(drive, "say") as say:
            drive.serve(io.StringIO("scan\nhold 5c1d Sam Smith\nhold 5c1d ../etc\nhold 5c1d ..\nhold 5c1d\nmount\n"))
        self.assertEqual([call.kwargs for call in say.call_args_list],
                         [{"drives": [], "steps": drive.STEPS}] + [{"state": "missing"}] * 4)
        self.assertEqual(hold.call_args_list[0].args, ("5c1d", "Sam Smith"))
        self.assertEqual(hold.call_count, 1)

    def test_every_open_asks_for_a_password(self):
        text = (Path(drive.__file__).parent / "dev.hyprbro.movein.drive.policy").read_text()
        for who in ("any", "inactive", "active"):
            self.assertIn(f"<allow_{who}>auth_admin</allow_{who}>", text)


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

    def test_real_view_knows_which_steam_this_pc_has(self):
        data = {"synthetic": False, "owner": os.getuid(), "profile": "Sam", "uuids": ["0123456789ABCDEF"],
                "letters": {"C": "Windows"}, "steam_account": None, "readonly": False}
        found = object()
        with tempfile.TemporaryDirectory() as home, patch.object(setup.Path, "home", return_value=Path(home)), \
                patch.object(setup.os.path, "ismount", return_value=True), \
                patch.object(setup, "windows_device", return_value=[0, 1, "ntfs3", 5]), \
                patch.object(setup, "home_device", return_value=["a", "btrfs", 256]), \
                patch("move_in_steam.library", return_value=found) as library:
            self.assertIs(setup.real(Path(home), data, os.getuid()).steam_library, found)
            library.assert_called_once_with(Path(home))

    def client(self, temp, body):
        """A WindowsDrive whose pkexec is a shell script. Every start leaves a line in the log."""
        temp = Path(temp)
        (temp / "pkexec").write_text(f'#!/bin/sh\necho "$*" >> {temp}/starts\n{body}\n')
        (temp / "pkexec").chmod(0o755)
        context = patch.dict(os.environ, PATH=f"{temp}:{os.environ['PATH']}")
        context.start()
        self.addCleanup(context.stop)
        return setup.WindowsDrive(temp / "helper"), lambda: (temp / "starts").read_text().splitlines()

    ANSWERS = '''while read verb what; do case "$verb $what" in
        scan*) echo '{"drives": [], "steps": {}}';;
        close*) echo '{"closed": true}';;
        "hold locked"*) echo '{"state": "bitlocker", "step": "Turn it off"}';;
        "hold gone"*) echo '{"state": "missing"}';;
        "hold broken"*) exit 1;;
        *) echo '{"state": "ready", "step": null}';;
        esac; done'''

    def test_one_password_for_the_whole_move(self):
        with tempfile.TemporaryDirectory() as temp:
            held, starts = self.client(temp, self.ANSWERS)
            self.assertFalse(held.running)
            self.assertEqual(held.scan(), ([], {}))
            for _ in range(3):
                self.assertEqual(held.hold({"partuuid": "a"}, "Sam Smith")["state"], "ready")
            with self.assertRaises(setup.Blocked) as caught:
                held.hold({"partuuid": "locked"}, "Sam")
            self.assertEqual(str(caught.exception), "Turn it off")
            with self.assertRaisesRegex(ValueError, setup.UNAVAILABLE):
                held.hold({"partuuid": "gone"}, "Sam")
            self.assertTrue(held.running)
            self.assertEqual(starts(), [f"--disable-internal-agent {temp}/helper open"])
            with self.assertRaisesRegex(ValueError, setup.UNAVAILABLE):
                held.hold({"partuuid": "broken"}, "Sam")
            self.assertFalse(held.running)  # The next question would need the password again.
            held.close()

    def test_a_closed_password_window(self):
        for code in (126, 127):
            with tempfile.TemporaryDirectory() as temp:
                held, starts = self.client(temp, f"exit {code}")
                with self.assertRaisesRegex(setup.NoPassword, setup.PASSWORD):
                    held.scan()
                self.assertFalse(held.running)
        with tempfile.TemporaryDirectory() as temp:  # Move In closed while the password window is up.
            held, starts = self.client(temp, "exec sleep 15")
            failed = []
            asking = threading.Thread(target=lambda: failed.append(self.assertRaises(setup.NoPassword, held.scan)))
            start = subprocess.Popen

            def slowly(*args, **options):  # The window can be up before Move In hears that it started.
                proc = start(*args, **options)
                time.sleep(.3)
                return proc
            with patch.object(setup.subprocess, "Popen", slowly):
                asking.start()
                while not Path(temp, "starts").exists():
                    time.sleep(.01)
                began = time.monotonic()
                held.close()
                asking.join(10)
            self.assertEqual(len(failed), 1)
            self.assertLess(time.monotonic() - began, 5)

    def test_a_saved_move_looks_for_its_partition(self):
        part = next((p for p in Path("/sys/class/block").iterdir() if (p / "partition").is_file()), None)
        if part is None:
            self.skipTest("no partition here")
        start, size = (int((part / name).read_text()) for name in ("start", "size"))
        self.assertTrue(setup.still_here({"source": [["00AA", start, size * 512, "ntfs3", 5]]}))
        self.assertFalse(setup.still_here({"source": [["00AA", start, size * 512 + 512, "ntfs3", 5]]}))


if __name__ == "__main__":
    unittest.main()
