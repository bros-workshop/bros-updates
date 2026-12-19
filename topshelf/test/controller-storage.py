"""Real controller storage against private testguard paths. No HID, pkexec or services."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import errno
import fcntl
import json
import os
import stat
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "controller/controller-layout"
KEY = "usb:1111:2222:pad"
ALIAS = "bt:aa:bb:cc:dd:ee:11"
BEFORE = {"version": 1, "all": "swap-ab", "controllers": {
    KEY: {"layout": "native", "previous": "swap-both", "name": "Test pad", "aliases": [ALIAS]}}}
CHANGE = ["set", ALIAS, "swap-ab"]


class Storage(unittest.TestCase):
    def setUp(self):
        self.h = h = types.ModuleType("layout")
        exec(compile(SOURCE.read_bytes(), str(SOURCE), "exec"), h.__dict__)
        h.OWNER = os.geteuid()
        h.device_name = lambda _: ""
        self.tree()

    def tree(self):
        tmp = tempfile.TemporaryDirectory(dir=os.environ["HYPRBRO_TEST_SANDBOX"])
        self.addCleanup(tmp.cleanup)
        self.h.ROOT = tmp.name
        lib = Path(tmp.name) / "var/lib"
        self.legacy = lib / "hyprbro"
        self.legacy.mkdir(parents=True)
        self.base = lib / "bros-controller-layouts"
        self.current = self.base / "current"
        self.pending = self.base / "pending"
        self.record = self.current / self.h.RECORD
        self.mapping = self.current / self.h.MAP

    def seed(self):
        (self.legacy / self.h.RECORD).write_text(json.dumps(BEFORE))
        (self.legacy / self.h.MAP).write_text("all native\n")  # older helper stopped between map and record
        (self.legacy / self.h.LOCK).touch()

    def paired(self):
        data = json.loads(self.record.read_bytes())
        self.assertEqual(self.mapping.read_bytes(), self.h.map_bytes(data))
        self.assertEqual({p.name for p in self.current.iterdir()}, {self.h.RECORD, self.h.MAP})
        for path in (self.record, self.mapping, self.base, self.current, self.base / self.h.LOCK):
            info = path.lstat()
            self.assertEqual(info.st_uid, os.geteuid())
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o755 if path.is_dir() else
                             0o600 if path.name == self.h.LOCK else 0o644)
        return data

    def refused(self, argv=None):
        with self.assertRaises((self.h.Refused, OSError)):
            self.h.update(argv)

    def test_fresh_and_first_use(self):
        self.assertIsNone(self.h.update())
        self.assertFalse(self.current.exists())
        self.assertFalse(self.h.parse(["update"]))
        self.assertFalse(self.h.parse(["migrate"]))
        self.refused(["undo", KEY])
        self.assertFalse(self.current.exists())
        self.h.update(["all", "swap-both"])
        self.h.update(["link", KEY, ALIAS])
        self.assertEqual(self.h.effective(self.paired(), ALIAS), "swap-both")
        self.assertEqual(list(self.legacy.iterdir()), [])

    def test_migrate_undo_reapply(self):
        self.seed()
        originals = {p: p.read_bytes() for p in self.legacy.iterdir()}
        self.assertEqual(self.h.update(), BEFORE)
        self.assertEqual(self.paired(), BEFORE)
        self.h.update(CHANGE)
        selected = self.paired()
        self.assertEqual(selected["controllers"][KEY], dict(BEFORE["controllers"][KEY], layout="swap-ab", previous="native"))
        self.assertEqual({p: p.read_bytes() for p in self.legacy.iterdir()}, originals)
        # Historical clients may restore either older settings or no settings at all.
        self.assertEqual(self.h.update(), selected)
        for p in originals:
            p.unlink()
        self.assertEqual(self.h.update(), selected)
        self.assertEqual(self.h.effective(self.h.update(["undo", ALIAS]), KEY), "native")
        self.assertEqual(self.h.update(["undo", KEY]), selected)
        self.assertEqual(self.paired(), selected)

    def test_incomplete_legacy(self):
        self.seed()
        with (self.legacy / self.h.LOCK).open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.refused()
        (self.legacy / self.h.RECORD).unlink()
        self.refused()
        self.assertEqual((self.legacy / self.h.MAP).read_text(), "all native\n")
        self.assertFalse(self.current.exists())
        self.seed()
        (self.legacy / self.h.MAP).unlink()
        self.assertEqual(self.h.update(), BEFORE)
        self.assertEqual(self.paired(), BEFORE)

    def test_malformed_records(self):
        raw = json.dumps(BEFORE)
        for text in ("{", raw.replace('"version": 1', '"version": true'),
                     raw.replace('"version": 1', '"version": 1, "version": 1'),
                     raw.replace(ALIAS, KEY), raw.replace(ALIAS, "invalid"),
                     raw.replace('["' + ALIAS + '"]', '""'), raw.replace("native", "foreign"),
                     raw.replace("Test pad", "x" * 81), " " * (self.h.LIMIT + 1)):
            path = self.legacy / self.h.RECORD
            path.write_text(text)
            self.refused(CHANGE)
            self.assertEqual(path.read_text(), text)
            self.assertFalse(self.current.exists())

    def test_damaged_current_never_reimports(self):
        for damaged in ("record", "mapping", "missing", "extra"):
            self.tree()
            self.seed()
            self.h.update()
            self.h.update(CHANGE)
            if damaged == "record":
                self.record.write_bytes(b"{")
            elif damaged == "mapping":
                self.mapping.write_text("all swap-both\n")
            elif damaged == "missing":
                self.record.unlink()
            else:
                (self.current / "extra").touch()
            before = {p: p.read_bytes() for p in self.current.iterdir()}
            self.refused()
            self.refused(CHANGE)
            self.assertEqual({p: p.read_bytes() for p in self.current.iterdir()}, before)

    def test_refuse_redirects_and_unsafe_modes(self):
        for area in ("legacy", "base", "current", "pending", "lib", "var"):
            for issue in ("link", "writable"):
                with self.subTest(area=area, issue=issue):
                    self.tree()
                    self.seed()
                    if area in ("base", "current", "pending"):
                        self.h.update()
                    if area == "pending":
                        self.pending.mkdir()
                    path = {"legacy": self.legacy, "base": self.base, "current": self.current,
                            "pending": self.pending, "lib": self.base.parent, "var": self.base.parent.parent}[area]
                    if issue == "link":
                        real = path.rename(path.with_name("real"))
                        path.symlink_to(real, target_is_directory=True)
                    else:
                        path.chmod(0o777)
                    self.refused(CHANGE)
        self.tree()
        self.seed()
        with patch.object(self.h, "OWNER", self.h.OWNER + 1):
            self.refused(CHANGE)

    def test_refuse_links_devices_and_unexpected_staging(self):
        for area in ("legacy", "current", "pending", "base"):
            for name in ([self.h.LOCK] if area == "base" else [self.h.RECORD, self.h.MAP]):
                for issue in ("symlink", "hardlink", "fifo", "writable"):
                    with self.subTest(area=area, name=name, issue=issue):
                        self.tree()
                        self.seed()
                        if area != "legacy":
                            self.h.update()
                        directory = getattr(self, area)
                        if area == "pending":
                            directory.mkdir()
                        path = directory / name
                        other = Path(self.h.ROOT) / "unrelated"
                        other.write_bytes(path.read_bytes() if path.exists() else b"unchanged")
                        original = other.read_bytes()
                        path.unlink(missing_ok=True)
                        if issue == "symlink":
                            path.symlink_to(other)
                        elif issue == "hardlink":
                            os.link(other, path)
                        elif issue == "fifo":
                            os.mkfifo(path)
                        else:
                            path.write_bytes(original)
                            path.chmod(0o666)
                        self.refused(CHANGE)
                        self.assertEqual(other.read_bytes(), original)
                        self.assertTrue(path.exists())
        self.tree()
        self.h.update(["all", "swap-ab"])
        self.pending.mkdir()
        unknown = self.pending / "other"
        unknown.write_text("keep")
        self.refused(CHANGE)
        self.assertEqual(unknown.read_text(), "keep")

    def test_exact_canonical_permissions(self):
        for attr, mode in (("base", 0o700), ("current", 0o700), ("record", 0o600),
                           ("mapping", 0o600), ("lock", 0o644)):
            self.tree()
            self.seed()
            self.h.update()
            path = self.base / self.h.LOCK if attr == "lock" else getattr(self, attr)
            path.chmod(mode)
            self.refused(CHANGE)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)

    def test_failed_exchange_or_flush(self):
        self.seed()
        self.h.update()
        for module, name in ((self.h, "exchange"), (os, "fsync")):
            with patch.object(module, name, side_effect=OSError(errno.ENOSPC, "injected")):
                self.refused(CHANGE)
            self.assertEqual(self.paired(), BEFORE)
            self.assertEqual(self.h.update(), BEFORE)
            self.assertFalse(self.pending.exists())

    def test_interrupted_install_and_edit(self):
        # Exit immediately after each durable step, directory publication and old-file removal.
        for install in (True, False):
            for cut in range(1, 21):
                self.tree()
                self.seed()
                if not install:
                    self.h.update()
                pid = os.fork()
                if pid == 0:
                    def stop_after(call):
                        def intercept(*args, **kwargs):
                            nonlocal cut
                            result = call(*args, **kwargs)
                            cut -= 1
                            if not cut:
                                os._exit(77)
                            return result
                        return intercept
                    for name in ("fsync", "rename", "unlink", "rmdir"):
                        setattr(os, name, stop_after(getattr(os, name)))
                    self.h.exchange = stop_after(self.h.exchange)
                    try:
                        self.h.update(None if install else CHANGE)
                    except BaseException:
                        os._exit(1)
                    os._exit(0)
                status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
                self.assertIn(status, (0, 77))
                if self.current.exists():
                    visible = self.paired()
                    self.assertIn(self.h.effective(visible, ALIAS), ("native", "swap-ab"))
                else:
                    self.assertTrue(install)
                self.h.update(None if install else CHANGE)
                self.assertEqual(self.h.effective(self.paired(), ALIAS), "native" if install else "swap-ab")
                self.assertFalse(self.pending.exists())
                if status == 0:
                    self.assertGreaterEqual(cut - 1, 6)
                    print("controller storage:", cut - 1, "process cuts passed for", "install" if install else "edit")
                    break
            else:
                self.fail("did not reach successful publication")

    def test_concurrent_edits(self):
        children = []
        for i in range(8):
            pid = os.fork()
            if not pid:
                try:
                    self.h.update(["set", KEY + str(i), "swap-both"])
                except BaseException:
                    os._exit(1)
                os._exit(0)
            children.append(pid)
        statuses = [os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) for pid in children]
        self.assertEqual(statuses, [0] * len(children))
        self.assertEqual(set(self.paired()["controllers"]), {KEY + str(i) for i in range(8)})


if __name__ == "__main__":
    unittest.main()
