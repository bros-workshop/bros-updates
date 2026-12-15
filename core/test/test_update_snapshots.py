"""Exercise BrOS retention with Snapper's JSON shape and disposable Snap-pac config."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update_packages
import update_snapshots as snapshots


def row(number, **fields):
    return {
        "number": number, "type": "single", "active": False, "default": False, "read-only": True,
        "user": "root", "cleanup": "", "description": "BrOS before update (v2026.11.3)",
        "userdata": {"bros-update": "managed"},
    } | fields


class Snapper:
    def __init__(self, *rows, free=60 * snapshots.GIB):
        self.rows = {entry["number"]: entry for entry in rows}
        self.free = free
        self.deleted = []
        self.modified = []
        self.sync = []

    def run(self, *args):
        if args[:len(snapshots.SNAPPER)] != snapshots.SNAPPER:
            raise AssertionError(args)
        command, *options = args[len(snapshots.SNAPPER):]
        if command == "--jsonout":
            return SimpleNamespace(stdout=json.dumps({"root": list(self.rows.values())}))
        if command == "modify":
            number = int(options[-1])
            self.modified.append(number)
            self.rows[number]["userdata"] = {"bros-update": "managed"}
        elif command == "delete":
            numbers = [int(n) for n in options if n != "--sync"]
            for number in numbers:
                del self.rows[number]
            self.deleted.extend(numbers)
            if "--sync" in options:
                self.sync.extend(numbers)
                self.free += len(numbers) * snapshots.GIB
        else:
            raise AssertionError(command)

    def usage(self, path):
        return SimpleNamespace(total=200 * snapshots.GIB, free=self.free)


class Retention(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.stderr = self.enterContext(redirect_stderr(io.StringIO()))

    def test_many_updates_leave_three(self):
        server = Snapper()
        for number in range(1, 31):
            server.rows[number] = row(number, userdata={"bros-update": "pending"})
            self.assertNotIn(number, snapshots.managed_numbers(snapshots.list_root(server.run)))
            snapshots.finish(server.run, str(number), {"successful": str(number)}, disk_usage=server.usage)
        self.assertEqual(sorted(server.rows), [28, 29, 30])
        self.assertEqual(server.deleted, list(range(1, 28)))

    def test_repeated_failures_do_not_displace_last_good_checkpoint(self):
        server = Snapper(row(1))
        saved = {"successful": "1"}
        for number in range(2, 26):
            server.rows[number] = row(number, userdata={"bros-update": "pending"})
            snapshots.finish(server.run, str(number), saved, disk_usage=server.usage)
        self.assertEqual(sorted(server.rows), [1, 24, 25])

    def test_legacy_cleanup_spares_manual_pinned_active_and_pending(self):
        server = Snapper(
            row(1, userdata={}),
            row(2, userdata={}, description="Manual recovery checkpoint"),
            row(3, userdata={"bros-update": "managed", "important": "yes"}),
            row(4, active=True),
            row(5, default=True),
            row(6, userdata={"bros-update": "pending"}),
            row(7, type="post"),
            row(8, **{"read-only": False}),
            row(9, cleanup="number"),
            row(10, userdata={}, user="other"),
            row(11), row(12), row(13),
        )
        snapshots.prune(server.run, {}, disk_usage=server.usage)
        self.assertEqual(server.deleted, [1])
        self.assertEqual(set(server.rows), set(range(2, 14)))

    def test_pressure_rechecks_free_space_with_sync(self):
        server = Snapper(*(row(n) for n in range(1, 8)), free=9 * snapshots.GIB)
        snapshots.prune(server.run, {"successful": "4", "package": "5"},
                        pressure_only=True, disk_usage=server.usage)
        self.assertEqual(server.deleted, [1])
        self.assertEqual(server.sync, [1])
        self.assertEqual(server.free, 10 * snapshots.GIB)

    def test_pressure_keeps_the_recent_recovery_points(self):
        server = Snapper(*(row(n) for n in range(1, 8)), free=snapshots.GIB)
        snapshots.prune(server.run, {"successful": "4", "package": "5", "failed_package": "6"},
                        disk_usage=server.usage)
        self.assertEqual(set(server.rows), {4, 5, 6, 7})
        self.assertIn("Root storage is still low", self.stderr.getvalue())

    def test_malformed_inventory_never_deletes(self):
        def wrong(*args):
            self.assertIn("list", args)
            return SimpleNamespace(stdout='{"root":[{"number":2}]}')
        snapshots.prune(wrong, {})
        self.assertIn("could not finish pruning", self.stderr.getvalue())

    def test_finished_number_cannot_claim_a_manual_snapshot(self):
        server = Snapper(row(42, description="Manual", userdata={}))
        snapshots.finish(server.run, "42", {}, disk_usage=server.usage)
        self.assertEqual(server.modified, [])
        self.assertEqual(server.deleted, [])

    def test_migrates_package_protection_from_the_old_updater(self):
        self.assertEqual(snapshots.history({"current": {"package_snapshot": "42"}}), {"package": "42"})

    def test_package_hooks_avoid_only_duplicate_root_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snap-pac.ini"
            self.assertEqual(update_packages.snap_pac_environment(None, path), {})
            self.assertEqual(update_packages.snap_pac_environment("42", path), {"SNAP_PAC_SKIP": "1"})
            for configuration in ("[home]\nsnapshot = true\n", "[DEFAULT]\nsnapshot = true\n", "[invalid\n"):
                path.write_text(configuration)
                self.assertEqual(update_packages.snap_pac_environment("42", path), {})


if __name__ == "__main__":
    unittest.main()
