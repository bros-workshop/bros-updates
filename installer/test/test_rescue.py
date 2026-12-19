"""Power cuts in disposable, regular-file partition images. No mounts or devices."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rescue.worker import Installed, PARTS, Personal, Record, Recovery, Release, Source, Target, Worker, plan


def digest(value):
    return sha256(value.encode()).hexdigest()


def release(version):
    return Release(version, str(version) * 40, *(digest(f"{part}-{version}") for part in PARTS))


OLD, NEW = release(2), release(3)
TARGET = Target("QA SSD", 512_000_000_000, "disk", "p5", "1234-ABCD", "p6", "data", "luks",
                "machine", "enrolled", "home", ("steam", "workspace"))
KEEP = Personal(digest("qa:1000:1000:wheel"), digest("wifi,host keys,printer"), digest("system flatpaks"),
                ("steam", "editor"))
BEFORE = Installed(TARGET, KEEP, OLD.commit, OLD.commit, None, Recovery(OLD, "42", "desktop-42", "esp-42"),
                   12 << 30, 2 << 30)
MEDIA = Source(OLD, ((OLD.commit, NEW),), 8 << 30, 1 << 30, KEEP.native_apps, TARGET.signing_cert)


class PowerCut(Exception):
    pass


class Images:
    """Single-writer image model. Store the boot choice in the root image.

    Model a recovered selector, not FAT durability or real boot firmware.
    Inject a cut both before publication and after every durable write.
    """
    def __init__(self, folder, cut=None):
        self.folder, self.cut, self.count = folder, cut, 0
        self.root, self.esp = folder / "p6.img", folder / "p5.img"
        self.installed = BEFORE
        self.staged = []
        if not self.root.exists():
            self.root.write_text(json.dumps({"old": ["root-2", "desktop-2"], "snapshots": [41, 42],
                                             "personal": asdict(KEEP), "journal": None}))
            self.esp.write_text(json.dumps({"old": "boot-2", "Microsoft": "shared"}))
            (folder / "p1.img").write_bytes(b"Windows EFI")
            (folder / "home.img").write_bytes(b"Deck, preferences, saves, Flatpaks, credentials")
            (folder / "library.img").write_bytes(b"Steam games")
            (folder / "stick.img").write_text(json.dumps({part: f"{part}-3" for part in PARTS}))

    def inspect(self):
        return self.installed

    def record(self):
        data = json.loads(self.root.read_bytes())["journal"]
        return Record(**data) if data else None

    def boundary(self):
        self.count += 1
        if self.count == self.cut:
            raise PowerCut

    def publish(self, path, contents):
        with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as stream:
            stream.write(json.dumps(contents).encode())
            stream.flush()
            os.fsync(stream.fileno())
        self.boundary()
        os.replace(stream.name, path)
        fd = os.open(self.folder, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        self.boundary()

    def change(self, approved, expected, new):
        if self.record() != expected or self.inspect().target != approved.target:
            raise ValueError("changed")
        data = json.loads(self.root.read_bytes())
        data["journal"] = asdict(new)
        self.publish(self.root, data)

    def stage(self, approved, part):
        if self.record() != Record(approved.token, part) or self.inspect().target != approved.target:
            raise ValueError("wrong stage")
        self.staged.append(part)
        path = self.esp if part == "boot" else self.root
        data = json.loads(path.read_bytes())
        slot = data.setdefault(approved.token, {})
        value = json.loads((self.folder / "stick.img").read_bytes())[part]
        if digest(value) != getattr(approved.source.result, part):
            raise ValueError("media changed")
        slot[part] = value
        if part == "root":
            slot["personal"] = data["personal"]
        self.publish(path, data)

    def verify(self, approved, part):
        path = self.esp if part == "boot" else self.root
        return digest(json.loads(path.read_bytes())[approved.token][part])

    def preserved(self, approved):
        values = json.loads(self.root.read_bytes())[approved.token]["personal"]
        values["native_apps"] = tuple(values["native_apps"])
        return Personal(**values)


class KeepFiles(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.approved = plan(BEFORE, MEDIA)
        self.token = self.approved.token

    def image(self, name="base", cut=None):
        folder = self.directory / str(name)
        folder.mkdir(exist_ok=True)
        return Images(folder, cut)

    def original(self, image):
        root = json.loads(image.root.read_bytes())
        self.assertEqual(root["old"], ["root-2", "desktop-2"])
        self.assertEqual(root["snapshots"], [41, 42])
        self.assertEqual(root["personal"], json.loads(json.dumps(asdict(KEEP))))
        boot = json.loads(image.esp.read_bytes())
        self.assertEqual((boot["old"], boot["Microsoft"]), ("boot-2", "shared"))
        self.assertEqual((image.folder / "p1.img").read_bytes(), b"Windows EFI")
        self.assertEqual((image.folder / "library.img").read_bytes(), b"Steam games")
        self.assertEqual((image.folder / "home.img").read_bytes(), b"Deck, preferences, saves, Flatpaks, credentials")

    def test_read_only_review_and_both_space_budgets(self):
        image = self.image()
        worker = Worker(image, self.approved)
        steps = self.approved.steps(read_bps=1 << 30, write_bps=1 << 29, startup_seconds=41)
        self.assertEqual([seconds for _, seconds in steps], [8, 24, 11, 41])
        for changes in ({"root_free": 1}, {"esp_free": 1}, {"desktop_commit": NEW.commit}):
            with self.assertRaises(ValueError):
                plan(replace(BEFORE, **changes), MEDIA)
        for changes in ({"certificate": "stick"}, {"compatible_apps": ("steam",)},
                        {"hops": (("other", NEW),)}):
            with self.assertRaises(ValueError):
                plan(BEFORE, replace(MEDIA, **changes))
        with self.assertRaises(ValueError):
            worker.prepare("wrong approval")
        for changes in ({"esp_guid": "p1"}, {"luks_uuid": None}, {"home_uuid": "changed"},
                        {"signing_cert": "other"}, {"disk_guid": "other"}):
            image.installed = replace(BEFORE, target=replace(TARGET, **changes))
            with self.assertRaises(ValueError):
                worker.prepare(self.token)
        self.assertEqual(image.count, 0)

    def test_older_stick_local_fallback_newer_factory_and_interrupted_update(self):
        older = replace(MEDIA, base=release(1), hops=())
        local = replace(MEDIA, hops=())
        with self.assertRaisesRegex(ValueError, "new"):
            plan(BEFORE, older)
        self.assertEqual(plan(BEFORE, older, local).source.result, OLD)
        self.assertEqual(plan(BEFORE, replace(MEDIA, base=NEW, hops=())).source.result, NEW)
        interrupted = replace(BEFORE, system_commit=NEW.commit, pending_predecessor=OLD.commit)
        approved = plan(interrupted, MEDIA)
        image = self.image()
        image.installed = interrupted
        worker = Worker(image, approved)
        self.assertEqual(worker.prepare(approved.token), "trial")
        self.assertEqual(worker.startup(), NEW)
        self.assertEqual(worker.startup(), OLD)
        self.original(image)
        with self.assertRaises(ValueError):
            plan(replace(interrupted, pending_predecessor="wrong"), MEDIA)

    def test_cut_before_and_after_every_stage_and_resume_from_disk(self):
        complete = self.image()
        Worker(complete, self.approved).prepare(self.token)
        for cut in range(1, complete.count + 1):
            with self.subTest(cut=cut):
                image = self.image(cut, cut)
                with self.assertRaises(PowerCut):
                    Worker(image, self.approved).prepare(self.token)
                self.original(image)
                reopened = self.image(cut)
                # A reboot loses the in-memory approval. Reconstruct it
                # from fresh facts, even when staged bytes now fill the disk.
                if reopened.record():
                    reopened.installed = replace(BEFORE, root_free=5 << 30)
                reviewed = plan(reopened.inspect(), MEDIA, resume=reopened.record())
                worker = Worker(reopened, reviewed)
                if reopened.record() != Record(self.token, "trial"):
                    self.assertEqual(worker.startup(), OLD)
                self.assertEqual(worker.prepare(self.token), "trial")
                self.assertEqual(worker.startup(), NEW)
                self.assertEqual(reopened.preserved(self.approved), KEEP)
                self.assertEqual(worker.startup(), OLD)
                self.assertEqual(worker.prepare(self.token), "restored")
                self.original(reopened)

    def test_resume_rejects_changed_media_and_changed_original(self):
        image = self.image(cut=6)
        with self.assertRaises(PowerCut):
            Worker(image, self.approved).prepare(self.token)
        reopened = self.image()
        for changed in (replace(BEFORE, pending_predecessor=OLD.commit, system_commit=NEW.commit),
                        replace(BEFORE, personal=replace(KEEP, settings="edited"))):
            with self.assertRaises(ValueError):
                plan(changed, MEDIA, resume=reopened.record())
            reopened.installed = changed
            with self.assertRaises(ValueError):
                Worker(reopened, self.approved).prepare(self.token)
        reopened.installed = BEFORE
        with self.assertRaises(ValueError):
            plan(BEFORE, replace(MEDIA, base=NEW, hops=()), resume=reopened.record())
        (reopened.folder / "stick.img").write_text(json.dumps(dict.fromkeys(PARTS, "corrupt")))
        with self.assertRaisesRegex(ValueError, "media changed"):
            Worker(reopened, self.approved).prepare(self.token)
        self.assertEqual(reopened.count, 0)
        self.original(reopened)

    def test_cut_at_startup_commit_and_undo(self):
        for cut in range(1, 7):
            with self.subTest(cut=cut):
                image = self.image(cut)
                worker = Worker(image, self.approved)
                worker.prepare(self.token)
                image.cut = image.count + cut
                with self.assertRaises(PowerCut):
                    trial = worker.startup()
                    worker.finish(trial, trial_token=self.token, signed_in=True, apps_ready=True)
                    self.assertEqual(worker.startup(), NEW)
                    worker.undo(self.token)
                reopened = self.image(cut)
                worker = Worker(reopened, self.approved)
                self.assertEqual(worker.startup(), NEW if cut in (1, 4, 5) else OLD)
                worker.undo(self.token)
                self.assertEqual(worker.startup(), OLD)
                self.original(reopened)

    def test_missing_apps_or_wrong_trial_does_not_commit(self):
        image = self.image()
        worker = Worker(image, self.approved)
        worker.prepare(self.token)
        self.assertEqual(worker.startup(), NEW)
        for release_, token, login, apps in ((OLD, self.token, True, True), (NEW, "old", True, True),
                                              (NEW, self.token, False, True), (NEW, self.token, True, False)):
            with self.assertRaises(ValueError):
                worker.finish(release_, trial_token=token, signed_in=login, apps_ready=apps)
        self.assertEqual(worker.startup(), OLD)

    def test_corrupted_trial_or_substitution_never_becomes_active(self):
        for part in (*PARTS, "personal"):
            image = self.image(part)
            worker = Worker(image, self.approved)
            worker.prepare(self.token)
            image.installed = replace(BEFORE, target=replace(TARGET, fat_uuid="changed"))
            with self.assertRaises(ValueError):
                worker.startup()
            image.installed = BEFORE
            path = image.esp if part == "boot" else image.root
            data = json.loads(path.read_bytes())
            if part == "personal":
                data[self.token]["personal"]["accounts"] = "different IDs"
            else:
                data[self.token][part] = "damaged"
            image.publish(path, data)
            self.assertEqual(worker.startup(), OLD)
            self.original(image)


if __name__ == "__main__":
    unittest.main()
