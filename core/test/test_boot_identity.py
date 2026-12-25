"""The updater must never treat a substituted ESP as the BrOS mount."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import boot_identity as guard
import fixed_release_apply as apply
import fixed_release_recovery as recovery


class BootIdentity(unittest.TestCase):
    def test_limine_pre_hook_stops_even_when_a_later_hook_would_succeed(self):
        script = (Path(__file__).resolve().parents[1] / "hooks/install-root").read_text()
        line, = [line for line in script.splitlines() if '>"$pre.new"' in line]
        guard = "/usr/bin/python3 -IB /usr/local/lib/hyprbro/boot_identity.py"
        self.assertIn(guard, line)
        for command, status in (("true", 0), ("false", 100)):
            hook = self.root / "hook.new"
            subprocess.run(["sh", "-c", line.replace(guard, command)], env={"pre": str(self.root / "hook")},
                           check=True)
            self.assertEqual(subprocess.run(["sh", hook]).returncode, status)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "etc").mkdir()
        self.boot = self.root / "boot"
        self.boot.mkdir()
        self.file = self.root / guard.RECORD
        self.mid = "a" * 32
        (self.root / "etc/machine-id").write_text(self.mid)
        (self.boot / "limine.conf").write_text(f"comment: machine-id={self.mid}\n")
        self.fstab = self.root / "etc/fstab"
        self.fstab.write_text("UUID=ABC1-DE23 /boot vfat umask=0077 0 2\n")
        self.disk = dict(type="disk", kname="vda", ptuuid=str(uuid4()), serial="disk-A", wwn=None)
        self.disk["maj:min"] = "254:0"
        self.esp = dict(type="part", kname="vda5", pkname="vda", parttype=guard.ESP,
                        partuuid=str(uuid4()), fstype="vfat", uuid="ABC1-DE23")
        self.esp["maj:min"] = guard.devno(self.boot.stat().st_dev)
        self.system = dict(type="part", kname="vda6", pkname="vda", fstype="btrfs")
        self.system["maj:min"] = "254:6"
        self.rows = [self.disk, self.system, self.esp]
        self.observation = (self.rows, "254:6", self.esp["maj:min"])
        self.probe = guard.observe
        self.observe = self.enterContext(patch.object(guard, "observe", return_value=self.observation))

    def test_mount_tree_and_on_disk_probe(self):
        number = self.esp["maj:min"]
        mount = f"88 23 {number} / {self.boot} rw - vfat /dev/vda5 rw"
        raw = f"TYPE=vfat\nUUID=ABC1-DE23\nPART_ENTRY_UUID={self.esp['partuuid']}"
        rows = json.dumps({"blockdevices": self.rows})
        observe = self.probe
        for table, probe, valid in ((mount, raw, True),
                                    (f"87 23 0:1 / {self.boot} rw - autofs systemd-1 rw\n" + mount, raw, True),
                                    (mount, raw.replace("ABC1", "0000"), False),
                                    (mount, raw.replace(self.esp["partuuid"], str(uuid4())), False),
                                    (mount + "\n" + mount.replace(str(self.boot), str(self.boot / "EFI")), raw, False)):
            with self.subTest(table=table, probe=probe), patch.object(Path, "read_text", return_value=table), \
                    patch.object(guard, "block", side_effect=["254:6", number]), \
                    patch.object(guard, "command", side_effect=["/dev/vda6", rows, probe]):
                if valid:
                    self.assertEqual(observe(self.root), self.observation)
                else:
                    with self.assertRaises(ValueError):
                        observe(self.root)

    def test_saved_copy_names_its_drive_by_the_start_options(self):
        self.system["uuid"] = "6fa820eb-b575-4a57-8797-9c3632f48602"
        rows = json.dumps({"blockdevices": self.rows})
        start = f"root=UUID={self.system['uuid']} rootflags=subvol=/@/.snapshots/4/snapshot rw quiet"
        for cmdline, valid in ((start, True), (start.replace("/@/.snapshots/4/snapshot", "@"), False),
                               (start.replace("6fa8", "0000"), False), ("quiet", False)):
            with self.subTest(cmdline=cmdline), patch.object(Path, "read_text", return_value=cmdline), \
                    patch.object(guard, "command", side_effect=["overlay", rows]):
                if valid:
                    self.assertEqual(guard.inventory(Path("/")), (self.rows, "254:6"))
                else:
                    with self.assertRaises((ValueError, KeyError)):
                        guard.inventory(Path("/"))

    def test_existing_system_enrolls_once_and_names_can_change(self):
        pin = guard.bind(self.root)
        self.assertEqual(json.loads(self.file.read_text()), pin)
        self.disk["kname"] = self.system["pkname"] = self.esp["pkname"] = "vdb"
        self.assertEqual(guard.bind(self.root), pin)
        self.assertEqual(pin["partuuid"], self.esp["partuuid"])

    def test_luks_and_installer_before_fstab(self):
        self.rows.append(dict(self.system, kname="vda6", fstype="crypto_LUKS", **{"maj:min": "254:7"}))
        self.system.update(kname="dm-0", type="crypt", pkname="vda6")
        self.fstab.unlink()
        with patch.object(guard, "block", return_value="254:8"), self.assertRaises(ValueError):
            guard.bind(self.root, install="wrong")
        self.assertFalse(self.file.exists())
        with patch.object(guard, "block", return_value=self.esp["maj:min"]):
            self.assertEqual(guard.bind(self.root, install="right")["disk"], self.disk["ptuuid"])

    def test_never_learn_substitution_from_live_mount(self):
        for content in ("", "UUID=FFFF-0001 /boot vfat defaults 0 2", self.fstab.read_text() * 2):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.fstab.write_text(content)
                guard.bind(self.root)
        self.fstab.write_text(f"PARTUUID={self.esp['partuuid']} /boot vfat defaults 0 2")
        (self.boot / "limine.conf").write_text("comment: machine-id=" + "b" * 32)
        with self.assertRaises(ValueError):
            guard.bind(self.root)
        self.assertFalse(self.file.exists())

    def test_swapped_drive_partition_or_fat_stops_all_writers_before_changes(self):
        saved = {"esp": guard.bind(self.root)}
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        for row, key, bad in ((self.disk, "ptuuid", str(uuid4())),
                              (self.esp, "partuuid", str(uuid4())), (self.esp, "uuid", "0000-FFFF"),
                              (self.esp, "pkname", "vdb"), (self.esp, "parttype", str(uuid4()))):
            with self.subTest(field=key), patch.dict(row, {key: bad}), patch("subprocess.run") as run:
                for call in (lambda: recovery.root_hook_checkpoint(self.root, self.root, self.root),
                             lambda: recovery.restore_root_hooks(self.root, self.root, self.root, saved),
                             lambda: apply.install_signed_root(self.root, "bad", 1000),
                             lambda: apply.prepare_successor(self.root, "bad", "bad", "bad", 1000)):
                    # Route installed-root entry points into the same fake machine.
                    bind = guard.bind
                    with patch.object(guard, "bind", side_effect=lambda *a, **kw: bind(self.root, **kw)), \
                            self.assertRaisesRegex(ValueError, "startup partition"):
                        call()
                run.assert_not_called()
                self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_duplicate_ids_never_accepted(self):
        for key in ("uuid", "partuuid"):
            self.rows.append({key: self.esp[key], "type": "part"})
            with self.assertRaises(ValueError):
                guard.bind(self.root)
            self.rows.pop()
        self.assertFalse(self.file.exists())

    def test_clone_and_usb_enclosure_keep_existing_checkpoint(self):
        original = guard.bind(self.root)
        self.disk.update(wwn="different", serial="cloned")
        self.assertEqual(guard.key(guard.bind(self.root, expected=original)), guard.key(original))
        self.assertEqual(json.loads(self.file.read_text()), original)

    def test_mike_windows_on_one_bros_on_five_root_on_six(self):
        self.rows.append(dict(self.esp, kname="vda1", uuid="DEAD-BEEF", partuuid=str(uuid4()),
                              **{"maj:min": "254:1"}))
        self.esp.update(label="BrOS", partlabel="BrOS ESP")
        for source in ["UUID=ABC1-DE23", 'UUID="ABC1-DE23"', "PARTUUID=" + self.esp["partuuid"],
                       "/dev/disk/by-uuid/ABC1-DE23", "/dev/disk/by-partuuid/" + self.esp["partuuid"],
                       "LABEL=BrOS", r"PARTLABEL=BrOS\040ESP", "/dev/vda5"]:
            with self.subTest(source=source), patch.object(guard, "block", return_value=self.esp["maj:min"]):
                self.fstab.write_text(f"{source} /boot vfat defaults,umask=0077 0 2")
                self.assertEqual(guard.bind(self.root)["partuuid"], self.esp["partuuid"])
        self.observe.return_value = (self.rows, "254:6", "254:1")
        with self.assertRaisesRegex(guard.Unavailable, "/dev/vda1"):
            guard.bind(self.root)

    def test_one_yes_from_update_and_doctor_rechecks_and_preserves_undo(self):
        old = guard.bind(self.root)
        for doctor in (False, True):
            self.disk["ptuuid"] = str(uuid4())
            self.esp["partuuid"] = str(uuid4())
            with self.assertRaises(guard.Changed) as changed:
                guard.bind(self.root)
            stale = changed.exception.token
            self.esp["partuuid"] = str(uuid4())
            with self.assertRaises(guard.Changed):
                guard.bind(self.root, accept=stale)

            def invoke(args, **kwargs):
                if args[-1] == "--review":
                    with self.assertRaises(guard.Changed) as change:
                        guard.bind(self.root)
                    return subprocess.CompletedProcess(args, 3, json.dumps([str(change.exception),
                                                                           change.exception.token]))
                if "--confirm" in args:
                    self.assertIn("/dev/vda5", args[-1])
                    return subprocess.CompletedProcess(args, 0)
                self.assertEqual(args[-2], "--accept")
                guard.bind(self.root, accept=args[-1])
                return subprocess.CompletedProcess(args, 0)

            with patch.object(guard.subprocess, "run", side_effect=invoke) as run, \
                    patch.object(sys.stdin, "isatty", return_value=doctor), patch("builtins.input", return_value="y") as ask:
                guard.offer(doctor=doctor, askpass="/fake-dialog")
                self.assertEqual(ask.call_count, int(doctor))
                self.assertEqual(run.call_count, 2 if doctor else 3)
            self.assertEqual(guard.bind(self.root, expected=old)["partuuid"], self.esp["partuuid"])

    def test_frozen_verifier_reprobes_after_the_desktop_answers(self):
        original = guard.bind(self.root)
        self.disk["ptuuid"] = str(uuid4())
        with self.assertRaises(guard.Changed) as changed:
            guard.bind(self.root)
        real = guard.bind
        with patch.object(guard, "bind", side_effect=lambda **kw: real(self.root, **kw)), \
                patch.object(sys.stdin, "readline", return_value=changed.exception.token + "\n"), \
                patch("builtins.print") as output:
            guard.review_pipe()
        self.assertTrue(output.call_args.args[0].startswith("BROS_STARTUP "))
        self.assertEqual(guard.bind(self.root, expected=original)["disk"], self.disk["ptuuid"])

    def test_mount_only_recorded_unique_partition_then_probe_again(self):
        guard.bind(self.root)
        (self.boot / "limine.conf").unlink()
        number = self.esp["maj:min"]
        with patch.object(guard, "mounted", side_effect=[None, None, number]), \
                patch.object(guard, "inventory", return_value=self.observation[:2]), \
                patch.object(guard, "probe", return_value="/dev/vda5") as probe, \
                patch.object(guard, "command") as mount:
            self.assertEqual(self.probe(self.root), self.observation)
            self.assertEqual(probe.call_count, 2)
            self.assertEqual(mount.call_args.args[-2:], ("/dev/vda5", self.boot))
        self.esp["partuuid"] = str(uuid4())
        with patch.object(guard, "mounted", return_value=None), \
                patch.object(guard, "inventory", return_value=self.observation[:2]), \
                patch.object(guard, "command") as mount, self.assertRaises(ValueError):
            self.probe(self.root)
        mount.assert_not_called()

    def test_shared_esp_preserves_windows_on_backup_and_restore(self):
        windows = self.boot / "EFI/Microsoft"
        windows.mkdir(parents=True)
        (windows / "boot.efi").write_bytes(b"first")
        checkpoint = self.root / "checkpoint"
        checkpoint.mkdir()
        with patch.object(recovery, "HOOK_ROOTS", ()), patch.object(recovery, "mount_points", return_value=[self.boot]):
            saved = {"esp": guard.bind(self.root),
                     "boot": recovery.root_hook_checkpoint(self.root, checkpoint, self.root)}
            legacy = checkpoint / "boot/EFI/Microsoft"
            self.assertFalse(legacy.exists())
            legacy.mkdir()
            (legacy / "boot.efi").write_bytes(b"obsolete")
            (windows / "boot.efi").write_bytes(b"latest")
            (windows / "other").write_bytes(b"keep")
            self.assertTrue(recovery.boot_evidence_matches(recovery.boot_evidence(self.root), saved["boot"]))
            (self.boot / "stale").write_text("remove")
            recovery.restore_root_hooks(self.root, checkpoint, self.root, saved)
            self.assertEqual((windows / "boot.efi").read_bytes(), b"latest")
            self.assertEqual((windows / "other").read_bytes(), b"keep")
            self.assertFalse((self.boot / "stale").exists())

    def test_recheck_before_destructive_sync(self):
        saved = {"esp": guard.bind(self.root)}
        other = [dict(row) for row in self.rows]
        other[-1]["partuuid"] = str(uuid4())
        self.observe.side_effect = [self.observation, (other, *self.observation[1:])]
        with patch.object(recovery, "HOOK_ROOTS", ()), patch.object(recovery, "protected_boot"), \
                patch("subprocess.run") as run, self.assertRaisesRegex(ValueError, "startup partition"):
            recovery.restore_root_hooks(self.root, self.root, self.root, saved)
        run.assert_not_called()

    def test_missing_mount_or_damaged_receipt_does_not_rebind(self):
        self.observe.side_effect = OSError()
        with self.assertRaises(ValueError):
            guard.bind(self.root)
        self.observe.side_effect = None
        self.file.write_text("{}")
        with self.assertRaises(ValueError):
            guard.bind(self.root)
        self.assertEqual(self.file.read_text(), "{}")


if __name__ == "__main__":
    unittest.main()
