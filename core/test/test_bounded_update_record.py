"""The update record keeps one release to go back to, so it stays small however many updates run."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import fixed_desktop_outputs as outputs
import update

REAL_OUTPUT = subprocess.check_output
OLD, NEW, TAG = "a" * 40, "b" * 40, "v2026.12.2"
ENTRIES, WIDTH = 880, 78   # the measured stuck guest: lists of 824-906 entries at about 78 bytes
LIMIT = update.CHECKPOINT_FILE_LIMIT   # 512 KiB: what published 12.0 and 12.1 hooks read


def managed(seed, count=ENTRIES):
    return [f"/home/qa/.local/share/hyprbro/{seed:02d}/{index:04d}-".ljust(WIDTH - 2, "x") for index in range(count)]


def level(seed, **extra):
    return {"id": f"{seed:02x}" * 6, "commit": f"{seed:02x}" * 20, "tag": f"v2026.12.{seed}", "managed": managed(seed),
            "unsigned_edge": False, "workbench": False, "local_edge": False} | extra


def old_shape_record():
    """What old code wrote: four remembered releases and a pending transaction holding the chain a second time."""
    chain = level(3, restore_previous=level(2, restore_previous=level(1)))   # previous and two nested levels
    old = level(4, restore_previous=copy.deepcopy(chain))
    pending = {"old": old, "branch": None, "components": ["alpha", "bouncer", "pacer"], "snapshot": "42",
               "user_only": False, "fixed_desktop": True, "local_edge": False, "checkout_commit": old["commit"],
               "release_previous": "", "generation_request": {"commit": NEW, "tag": TAG}}
    return {"current": level(5, managed=managed(5)), "previous": chain, "pending": pending,
            "snapshots": {"successful": "41"}}


def keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys(item)


def size(record):
    return len(json.dumps(record, ensure_ascii=True, separators=(",", ":"))) + 1


class Fixture(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="bounded-record-")))
        self.updates = self.home / ".local/state/hyprbro/updates"
        self.path = self.updates / "releases.json"
        self.enterContext(patch.object(update, "RECORD", self.path))


class OversizedRecord(Fixture):
    def test_the_measured_shape_is_over_the_old_limit_and_heals_on_read(self):
        update.save(self.path, old_shape_record())
        measured = self.path.stat().st_size
        self.assertGreater(measured, LIMIT)
        self.assertTrue(540_000 < measured < 570_000, measured)   # the guest's record was 553,797 bytes
        with self.assertRaisesRegex(ValueError, "Unsupported desktop checkpoint file"):
            outputs.inspect(self.home, self.path)
        record = update.read(self.path, {})
        self.assertNotIn("restore_previous", set(keys(record)))
        self.assertEqual(record["previous"]["managed"], managed(3))
        self.assertEqual(record["pending"]["old"]["managed"], managed(4))
        self.assertEqual(set(record["previous"]["history"]), {"id", "commit", "tag"})
        self.assertEqual(record["pending"]["generation_request"], {"commit": NEW, "tag": TAG})
        update.save(self.path, record)
        self.assertLess(self.path.stat().st_size, LIMIT * 2 // 3)
        outputs.inspect(self.home, self.path)   # the 512 KiB reader of a predecessor tree accepts it again
        self.assertEqual(update.read(self.path, {}), record)   # healing twice changes nothing

    def test_the_new_readers_accept_the_oversized_record_without_healing(self):
        record = old_shape_record()
        record["pending"].pop("generation_request")
        update.save(self.path, record)
        self.assertGreater(self.path.stat().st_size, LIMIT)
        outputs.staged("record-registrations", self.home / "release" / ("c" * 40), self.home, self.updates,
                       self.home, self.home)   # reads the record and finds nothing for it to do
        process = subprocess.Popen(["true"])
        pidfd = os.pidfd_open(process.pid)
        process.wait()
        restored = []
        checkpoint = SimpleNamespace(home=self.home, updates=self.updates,
                                     restore=lambda **kwargs: restored.append(kwargs))
        release = self.home / "release"
        release.mkdir()
        (release / "current").symlink_to("dd")
        record["current"]["commit"] = "e" * 40
        update.save(self.path, record)
        outputs.failed_apply(checkpoint, release, "dd", NEW, "42", pidfd)
        self.assertEqual(restored, [{"failed_apply": True}])   # a large record is read, so the restore happens
        os.close(pidfd)

    def test_the_documented_repair_command_makes_a_stuck_record_readable(self):
        text = (Path(__file__).resolve().parents[2] / "docs/UPDATES.md").read_text()
        command = next(line for line in text.splitlines() if line.startswith("f=~/.local/state/hyprbro/updates/releases.json;"))
        record = old_shape_record()
        update.save(self.path, record)
        subprocess.run(["bash", "-c", command], check=True, env={"HOME": str(self.home), "PATH": os.environ["PATH"]})
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertLess(self.path.stat().st_size, LIMIT)
        outputs.inspect(self.home, self.path)   # the 512 KiB reader accepts it
        repaired = json.loads(self.path.read_text())
        self.assertEqual(repaired["pending"]["old"]["managed"], managed(4))   # recovery keeps what it reads
        self.assertEqual(repaired["previous"]["managed"], managed(3))   # undo keeps its release
        self.assertNotIn("managed", repaired["current"])
        self.assertNotIn("restore_previous", set(keys(repaired)))

    def test_undo_from_an_oversized_record_carries_one_level_and_stays_small(self):
        update.save(self.path, old_shape_record())
        record = update.read(self.path, {})
        record.pop("pending")
        candidate = update.undo_candidate(record, record["current"]["commit"], False)
        undo = update.fixed_undo_record(candidate, {"fixed_undo": {"commit": NEW, "tag": TAG}}, {})
        self.assertNotIn("previous", undo)
        self.assertEqual(undo["pending"]["old"]["managed"], candidate["managed"])
        self.assertLess(size(undo), LIMIT // 2)
        update.finish_undo(undo, undo["pending"]["old"])
        self.assertEqual(undo["undone"], undo["current"]["commit"])
        self.assertNotIn("restore_previous", set(keys(undo)))

    def test_sign_in_repair_completes_on_an_oversized_record_with_a_pending_entry(self):
        # The stuck guest: boot recovery restored the system, then every sign-in failed in the restored tree's
        # installer, which reads the record with the 512 KiB limit. The real recover() compacts before installing.
        release = self.home / "release"
        (release / OLD[:12]).mkdir(parents=True)
        (release / OLD[:12] / ".hyprbro-release").write_text(f"commit={OLD}\n")
        (release / NEW).mkdir()
        current = release / "current"
        current.symlink_to(OLD[:12])
        head = self.home / "head"
        head.write_text(OLD)
        record = old_shape_record()
        record["pending"]["old"] = level(4, id=OLD[:12], commit=OLD, restore_previous=record["previous"])
        record["pending"]["old"]["tag"] = "v2026.12.1"
        record["pending"]["checkout_commit"] = OLD
        update.save(self.path, record)
        self.assertGreater(self.path.stat().st_size, LIMIT)
        login = self.home / "run"
        account = login / str(os.getuid())
        account.mkdir(parents=True, mode=0o755)
        request = account / "request.json"
        proof = {"uid": os.getuid(), "snapshot": "42", "predecessor": OLD, "commit": NEW, "tag": TAG,
                 "undo": False, "ready": True}
        update.save(request, proof)
        lstat = Path.lstat

        def root_owned(path, *args, **kwargs):
            info = lstat(path, *args, **kwargs)
            if path in (login, account, request):
                return SimpleNamespace(st_mode=info.st_mode, st_size=info.st_size, st_uid=0)
            return info

        seen = []

        def reinstall(ident, components, *, user_only=False, extra=None):
            # bro-install of the restored tree reads the record before it does anything else.
            outputs.inspect(self.home, self.path)   # 512 KiB: would raise on the stuck guest's file
            seen.append(self.path.stat().st_size)

        bus = f"unix:path={self.home}/bus"
        session = {"XDG_RUNTIME_DIR": str(self.home), "DBUS_SESSION_BUS_ADDRESS": bus, "WAYLAND_DISPLAY": "wayland-test"}
        with (patch.multiple(update, HOME=self.home, RELEASE=release, PROMOTION_LOGIN=login,
                             active_commit=lambda: current.readlink().name and OLD, local_head=head.read_text,
                             active_id=lambda: current.readlink().name, install=reinstall, refresh=lambda **kw: None,
                             flip=lambda *a, **kw: None, flush_desktop=lambda: None, check_tree=lambda *a, **kw: None,
                             remove_additions=lambda *a, **kw: None, require_ready_services=lambda **kw: None,
                             settle_source_migration=lambda *a, **kw: None, Checkpoint=lambda *a, **kw: SimpleNamespace(
                                 restore=lambda **kwargs: None)),
              patch.object(update.snapshots, "finish"),
              patch.object(Path, "lstat", root_owned),
              patch.dict(os.environ, session, clear=True)):
            update.recover_promotion_desktop("42", "apply", OLD, NEW, TAG)
        self.assertEqual(len(seen), 1)
        self.assertLess(seen[0], LIMIT * 2 // 3)
        after = json.loads(self.path.read_text())
        self.assertNotIn("pending", after)   # the pending entry is resolved
        self.assertEqual(after["failed_attempt"], {"from": OLD, "tag": TAG})
        self.assertEqual(after["current"]["id"], record["current"]["id"])
        self.assertEqual(after["previous"]["managed"], managed(3))   # undo still has its one release
        self.assertLess(self.path.stat().st_size, LIMIT * 2 // 3)
        self.assertNotIn("restore_previous", set(keys(after)))


class BoundedWriter(Fixture):
    def apply(self, record, index):
        """The record functions apply_release uses, in its order: pending, then completion."""
        old = {"id": record["current"]["id"], "commit": record["current"]["commit"], "tag": record["current"]["tag"],
               "managed": managed(index % 50)}
        if record.get("previous"):
            old["history"] = update.history_stub(record["previous"])
        record["pending"] = {"old": update.pending_old(old), "branch": None, "components": ["alpha"], "snapshot": "42"}
        update.save(self.path, record)
        mid = self.path.stat().st_size
        new = level(index % 200, managed=managed(index % 50))
        done = update.completed_record(new, old, record.get("previous"), undo=False, package_only=False)
        update.save(self.path, done)
        return done, mid

    def undo(self, record):
        candidate = update.undo_candidate(record, record["current"]["commit"], False)
        undo = update.fixed_undo_record(candidate, {"fixed_undo": {"commit": record["current"]["commit"], "tag": TAG}}, {})
        update.save(self.path, undo)
        update.finish_undo(undo, undo["pending"]["old"])
        undo.pop("pending")
        update.save(self.path, undo)
        return undo, self.path.stat().st_size

    def test_size_is_flat_over_many_applies_undos_and_redos(self):
        update.save(self.path, {"current": level(0)})
        rest, middle = [], []
        for round_ in range(1, 25):
            record = update.read(self.path, {})
            record, mid = self.apply(record, round_)
            middle.append(mid)
            rest.append(self.path.stat().st_size)
            if round_ % 3 == 0:   # undo, then the redo is an ordinary apply
                record, after = self.undo(update.read(self.path, {}))
                rest.append(after)
                self.assertNotIn("previous", record)
        self.assertLessEqual(max(rest) - min(rest[2:]), 2 * ENTRIES * WIDTH)   # steady state: at most one list apart
        self.assertLess(max(middle), 3 * ENTRIES * WIDTH + 12_000)
        self.assertLess(max(middle), LIMIT * 2 // 3)
        self.assertLess(max(rest), 2 * ENTRIES * WIDTH + 8_000)
        self.assertLess(abs(max(middle[:8]) - max(middle[-8:])), 4_000)   # no growth between the first and last applies
        self.assertLess(abs(max(rest[:8]) - max(rest[-8:])), 4_000)
        print(f"Bounded record: at rest {min(rest)}..{max(rest)} bytes, mid-transaction {min(middle)}..{max(middle)} bytes")

    def test_failed_attempt_does_not_silently_consume_the_previous_release(self):
        current, kept = level(1), level(0)
        record = {"current": current, "previous": kept, "failed_attempt": {"from": current["commit"], "tag": TAG}}
        update.save(self.path, record)
        with self.assertRaisesRegex(update.UpdateError, "already put back v2026.12.1.*bro go back to v2026.12.0"):
            update.undo_candidate(record, current["commit"], False)
        with self.assertRaisesRegex(update.UpdateError, "bro dev daily"):
            update.undo_candidate(record, current["commit"], True)
        for version in ("12.0", "2026.12.0", "v2026.12.0"):
            self.assertEqual(update.undo_candidate(record, current["commit"], False, version), kept)
        for version in ("v2025.12.0", "12.1", "12", "--confirm"):
            with self.assertRaisesRegex(update.UpdateError, "can only go back to v2026.12.0"):
                update.undo_candidate(record, current["commit"], False, version)
        self.assertEqual(update.read(self.path, {}), record)
        done = update.completed_record(level(2), current, kept, undo=False, package_only=False)
        self.assertNotIn("failed_attempt", done)
        self.assertEqual(update.undo_candidate(done, level(2)["commit"], False), current)
        update.finish_undo(record, kept)
        self.assertNotIn("failed_attempt", record)
        record["failed_attempt"] = {"from": kept["commit"], "tag": TAG}
        with self.assertRaisesRegex(update.UpdateError, "already gone back"):
            update.undo_candidate(record, kept["commit"], False)

    def test_named_undo_asks_before_discovery_and_only_for_the_kept_version(self):
        current, kept = level(1), level(0)
        record = {"current": current, "previous": kept, "failed_attempt": {"from": current["commit"], "tag": TAG}}
        update.save(self.path, record)
        helper = self.home / "helper"
        helper.touch()
        with (patch.multiple(update, STATE=self.updates, HOME=self.home, FIXED_RECOVERY=helper,
                             ready=lambda: (current["id"], current["commit"]), fixed_runtime_present=lambda: True),
              patch.object(update, "reconcile_component_removals"),
              patch.object(update, "reconcile_legacy_components"), patch.object(update, "settle_resumed_components"),
              patch.object(update, "sudo_ticket", side_effect=RuntimeError("confirmed")) as ticket,
              patch.object(sys, "stdin") as terminal, patch("builtins.print") as output):
            terminal.isatty.return_value = True
            for wanted in (None, "12.3"):
                with self.assertRaises(update.UpdateError):
                    update.apply({"channel": "stable"}, "undo", undo_to=wanted)
            terminal.readline.assert_not_called()
            terminal.readline.side_effect = ["\n", "yes\n"]
            with self.assertRaisesRegex(update.UpdateError, "Undo canceled"):
                update.apply({"channel": "stable"}, "undo", undo_to="12.0")
            ticket.assert_not_called()
            self.assertIn("Go back to v2026.12.0?", output.call_args.args[0])
            with self.assertRaisesRegex(RuntimeError, "confirmed"):
                update.apply({"channel": "stable"}, "undo", undo_to="12.0")
            ticket.assert_called_once()
        self.assertEqual(update.read(self.path, {}), record)

    def test_a_second_undo_in_a_row_refuses_in_plain_words(self):
        update.save(self.path, {"current": level(0)})
        record, _ = self.apply(update.read(self.path, {}), 1)
        record, _ = self.apply(update.read(self.path, {}), 2)
        record, _ = self.undo(update.read(self.path, {}))
        with self.assertRaises(update.UpdateError) as caught:
            update.undo_candidate(update.read(self.path, {}), record["current"]["commit"], False)
        self.assertEqual(str(caught.exception), "BrOS keeps one release to go back to, and you've already gone back "
                         "to it. To move forward again, run bro update.")
        with self.assertRaises(update.UpdateError) as caught:
            update.undo_candidate(update.read(self.path, {}), record["current"]["commit"], True)
        self.assertIn("run bro dev daily.", str(caught.exception))
        # Studio's button asks first. With nothing to go back to there is nothing to ask.
        with (patch.multiple(update, HOME=self.home, RECORD=self.path, CONFIG=self.home / "config",
                             active_commit=lambda: record["current"]["commit"]),
              patch.object(sys, "argv", ["bro update", "undo", "--confirm"]),
              self.assertRaisesRegex(update.UpdateError, "already gone back to it")):
            update.main()
        self.assertEqual(update.read(self.path, {}), record)   # refusing changes nothing
        record, _ = self.apply(update.read(self.path, {}), 3)   # moving forward makes one release to go back to again
        self.assertTrue(update.undo_candidate(record, record["current"]["commit"], False))

    def test_a_record_that_never_updated_keeps_the_old_sentence(self):
        with self.assertRaisesRegex(update.UpdateError, "There is no recorded update to undo for this release."):
            update.undo_candidate({"current": level(0)}, level(0)["commit"], False)


class Readers(unittest.TestCase):
    def load(self, name, file):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "libexec" / file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def home(self, size_):
        home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="bounded-reader-")))
        record = home / ".local/state/hyprbro/updates/releases.json"
        record.parent.mkdir(parents=True)
        body = json.dumps({"current": {"commit": NEW, "tag": TAG}, "previous": {"commit": OLD},
                           "pad": "x" * max(0, size_ - 100)})
        record.write_text(body)
        return home

    def test_desktop_committed_refuses_instead_of_rolling_back(self):
        module = self.load("bro_fixed_release_under_test", "bro-fixed-release.py")
        account = lambda home: SimpleNamespace(pw_dir=str(home), pw_gid=os.getgid())
        context = lambda home: patch.multiple(module.pwd, getpwuid=lambda uid: account(home))
        
        def reader(home):
            def read(command, **options):
                if command[0] == "/usr/bin/head":
                    return REAL_OUTPUT(command[:2] + [command[2], "--", command[4]])
                return str(home / ".local/lib/hyprbro/release" / NEW).encode().replace(
                    str(home / ".local/lib/hyprbro/release" / NEW).encode(), NEW.encode())
            return read

        big = self.home(600 * 1024)
        with context(big), patch.object(module.subprocess, "check_output", reader(big)):
            self.assertTrue(module.desktop_committed(os.getuid(), TAG, NEW, OLD))   # 600 KiB is read in full now
        huge = self.home(module.RECORD_LIMIT + 4096)
        with context(huge), patch.object(module.subprocess, "check_output", reader(huge)):
            with self.assertRaisesRegex(RuntimeError, "too large. Nothing was rolled back"):
                module.desktop_committed(os.getuid(), TAG, NEW, OLD)

    def test_bootstrap_read_refuses_a_record_that_is_too_large(self):
        module = self.load("bro_fixed_release_bootstrap_under_test", "bro-fixed-release-bootstrap.py")
        account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())

        def head(*args, **options):
            return REAL_OUTPUT(args)

        with patch.object(module, "command", head), patch.object(module, "child", lambda account: {}):
            fine = self.home(600 * 1024) / ".local/state/hyprbro/updates/releases.json"
            self.assertEqual(json.loads(module.record_read(fine, account))["current"]["commit"], NEW)
            huge = self.home(module.RECORD_LIMIT + 4096) / ".local/state/hyprbro/updates/releases.json"
            with self.assertRaisesRegex(RuntimeError, "too large. Nothing was changed"):
                module.record_read(huge, account)


if __name__ == "__main__":
    unittest.main()
