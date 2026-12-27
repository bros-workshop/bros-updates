"""Validate stock EFI enrollment and the supported boot path with fixture files."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import fcntl
import hashlib
import json
import os
import shutil
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import fixed_release_apply as apply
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

    def moved_entry(self, **changes):
        # The v12 guest originally booted Boot0004 on p1. Moving BrOS to
        # p5 preserved the GUID and loader but OVMF allocated Boot0003.
        def put(name, data):
            (self.variables / f"{name}-{recovery.EFI_GLOBAL}").write_bytes(b"\0"*4 + data)

        def write(number, slot, *, partition=PARTUUID, path=r"\EFI\BrOS\shimx64.efi",
                  order=(1, 2, 0), extra=b""):
            hd = node(4, 1, struct.pack("<IQQ16sBB", slot, 2048, 8388608, partition.bytes_le, 2, 2))
            nodes = hd + node(4, 4, (path + "\0").encode("utf-16-le")) + node(0x7f, 0xff)
            put("BootCurrent", struct.pack("<H", number))
            put("BootOrder", struct.pack("<4H", number, *order))
            put(f"Boot{number:04X}", struct.pack("<IH", 1, len(nodes)) + "BrOS\0".encode("utf-16-le") + nodes + extra)

        write(4, 1)
        prior = recovery.boot_evidence(self.root)
        (self.variables / f"Boot0004-{recovery.EFI_GLOBAL}").unlink()
        write(**({"number": 3, "slot": 5} | changes))
        return prior

    def test_cut_update_restores_despite_changed_order_but_keeps_partition_and_file_checks(self):
        prior = self.moved_entry(order=(2, 1, 0))
        pin = {"partuuid": str(PARTUUID)}
        saved = {"esp": pin, "boot": prior}
        with patch.object(recovery.boot_identity, "bind", return_value=pin) as bind:
            with self.assertRaises(ValueError):
                recovery.startup_before_restore(self.root, saved, "active")
            for phase in ("prepared", "packages-applied", "restoring"):
                self.assertIsNone(recovery.startup_before_restore(self.root, saved, phase))
                bind.assert_called_with(self.root, expected=pin)
            bind.side_effect = ValueError("wrong drive")
            with self.assertRaisesRegex(ValueError, "wrong drive"):
                recovery.startup_before_restore(self.root, saved, "restoring")
        with patch("sys.stderr") as report:
            recovery.verify_interrupted_boot(self.root, prior)
            self.assertIn("startup choices changed", str(report.write.call_args_list))
        key = self.variables / f"SecureBoot-{recovery.EFI_GLOBAL}"
        key.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            recovery.verify_interrupted_boot(self.root, prior)
        key.unlink()
        (self.root / "boot/limine.conf").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            recovery.verify_interrupted_boot(self.root, prior)

    def test_undo_accepts_the_same_loader_after_firmware_and_partition_renumbering(self):
        prior = self.moved_entry()
        pin = {"partuuid": str(PARTUUID)}
        expected = recovery.recovery_boot(self.root, prior, pin)
        self.assertIn(f"Boot0004-{recovery.EFI_GLOBAL}", prior)
        self.assertNotIn(f"Boot0004-{recovery.EFI_GLOBAL}", expected)
        recovery.verify_boot(self.root, None, expected)
        (self.root / "boot/limine.conf").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Boot or EFI"):
            recovery.verify_boot(self.root, None, expected)

    def test_undo_rechecks_the_approved_entry_after_restore(self):
        prior = self.moved_entry(slot=1)
        expected = recovery.recovery_boot(self.root, prior, {"partuuid": str(PARTUUID)})
        recovery.verify_boot(self.root, None, expected)
        (self.variables / f"Boot0003-{recovery.EFI_GLOBAL}").write_bytes(b"changed while restoring")
        with self.assertRaisesRegex(ValueError, "Boot or EFI"):
            recovery.verify_boot(self.root, None, expected)

    def test_undo_rejects_changes_other_than_the_two_slot_numbers(self):
        for changes in (dict(partition=OTHER_PARTITION), dict(path=r"\EFI\BOOT\BOOTX64.EFI"),
                        dict(path=r"\EFI\Microsoft\Boot\bootmgfw.efi"), dict(extra=b"changed"),
                        dict(order=(2, 1, 0))):
            with self.subTest(changes=changes):
                prior = self.moved_entry(**changes)
                with self.assertRaisesRegex(ValueError, "firmware startup"):
                    recovery.recovery_boot(self.root, prior, {"partuuid": str(PARTUUID)})
                (self.variables / f"Boot0003-{recovery.EFI_GLOBAL}").unlink()

    def test_undo_preserves_efi_trust_and_other_boot_choices(self):
        prior = self.moved_entry()
        for name in ("SecureBoot", "Boot0007"):
            path = self.variables / f"{name}-{recovery.EFI_GLOBAL}"
            before = path.read_bytes()
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "firmware startup"):
                recovery.recovery_boot(self.root, prior, {"partuuid": str(PARTUUID)})
            path.write_bytes(before)
        with self.assertRaisesRegex(ValueError, "firmware startup"):
            recovery.recovery_boot(self.root, prior, {"partuuid": str(OTHER_PARTITION)})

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

    def test_kept_menu_checks_both_slots_even_when_only_the_copy_changed(self):
        self.write("etc/machine-id", b"a" * 32)
        checkpoint = recovery.loader_checkpoint(self.root / "boot")
        before = recovery.boot_evidence(self.root)
        menu = (self.root / "boot/limine.conf").read_bytes()
        kept = self.write("boot/limine.conf.good", menu)
        checked = []

        def verify(args, **kwargs):
            if args[0] == self.verifier:
                checked.append(args[-1].relative_to(self.root / "boot").as_posix())
            else:
                self.assertEqual(args[0], "/usr/bin/openssl")
            return subprocess.CompletedProcess(args, 0)

        def validate(baseline=before):
            recovery.verify_root_hook_boot(self.root, baseline, verifier=self.verifier, loader_enrollment=checkpoint)

        with (patch.object(recovery, "owned", side_effect=lambda path, **_: path),
              patch.object(recovery.subprocess, "check_output", side_effect=self.read_device),
              patch.object(recovery.subprocess, "run", side_effect=verify)):
            validate()
            self.assertEqual(checked, sorted([BROS_LOADER, FALLBACK]))
            kept.write_bytes(menu + b"# extra")
            with self.assertRaisesRegex(ValueError, "limine.conf.good"):
                validate()
            kept.write_bytes(menu)
            for name in (BROS_LOADER, FALLBACK):
                loader = self.root / "boot" / name
                original = loader.read_bytes()
                loader.write_bytes(self.enrollment_prefix + b"f" * 128)
                # The loader was already stale at checkpoint time.
                with self.assertRaisesRegex(ValueError, "limine.conf.good"):
                    validate(before | {"boot": before["boot"] | {name: recovery.describe(loader, boot=True)}})
                loader.unlink()
                with self.assertRaisesRegex(ValueError, "limine.conf.good"):
                    validate(before | {"boot": {k: v for k, v in before["boot"].items() if k != name}})
                loader.write_bytes(original)
            other = self.write("boot/limine.conf.other", menu)
            with self.assertRaisesRegex(ValueError, "protected boot files"):
                validate()
            other.unlink()
            copied = recovery.boot_evidence(self.root)
            kept.unlink()
            with self.assertRaisesRegex(ValueError, "protected boot files"):
                validate(copied)
            kept.symlink_to("limine.conf")
            with self.assertRaisesRegex(ValueError, "protected boot files"):
                validate()

    def test_unsigned_raw_loader_cannot_authorize_a_kept_menu(self):
        self.write("etc/machine-id", b"a" * 32)
        self.variables.joinpath(f"SecureBoot-{recovery.EFI_GLOBAL}").write_bytes(bytes(5))
        for name in (BROS_LOADER, FALLBACK):
            (self.root / "boot" / name).unlink()
        before = recovery.boot_evidence(self.root)
        self.write("boot/limine.conf.good", (self.root / "boot/limine.conf").read_bytes())
        with self.assertRaisesRegex(ValueError, "limine.conf.good"):
            recovery.verify_root_hook_boot(self.root, before, loader_enrollment=recovery.loader_checkpoint(self.root / "boot"))

    def test_stock_zero_checksum_requires_original_zeros_and_secure_boot_off(self):
        raw = recovery.RAW_LIMINE
        state = self.variables / f"SecureBoot-{recovery.EFI_GLOBAL}"
        original = self.raw.read_bytes()
        enrolled = recovery.loader_checkpoint(self.root / "boot")
        zeros = self.enrollment_prefix + b"0" * 128 + self.enrollment_suffix
        self.raw.write_bytes(zeros)
        stock = recovery.loader_checkpoint(self.root / "boot")

        def verify(checkpoint=stock):
            recovery.verify_changed_efi(self.root, {raw}, None, checkpoint=checkpoint)

        for value in (b"\1", b"\2", b"", None):
            if value is None:
                state.unlink()
            else:
                state.write_bytes(bytes(4) + value)
            with self.assertRaisesRegex(ValueError, "current boot menu"):
                verify()
        other = self.variables / "SecureBoot-foreign"
        other.write_bytes(bytes(5))
        with self.assertRaisesRegex(ValueError, "current boot menu"):
            verify()
        state.write_bytes(bytes(5))
        with self.assertRaisesRegex(ValueError, "current boot menu"):
            verify()
        other.unlink()
        verify()
        with self.assertRaisesRegex(ValueError, "current boot menu"):
            verify(enrolled)
        for field in (b"0" * 127 + b"1", bytes(128)):
            self.raw.write_bytes(self.enrollment_prefix + field + self.enrollment_suffix)
            with self.assertRaisesRegex(ValueError, "current boot menu"):
                verify()
        self.raw.write_bytes(b"!" + zeros[1:])
        with self.assertRaisesRegex(ValueError, "differs from its checkpoint"):
            verify()
        self.raw.write_bytes(original)
        verify()
        self.raw.write_bytes(zeros)
        self.write("etc/machine-id", b"a" * 32)
        before = recovery.boot_evidence(self.root)
        menu = self.root / "boot/limine.conf"
        contents = menu.read_bytes()
        menu.write_bytes(contents + b"# updated menu\n")
        recovery.verify_root_hook_boot(self.root, before, loader_enrollment=stock)
        menu.write_bytes(contents)
        recovery.verify_boot(self.root, None, before)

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


class SignedUpdate(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root, self.signed = work / "installed", work / "release"
        self.snapshot, self.saved = work / "snapshot", work / "saved"
        self.saved.mkdir()
        self.refresh = self.root / "usr/lib/bros-install/refresh-secure-boot"
        self.refresh.parent.mkdir(parents=True)
        (self.root / "run").mkdir()
        (self.root / "run/bros-secureboot.lock").touch(mode=0o600)
        self.refresh.write_bytes(b"previous signer")
        self.refresh.chmod(0o755)
        self.post = self.root / "etc/boot/hooks/post.d/95-bros-sign"
        self.post.parent.mkdir(parents=True)
        self.post.symlink_to(self.refresh)
        self.pre = self.root / "etc/boot/hooks/pre.d/05-bros-boot-settle"
        self.pre.parent.mkdir()
        self.deploy = self.root / "etc/pacman.d/hooks/80-limine-efi-deploy.hook"
        self.deploy.parent.mkdir(parents=True)
        self.deploy.write_bytes(b"[Trigger]\nTarget = limine\n[Action]\nExec = /usr/lib/bros-install/refresh-secure-boot\n")
        self.state = self.root / "var/lib/bros-secureboot"
        (self.state / "vendor").mkdir(parents=True)
        for name in ("machine.key", "machine.pem", "vendor/shimx64.efi.signed", "vendor/mmx64.efi.signed"):
            (self.state / name).write_bytes(b"fixture")
        self.boot = self.root / "boot"
        self.boot.mkdir()
        (self.boot / "limine.conf").write_bytes(b"original menu")
        self.target = self.signed / "installer/secureboot/target"
        self.target.mkdir(parents=True)
        (self.signed / "core/lib").mkdir(parents=True)
        (self.signed / "core/lib/roles.py").write_bytes(b"role helper")
        for name in ("boot-commit", "refresh"):
            path = self.target / name
            path.write_text("#!/bin/sh\nexit 0\n")
            path.chmod(0o755)

    def test_legacy_recovery_records_both_core_hooks_even_without_a_signer(self):
        hooks = {"etc/boot/hooks/pre.d/00-bros-esp", "etc/boot/hooks/post.d/90-bros-labels"}
        journal = {"root_hooks": True}
        self.assertEqual(set(recovery.legacy_hook_paths(self.root, journal)), hooks | set(recovery.SIGNER_PATHS))
        self.refresh.unlink()
        self.assertEqual(set(recovery.legacy_hook_paths(self.root, journal)), hooks)
        self.assertEqual(recovery.legacy_hook_paths(self.root, {}), ())

    def test_incomplete_signed_release_stops_before_any_write(self):
        before = recovery.tree(self.root, boot=True)
        for name in ("boot-commit", "refresh"):
            source = self.target / name
            source.rename(self.target / "missing")
            with self.assertRaisesRegex(ValueError, name):
                apply.install_boot_signer(self.signed, self.root)
            self.assertEqual(before, recovery.tree(self.root, boot=True))
            (self.target / "missing").rename(source)

    def test_no_signer_does_not_opt_in_and_broken_signer_stops(self):
        (self.state / "machine.pem").unlink()
        before = recovery.tree(self.root, boot=True)
        with self.assertRaisesRegex(ValueError, "machine.pem is missing. No Secure Boot files were installed"):
            apply.install_boot_signer(self.signed, self.root)
        self.assertEqual(before, recovery.tree(self.root, boot=True))
        self.refresh.unlink()
        before = recovery.tree(self.root, boot=True)
        apply.install_boot_signer(self.signed, self.root)
        self.assertEqual(before, recovery.tree(self.root, boot=True))

    def test_checkpoint_and_undo_leave_windows_alone(self):
        (self.root / "etc/machine-id").write_text("1" * 32)
        windows = self.boot / "EFI/MiCrosoft/Boot"
        windows.mkdir(parents=True)
        bcd, extra = windows / "BCD", windows / "new.efi"
        bcd.write_bytes(b"at checkpoint")
        shutil.copytree(self.root, self.snapshot, symlinks=True)
        run = subprocess.run

        def local_files(args, **kwargs):
            if args[0] != "/usr/bin/sync":
                return run(args, **kwargs)

        with (patch.object(recovery.boot_identity, "bind"),
              patch.object(recovery, "mount_points", return_value=[self.boot]),
              patch.object(recovery.subprocess, "run", side_effect=local_files)):
            before = recovery.root_hook_checkpoint(self.root, self.saved, self.snapshot)
            name = bcd.relative_to(self.boot).as_posix()
            self.assertFalse((self.saved / "boot" / name).exists())
            self.assertNotIn(name, before["boot"])
            bcd.write_bytes(b"new Windows settings")
            extra.write_bytes(b"new Windows loader")
            original = {p: (p.stat().st_ino, p.stat().st_ctime_ns, p.read_bytes()) for p in (bcd, extra)}
            recovery.verify_root_hook_boot(self.root, before)
            recovery.restore_root_hooks(self.root, self.saved, self.snapshot, {"boot": before})
            self.assertEqual(original, {p: (p.stat().st_ino, p.stat().st_ctime_ns, p.read_bytes()) for p in (bcd, extra)})
            recovery.verify_boot(self.root, self.saved, before)

    def test_later_snapshot_sync_may_refresh_the_stamp_but_not_the_signer(self):
        stamp = self.state / "published.json"
        stamp.write_bytes(b"prior cache")
        stamp.chmod(0o644)
        self.pre.symlink_to(self.refresh)
        package = self.root / "usr/share/limine/BOOTX64.EFI"
        for path in (package, self.boot / BROS_LOADER, self.boot / FALLBACK):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"loader")
        shutil.copytree(self.root, self.snapshot, symlinks=True)
        updated = {"package": recovery.digest(package), "menu": recovery.boot_menu_checksum(self.boot).decode(),
                   "loader": recovery.digest(self.boot / BROS_LOADER)}
        stamp.chmod(0o600)
        with (patch.object(recovery.boot_identity, "bind"),
              patch.object(recovery, "mount_points", return_value=[self.boot]),
              patch.object(recovery.subprocess, "run") as run):
            def copy_boot(args, **kwargs):
                if args[0] == "/usr/bin/rsync":
                    shutil.copytree(self.boot, args[-1])

            run.side_effect = copy_boot
            recovery.root_hook_checkpoint(self.root, self.saved, self.snapshot)
            shutil.rmtree(self.saved / "boot")
            stamp.write_text(json.dumps(updated))
            recovery.root_hook_checkpoint(self.root, self.saved, self.snapshot)
            stamp.write_text(json.dumps(updated | {"menu": "wrong"}))
            with self.assertRaisesRegex(ValueError, "cache does not match"):
                recovery.root_hook_checkpoint(self.root, self.saved, self.snapshot)
            stamp.write_text(json.dumps(updated))
            self.refresh.write_bytes(b"different signer")
            with self.assertRaisesRegex(ValueError, "System files changed"):
                recovery.root_hook_checkpoint(self.root, self.saved, self.snapshot)

    def undo_fixture(self, *, with_kept_menu=False):
        folder = "1" * 32 + "/linux-cachyos/"
        images = [folder + "initramfs", folder + "vmlinuz"]
        names = [*images, "limine.conf", BROS_LOADER, FALLBACK]
        for name in [*names, "history"]:
            path = self.boot / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"old " + name.encode())
            path.chmod(0o600)
        (self.boot / "limine.conf").write_text("".join(
            f"{field}: boot():/{name}#{hashlib.blake2b((self.boot / name).read_bytes()).hexdigest()}\n"
            for field, name in zip(("module_path", "path"), images)))
        if with_kept_menu:
            shutil.copy(self.boot / "limine.conf", self.boot / "limine.conf.good")
        shutil.copytree(self.root, self.snapshot, symlinks=True)
        shutil.copytree(self.boot, self.saved / "boot")
        saved = {"boot": recovery.boot_evidence(self.root)}
        tool = self.refresh.parent / "boot-commit"
        source = Path(__file__).resolve().parents[2] / "installer/secureboot/target/boot-commit"
        self.enterContext(patch.object(recovery.boot_identity, "bind"))
        self.enterContext(patch.object(recovery, "owned_tree", side_effect=lambda path: path))
        self.enterContext(patch.object(recovery, "owned", side_effect=lambda path, **kwargs: path))

        def updated():
            for name in [*names, "history"]:
                (self.boot / name).write_bytes(b"new " + name.encode())
            (self.boot / "limine.conf.good").write_bytes(b"new limine.conf")
            shutil.copyfile(source, tool)
            tool.chmod(0o755)

        return names, saved, tool, updated

    def check_signer_lock(self, held):
        with (self.root / "run/bros-secureboot.lock").open("a") as lock:
            if held:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_undo_removes_house_settings_from_both_menus(self):
        _, saved, _, updated = self.undo_fixture(with_kept_menu=True)
        menu, kept = self.boot / "limine.conf", self.boot / "limine.conf.good"
        before = menu.read_bytes()
        updated()
        for path in (menu, kept):
            path.write_bytes(before + b"/House settings\nprotocol: linux\ncmdline: quiet bros.house=1\n")
        writer = recovery.load_boot_writer(self.root, self.snapshot, self.saved)
        self.assertIsNotNone(writer)
        recovery.restore_root_hooks(self.root, self.saved, self.snapshot, saved, writer=writer)
        for path in (menu, kept):
            self.assertEqual(path.read_bytes(), before)

    def test_undo_falls_back_for_missing_damaged_or_incompatible_writer(self):
        _, saved, tool, updated = self.undo_fixture()
        run = subprocess.run

        def local_files(args, **kwargs):
            if args[0] == "/usr/bin/sync":
                self.check_signer_lock(True)
                return
            return run(args, **kwargs)

        with patch.object(recovery.subprocess, "run", side_effect=local_files):
            for case in ("missing", "truncated", "empty", "renamed", "missing import", "wrong exception"):
                with self.subTest(case=case):
                    updated()
                    if case == "missing":
                        tool.unlink()
                    elif case == "truncated":
                        tool.write_bytes(b"def replace(")
                    elif case == "empty":
                        tool.write_bytes(b"")
                    elif case == "renamed":
                        tool.write_text(tool.read_text().replace("check_space", "room_for"))
                    elif case == "missing import":
                        tool.write_text("import missing_bros_fixture_module")
                    else:
                        tool.write_text(tool.read_text() + "\nRefused = 42\n")
                    writer = recovery.load_boot_writer(self.root, self.snapshot, self.saved)
                    self.assertIsNone(writer)
                    recovery.restore_root_hooks(self.root, self.saved, self.snapshot, saved, writer=writer)
                    self.check_signer_lock(False)
                    self.assertFalse(tool.exists())
                    self.assertEqual(recovery.tree(self.boot, boot=True), saved["boot"]["boot"])

    def test_undo_preloaded_writer_works_without_stdlib_and_can_resume(self):
        names, saved, tool, updated = self.undo_fixture()
        updated()
        writer = recovery.load_boot_writer(self.root, self.snapshot, self.saved)
        self.assertIsNotNone(writer)
        kept = self.boot / "limine.conf.good"
        events = []
        run = subprocess.run

        def local_files(args, **kwargs):
            if args[0] == "/usr/bin/sync":
                self.assertEqual((self.boot / "history").read_bytes(), b"old history")
                if not events:
                    for name in names:
                        self.assertEqual((self.boot / name).read_bytes(), b"new " + name.encode())
                events.append("flush")
                return
            return run(args, **kwargs)

        def observe(label):
            self.check_signer_lock(True)
            self.assertEqual(kept.read_bytes(), b"new limine.conf")
            if label.endswith(":done"):
                events.append(label)
                if label == "undo:limine.conf:done":
                    raise writer["Refused"]("cut after menu")

        hooks = recovery.restore_hook_files

        def restore_hooks(*args):
            self.check_signer_lock(False)
            hooks(*args)

        writer["stops"].at = observe
        with (patch.object(sys, "path", []),
              patch.object(recovery, "restore_hook_files", side_effect=restore_hooks),
              patch.object(recovery.runpy, "run_path", side_effect=AssertionError("late load")),
              patch.object(recovery.subprocess, "run", side_effect=local_files)):
            with self.assertRaisesRegex(ValueError, "cut after menu"):
                recovery.restore_root_hooks(self.root, self.saved, self.snapshot, saved, writer=writer)
            self.check_signer_lock(False)
            self.assertEqual(events, ["flush", *(f"undo:{name}:done" for name in names[:3])])
            self.assertTrue(tool.is_file())
            self.assertEqual((self.boot / BROS_LOADER).read_bytes(), b"new " + BROS_LOADER.encode())
            recovery.restore_root_hooks(self.root, self.saved, self.snapshot, saved, writer=writer)
        self.assertEqual(events[4:], ["flush", f"undo:{BROS_LOADER}:done", f"undo:{FALLBACK}:done"])
        self.check_signer_lock(False)
        self.assertFalse(kept.exists())
        self.assertFalse(tool.exists())
        self.assertEqual(recovery.tree(self.boot, boot=True), saved["boot"]["boot"])

    def test_undo_tight_space_returns_images_to_bulk_and_rechecks_menu(self):
        names, saved, _, updated = self.undo_fixture()
        updated()
        writer = recovery.load_boot_writer(self.root, self.snapshot, self.saved)
        checks = []
        run = subprocess.run

        def local_files(args, **kwargs):
            if args[0] != "/usr/bin/sync":
                return run(args, **kwargs)

        def check(esp, changes):
            checks.append([str(path.relative_to(esp)) for path, data, label in changes])
            if len(checks) == 1:
                raise writer["Refused"]("too little space to stage the images")
            for name in names[:2]:
                self.assertEqual((self.boot / name).read_bytes(), b"old " + name.encode())
            self.assertEqual((self.boot / "limine.conf").read_bytes(), b"new limine.conf")

        writer["check_space"] = check
        with patch.object(recovery.subprocess, "run", side_effect=local_files):
            recovery.restore_root_hooks(self.root, self.saved, self.snapshot, saved, writer=writer)
        self.assertEqual(checks, [names, names[2:]])
        self.assertEqual(recovery.tree(self.boot, boot=True), saved["boot"]["boot"])

    def test_install_and_restore_exact_signer_hooks_and_boot_partition(self):
        shutil.copytree(self.root, self.snapshot, symlinks=True)
        before = recovery.tree(self.root, boot=True)
        run = subprocess.run

        def local_files(args, **kwargs):
            if args[0] == "/usr/bin/sync":
                return subprocess.CompletedProcess(args, 0)
            return run(args, **kwargs)

        with (patch.object(recovery.boot_identity, "bind"),
              patch.object(recovery, "mount_points", return_value=[self.boot]),
              patch.object(recovery.subprocess, "run", side_effect=local_files)):
            evidence = recovery.root_hook_checkpoint(self.root, self.saved, self.snapshot)
            for status in (0, 2, 100):
                (self.target / "refresh").write_text(f"#!/bin/sh\nexit {status}\n")
                if status:
                    with self.assertRaises(subprocess.CalledProcessError) as error:
                        apply.install_boot_signer(self.signed, self.root)
                    self.assertEqual(error.exception.returncode, status)
                else:
                    apply.install_boot_signer(self.signed, self.root)
                self.assertEqual(self.deploy.read_bytes().splitlines().count(b"Target = bros-limine"), 1)
                for hook in (self.pre, self.post):
                    self.assertEqual(hook.readlink(), self.refresh)
                for source, (name, mode) in apply.BOOT_SIGNER_FILES.items():
                    installed = self.refresh.parent / name
                    self.assertEqual(installed.read_bytes(), (self.signed / source).read_bytes())
                    self.assertEqual(installed.stat().st_mode & 0o777, mode)
                    self.assertEqual(installed.stat().st_uid, os.geteuid())
                (self.boot / "limine.conf.good").write_bytes(b"original menu")
                (self.state / "published.json").write_bytes(b"new cache")
                (self.state / "published.new").write_bytes(b"interrupted cache")
                recovery.restore_root_hooks(self.root, self.saved, self.snapshot, {"boot": evidence})
                self.assertEqual(before, recovery.tree(self.root, boot=True))


def portable_executable(sections, entry=0x1000):
    """A minimal PE32+ file: the parts pe_sections reads, then each section's bytes."""
    table = 64 + 24 + 0xF0
    data = table + 40 * len(sections)
    header = bytearray(b"MZ" + bytes(58) + struct.pack("<I", 64) + b"PE\0\0")
    header += struct.pack("<HHIIIHH", 0x8664, len(sections), 0, 0, 0, 0xF0, 0x22)
    optional = bytearray(0xF0)
    struct.pack_into("<HI", optional, 0, 0x20B, 0)
    struct.pack_into("<I", optional, 16, entry)
    header += optional
    body = b""
    for name, contents in sections:
        header += name.ljust(8, b"\0") + struct.pack("<IIII", len(contents), 0, len(contents), data + len(body)) + bytes(16)
        body += contents
    return bytes(header) + body


