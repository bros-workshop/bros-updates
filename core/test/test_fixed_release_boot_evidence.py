"""Validate stock EFI enrollment and the supported boot path with fixture files."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import fixed_release_recovery as recovery


PARTUUID = uuid.UUID("4c4630c4-c6ca-44bd-b2df-cf980d9b5a3b")
OTHER_PARTITION = uuid.UUID("10303d5b-8568-43d5-af91-a717f4aa509b")
BROS_LOADER = "EFI/BrOS/grubx64.efi"
FALLBACK = "EFI/BOOT/grubx64.efi"


def node(kind, subtype, payload=b""):
    return struct.pack("<BBH", kind, subtype, len(payload) + 4) + payload


class BootEvidence(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="fixed-efi-test-")))
        self.variables = self.root / "sys/firmware/efi/efivars"
        self.variables.mkdir(parents=True)
        self.variables.joinpath(f"SecureBoot-{recovery.EFI_GLOBAL}").write_bytes(b"\0" * 4 + b"\1")
        self.cert = self.write("boot/BROS-PC.CER", b"fixture DER")
        x509 = uuid.UUID("a5c059a1-94e4-4aa7-87b5-ab155c2bf072")
        signature = PARTUUID.bytes_le + self.cert.read_bytes()
        self.variables.joinpath("MokListRT-fixture").write_bytes(
            b"\0" * 4 + struct.pack("<16sIII", x509.bytes_le, 28 + len(signature), 0, len(signature)) + signature)
        self.write("var/lib/bros-secureboot/vendor/shimx64.efi.signed", b"fixture shim")
        self.write("boot/EFI/BrOS/shimx64.efi", b"fixture shim")
        self.write("boot/EFI/BOOT/BOOTX64.EFI", b"fixture shim")
        self.verifier = self.write("usr/bin/verify-fixture", b"fixture verifier")
        self.enrollment_prefix = b"fixed loader\0CONFIG_B2SUM_SIGNATURE++"
        self.enrollment_suffix = b"\0fixed tail"
        self.write("usr/share/limine/BOOTX64.EFI", self.enrollment_prefix + b"0" * 128 + self.enrollment_suffix)
        menu = self.write("boot/limine.conf", b"timeout: 5\n").read_bytes()
        self.raw = self.write("boot/" + recovery.RAW_LIMINE,
                              self.enrollment_prefix + hashlib.blake2b(menu).hexdigest().encode() +
                              self.enrollment_suffix)
        self.write("boot/" + BROS_LOADER, self.raw.read_bytes() + b"fixture BrOS signature")
        self.write("boot/" + FALLBACK, self.raw.read_bytes() + b"fixture fallback signature")
        self.boot_current()

    def write(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def boot_current(self, partition=PARTUUID, name=r"\EFI\BOOT\BOOTX64.EFI"):
        disk = node(4, 1, struct.pack("<IQQ16sBB", 1, 2048, 1024, partition.bytes_le, 2, 2))
        file = node(4, 4, (name + "\0").encode("utf-16-le")) if name is not None else b""
        nodes = disk + file + node(0x7f, 0xff)
        self.variables.joinpath(f"BootCurrent-{recovery.EFI_GLOBAL}").write_bytes(
            b"\0" * 4 + struct.pack("<H", 7))
        self.variables.joinpath(f"Boot0007-{recovery.EFI_GLOBAL}").write_bytes(
            b"\0" * 4 + struct.pack("<IH", 1, len(nodes)) + "Fixture\0".encode("utf-16-le") + nodes)

    def read_device(self, args, **kwargs):
        if args[0] == "/usr/bin/findmnt":
            self.assertEqual(args, ["/usr/bin/findmnt", "-nro", "SOURCE", "--mountpoint", self.root / "boot"])
            return "/dev/fixture-esp\n"
        self.assertEqual(args, ["/usr/bin/lsblk", "-ndo", "PARTUUID", "--", "/dev/fixture-esp"])
        return f"{PARTUUID}\n"

    def test_raw_loader_retains_its_checkpoint_code_even_with_a_newer_package(self):
        for packaged in (self.enrollment_prefix, b"newer package" + self.enrollment_prefix):
            with self.subTest(packaged=packaged):
                self.write("usr/share/limine/BOOTX64.EFI", packaged + b"0" * 128 + self.enrollment_suffix)
                checkpoint = recovery.loader_checkpoint(self.root / "boot")
                self.assertFalse(checkpoint["stale_raw"])
                recovery.verify_raw_limine(self.root, checkpoint["codes"][recovery.RAW_LIMINE])

    def test_boot_evidence_changes_names_keys_and_paths_without_values(self):
        before = {"mounts": ["boot"], "BootOrder": "before", "boot": {"limine.conf": "before"}}
        after = {"mounts": ["boot"], "BootOrder": "after", "boot": {"loader/random-seed": "after"}}
        self.assertEqual(recovery.boot_evidence_changes(before, after),
                         ["BootOrder", "/boot/limine.conf", "/boot/loader/random-seed"])
        self.assertEqual(recovery.boot_evidence_changes(before, before), [])
        self.assertEqual(recovery.boot_evidence_changes({"boot": None}, {"boot": {}}), ["/boot"])

    def test_stock_refresh_only_admits_history_and_enrollment(self):
        machine = "a" * 32
        self.write("etc/machine-id", machine.encode())
        for loader in (BROS_LOADER, FALLBACK):
            (self.root / "boot" / loader).unlink()
        self.variables.joinpath(f"SecureBoot-{recovery.EFI_GLOBAL}").write_bytes(b"\0" * 5)
        index = f"{machine}/limine_history/snapshots.json"
        self.write(f"boot/{index}", b"history before")
        image = self.write(f"boot/{machine}/linux-cachyos/initramfs", b"original image")
        history_image = f"boot/{machine}/limine_history/initramfs_sha256_{recovery.digest(image)}"
        menu = b"timeout: 5\n/+BrOS\n  //linux-cachyos\n  protocol: linux\n"
        parents = b"     //Snapshots\n     ### Auto-generated by limine-snapper-sync\n"
        last_entry = b"/Firmware Setup\nprotocol: efi\n"

        def write_menu(contents, *, code=self.enrollment_prefix):
            self.write("boot/limine.conf", contents)
            field = hashlib.blake2b(contents).hexdigest().encode()
            self.raw.write_bytes(code + field + self.enrollment_suffix)

        def measure():
            fresh = recovery.boot_evidence(self.root)
            # The production ESP is mounted root-owned. The fixture can run as a user.
            for row in fresh["boot"].values():
                if row[0] == "file":
                    row[2:4] = [0, 0]
            return fresh

        write_menu(menu + parents + b"     ///4\n" + last_entry)
        checkpoint = recovery.stock_boot_checkpoint(self.root)
        before = measure()
        self.assertEqual(recovery.reconcile_stock_boot(self.root, before, before, checkpoint, None), [])
        updated = menu + parents + b"     ///5\n     ///4\n" + last_entry
        write_menu(updated)
        self.write(f"boot/{index}.old", b"history before")
        self.write(f"boot/{index}", b"history after")
        self.write(history_image, image.read_bytes())
        after = measure()
        changed = recovery.reconcile_stock_boot(self.root, before, after, checkpoint, None)
        self.assertEqual(set(changed), {"/boot/limine.conf", f"/boot/{recovery.RAW_LIMINE}",
                                       f"/boot/{index}", f"/boot/{index}.old", f"/{history_image}"})

        write_menu(updated.replace(b"protocol: efi", b"protocol: linux"))
        with self.assertRaisesRegex(ValueError, "/boot/limine.conf"):
            recovery.reconcile_stock_boot(self.root, before, measure(), checkpoint, None)
        write_menu(updated, code=b"changed loader " + self.enrollment_prefix)
        with self.assertRaisesRegex(ValueError, "raw Limine code differs"):
            recovery.reconcile_stock_boot(self.root, before, measure(), checkpoint, None)
        write_menu(updated)
        self.write(history_image, b"unexpected image")
        with self.assertRaisesRegex(ValueError, "initramfs_sha256"):
            recovery.reconcile_stock_boot(self.root, before, measure(), checkpoint, None)
        with self.assertRaisesRegex(ValueError, "BootOrder"):
            recovery.reconcile_stock_boot(self.root, before, after | {"BootOrder": "new"}, checkpoint, None)

    def test_stale_raw_menu_is_recorded_then_checked_against_the_current_menu(self):
        original = self.raw.read_bytes()
        offset = len(self.enrollment_prefix)
        end = offset + 128
        self.raw.write_bytes(original[:offset] + b"0" * 128 + original[end:])
        checkpoint = recovery.loader_checkpoint(self.root / "boot")
        self.assertTrue(checkpoint["stale_raw"])
        code = checkpoint["codes"][recovery.RAW_LIMINE]
        with self.assertRaisesRegex(ValueError, "current boot menu"):
            recovery.verify_raw_limine(self.root, code)
        self.raw.write_bytes(original)
        recovery.verify_raw_limine(self.root, code)
        self.raw.write_bytes(b"x" + original[1:])
        with self.assertRaisesRegex(ValueError, "differs from its checkpoint"):
            recovery.verify_raw_limine(self.root, code)
        self.raw.write_bytes(original + recovery.LIMINE_ENROLLMENT + b"0" * 128)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            recovery.loader_checkpoint(self.root / "boot")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            recovery.verify_raw_limine(self.root, code)

    def test_signed_pe_identity_ignores_signing_metadata_and_checks_the_remaining_image(self):
        pe = 64
        optional = pe + 24
        section = optional + 240
        end = 960

        def image(field, certificate, code=b"loader program", check=1, timestamp=1):
            buf = bytearray(end)
            buf[:2] = b"MZ"
            struct.pack_into("<I", buf, 60, pe)
            buf[pe:pe + 4] = b"PE\0\0"
            struct.pack_into("<H", buf, pe + 6, 1)
            struct.pack_into("<I", buf, pe + 8, timestamp)
            struct.pack_into("<H", buf, pe + 20, 240)
            struct.pack_into("<H", buf, optional, 0x20b)
            struct.pack_into("<I", buf, optional + 64, check)
            struct.pack_into("<I", buf, optional + 108, 16)
            struct.pack_into("<II", buf, optional + 144, end, len(certificate))
            struct.pack_into("<II", buf, section + 16, 400, 512)
            payload = code + recovery.LIMINE_ENROLLMENT + field
            buf[512:512 + len(payload)] = payload
            return bytes(buf) + certificate

        field = recovery.boot_menu_checksum(self.root / "boot")
        self.write("boot/" + BROS_LOADER, image(field, b"old signature"))
        checkpoint = recovery.loader_checkpoint(self.root / "boot")
        self.write("boot/" + BROS_LOADER, image(field, b"changed signature table", check=2, timestamp=2))
        self.variables.joinpath(f"SecureBoot-{recovery.EFI_GLOBAL}").write_bytes(b"\0" * 5)
        recovery.verify_changed_efi(self.root, {BROS_LOADER}, self.verifier, checkpoint=checkpoint)
        self.write("boot/" + BROS_LOADER, image(field, b"changed signature table", code=b"bad loader"))
        with self.assertRaisesRegex(ValueError, "differs from its checkpoint"):
            recovery.verify_changed_efi(self.root, {BROS_LOADER}, self.verifier, checkpoint=checkpoint)

    def test_verifies_both_changed_loader_and_the_other_booted_loader(self):
        checks = []
        rejected = None
        checkpoint = recovery.loader_checkpoint(self.root / "boot")

        def verify(args, **kwargs):
            if args[0] == "/usr/bin/openssl":
                self.assertEqual(args[1:6], ["x509", "-inform", "DER", "-in", self.cert])
                args[-1].write_bytes(b"fixture PEM")
                return subprocess.CompletedProcess(args, 0)
            self.assertEqual(args[:2], [self.verifier, "--cert"])
            self.assertEqual(args[2].read_bytes(), b"fixture PEM")
            checks.append(args[3].relative_to(self.root / "boot").as_posix())
            return subprocess.CompletedProcess(args, int(checks[-1] == rejected))

        with (patch.object(recovery, "owned", side_effect=lambda path, **_: path),
              patch.object(recovery.subprocess, "check_output", side_effect=self.read_device),
              patch.object(recovery.subprocess, "run", side_effect=verify)):
            recovery.verify_changed_efi(self.root, {recovery.RAW_LIMINE, BROS_LOADER}, self.verifier,
                                        checkpoint=checkpoint)
            self.assertEqual(checks, sorted([BROS_LOADER, FALLBACK]))
            rejected = FALLBACK
            with self.assertRaisesRegex(ValueError, FALLBACK):
                recovery.verify_changed_efi(self.root, {recovery.RAW_LIMINE, BROS_LOADER}, self.verifier,
                                        checkpoint=checkpoint)
            rejected = None
            self.write("boot/" + FALLBACK, self.enrollment_prefix + b"0" * 128 + self.enrollment_suffix)
            with self.assertRaisesRegex(ValueError, "current boot menu"):
                recovery.verify_changed_efi(self.root, {recovery.RAW_LIMINE, BROS_LOADER}, self.verifier,
                                        checkpoint=checkpoint)

    def test_booted_loader_must_be_on_the_mounted_partition(self):
        self.boot_current(OTHER_PARTITION)
        with (patch.object(recovery, "owned", side_effect=lambda path, **_: path),
              patch.object(recovery.subprocess, "check_output", side_effect=self.read_device),
              patch.object(recovery.subprocess, "run") as sign_check):
            with self.assertRaisesRegex(ValueError, "another EFI partition"):
                recovery.verify_changed_efi(self.root, {BROS_LOADER}, self.verifier)
            sign_check.assert_not_called()

    def test_firmware_known_disk_only_and_unrecognized_paths(self):
        with (patch.object(recovery, "owned", side_effect=lambda path, **_: path),
              patch.object(recovery.subprocess, "check_output", side_effect=self.read_device)):
            for path, loaders in ((r"\EFI\BrOS\shimx64.efi", {BROS_LOADER}),
                                  (r"\EFI\BOOT\BOOTX64.EFI", {FALLBACK}),
                                  (None, {FALLBACK}),
                                  (r"\EFI\firmware\other.efi", {BROS_LOADER, FALLBACK})):
                with self.subTest(path=path):
                    self.boot_current(name=path)
                    self.assertEqual(recovery.booted_shims(self.root), loaders)
            self.variables.joinpath(f"BootCurrent-{recovery.EFI_GLOBAL}").unlink()
            self.assertEqual(recovery.booted_shims(self.root), {BROS_LOADER, FALLBACK})
            self.write("boot/EFI/BOOT/BOOTX64.EFI", b"different shim")
            with self.assertRaisesRegex(ValueError, "differs from the installed copy"):
                recovery.booted_shims(self.root)

    def test_secure_boot_off_with_raw_limine_only_checks_enrollment(self):
        self.boot_current(name=r"\EFI\limine\limine_x64.efi")
        self.variables.joinpath(f"SecureBoot-{recovery.EFI_GLOBAL}").write_bytes(b"\0" * 5)
        checkpoint = recovery.loader_checkpoint(self.root / "boot")
        with patch.object(recovery.subprocess, "run") as verify:
            recovery.verify_changed_efi(self.root, {recovery.RAW_LIMINE}, self.verifier, checkpoint=checkpoint)
            original = self.raw.read_bytes()
            self.raw.write_bytes(b"x" + original[1:])
            with self.assertRaisesRegex(ValueError, "differs from its checkpoint"):
                recovery.verify_changed_efi(self.root, {recovery.RAW_LIMINE}, self.verifier, checkpoint=checkpoint)
            verify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
