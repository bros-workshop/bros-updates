"""File-only tests of matching a successor and switching the two trees."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import nullcontext
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "core/lib"), str(HERE / "erase")]
from rescue import advance, checkpoint, media, storage, transition, trial

OLD, NEW = "a"*40, "b"*40
BEFORE = {"phase": "active", "authorization": {"commit": OLD, "tag": "v2026.11.4", "sequence": 4,
          "channel": "stable", "selected": ["welcome", "steam"]}}
FACTORY = media.Factory(NEW, "v2026.12.3", 7, "signed", {}, 3, media.Payload("c"*40, {}))
TABLE = "UUID=fs /home btrfs subvol=/@home,compress=zstd,noatime 0 0\n"


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(trial, "secure", side_effect=lambda path: path))

    def test_choose_only_a_supported_signed_successor(self):
        self.assertEqual(transition.choose(BEFORE, OLD, FACTORY).new, FACTORY.version)
        self.assertIsNone(transition.choose(BEFORE, OLD, replace(FACTORY, sequence=4, commit=OLD, version="v2026.11.4")))
        for changes in ({"sequence": 4}, {"minimum": 5}, {"version": "v2026.11.1"},
                        {"payload": None}, {"payload": replace(FACTORY.payload, keep_boot=False)},
                        {"commit": OLD}, {"minimum": True}):
            with self.assertRaises(ValueError):
                transition.choose(BEFORE, OLD, replace(FACTORY, **changes))

    def test_a_half_installed_system_is_never_the_recovery_base(self):
        marker = dict(snapshot="42", uid=1000, predecessor=OLD, system_before=OLD,
                      tag=FACTORY.version, commit=NEW, undo=False)
        previous = dict(id=OLD[:12], commit=OLD)
        intent = dict(old=previous, snapshot="42", generation_request=dict(commit=NEW, tag=FACTORY.version))
        desktop = dict(current=previous, pending=intent)
        receipt = dict(snapshot="42", uid=1000, predecessor=OLD, recovery="d"*64)
        auth = dict(sequence=7, channel="stable", tag=FACTORY.version, commit=NEW,
                    recovery=receipt["recovery"], predecessor=OLD)
        journal = dict(authorization=auth, previous=BEFORE, phase="prepared")
        for phase in ("prepared", "packages-applied", "active", "restoring"):
            repair = checkpoint.match(marker, journal | {"phase": phase}, BEFORE, desktop, receipt)
            self.assertEqual(repair["old_id"], OLD[:12])
        self.assertEqual(checkpoint.match(marker, BEFORE, BEFORE, desktop, None)["number"], "42")
        for changed in ({"uid": 1001}, {"snapshot": "43"}, {"recovery": "e"*64}, {"predecessor": NEW}):
            with self.assertRaises(ValueError):
                checkpoint.match(marker, journal, BEFORE, desktop, receipt | changed)
        for changed in ({"old": {"commit": NEW}}, {"snapshot": "43"}, {"user_only": True}):
            with self.assertRaises(ValueError):
                checkpoint.match(marker, journal, BEFORE, desktop | {"pending": intent | changed}, receipt)
        with self.assertRaises(ValueError):
            checkpoint.match(marker | {"snapshot": "../../42"}, journal, BEFORE, desktop, receipt)
        with self.assertRaises(ValueError):
            checkpoint.select(BEFORE, repair, replace(FACTORY, commit="1"*40), "proof")

    def test_desktop_recovery_uses_the_recorded_update_protocol(self):
        u = Mock(HOME=self.top)
        u.lock.return_value = nullcontext()
        old = {"id": OLD[:12], "commit": OLD}
        pending = {"old": old}
        first = {"pending": pending, "current": old}
        u.read.side_effect = [first, {"current": old}]
        u.promotion_desktop_pending.return_value = pending
        u.active_id.return_value = OLD[:12]
        u.local_head.return_value = u.active_commit.return_value = OLD
        u.ready.return_value = (OLD[:12], OLD)
        request = dict(number="42", attempted=NEW, tag=FACTORY.version)
        advance.restore_desktop(u, dict(recover=request, commit=OLD, desktop=OLD[:12]))
        u.prepare_promotion_desktop.assert_called_once_with("42", "apply", OLD, NEW, FACTORY.version)
        u.recover.assert_called_once_with(first, system_restored=True, desktop_prepared=True)

    def test_same_profile_and_carried_apps_are_required(self):
        data = dict(commit=OLD, advancing=NEW, tag=FACTORY.version, uid=1000)
        spec = advance.successor(BEFORE, data, dict(root_hooks=True, sequence=7), "config")
        auth = spec["authorization"]
        self.assertEqual(auth["selected"], ["welcome", "steam"])
        self.assertEqual(auth["predecessor"], OLD)
        extra = dict(name="my-editor", version="1", arch="any")
        journal = dict(phase="active", previous=BEFORE | {"after": []}, authorization=auth,
                       before=[extra], after=[extra], additions=[])
        active = {"my-editor": ("1", "any")}
        advance.verify_after(journal["previous"], journal, data, active)
        for change, actual in (({"after": []}, {}), ({"phase": "prepared"}, active),
                               ({"additions": [{"name": "linux-cachyos"}]}, active),
                               ({"set_aside_packages": ["my-editor"]}, active)):
            with self.assertRaises(ValueError):
                advance.verify_after(journal["previous"], journal | change, data, actual)

    def pair(self):
        data = dict(token="f"*64, slot="@bros-repair-" + "f"*64, old="old", new="new",
                    home="before", new_home="after", home_number=412, phase="testing", advanced=True)
        for path, value in (("@", "old"), ("@home", "before"), (data["slot"], "new"),
                            (trial.home_slot(data), "after")):
            folder = self.top / path
            folder.mkdir()
            (folder / "id").write_text(value)
        candidate = self.top / data["slot"]
        override = candidate / "etc/systemd/system" / trial.OVERRIDE
        override.parent.mkdir(parents=True)
        (candidate / "etc/fstab").write_text(TABLE)
        override.write_bytes(trial.home_override(412, TABLE))
        self.enterContext(patch.object(trial, "uuid", side_effect=lambda path: (path / "id").read_text()))
        trial.save(self.top, data)
        return data

    def test_trial_failure_leaves_old_root_and_old_desktop_together(self):
        data = self.pair()
        self.assertEqual(trial.arrangement(self.top, data), "original")
        self.assertEqual(trial.homes(self.top, data), "original")
        override = self.top / data["slot"] / "etc/systemd/system" / trial.OVERRIDE
        override.write_text("[Mount]\nOptions=subvolid=413\n")
        with self.assertRaises(ValueError):
            trial.exchange(self.top, data, "active")
        self.assertEqual(trial.arrangement(self.top, data), "original")
        self.assertEqual(trial.homes(self.top, data), "original")

    def test_power_cut_between_renames_and_retry(self):
        data = self.pair()
        swap = trial.swap
        def cut(top, left, right):
            swap(top, left, right)
            raise OSError("power cut")
        with patch.object(trial, "swap", side_effect=cut), self.assertRaises(OSError):
            trial.exchange(self.top, data, "active")
        self.assertEqual(trial.arrangement(self.top, data), "active")
        self.assertEqual(trial.homes(self.top, data), "original")
        override = trial.check_override(self.top / "@", data)
        self.assertIn("subvolid=412,compress=zstd,noatime", override.read_text())
        trial.exchange(self.top, data, "active")
        self.assertFalse(override.exists())
        self.assertEqual(trial.homes(self.top, data), "active")
        self.assertEqual(trial.record(self.top)["phase"], "active")
        with self.assertRaises(ValueError):
            trial.exchange(self.top, trial.record(self.top), "original")

    def test_abandoned_trial_files_are_named_and_exposed_read_only(self):
        data = self.pair() | {"fs": str(uuid4())}
        saved = self.top / trial.home_slot(data) / "qa/a new drawing"
        saved.parent.mkdir()
        saved.write_bytes(b"made in trial")
        root = self.top / "@"
        base = root / "etc/systemd/system"
        base.mkdir(parents=True)
        with patch.object(storage.identity, "volume", return_value=(412, "after", "before")):
            storage.notice(root, 1000, data["token"], state=data)
        unit = (base / "mnt-BrOSRecovered.mount").read_text()
        self.assertIn("Options=ro,nodev,nosuid,noexec,subvolid=412", unit)
        self.assertIn("Where=/mnt/BrOSRecovered", unit)
        self.assertIn("/mnt/BrOSRecovered", next(base.glob("bros-keep-return-*.service")).read_text())
        self.assertEqual(saved.read_bytes(), b"made in trial")

    def test_retire_only_the_old_home_after_a_different_healthy_boot(self):
        data = self.pair()
        trial.exchange(self.top, data, "active")
        data = trial.record(self.top) | {"retained": 42, "accepted_boot": str(uuid4()), "fs": str(uuid4())}
        trial.save(self.top, data)
        old = self.top / trial.home_slot(data)
        saves = self.top / "@home/new work"
        saves.write_bytes(b"keep this")
        def command(*args):
            if args[:3] == ("btrfs", "subvolume", "list"):
                return ""
            if args[:3] == ("btrfs", "property", "get"):
                return "ro=true"
            if args[0] == "findmnt":
                return data["fs"] + " /@home"
            self.assertEqual(args, ("btrfs", "subvolume", "delete", "--commit-after", old))
            old.rename(self.top / "deleted-fixture")
        with patch.object(trial, "run", side_effect=command), patch.object(trial, "generation", return_value=42):
            with self.assertRaises(ValueError):
                trial.retire(self.top, data, data["accepted_boot"])
            self.assertTrue(old.exists())
            with patch.object(trial, "generation", return_value=43), self.assertRaises(ValueError):
                trial.retire(self.top, data, str(uuid4()))
            self.assertTrue(old.exists())
            trial.retire(self.top, data, str(uuid4()))
        self.assertEqual(saves.read_bytes(), b"keep this")
        self.assertEqual(trial.record(self.top)["phase"], "retired")

    def test_completed_repair_releases_its_slot_without_touching_a_new_file(self):
        data = self.pair()
        trial.exchange(self.top, data, "active")
        (self.top / trial.home_slot(data)).rename(self.top / "retired-fixture")
        folder = self.top / trial.PAYLOAD
        folder.mkdir(parents=True)
        (folder / "cleanup").write_text(data["token"])
        bundle = folder / "release.bundle"
        bundle.write_bytes(b"signed archive")
        trial.save(self.top, data | {"phase": "retired", "proof": {"release.bundle": media.sha(bundle)}})
        other = folder / "notes"
        other.write_bytes(b"keep")
        trial.close_trial(self.top, folder)
        self.assertIsNone(trial.record(self.top))
        self.assertTrue((self.top / data["slot"]).exists())
        self.assertEqual(other.read_bytes(), b"keep")
        self.assertFalse(bundle.exists())

    def test_adopted_home_keeps_its_config_and_classic_map(self):
        config = self.top / ".config/hypr/config"
        state = self.top / ".local/state/hyprbro"
        config.mkdir(parents=True)
        (state / "shortcuts").mkdir(parents=True)
        (state / "installed.json").write_text('{"adopt":true}')
        (config / "binds.lua").write_text("my binds")
        (config / "shortcut-classic.json").write_text('{"edition":1}')
        (state / "shortcuts/profile.json").write_text('{"edition":1}')
        u = Mock(HOME=self.top, RELEASE=self.top / "release")
        advance.user_install(u, NEW, ["core"], {})
        self.assertIn("--adopt", u.shell.call_args.args)
        u.install.assert_not_called()
        u.shell.side_effect = lambda *a, **kw: (config / "binds.lua").write_text("different")
        with self.assertRaises(ValueError):
            advance.user_install(u, NEW, ["core"], {})

    def test_copy_cannot_replace_a_different_bundle(self):
        source, target = self.top / "usb", self.top / "stage"
        source.write_bytes(b"authenticated")
        digest = media.sha(source)
        transition.copy_verified(source, target, digest)
        transition.copy_verified(source, target, digest)
        source.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            transition.copy_verified(source, target, media.sha(source))
        self.assertEqual(target.read_bytes(), b"authenticated")
        with self.assertRaises(ValueError):
            transition.copy_verified(source, self.top / "new", digest)
        self.assertFalse((self.top / "new").exists())

    def test_mount_override_requires_an_exact_home(self):
        for table in (TABLE.replace("@home", "@other"), TABLE + TABLE,
                      TABLE.replace("noatime", "subvolid=5"), TABLE.replace("noatime", "%h")):
            with self.assertRaises(ValueError):
                trial.home_override(412, table)

    def test_prepare_then_login_requires_the_same_root_and_home(self):
        data = self.pair() | dict(phase="trial", disk="disk", system="root", partition="esp",
                                  fs="fs", fat="fat", machine="machine", commit=OLD,
                                  advancing=NEW, uid=1000, user="qa", desktop=OLD, target_pointer=NEW)
        data.pop("advanced")
        trial.save(self.top, data)
        identify = trial.uuid
        boot_id = str(uuid4())
        def volume(path):
            if path == Path("/"):
                return "new"
            if path == Path("/home"):
                return "after"
            return identify(path)
        journal = self.top / "fixture.json"
        journal.write_text(json.dumps(dict(phase="active", authorization=dict(commit=NEW))))
        override = trial.check_override
        def check_override(path, state):
            return override(self.top / state["slot"] if path == Path("/") else path, state)
        def secure(path):
            return journal if path == Path("/var/lib/bros-fixed-release/journal.json") else path
        read = Path.read_text
        def contents(path, *args, **kwargs):
            if path == Path("/etc/machine-id"):
                return "machine"
            if path == Path("/proc/sys/kernel/random/boot_id"):
                return boot_id
            return read(path, *args, **kwargs)
        probes = ["fs", "fat", "/dev/vda6", "/dev/vda5", "root", "esp", "vda", "vda", "disk"]
        with (patch.object(trial, "run", side_effect=probes + [""] + probes),
              patch.object(trial, "uuid", side_effect=volume), patch.object(Path, "read_text", contents),
              patch.object(trial, "secure", side_effect=secure), patch.object(trial, "check_override", check_override),
              patch.object(trial, "retire_entry"), patch.object(trial, "protect_startup") as protect,
              patch.object(trial, "prepare") as prepare, patch.object(trial, "wait_desktop") as wait,
              patch.object(trial, "retain") as retain):
            trial.finish(self.top, data["token"], preparing=True)
            protect.assert_called_once_with("/dev/vda5")
            prepare.assert_called_once_with(data)
            wait.assert_not_called()
            self.assertEqual(trial.record(self.top)["phase"], "prepared")
            self.assertEqual(trial.arrangement(self.top, data), "original")
            trial.finish(self.top, data["token"])
            wait.assert_called_once()
            retain.assert_called_once()
            self.assertEqual(trial.arrangement(self.top, data), "active")
            self.assertEqual(trial.homes(self.top, data), "active")
            self.assertEqual(trial.record(self.top)["accepted_boot"], boot_id)

    def test_only_private_read_only_startup_is_accepted(self):
        with patch.object(trial.os, "readlink", return_value="same"), patch.object(trial, "run") as command:
            with self.assertRaises(ValueError):
                trial.protect_startup("/dev/vda5")
            command.assert_not_called()
        for source, flags in (("/dev/vda5", "ro,nodev"), ("/dev/vda1", "ro,nodev"), ("/dev/vda5", "rw")):
            with (patch.object(trial.os, "readlink", side_effect=["private", "initial"]),
                  patch.object(trial, "run", side_effect=["", source, flags]) as command):
                if source == "/dev/vda5" and flags.startswith("ro"):
                    trial.protect_startup("/dev/vda5")
                    self.assertEqual(command.call_args_list[0].args, ("mount", "-o", "remount,bind,ro", "/boot"))
                else:
                    with self.assertRaises(ValueError):
                        trial.protect_startup("/dev/vda5")

    def test_gate_requires_full_payload_before_running(self):
        with patch.object(trial, "secure", return_value=self.top):
            with self.assertRaises(ValueError):
                trial.prepare({"proof": {"../other": "bad"}})


if __name__ == "__main__":
    unittest.main()