class PackagedLoader(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="packaged-loader-test-")))
        self.text = (b".text", b"BrOS loader code" * 8)
        self.data = (b".data", b"menu \0CONFIG_B2SUM_SIGNATURE++" + b"0" * 128 + b"\0tail")
        package = self.root / recovery.PACKAGED_LIMINE
        package.parent.mkdir(parents=True)
        package.write_bytes(portable_executable([self.text, self.data]))

    def published(self, sections, entry=0x1000):
        image = portable_executable(sections, entry)
        return image.replace(b"++" + b"0" * 128, b"++" + b"ab" * 64)

    def test_accepts_only_the_installed_package_program_with_sbat(self):
        sbat = (b".sbat", b"sbat,1\nlimine.bros,1\n")
        self.assertTrue(recovery.packaged_program(self.root, self.published([self.text, self.data, sbat])))
        self.assertTrue(recovery.packaged_program(self.root, self.published([self.text, self.data])))
        for sections, entry in (([(b".text", b"Stock loader code" * 8), self.data, sbat], 0x1000),
                                ([self.text, self.data, sbat], 0x2000),
                                ([self.text, self.data, (b".extra", b"more")], 0x1000),
                                ([self.text, sbat], 0x1000)):
            with self.subTest(sections=[name for name, _ in sections], entry=entry):
                self.assertFalse(recovery.packaged_program(self.root, self.published(sections, entry)))
        (self.root / recovery.PACKAGED_LIMINE).unlink()
        self.assertFalse(recovery.packaged_program(self.root, self.published([self.text, self.data, sbat])))

    def test_raw_loader_may_carry_the_installed_package_program(self):
        menu = self.root / "boot/limine.conf"
        menu.parent.mkdir()
        menu.write_bytes(b"timeout: 5\n")
        raw = self.root / "boot" / recovery.RAW_LIMINE
        raw.parent.mkdir(parents=True)
        package = (self.root / recovery.PACKAGED_LIMINE).read_bytes()
        raw.write_bytes(package.replace(b"0" * 128, recovery.boot_menu_checksum(self.root / "boot")))
        recovery.verify_raw_limine(self.root, {"sha256": "0" * 64, "size": 1})
        raw.write_bytes(raw.read_bytes().replace(b"BrOS loader", b"Some loader"))
        with self.assertRaisesRegex(ValueError, "differs from its checkpoint"):
            recovery.verify_raw_limine(self.root, {"sha256": "0" * 64, "size": 1})


