#!/usr/bin/env python3
"""Only synthetic EFI variables, TPM events, mounts and Btrfs metadata."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import boot_target as b

FS = str(uuid.UUID(int=1))
PART = str(uuid.UUID(int=2))
MID = "a" * 32
NORMAL = "BrOS.linux-cachyos"
SNAP = "BrOS.Snapshots.41-----2026-12-02-15-49-22.linux-cachyos"


def tcg(events):
    spec = struct.pack("<16s8xIHHB", b"Spec ID Event03", 1, 11, 32, 0)
    log = struct.pack("<II20xI", 0, 3, len(spec)) + spec
    for pcr, name, content in events:
        log += struct.pack("<IIIH32sI", pcr, 13, 1, 11, hashlib.sha256(content).digest(), len(name) + 1)
        log += name + b"\0"
    return log


class Target(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.space = Path(temp.name)
        self.fake = {}
        read = b._read

        def fixture(path, limit=4096):
            if path.is_relative_to(self.space):
                return read(path, limit)
            return self.fake[str(path)]

        patches = patch.multiple(b, _EFI=self.space, _ESP=self.space, _read=fixture,
                                 _open_root=lambda p: os.open(self.space, os.O_DIRECTORY), _owned=None)
        patches.start()
        self.addCleanup(patches.stop)
        ioctl = patch.object(b.fcntl, "ioctl", self.ioctl)
        ioctl.start()
        self.addCleanup(ioctl.stop)
        self.gen = 33
        self.flags = 1
        self.one = b._request()
        self.stock = b._var("LoaderEntryOneShot")
        self.cap = b._var("BrOSRescueCap1", b._BROS)
        self.last = b._var("LimineLastBootedEntry", b._LIMINE)
        clock = patch.object(b.time, "gmtime", return_value=time.struct_time((2026, 12, 16, 1, 0, 0, 2, 350, 0)))
        clock.start()
        self.addCleanup(clock.stop)
        self.fake["/run/udev/data/b8:1"] = f"E:ID_PART_ENTRY_UUID={PART}\n".encode()
        self.fake["/etc/machine-id"] = MID.encode()
        self.var("LoaderInfo", "Limine 12.11.1")
        self.var("LoaderDevicePartUUID", PART)
        self.var("LoaderFeatures", struct.pack("<Q", 0x200f))
        self.var("LoaderEntries", NORMAL + "\0" + SNAP)
        self.boot(True)
        self.old = json.loads(json.dumps(b.current_target()))
        self.assertIsNotNone(self.old)
        self.boot(False)

    def offer(self, extra="", name=SNAP):
        self.boot(False, f"bros_rescue_entry: {name}\n" + extra)
        self.ticket = struct.pack("<IHH16s64s", 11, 66, 1, uuid.UUID(PART).bytes_le,
                                  hashlib.blake2b(self.menu.read_bytes()).digest())
        self.cap.write_bytes(b"\x06\0\0\0" + self.ticket)
        for key, data in (("BootCurrent", b"\x42\0"), ("SecureBoot", b"\1"), ("SetupMode", b"\0")):
            b._var(key, b._GLOBAL).write_bytes(b"\x06\0\0\0" + data)

    def test_loader_trial_blocks_rescue_until_retired(self):
        self.offer()
        for remaining in (1, 0):
            b._var("BrOSTrial1", b._BROS).write_bytes(struct.pack("<I64sI", 7, bytes(64), remaining))
            self.assertIsNone(b.choose_target([self.old]))
            self.assertFalse(b.arm_once(self.old))
            self.assertFalse(self.one.exists())

    def ioctl(self, fd, request, buf):
        if request == 0x8400941f:
            return bytes(16) + uuid.UUID(FS).bytes + bytes(992)
        self.assertEqual(request, 0xd0009411)
        tree, obj, _, offset = struct.unpack_from("<4Q", buf)
        kind, = struct.unpack_from("<I", buf, 56)
        if kind == 84:
            name, child, typ = {(5, 256): (b"@", 257, 132), (257, 256): (b".snapshots", 258, 132),
                                (258, 256): (b"41", 400, 1), (258, 400): (b"snapshot", 259, 132)}[tree, obj]
            data = struct.pack("<QBQQHHB", child, typ, 0, 0, 0, len(name), 2) + name
        else:
            self.assertEqual((tree, kind, offset), (1, 132, 0))
            data = bytearray(439)
            snap = obj == 259
            struct.pack_into("<Q", data, 160, self.gen)
            struct.pack_into("<QI", data, 208, self.flags if snap else 0, 1)
            struct.pack_into("<Q16s16s", data, 239, self.gen, (b"s" if snap else b"b")*16, b"b"*16)
            struct.pack_into("<Q", data, 303, self.gen)
            struct.pack_into("<Q", data, 339, 1000)
        struct.pack_into("<3Q2I", buf, 104, 42, obj, offset, kind, len(data))
        buf[136:136+len(data)] = data

    def var(self, name, data):
        if isinstance(data, str):
            data = (data + "\0").encode("utf-16-le")
        b._var(name).write_bytes(b"\x06\0\0\0" + data)

    def boot(self, snapshot, extra=""):
        self.var("LoaderEntrySelected", SNAP if snapshot else NORMAL)
        self.fake["/proc/sys/kernel/random/boot_id"] = str(uuid.UUID(int=3 if snapshot else 4)).encode()
        root = ("/ / rw - overlay overlay rw,lowerdir=/sysroot,upperdir=/cowspace_ABC/upper,"
                "workdir=/cowspace_ABC/work,uuid=on" if snapshot else "/@ / rw - btrfs disk rw")
        self.fake["/proc/self/mountinfo"] = (
            f"1 0 0:1 {root}\n2 1 8:1 / /boot rw - vfat esp rw\n"
            f"3 1 0:3 / {self.space} rw - efivarfs efivarfs rw\n"
            "4 1 0:4 /@log /var/log rw - btrfs disk rw\n").encode()
        menu = "timeout: 4\ndefault_entry: 2\n" + extra + "/+BrOS\n"
        for snap in (False, True):
            menu += ("  //Snapshots\n   ///41 │ 2026-12-02 15:49:22\n    ////linux-cachyos\n"
                     if snap else "  //linux-cachyos\n")
            subvol = "/@/.snapshots/41/snapshot" if snap else "@"
            cmd = f"root=UUID={FS} rootflags=subvol={subvol} rw quiet splash"
            menu += f"protocol: linux\ncmdline: {cmd}\n"
            if snapshot == snap:
                self.fake["/proc/cmdline"] = (cmd + "\n").encode()
                events = [(8, b"cmdline: " + cmd.encode(), cmd.encode())]
            for key, label in (("path", "vmlinuz"), ("module_path", "initramfs")):
                data = f"{label} {snap}".encode()
                relative = ("limine_history/" + label + "_sha256_" + hashlib.sha256(data).hexdigest()
                            if snap else "linux-cachyos/" + label)
                path = self.space / MID / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                line = f"{key}: boot():/{MID}/{relative}#{hashlib.blake2b(data).hexdigest()}"
                menu += line + "\n"
                if snapshot == snap:
                    events.append((9, line.encode(), data))
        self.menu = self.space / "limine.conf"
        self.menu.write_text(menu)
        self.log = "/sys/kernel/security/tpm0/binary_bios_measurements"
        self.fake[self.log] = tcg([(9, b"limine_cfg", menu.encode()), *events])

    def test_display_titles_preserve_paths_and_snapshot_identity(self):
        raw = self.menu.read_bytes().replace(b"//linux-cachyos\n", b"//BrOS\n")
        _, entries = b._menu(raw)
        self.assertEqual(list(entries), ["BrOS.BrOS", SNAP.replace("linux-cachyos", "BrOS")])
        with patch.object(b, "_root", return_value=(FS, 257, 33)):
            record = b._record("BrOS.BrOS", entries, None, PART, raw, False)
        self.assertEqual(record["kernel"], hashlib.sha256(b"vmlinuz False").hexdigest())
        chunk = raw[raw.index(b"  //BrOS"):raw.index(b"  //Snapshots")]
        self.menu.write_bytes(raw.replace(chunk, chunk + chunk.replace(b"//BrOS", b"//Spare BrOS")))
        self.assertEqual(b.menu_choices(), (True, True))
        self.menu.write_bytes(self.menu.read_bytes().replace(b"timeout: 4", b"timeout: 0"))
        self.assertEqual(b.menu_choices(), (False, False))
        with self.assertRaises(ValueError):
            b._menu(raw.replace(chunk, chunk + chunk.replace(b"//BrOS", b"//linux-cachyos")))

    def test_house_beside_setup_windows_and_several_menu_sizes(self):
        menu = self.menu.read_text()
        normal = menu.split("  //linux-cachyos\n", 1)[1].split("  //Snapshots", 1)[0]
        windows = ("/Windows\ncomment: Windows Boot Manager on this drive\nprotocol: efi\n"
                   f"path: guid({PART}):/EFI/Microsoft/Boot/bootmgfw.efi\n")
        house = "/House settings\n" + normal.replace("quiet splash", "quiet splash bros.house=1")
        looks = "bros_look: boot():/look-800x600.gz\nbros_look: boot():/look-1920x1080.gz\n"
        raw = (looks + menu + windows + house).encode()
        _, entries = b._menu(raw)
        self.assertEqual(list(entries), [NORMAL, SNAP, "Windows", "House-settings"])
        self.menu.write_bytes(raw)
        self.assertEqual(b.menu_choices(), (False, True))
        for changed in (raw.replace(b"protocol: efi", b"protocol: linux"),
                        raw.replace(b"/Windows", b"/Windows extra"),
                        raw.replace(b"timeout: 4", b"timeout: 4\ntimeout: 4")):
            with self.assertRaises(ValueError):
                b._menu(changed)

    def test_remembered_spare_uses_literal_title(self):
        selected = "BrOS.Spare-BrOS"
        self.last.write_bytes(b"\x07\0\0\0BrOS/Spare BrOS\0")
        b._normal({"remember_last_entry": "yes"}, {selected: (None, {})}, selected)
        self.last.write_bytes(b"\x07\0\0\0BrOS/Spare-BrOS\0")
        with self.assertRaises(ValueError):
            b._normal({"remember_last_entry": "yes"}, {selected: (None, {})}, selected)

    def test_success_then_normal(self):
        self.assertEqual(self.old["entry"], SNAP)
        self.assertEqual(b.choose_target([self.old]), self.old)
        self.assertIsNone(b.choose_target([b.current_target()]))
        self.assertIsNone(b.choose_target([]))
        self.assertFalse(b.arm_once(self.old))  # stock ignores failed consumption
        self.assertFalse(self.one.exists())
        self.boot(True)
        self.assertIsNone(b.choose_target([self.old]))

    def test_recovery_only_mentions_visible_menu_choices(self):
        raw = Path(__file__).with_name("fixtures").joinpath("real-cachyos-limine.conf").read_bytes()
        self.menu.write_bytes(raw)
        self.assertEqual(b.menu_choices(), (True, True))
        self.menu.write_bytes(raw.replace(b"timeout: 5", b"timeout: 0"))
        self.assertEqual(b.menu_choices(), (False, False))
        self.menu.write_bytes(raw.split(b"//Snapshots")[0])
        self.assertEqual(b.menu_choices(), (True, False))
        self.menu.write_bytes(raw.split(b"//linux-cachyos-lts")[0])
        self.assertEqual(b.menu_choices(), (False, False))
        self.menu.write_bytes(b"unexpected")
        self.assertEqual(b.menu_choices(), (False, False))

    def test_snapshot_number_padding_preserves_real_efi_id(self):
        raw = self.menu.read_bytes().replace(b"///41 ", b"///9  ")
        _, entries = b._menu(raw)
        padded = SNAP.replace(".41-----", ".9------")
        self.assertEqual(entries[padded][0], "9")
        with self.assertRaises(ValueError):
            b._menu(raw.replace(b"///9  ", b"///9\t "))

    def test_vendor_fixture_and_publication_limit(self):
        raw = Path(__file__).with_name("fixtures").joinpath("real-cachyos-limine.conf").read_bytes()
        header, entries = b._menu(raw)
        self.assertEqual(header["remember_last_entry"], "yes")
        self.assertEqual(len(entries), 10)
        self.assertEqual(list(entries)[2], "CachyOS.Snapshots.42-----2026-11-25-02-19-36.linux-cachyos")
        self.assertEqual(list(entries)[-1], "EFI-fallback")
        ids = ["A" * 231] * 8 + ["B" * 191, "C"]
        self.assertEqual(b._published(ids), ids[:-1])
        with self.assertRaises(ValueError):
            b._menu(raw.replace(b"//linux-cachyos-lts", b"//linux-cachyos"))

    def test_uncertain_ready_state(self):
        self.fake["/run/udev/data/b8:1"] = b"E:ID_PART_ENTRY_UUID=wrong"
        self.assertIsNone(b.current_target())
        self.fake["/run/udev/data/b8:1"] = f"E:ID_PART_ENTRY_UUID={PART}\n".encode()
        self.fake["/proc/cmdline"] += b"rootflags=subvol=@"
        self.assertIsNone(b.current_target())
        self.boot(False)
        (self.space / "limine").mkdir()
        (self.space / "limine/limine.conf").write_bytes(b"shadow")
        self.assertIsNone(b.current_target())

    def test_unproven_or_replaced(self):
        for change in (dict(volume="other"), dict(kernel="same name"), dict(initramfs="other"),
                       dict(boot=b.current_target()["boot"]), dict(snapshot="42"), dict(generation=True)):
            self.assertIsNone(b.choose_target([dict(self.old, **change), self.old]))
        self.gen += 1
        self.assertIsNone(b.choose_target([self.old]))
        self.gen -= 1
        self.flags = 0
        self.assertIsNone(b.choose_target([self.old]))

    def test_missing_checksums_or_changed_menu(self):
        next((self.space / MID / "limine_history").iterdir()).write_bytes(b"other")
        self.assertIsNone(b.choose_target([self.old]))
        self.menu.write_text(self.menu.read_text() + "# post-boot edit\n")
        self.assertIsNone(b.current_target())

    def test_firmware_and_measurement_uncertainty(self):
        for key, value in (("LoaderInfo", "Limine 12.11.3"), ("LoaderFeatures", bytes(8)),
                           ("LoaderEntries", NORMAL), ("LoaderEntrySelected", b"x\0"),
                           ("LoaderEntries", NORMAL + "\0" + SNAP + "\0" + SNAP)):
            with self.subTest(key=key):
                previous = b._var(key).read_bytes()
                self.var(key, value)
                self.assertIsNone(b.current_target())
                b._var(key).write_bytes(previous)
        for data in (self.fake[self.log][:-1], bytes(128), b""):
            self.fake[self.log] = data
            self.assertIsNone(b.current_target())

    def test_repeated_or_ambiguous(self):
        for header in ("remember_LAST_entry: YES\n", "default_entry: 3\n", "timeout: no\n",
                       "hash_mismatch_panic: no\n", "remember_last_entry: no\nremember_last_entry: yes\n"):
            self.boot(False, header)
            self.assertIsNone(b.choose_target([self.old]))
        self.boot(True)
        self.fake["/proc/self/mountinfo"] = self.fake["/proc/self/mountinfo"].replace(b"/sysroot", b"/wrong")
        self.assertIsNone(b.current_target())

    def test_capability_is_not_authority(self):
        self.offer()
        self.assertFalse(b.rescue_supported(self.old))
        self.assertFalse(b.arm_once(self.old))
        self.assertFalse(self.stock.exists() or self.one.exists())

    @patch.object(b, "_qualified_route", return_value=True)
    def test_no_stock_fallback_or_wrong_target(self, checked):
        self.assertFalse(b.arm_once(self.old))
        self.offer(name=NORMAL)
        self.assertFalse(b.arm_once(self.old))
        self.offer()
        self.cap.unlink()
        self.assertFalse(b.arm_once(self.old))
        self.assertFalse(self.stock.exists() or self.one.exists())

    @patch.object(b, "_qualified_route", return_value=True)
    def test_conflicting_capability(self, checked):
        self.offer()
        good = self.cap.read_bytes()
        for pos in (0, 4, 8, 10, 12, 28, 91):
            bad = bytearray(good)
            bad[pos] = 0 if pos == 4 else bad[pos] ^ 1
            self.cap.write_bytes(bad)
            self.assertFalse(b.arm_once(self.old))
        self.cap.write_bytes(good + b"\0")
        self.assertFalse(b.rescue_supported(self.old))
        self.offer()
        for key in ("SecureBoot", "SetupMode", "BootCurrent"):
            var = b._var(key, b._GLOBAL)
            prev = var.read_bytes()
            var.write_bytes(prev[:4] + b"\x02")
            self.assertFalse(b.arm_once(self.old))
            var.write_bytes(prev)
        self.assertFalse(self.stock.exists() or self.one.exists())

    @patch.object(b, "_qualified_route", return_value=True)
    def test_remembered_ordinary_only(self, checked):
        self.offer("remember_last_entry: yes\n")
        for path in (b"BrOS/Snapshots/41\0", b"BrOS/linux-cachyos", b"BrOS/linux-cachyos-lts\0"):
            self.last.write_bytes(b"\x07\0\0\0" + path)
            self.assertFalse(b.arm_once(self.old))
        saved = b"\x07\0\0\0BrOS/linux-cachyos\0"
        self.last.write_bytes(saved)
        self.assertTrue(b.rescue_supported(self.old))
        self.assertTrue(b.arm_once(self.old))
        self.assertTrue(b.disarm_owned(self.old))
        self.assertEqual(self.last.read_bytes(), saved)
        self.assertFalse(self.stock.exists())

    @patch.object(b, "_qualified_route", side_effect=[True, False])
    def test_lost_authority_after_write(self, checked):
        self.offer()
        self.assertFalse(b.arm_once(self.old))
        self.assertFalse(self.one.exists())

    @patch.object(b, "_qualified_route", return_value=True)
    def test_expiry_boundary(self, checked):
        self.offer()
        b.time.gmtime.return_value = time.struct_time((2026, 12, 16, 23, 55, 0, 2, 350, 0))
        self.assertFalse(b.rescue_supported(self.old))
        self.assertFalse(b.arm_once(self.old))
        self.assertFalse(self.one.exists())

    def test_competing_intent_after_creation(self):
        self.offer()
        def route(*args):
            if self.one.exists():
                self.stock.write_bytes(b"other")
            return True
        with patch.object(b, "_qualified_route", side_effect=route):
            self.assertFalse(b.arm_once(self.old))
        self.assertFalse(self.one.exists())
        self.assertEqual(self.stock.read_bytes(), b"other")

    @patch.object(b, "_qualified_route", return_value=True)
    def test_unconfirmed_cancel(self, checked):
        self.offer()
        self.assertTrue(b.arm_once(self.old))
        with patch.object(Path, "unlink", side_effect=PermissionError()):
            self.assertFalse(b.disarm_owned(self.old))
        self.assertTrue(self.one.exists())
        self.assertFalse(b.arm_once(self.old))
        self.assertTrue(b.disarm_owned(self.old))

    @patch.object(b, "_qualified_route", return_value=True)
    def test_exclusive_readback_and_cancel(self, checked):
        self.offer()
        self.assertTrue(b.arm_once(self.old))
        self.assertEqual(self.one.read_bytes(), b"\x07\0\0\0" + self.ticket + struct.pack("<II", 20261216, 3600))
        self.assertFalse(b.arm_once(self.old))
        self.assertFalse(b.disarm_owned(dict(self.old, entry=NORMAL)))
        self.assertTrue(b.disarm_owned(self.old))
        self.assertFalse(self.one.exists())
        self.assertFalse(b.disarm_owned(self.old))

    @patch.object(b, "_qualified_route", return_value=True)
    def test_foreign_intent(self, checked):
        self.offer()
        for path in (self.one, self.stock, b._var("BootNext", b._GLOBAL), b._var("LoaderConfigTimeoutOneShot")):
            path.write_bytes(b"other")
            self.assertFalse(b.arm_once(self.old))
            self.assertFalse(b.disarm_owned(self.old))
            self.assertEqual(path.read_bytes(), b"other")
            path.unlink()
        self.assertTrue(b.arm_once(self.old))
        replacement = self.space / "replacement"
        replacement.write_bytes(self.one.read_bytes())
        replacement.replace(self.one)
        self.assertFalse(b.disarm_owned(self.old))
        self.assertTrue(self.one.exists())

    @patch.object(b, "_qualified_route", return_value=True)
    def test_race_and_readback_failure(self, checked):
        self.offer()
        with patch.object(b, "_free", return_value=True):
            self.one.write_bytes(b"race")
            self.assertFalse(b.arm_once(self.old))
            self.assertEqual(self.one.read_bytes(), b"race")
            self.one.unlink()
        with patch.object(b, "_matches", side_effect=[OSError(), True]):
            self.assertFalse(b.arm_once(self.old))
            self.assertFalse(self.one.exists())

    @patch.object(b, "_qualified_route", return_value=True)
    def test_refuse_changed_payload(self, checked):
        self.offer()
        self.assertTrue(b.arm_once(self.old))
        self.one.write_bytes(b"another selection")
        self.assertFalse(b.disarm_owned(self.old))
        self.assertEqual(self.one.read_bytes(), b"another selection")


if __name__ == "__main__":
    unittest.main()
