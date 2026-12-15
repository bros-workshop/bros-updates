#!/usr/bin/env python3
"""Exercise the durable trial staging sequence without host system commands."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from contextlib import ExitStack, nullcontext
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps/lib"), str(ROOT / "core/lib")]
import do_over


class StagingTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=os.environ["APPS_TEST_SCRATCH"])
        self.addCleanup(directory.cleanup)
        self.store = Path(directory.name)
        self.release = "1" * 40
        boot = self.store / "boot"
        boot.mkdir()
        self.fstab = "UUID=example / btrfs subvol=/@,noatime 0 0\nUUID=example /home btrfs subvol=/@home 0 0\n"
        (self.store / "etc").mkdir()
        (self.store / "etc/fstab").write_text(self.fstab)
        (boot / "limine.conf").write_text(f"""/+BrOS
    //linux
    comment: Kernel version: {os.uname().release}
    protocol: linux
    path: boot():/vmlinuz
    module_path: boot():/initramfs
    cmdline: root=UUID=example rw rootflags=subvol=/@
""")
        self.events = []
        fixtures = ExitStack()
        self.addCleanup(fixtures.close)

        def read(path):
            if path.name == "journal.json":
                return {"authorization": {"commit": self.release}, "phase": "active"}
            return json.loads(path.read_bytes())

        def checkpoint(app):
            self.events.append(("checkpoint", app))
            return "42", self.store / "snapshot"

        def perform(*argv):
            if argv[2] == "snapshot":
                self.events.append(("trial clone", self.state()["phase"]))
                (argv[-1] / "etc").mkdir(parents=True)
                (argv[-1] / "etc/fstab").write_text(self.fstab)
            elif argv[2] == "delete":
                self.events.append(("discard", self.state()["phase"]))
                (argv[-1] / "etc/fstab").unlink()
                (argv[-1] / "etc").rmdir()
                argv[-1].rmdir()
            else:
                raise AssertionError(argv)

        fixtures.enter_context(patch.object(do_over.os, "geteuid", return_value=0))
        fixtures.enter_context(patch.multiple(
            do_over, ROOT=self.store, owned=lambda path, **_: path, owned_tree=lambda path: path, read=read,
            exclusive=lambda _: nullcontext(), checkpoint=checkpoint, command=perform,
            layout=lambda _: ("/@", "/@bros-do-over"), root_hook_checkpoint=lambda *_: {"menu": "known"},
            mount_info=lambda _: {"target": str(self.store)}, flush=lambda _: None))

    def state(self):
        return json.loads((self.store / "pending.json").read_bytes())

    def prepare(self):
        return do_over.prepare("gamescope", self.release, [], self.store,
                               store=self.store, release_state=self.store)

    def discard(self):
        return do_over.discard_before_boot(store=self.store, release_state=self.store)

    def test_records_protected_snapshot_before_install_and_discard(self):
        def apply(*_):
            trial = self.store / Path(self.state()["trial_root"]).name
            adjusted = (trial / "etc/fstab").read_text()
            self.assertIn("subvol=/@bros-do-over/trial-", adjusted)
            self.assertIn("UUID=example /home btrfs subvol=/@home 0 0", adjusted)
            self.assertEqual((self.store / "etc/fstab").read_text(), self.fstab)
            self.events.append(("packages", self.state()["phase"]))
            return {"gamescope": ("1-1", "x86_64")}

        with patch.object(do_over, "install_in_trial", side_effect=apply):
            self.assertEqual(self.prepare()["phase"], "staged")
        self.assertEqual(self.state()["base_snapshot"], "42")
        self.assertEqual(self.state()["base_entry"], "BrOS/linux")
        self.assertIn("rootflags=subvol=/@bros-do-over/trial-", self.state()["trial_config"])
        self.assertTrue(self.discard())
        self.assertFalse(self.discard())
        self.assertEqual(self.events, [("checkpoint", "gamescope"), ("trial clone", "checkpointed"),
                                       ("packages", "checkpointed"), ("discard", "discarding")])

    def test_signed_catalog_binds_the_staged_archive(self):
        stage = self.store / "inputs"
        stage.mkdir()
        payload = b"curated archive"
        digest = hashlib.sha256(payload).hexdigest()
        filename = digest + ".pkg.tar.zst"
        (stage / filename).write_bytes(payload)

        def signed_blob(_, release, name, output, _limit):
            self.assertEqual(release, self.release)
            self.assertEqual(name, "apps/curated-packages.json")
            output.write_text(json.dumps({
                "format": "bros-curated-apps-v1",
                "apps": {"gamescope": [{"name": "gamescope", "version": "1-1", "arch": "x86_64",
                                       "sha256": digest, "size": len(payload)}]},
            }))
            return output

        def stage_install(app, release, closure, objects, **_):
            self.assertEqual((app, release), ("gamescope", self.release))
            self.assertEqual(closure[0]["sha256"], digest)
            self.assertEqual((objects / filename).read_bytes(), payload)
            return "passed"

        with patch.multiple(do_over, authenticate_tag=lambda *_: None, write_blob=signed_blob,
                            prepare=stage_install):
            args = {"store": self.store, "release_state": self.store}
            self.assertEqual(do_over.prepare_from_release("gamescope", stage, **args), "passed")
            (stage / filename).write_bytes(b"forged archive!")
            with self.assertRaisesRegex(ValueError, "differs from the signed release"):
                do_over.prepare_from_release("gamescope", stage, **args)

    def test_failed_package_stage_keeps_a_durable_receipt(self):
        with patch.object(do_over, "install_in_trial", side_effect=ValueError("bad package")):
            with self.assertRaisesRegex(ValueError, "bad package"):
                self.prepare()
        self.assertEqual(self.state()["phase"], "checkpointed")
        with self.assertRaisesRegex(ValueError, "Finish the current Do Over trial"):
            self.prepare()
        self.assertTrue(self.discard())


if __name__ == "__main__":
    unittest.main()