class UnsignedLoader(unittest.TestCase):
    """Without Secure Boot nobody signs a loader, so the package's own has to reach the files the firmware starts."""
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="unsigned-loader-test-")))
        self.esp = self.root / "boot"
        self.stock, self.ours = (name + b" \0CONFIG_B2SUM_SIGNATURE++" + b"0" * 128 + b"\0tail" for name in (b"stock", b"BrOS"))
        for name, data in ((recovery.PACKAGED_LIMINE, self.ours), ("boot/" + recovery.RAW_LIMINE, self.stock),
                           ("boot/EFI/Boot/bootx64.efi", self.stock), ("boot/limine.conf", b"timeout: 4\n"),
                           ("boot/EFI/Microsoft/Boot/bootmgfw.efi", b"Windows"), ("etc/machine-id", b"0" * 32 + b"\n")):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        subprocess.run(["tar", "-cf", self.esp / recovery.SAVED_LIMINE, "-C", self.esp / "EFI/limine", "limine_x64.efi"], check=True)

    def files(self):
        return {str(path.relative_to(self.esp)): path.read_bytes() for path in self.esp.rglob("*") if path.is_file()}

    def test_the_package_loader_reaches_every_copy_and_nothing_else(self):
        before = self.files()
        recovery.publish_loader(self.root)
        after = self.files()
        self.assertEqual(before.keys(), after.keys())
        changed = {name for name in after if after[name] != before[name]}
        self.assertEqual(changed, {recovery.RAW_LIMINE, recovery.SAVED_LIMINE, "EFI/Boot/bootx64.efi"})
        self.assertEqual((after[recovery.RAW_LIMINE], after["EFI/Boot/bootx64.efi"]), (self.ours, self.ours))
        # The menu tool unpacks its copy at the next change of the menu.
        self.assertEqual(subprocess.check_output(["tar", "-xOf", self.esp / recovery.SAVED_LIMINE, "limine_x64.efi"]), self.ours)
        with patch.object(recovery, "atomic") as write:
            recovery.publish_loader(self.root)
            write.assert_not_called()

    def test_another_systems_fallback_and_a_signed_pc_are_left_alone(self):
        other = self.esp / "EFI/Boot/bootx64.efi"
        other.write_bytes(b"another system")
        recovery.publish_loader(self.root)
        self.assertEqual(other.read_bytes(), b"another system")
        (self.esp / recovery.RAW_LIMINE).write_bytes(self.stock)
        refresh = self.root / recovery.SIGNER_DIR / "refresh-secure-boot"
        refresh.parent.mkdir(parents=True)
        refresh.write_text(f"#!/bin/sh\necho signed >{self.root}/said\n")
        refresh.chmod(0o755)
        recovery.publish_loader(self.root)
        self.assertEqual((self.root / "said").read_text(), "signed\n")
        self.assertEqual((self.esp / recovery.RAW_LIMINE).read_bytes(), self.stock)

    def test_an_update_accepts_the_new_copies_and_no_other_program(self):
        variables = self.root / "sys/firmware/efi/efivars"
        variables.mkdir(parents=True)
        (variables / f"SecureBoot-{recovery.EFI_GLOBAL}").write_bytes(b"\0" * 5)
        evidence = lambda *_: {"boot": recovery.tree(self.esp, boot=True, esp=True)}
        with patch.object(recovery, "boot_evidence", evidence):
            before, checkpoint = evidence(), recovery.loader_checkpoint(self.esp)
            recovery.publish_loader(self.root)
            recovery.verify_root_hook_boot(self.root, before, loader_enrollment=checkpoint)
            for name in ("EFI/Boot/bootx64.efi", recovery.SAVED_LIMINE, recovery.RAW_LIMINE):
                good = (self.esp / name).read_bytes()
                (self.esp / name).write_bytes(good.replace(b"BrOS", b"Evil"))
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "differs from its (package|checkpoint)"):
                    recovery.verify_root_hook_boot(self.root, before, loader_enrollment=checkpoint)
                (self.esp / name).write_bytes(good)


class LostSockets(unittest.TestCase):
    """An undo closes a BrOS socket whose unit file it took away. Only on the running system, and never fatally."""

    def close(self, root, shown, missing=(), error=None):
        calls = []

        def systemctl(args, **options):
            calls.append(args[1:])
            if error:
                raise error
            return subprocess.CompletedProcess(args, 0, shown if args[1] == "show" else "", "")

        with (patch.object(recovery.subprocess, "run", side_effect=systemctl),
              patch.object(recovery.Path, "is_dir", return_value=True),
              patch.object(recovery.os.path, "lexists", side_effect=lambda path: path not in missing)):
            recovery.close_lost_sockets(root)
        return calls

    def test_only_a_socket_without_its_file_is_closed(self):
        units = "/etc/systemd/system/"
        shown = (f"Id=bros-kept.socket\nFragmentPath={units}bros-kept.socket\n\n"
                 f"Id=bros-lost.socket\nFragmentPath={units}bros-lost.socket\n\n"
                 "Id=bros-made-up.socket\nFragmentPath=\n")
        show = ["show", "--property=Id,FragmentPath", "bros-*.socket"]
        self.assertEqual(self.close(Path("/"), shown), [show])
        self.assertEqual(self.close(Path("/"), ""), [show])
        self.assertEqual(self.close(Path("/"), shown, {units + "bros-lost.socket"}),
                         [show, ["stop", "bros-lost.socket", "bros-lost.service"], ["daemon-reload"]])

    def test_another_root_and_a_failing_systemd_change_nothing(self):
        self.assertEqual(self.close(Path("/mnt"), "Id=bros-lost.socket"), [])
        for error in (OSError("no systemctl"), subprocess.TimeoutExpired("systemctl", 30)):
            self.assertEqual(len(self.close(Path("/"), "", error=error)), 1)


if __name__ == "__main__":
    unittest.main()
