"""Guarded local inventory, mount accounting and real offscreen Big Bro controls."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "bigbro/test")]
os.environ["HYPRBRO_ROOT"] = str(ROOT)
import session
import disks
import home_sizes
import t_couch_glass

G = 1 << 30


def sample_disks():
    def node(n, size, parent="", start=0, model="", fmt="", usb=False):
        return dict(number=n, size=size*G, start=start*G, parents=[parent] if parent else [],
                    part=bool(parent), format=fmt, removable=usb, model=model)
    nodes = {
        "nvme0n1": node("259:0", 1024, model="Orbit NVMe"),
        "nvme0n1p1": node("259:1", 1, "nvme0n1", fmt="vfat"),
        "nvme0n1p2": node("259:2", 768, "nvme0n1", 1, fmt="btrfs"),
        "nvme0n1p3": node("259:3", 255, "nvme0n1", 769, fmt="ext4"),
        "sda": node("8:0", 512, model="Studio SSD"),
        "sda1": node("8:1", 320, "sda", fmt="ext4"),
        "sda2": node("8:2", 192, "sda", 320, fmt="ntfs"),
        "sdb": node("8:16", 128, model="Pocket USB", usb=True),
        "sdb1": node("8:17", 128, "sdb", fmt="exfat")
    }

    def point(path, device, total, used, pack=False):
        item = nodes[device]
        return dict(path=path, origin=[item["format"], item["number"], len(path)], members=[device],
                    ro=path == "/boot", pack=pack, total=int(total*G), used=int(used*G), free=int(total*G)-int(used*G))
    return disks.layout(nodes, [point("/boot", "nvme0n1p1", 1, .24), point("/", "nvme0n1p2", 768, 531),
                                point("/home", "nvme0n1p2", 768, 531), point("/games", "nvme0n1p3", 251, 102),
                                point("/studio", "sda1", 318, 24), point("/media/Pocket", "sdb1", 128, 73, True)])


class Fixture:
    def advance(self):
        return sample_disks()

    def close(self):
        pass


class Reading:
    """Only used for rendering. Use controlled amounts without allocating hundreds of GiB."""
    def __init__(self, home, chain, *, system, audit, sequence, previous=None):
        self.snapshot = b"fixture"
        self.restored = "12:34:56 PM" if previous else None
        assert not system and audit
        self.chain = chain or [("", [1, 1])]
        self.path = Path(home).joinpath(*(p[0] for p in chain[1:]))
        self.done = False
        self.files = self.barriers = self.skipped = self.total = self.linked = 0
        self.largest = self.rows = []

    def close(self):
        pass

    def advance(self):
        if self.path == Path("/media/Pocket"):
            return  # exercise the actual Stop control on a busy drive
        self.done = True
        self.files, self.skipped, self.barriers = 24681, 2, 3
        self.total, self.linked = 163*G, 8*G
        self.rows = [[name, [1, 2+i], n*G] for i, (name,n) in enumerate(
            [("Video projects", 72), ("Games", 45), ("Music", 22), ("Downloads", 13), ("Pictures", 6), ("Documents", 3)])]
        self.largest = [[n*G, name, links] for n, name, links in [
            (21, "Video projects/Coastline.mov", 1), (16, "Games/Circuit/data.pak", 1),
            (13, "Video projects/Opening cut.mov", 1), (8, "Downloads/Concert.flac", 2),
            (6, "Music/Live/Session 04.wav", 1), (4, "Games/Rocket/Tracks.pak", 1)]]
        self.largest.extend([[G, f"Music/Practice/North Shore rehearsal – percussion and room microphones – take {n:02}.wav", 1]
                             for n in range(6, 48)])

    def reveal(self, index, peers):
        assert self.done and not peers
        with Path(os.environ["DISK_REVEALS"]).open("a") as receiver:
            print(index, file=receiver)
        if index == 1:
            raise OSError
        return index == 47


def worker():
    def readings(self):
        items = sample_disks()
        items[0]["sequence"] = ("fixture", "137")
        return items

    Fixture.advance = readings
    disks.Snapshot = Fixture
    home_sizes.Survey = Reading

    def sample(self):
        frame = dict(id=1, stamp="12:34", at=time.monotonic(), cpu=12, gpu=dict(busy=0), tasks=[],
                     ram={}, disk=dict(total=768*G, used=531*G, free=237*G), temp=None, traffic=None, connected=False)
        self.readings.frames.append(frame)
        return frame

    session.Session.sample = sample
    session.voice_setting.enabled = lambda: False
    session.main()


PROBE = """
    Item {
        id: probe
        property int step: 0
        property bool saving: false
        TestEvent { id: events }
        function find(item, label) {
            if (!item.visible) return null
            if (item.Accessible.name === label && item.click !== undefined) return item
            for (const child of item.children) {
                const hit = find(child, label)
                if (hit) return hit
            }
            return null
        }
        function press(label) {
            const item = find(dashboard, label)
            if (!item) { console.log("MISSING",label); Qt.quit(); return }
            console.log("PRESS",label)
            events.mouseClick(item,item.width/2,item.height/2,Qt.LeftButton,Qt.NoModifier,-1)
        }
"""


HOOK = PROBE + """
        function run() {
            const card = app.view.disks
            if (app.waiting || saving || (app.view.scan && step !== 6)) return
            if (!card && step === 9) {
                step++
                press("Disks and partitions")
                return
            }
            if (!card) return
            if (step >= 11) {
                const first = find(dashboard, "Show in Files: Video projects/Coastline.mov 21.0 GiB")
                if (step === 11) {
                    for (let n=0; n<40 && !first.activeFocus; ++n)
                        events.keyClick(Qt.Key_Tab,Qt.NoModifier,-1)
                    console.log("TAB TO FILE", first.activeFocus)
                    const out = Quickshell.env("DISK_SHOTS")
                    if (out) {
                        saving = true
                        lens.grabToImage(r => {
                            console.log("SAVED",r.saveToFile(out+"/focus.png"))
                            probe.saving = false
                            probe.press(first.Accessible.name)
                        })
                    } else press(first.Accessible.name)
                } else if (step === 12) {
                    console.log("RETRY", first.activeFocus,card.count.notice)
                    events.keyClick(Qt.Key_Down,Qt.NoModifier,-1)
                    events.keyClick(Qt.Key_Return,Qt.NoModifier,-1)
                } else if (step === 13) {
                    console.log("STALE",find(dashboard,"Refresh").activeFocus,card.count.stale)
                    events.keyClick(Qt.Key_Return,Qt.NoModifier,-1)
                } else if (step === 14) {
                    for (let n=0; n<40 && !first.activeFocus; ++n)
                        events.keyClick(Qt.Key_Tab,Qt.NoModifier,-1)
                    for (let n=0; n<47; ++n) events.keyClick(Qt.Key_Down,Qt.NoModifier,-1)
                } else if (step === 15) {
                    const last = card.count.files[47]
                    const button = find(dashboard,"Show in Files: " + last.label + " " + last.amount)
                    const list = button.ListView.view
                    const y = button.mapToItem(list,0,0).y
                    console.log("OVERFLOW",button.activeFocus,button.index,y>=-1 && y+button.height<=list.height+1)
                    events.keyClick(Qt.Key_Return,Qt.NoModifier,-1)
                } else Qt.quit()
                step++
                return
            }
            const mark = ["map","count","nested","back","parts","usb","busy","stopped","refresh","storage","return"][step]
            console.log("SEEN", mark, card.count?.path || card.drives[card.selected]?.name)
            const next = ["Count files in /home","Video projects 72.0 GiB","Up one folder","Partitions",
                          "Pocket USB Backpack  ·  Removable 128.0 GiB","Count files in /media/Pocket",
                          "Stop","Refresh","Storage","","Count files in /home"][step++]
            const out = Quickshell.env("DISK_SHOTS")
            function advance() {
                probe.saving = false
                if (next) probe.press(next)
                else Qt.quit()
            }
            if (out) {
                saving = true
                lens.grabToImage(r => {
                    console.log("SAVED", r.saveToFile(out+"/"+mark+".png"))
                    advance()
                })
            } else advance()
        }
        Timer { id: startup; interval: 3800; running: !!Quickshell.env("DISK_SHOTS"); onTriggered: stop() }
        Timer {
            interval: 380; running: !startup.running; repeat: true
            onTriggered: if (dashboard.opacity === 1) probe.run()
        }
        Timer { interval: 17000; running: true; onTriggered: Qt.quit() }
    }
"""


KEYS = PROBE + """
        property string stamp
        function check(ok, label) {
            if (!ok) { console.log("KEY FAILED", label); Qt.quit() }
        }
        function key(k, mods = Qt.NoModifier) { events.keyClick(k,mods,-1) }
        function blocked(label) {
            const before = app.view
            const focus = dashboard.Window.window.activeFocusItem
            key(Qt.Key_F5)
            key(Qt.Key_Up, Qt.AltModifier)
            key(Qt.Key_Left, Qt.AltModifier)
            check(!app.waiting && app.view === before && dashboard.Window.window.activeFocusItem === focus, label)
        }
        function run() {
            if (app.waiting || (app.view.scan && step !== 10 && step !== 11)) return
            const card = app.view.disks
            const count = card?.count
            const alt = Qt.AltModifier
            switch (step++) {
            case 0:
                stamp = card.revision
                key(Qt.Key_Up,alt)
                key(Qt.Key_F5,Qt.ControlModifier)
                check(!app.waiting && app.view.disks === card, "map ignores Up and Ctrl+F5")
                key(Qt.Key_F5)
                break
            case 1:
                check(card.revision !== stamp, "refresh map")
                press("Count files in /home")
                break
            case 2:
                stamp = count.page
                key(Qt.Key_Up,alt)
                check(!app.waiting && app.view.disks.count === count, "no Up at root")
                key(Qt.Key_F5)
                break
            case 3:
                check(count.path === "/home" && count.page !== stamp, "refresh count")
                press("Video projects 72.0 GiB")
                break
            case 4: {
                check(count.nested, "nested")
                dashboard.focusField()
                const field = dashboard.Window.window.activeFocusItem
                key(Qt.Key_X)
                check(dashboard.typing, "typed draft")
                blocked("editing")
                key(Qt.Key_Tab)
                check(!field.activeFocus, "Tab left prompt")
                blocked("draft after Tab")
                check(field.text === "x", "draft preserved")
                dashboard.focusField()
                key(Qt.Key_A,Qt.ControlModifier)
                key(Qt.Key_Backspace)
                check(!dashboard.typing, "clear draft")
                const saved = app.view
                app.view = Object.assign({},saved,{review:"fixture"})
                blocked("review")
                app.view = saved
                app.listening = true
                blocked("listening")
                app.listening = false
                key(Qt.Key_Up,alt)
                break
            }
            case 5:
                check(count.path === "/home" && !count.nested, "Alt+Up")
                press("Video projects 72.0 GiB")
                break
            case 6:
                find(dashboard,"Up one folder").forceActiveFocus(Qt.TabFocusReason)
                key(Qt.Key_Left,alt)
                break
            case 7:
                check(count.path === "/home" && !count.nested, "Alt+Left to parent")
                key(Qt.Key_Left,alt)
                break
            case 8:
                check(!count && card.parts.length, "Alt+Left to partitions")
                press("Pocket USB Backpack  ·  Removable 128.0 GiB")
                break
            case 9:
                press("Count files in /media/Pocket")
                break
            case 10:
                check(app.view.scan, "busy")
                stamp = count.page
                key(Qt.Key_F5)
                break
            case 11:
                check(app.view.scan && count?.page === stamp, "F5 left count running")
                key(Qt.Key_Left,alt)
                break
            case 12:
                check(!count && card.parts.length, "Back during count")
                key(Qt.Key_Left,alt)
                break
            case 13:
                check(!card && !!find(dashboard,"Disks and partitions"), "Back to Storage")
                blocked("inactive map")
                console.log("DISK KEYS COMPLETE")
                Qt.quit()
            }
        }
        Timer {
            interval: 160; running: true; repeat: true
            onTriggered: if (dashboard.opacity === 1 && (app.view.disks || probe.step === 13)) probe.run()
        }
        Timer { interval: 12000; running: true; onTriggered: Qt.quit() }
    }
"""


class Inventory(unittest.TestCase):
    def test_device_chain_btrfs_aliases_and_unmounted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            blocks, db = root / "block", root / "udev"
            blocks.mkdir()
            db.mkdir()

            def node(path, number, part=None, start=0):
                path.mkdir(parents=True)
                (path/"dev").write_text(number)
                (path/"size").write_text("204800")
                if part:
                    (path/"partition").write_text(str(part))
                    (path/"start").write_text(str(start))
                else:
                    (path/"slaves").mkdir()
                (blocks/path.name).symlink_to(path)

            disk = root/"sys/nvme0n1"
            node(disk,"259:0")
            node(disk/"nvme0n1p1","259:1",1,2048)
            node(disk/"nvme0n1p2","259:2",2,10240)
            node(root/"dm-0","253:0")
            (root/"dm-0/slaves/nvme0n1p2").symlink_to(disk/"nvme0n1p2")
            node(root/"usb2/sdb","8:16")
            node(root/"loop1","7:1")
            (db/"b259:1").write_text("E:ID_FS_TYPE=vfat\n")
            nodes = disks.devices(blocks, db)
            self.assertNotIn("loop1", nodes)
            self.assertEqual(nodes["nvme0n1p1"]["start"], 1 << 20)
            lines = ["21 1 0:24 /@ / rw - btrfs /dev/dm-0 rw",
                     "22 1 0:25 /@home /home rw - btrfs /dev/dm-0 rw",
                     r"23 1 8:16 / /media/The\040Drive ro - vfat /dev/sdb ro",
                     "24 1 0:31 / /cloud rw - nfs server:/root rw"]
            points = list(disks.mounts(lines, nodes, root/"btrfs"))
            self.assertEqual([p["path"] for p in points], ["/","/home","/media/The Drive"])
            self.assertTrue(points[2]["ro"])
            internal, usb = disks.layout(nodes,points)
            self.assertTrue(internal["system"])
            self.assertEqual(internal["parts"][0]["format"], "vfat")
            self.assertFalse(internal["parts"][0]["mounts"])
            self.assertTrue(internal["parts"][1]["layered"])
            self.assertEqual(len(internal["parts"][1]["mounts"]), 2)
            self.assertTrue(usb["removable"])
            self.assertFalse(usb["pack"])
            pool = root/"btrfs/fsid/devices"
            pool.mkdir(parents=True)
            (pool/"dm-0").symlink_to(root/"dm-0")
            (pool/"sdb").symlink_to(root/"usb2/sdb")
            self.assertEqual(next(disks.mounts(lines,nodes,root/"btrfs"))["members"], ["dm-0","sdb"])

    def test_snapshot_subprocess_with_only_fixture_devices(self):
        # Run the installed worker entry and pipe protocol, feeding the disposable
        # mount's real identifiers to an invented, single-device block tree.
        root = Path(os.environ["HYPRBRO_TEST_SANDBOX"])
        fs, number, mount = home_sizes.mount_info()[root]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path/"block/mock/slaves").mkdir(parents=True)
            (path/"block/mock/dev").write_text(number)
            (path/"block/mock/size").write_text("2000000")
            (path/"mountinfo").write_text(f"{mount} 1 {number} / {root} rw - {fs} /dev/mock rw\n")
            driver = path / "fixture.py"
            driver.write_text(f"""
from pathlib import Path
import runpy
base = Path({folder!r})
paths = {{"/sys/class/block": base/"block", "/sys/fs/btrfs": base/"pools", "/run/udev/data": base/"db",
         "/proc/self/mountinfo": base/"mountinfo"}}
read, entries, glob = Path.read_text, Path.iterdir, Path.glob
def fixture(p):
    if str(p).startswith("/run/udev/data/"):
        return base/"db"/p.name
    return paths.get(str(p), p)
Path.read_text = lambda p,*a,**kw: read(fixture(p),*a,**kw)
Path.iterdir = lambda p: entries(fixture(p))
Path.glob = lambda p,*a,**kw: glob(fixture(p),*a,**kw)
runpy.run_path({disks.__file__!r}, run_name="__main__")
""")
            with patch.object(disks, "__file__", str(driver)):
                snapshot = disks.Snapshot()
            try:
                for _ in range(300):
                    records = snapshot.advance()
                    if records is not None:
                        break
                    time.sleep(.01)
                self.assertEqual(records[0]["name"], "mock")
                point = records[0]["parts"][0]["mounts"][0]
                self.assertEqual(point["origin"], [fs, number, mount])
                self.assertGreater(point["total"], 0)
            finally:
                snapshot.close()

    def test_capacity_paired_identity_and_denial(self):
        root = Path(os.environ["HYPRBRO_TEST_SANDBOX"])
        origin = home_sizes.mount_info()[root]
        point = dict(path=str(root), origin=origin, ro=False)
        with patch.object(disks.backpack_drive, "identity", return_value="match"):
            disks.measure(point, "match")
            self.assertTrue(point["pack"])
            self.assertGreater(point["total"], 0)
            self.assertGreaterEqual(point["total"], point["free"] + point["used"])
            disks.measure(point, "other")
            self.assertFalse(point["pack"])
        with patch.object(home_sizes, "directory", side_effect=PermissionError):
            denied = dict(path=str(root), origin=origin)
            disks.measure(denied, None)
            self.assertIn("permission", denied["reason"])
            self.assertNotIn("free", denied)
        changed = dict(path=str(root), origin=(*origin[:2],-1))
        disks.measure(changed, None)
        self.assertIn("Refresh", changed["reason"])
        self.assertNotIn("total", changed)


class Journey(unittest.TestCase):
    def setUp(self):
        self.app = session.Session()
        self.app.readings.frames.append(dict(id=1, stamp="12:34", temp=None, disk=dict(total=10, used=5, free=4)))
        self.addCleanup(self.app.receive, dict(type="fold"))
        replace = patch.object(disks, "Snapshot", Fixture)
        replace.start()
        self.addCleanup(replace.stop)

    def choose(self, key):
        return self.app.receive(dict(type="choose", id=key))["view"]

    def test_discovery_and_real_command(self):
        with patch.object(home_sizes,"Survey", side_effect=AssertionError("unexpected walk")):
            self.assertIn("disks", [c["id"] for c in self.choose("space")["choices"]])
            for sentence in ("show my disks", "show me my drives", "list my partitions",
                             "open the disk map", "how much space is on each drive"):
                matches, status = session.grammar.resolve(sentence, fuzzy=False)
                self.assertEqual(status, "ok")
                self.assertEqual(matches[0].argv, ["bigbro", "disks"])
                view = self.app.receive(dict(type="ask",text=sentence))["view"]
                self.assertEqual(view["ability"], "storage.disks")
                self.assertTrue(view["disks"]["parts"][1]["shared"])
            with tempfile.TemporaryDirectory() as stub:
                for name in ("qs","hyprctl","systemctl","loginctl","sudo","pkexec","pacman","reboot",
                             "poweroff","shutdown","notify-send","snapper","bootctl","mkinitcpio","limine-snapper-sync"):
                    script = Path(stub)/name
                    script.write_text('#!/bin/sh\necho "$0 $HYPRBRO_BIGBRO_PAGE $*"\n' + ("exit 1\n" if name != "qs" else ""))
                    script.chmod(0o755)
                env = dict(os.environ, PATH=stub + ":/usr/bin:/bin")
                env.pop("DBUS_SESSION_BUS_ADDRESS", None)
                # bro-bigbro requires a runtime for its instance lock. Use the empty test runtime.
                result = subprocess.check_output([ROOT/"bin/bro","show","my","disks"],env=env,text=True)
                self.assertIn("/qs disks -p " + str(ROOT / "bigbro/ui/shell.qml"), result)
                bad = subprocess.run([ROOT/"bin/bro","bigbro","disks","/"],env=env,capture_output=True)
                self.assertNotEqual(bad.returncode, 0)

    def test_refresh_invalidates_actions_and_disabled_mount(self):
        view = self.choose("disks")["disks"]
        stale = view["parts"][0]["mounts"][0]["id"]
        self.assertEqual(self.choose(view["drives"][2]["id"])["disks"]["drives"][2]["kind"], "Backpack  ·  Removable")
        self.assertNotIn(stale, self.app.folders)
        self.choose("disk-refresh")
        self.assertNotIn(stale, self.app.folders)
        with patch.object(home_sizes,"Survey", side_effect=AssertionError("stale target")):
            self.choose(stale)
        records = sample_disks()
        records[0]["parts"][0]["mounts"][0].update(reason="No permission")
        with patch.object(Fixture, "advance", return_value=records):
            denied = self.choose("disks")["disks"]["parts"][0]["mounts"][0]
            self.assertNotIn(denied["id"], self.app.folders)
            self.assertTrue(denied["reason"])

    def test_count_stop_fold_and_missing_volume(self):
        first = self.choose("disks")
        root = Path(os.environ["HYPRBRO_TEST_SANDBOX"])
        origin = home_sizes.mount_info()[root]
        for event in (dict(type="choose",id="disk-stop"),dict(type="fold"),dict(type="home")):
            item = self.choose("disks")["disks"]["parts"][0]["mounts"][0]["id"]
            self.app.folders[item][1].update(path=str(root), origin=origin)
            self.choose(item)
            worker = self.app.survey.scan.worker
            self.app.receive(event)
            self.assertIsNotNone(worker.poll())
            if event["type"] == "fold":
                self.app.readings.frames.append(dict(id=1, stamp="12:34", disk={},temp=None))
        self.assertTrue(first["disks"])
        item = self.choose("disks")["disks"]["parts"][0]["mounts"][0]["id"]
        self.app.folders[item][1].update(path=str(root), origin=(*origin[:2],-1))
        view = self.choose(item)
        for _ in range(100):
            if not view["scan"]:
                break
            time.sleep(.01)
            view = self.app.receive(dict(type="scan"))["view"]
        self.assertIn("Refresh", view["disks"]["error"])
        self.assertFalse(view["disks"]["count"])

    def finish(self, key):
        view = self.choose(key)
        for _ in range(500):
            if not view["scan"]:
                return view["disks"]
            time.sleep(.005)
            view = self.app.receive(dict(type="scan"))["view"]
        self.fail("count did not finish")

    def folder(self, card, name):
        return next(row["id"] for row in card["count"]["folders"] if row["label"] == name)

    def large_parent(self, *, long_names=False):
        root = Path(os.environ["HYPRBRO_TEST_SANDBOX"])
        tmp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(tmp.cleanup)
        parent = Path(tmp.name)
        (parent/"Small").mkdir()
        stub = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(stub.cleanup)
        self.seq = Path(stub.name)/"diskseq"  # absolute fixture path in place of a sysfs disk
        self.seq.write_text("137")
        self.work = parent/"Work"
        self.work.mkdir()
        deep = self.work
        if long_names:
            for _ in range(6):
                deep /= "w"*240
                deep.mkdir()
        for n in range(5000):
            (deep/str(n)).touch()
        self.big = deep/"largest"
        self.big.write_bytes(b"large"*1024)
        item = self.choose("disks")["disks"]["parts"][0]["mounts"][0]["id"]
        self.app.folders[item][1].update(path=str(root), origin=home_sizes.mount_info()[root])
        self.app.survey.records[0]["sequence"] = (str(self.seq.parent), "137")
        card = self.finish(item)
        return self.finish(self.folder(card, parent.name))

    def test_back_rechecks_actions_and_refresh_drops_history(self):
        card = self.large_parent()
        old = self.folder(card, "Small")
        self.finish(old)
        self.assertLessEqual(len(self.app.survey.parent), 65536)
        restored = self.finish("folder-back")
        self.assertIn("Snapshot", restored["count"]["status"])
        for before, after in zip(card["count"]["files"], restored["count"]["files"], strict=True):
            self.assertNotEqual(before["id"], after["id"])
            self.assertNotIn(before["id"], self.app.folders)
            self.assertEqual(before | {"id": after["id"]}, after)
        self.assertNotIn(old, self.app.folders)
        self.finish(self.folder(restored, "Small"))
        self.finish("disk-refresh")
        self.assertIsNone(self.app.survey.parent)
        fresh = self.finish("folder-back")
        self.assertNotIn("Snapshot", fresh["count"]["status"])
        self.finish(self.folder(fresh, "Small"))
        restored = self.finish("folder-back")
        self.assertIn("Snapshot", restored["count"]["status"])
        self.work.chmod(0)
        try:
            self.assert_changed(self.finish(self.folder(restored, "Work")))
        finally:
            self.work.chmod(0o700)

    def assert_changed(self, card):
        self.assertIn("Refresh", card["error"])
        self.assertFalse(card["count"])
        self.assertFalse(any(k.startswith("dir-") for k in self.app.folders))

    def test_back_before_child_reply_never_replays_replaced_parent(self):
        card = self.large_parent()
        with patch.object(home_sizes.Survey, "advance"):
            self.choose(self.folder(card, "Small"))
        self.assertFalse(self.app.survey.scan.done)
        parent = self.work.parent
        parent.rename(parent.with_name(parent.name + "-old"))
        try:
            parent.mkdir()
            self.assert_changed(self.finish("folder-back"))
        finally:
            parent.rmdir()
            parent.with_name(parent.name + "-old").rename(parent)

    def test_back_rechecks_file_disk_and_permission(self):
        card = self.large_parent()
        self.finish(self.folder(card, "Small"))
        self.big.write_bytes(b"changed")
        fresh = self.finish("folder-back")
        self.assertNotIn("Snapshot", fresh["count"]["status"])
        self.finish(self.folder(fresh, "Small"))
        self.work.chmod(0)
        try:
            denied = self.finish("folder-back")["count"]
            self.assertNotIn("Snapshot", denied["status"])
            self.assertIn("unreadable", denied["status"])
            self.assertNotIn("Work", str(denied))
        finally:
            self.work.chmod(0o700)
        fresh = self.finish("disk-refresh")
        self.finish(self.folder(fresh, "Small"))
        self.seq.write_text("138")
        self.assert_changed(self.finish("folder-back"))

    def test_back_mount_change_expiry_and_cancellation(self):
        card = self.large_parent()
        for field, value in (("finished", -301), ("mounts", "changed")):
            self.finish(self.folder(card, "Small"))
            report = json.loads(self.app.survey.parent)
            report[field] = value
            self.app.survey.parent = json.dumps(report).encode()
            card = self.finish("folder-back")
            self.assertNotIn("Snapshot", card["count"]["status"])
        explorer = self.app.survey
        with patch.object(home_sizes.Survey, "advance"):
            self.choose(self.folder(card, "Small"))
        self.assertTrue(explorer.parent)
        self.choose("disk-stop")
        self.assertIsNone(explorer.parent)
        self.assertIsNone(explorer.scan)
        card = self.large_parent()
        self.finish(self.folder(card, "Small"))
        explorer = self.app.survey
        self.assertTrue(explorer.parent)
        self.app.receive(dict(type="fold"))
        self.assertIsNone(explorer.parent)
        self.assertIsNone(explorer.scan)

    def test_file_reveal_uses_exact_observed_name_and_private_action(self):
        card = self.large_parent()
        old = card["count"]["files"][0]["id"]
        self.big = self.big.rename(self.work / "run & '() #?$%.desktop")
        self.big.chmod(0o700)
        card = self.finish("disk-refresh")
        self.assertNotIn(old, self.app.folders)
        self.assertNotIn("run &", str(self.app.labels))
        self.finish(self.folder(card, "Small"))
        card = self.finish("folder-back")
        self.assertIn("Snapshot", card["count"]["status"])
        row = card["count"]["files"][0]
        key = row["id"]
        self.assertRegex(key, r"^file-[0-9a-f]{24}$")
        self.assertNotIn(key, self.app.options)
        self.assertNotIn("proof", str(row))
        with patch.object(home_sizes.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as bus:
            self.assertTrue(self.app.survey.scan.reveal(0, []))
        args = bus.call_args.args[0]
        self.assertEqual(args[:3], ["/usr/bin/busctl", "--user", "--timeout=2s"])
        self.assertEqual(args[-5:], ["ShowItems", "ass", "1", self.big.as_uri(), ""])
        self.assertNotIn("shell", bus.call_args.kwargs)
        with patch.object(home_sizes, "show_uri", side_effect=[False, True]) as receiver, \
             patch.object(home_sizes, "Survey", side_effect=AssertionError("unexpected recount")):
            refused = self.choose(key)["disks"]["count"]
            self.assertIn("Files", refused["notice"])
            self.assertEqual(refused["files"][0], row)
            delivered = self.app.receive(dict(type="choose", id=key, path="/other"))["view"]
            self.assertTrue(delivered["handoff"])
            self.assertNotIn("desktop", str(delivered))
            self.assertFalse(self.app.folders)
            self.assertIsNone(self.app.survey)
            self.choose(key)
            self.assertEqual(receiver.call_count, 2)
            receiver.assert_called_with(self.big.as_uri(), select=True)

    def test_file_reveal_revalidates_snapshot_disk_and_access(self):
        card = self.large_parent()
        self.finish(self.folder(card, "Small"))
        back = self.finish("folder-back")
        self.assertIn("Snapshot", back["count"]["status"])
        with patch.object(home_sizes, "show_uri", return_value=False) as receiver:
            def rejected(card):
                key = card["count"]["files"][0]["id"]
                result = self.choose(key)["disks"]["count"]
                self.assertIn("Refresh", result["notice"])
                self.assertTrue(result["stale"])
                self.assertFalse(any("id" in item for item in result["files"]))
                self.assertNotIn(key, self.app.folders)
                receiver.assert_not_called()

            with patch.object(home_sizes.time, "clock_gettime", return_value=10**12):
                rejected(back)
            card = self.finish("disk-refresh")
            self.big.write_bytes(b"changed")
            rejected(card)
            card = self.finish("disk-refresh")
            self.work.chmod(0)
            try:
                rejected(card)
            finally:
                self.work.chmod(0o700)
            self.big.chmod(0)
            rejected(self.finish("disk-refresh"))
            self.big.chmod(0o600)
            card = self.finish("disk-refresh")
            with patch.object(home_sizes, "mount_info", return_value={}):
                rejected(card)
            card = self.finish("disk-refresh")
            self.app.survey.peers = [(str(self.seq.parent), "138")]
            rejected(card)
            self.app.survey.peers = []
            card = self.finish("disk-refresh")
            self.seq.write_text("138")
            rejected(card)

    def test_file_reveal_checks_intermediate_identity_and_no_symlinks(self):
        self.large_parent()
        nested = self.work/"nested"
        nested.mkdir()
        self.big = self.big.rename(nested/"item")
        card = self.finish("disk-refresh")
        before = self.big.stat()
        moved = self.work.rename(self.work.with_name("moved"))
        self.work.mkdir()
        (moved/"nested").rename(nested)
        self.assertEqual(self.big.stat().st_ctime_ns, before.st_ctime_ns)
        with patch.object(home_sizes, "show_uri", side_effect=AssertionError("stale file")):
            self.assertTrue(self.choose(card["count"]["files"][0]["id"])["disks"]["count"]["stale"])
            card = self.finish("disk-refresh")
            real = nested.rename(self.work/"elsewhere")
            nested.symlink_to(real)
            self.assertTrue(self.choose(card["count"]["files"][0]["id"])["disks"]["count"]["stale"])
            nested.unlink()
            real.rename(nested)
            card = self.finish("disk-refresh")
            self.big.symlink_to(self.big.rename(nested/"original"))
            self.assertTrue(self.choose(card["count"]["files"][0]["id"])["disks"]["count"]["stale"])

    def test_unfinished_or_unverified_count_has_no_file_actions(self):
        card = self.large_parent()
        self.assertTrue(card["count"]["files"])
        scan = self.app.survey.scan
        scan.done = False
        with patch.object(scan, "advance"):
            current = self.app.receive(dict(type="scan"))["view"]["disks"]
        self.assertFalse(any("id" in row for row in current["count"]["files"]))
        self.assertFalse(any(k.startswith("file-") for k in self.app.folders))
        scan.done = True
        self.app.receive(dict(type="scan"))
        self.app.survey.records[0]["sequence"] = None
        card = self.finish("disk-refresh")
        self.assertFalse(any("id" in row for row in card["count"]["files"]))

    def test_over_limit_recounts(self):
        card = self.large_parent(long_names=True)
        self.assertGreater(sum(len(name) for _, name, _ in self.app.survey.scan.largest), 65536)
        self.assertIsNone(self.app.survey.scan.snapshot)
        self.finish(self.folder(card, "Small"))
        self.assertIsNone(self.app.survey.parent)
        self.big.unlink()
        fresh = self.finish("folder-back")
        self.assertNotIn("Snapshot", fresh["count"]["status"])
        self.assertEqual(self.app.survey.scan.files, 5000)
        self.assertNotIn("largest", str(fresh["count"]["files"]))


class Count(unittest.TestCase):
    def test_worker_at_real_test_mount_no_links_no_private_paths(self):
        root = Path(os.environ["HYPRBRO_TEST_SANDBOX"])
        origin = home_sizes.mount_info()[root]
        with tempfile.TemporaryDirectory(dir=root) as folder:
            here = Path(folder)
            nested = here/"Photos"
            nested.mkdir()
            (here/".ssh").mkdir()
            (here/".ssh/private").write_bytes(b"x"*2048)
            (here/"link").symlink_to(here)
            (here/"denied").mkdir(mode=0)
            os.mkfifo(here/"fifo")
            a = nested/"one.raw"
            a.write_bytes(os.urandom(100000))
            (nested/"duplicate").hardlink_to(a)
            with (here/"sparse").open("wb") as stream:
                stream.truncate(2 * G)
            chain = [("",home_sizes.identity(root.stat())),(here.name,home_sizes.identity(here.stat()))]
            scan = home_sizes.Survey(root, chain, system=False, audit=origin)
            try:
                for _ in range(200):
                    scan.advance()
                    if scan.done:
                        break
                    time.sleep(.01)
                self.assertTrue(scan.done)
                self.assertEqual(scan.files, 2)
                self.assertEqual(scan.skipped, 1)
                self.assertEqual(scan.barriers, 1)
                self.assertEqual(scan.linked, a.stat().st_blocks * 512)
                self.assertEqual(scan.largest[0][2], 2)
                self.assertEqual(scan.largest[1][0], 0)
                self.assertNotIn("private", str(scan.largest))
                self.assertEqual(scan.rows[0][0], "Photos")
            finally:
                scan.close()
                (here/"denied").chmod(0o700)

    def test_bind_mount_and_replaced_folder(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root/"block").mkdir()
            (root/"block/skip").write_text("ignored")
            (root/"real").mkdir()
            table = home_sizes.mount_info()
            origin = table[home_sizes.volume(root,table)]
            table[root] = origin
            table[root/"block"] = origin
            count = home_sizes.Counter(table, origin)
            with patch.object(count,"report"):
                count.run(root, [], False)
            self.assertFalse(count.largest)
            self.assertEqual(count.barriers,1)
            stamp = count.rows["real"][1]
            (root/"real").rename(root/"moved")
            (root/"real").mkdir()
            with self.assertRaises(OSError):
                home_sizes.Counter(table,origin).run(root,[("",count.root),("real",stamp)],False)
            with patch.object(Path, "read_text", return_value="other"):
                with self.assertRaisesRegex(OSError, "Disk changed"):
                    home_sizes.Counter(table, origin, ("fixture", "original")).run(root, [], False)
            with patch.object(home_sizes,"mount_info",return_value={}):
                with self.assertRaises(OSError):
                    count.report(True)


class Glass(unittest.TestCase):
    def glass(self, hook):
        with tempfile.TemporaryDirectory(dir=Path.home()) as name, patch.object(t_couch_glass, "HOOK", hook):
            here = Path(name)
            shell = t_couch_glass.glass(here)
            original = shell.read_text()
            start = original.index('        command: ["python3", "-ISB"')
            shell.write_text(original[:start] + '        command: ["python3", "-IB", "' + str(Path(__file__).resolve())
                             + '", "worker"]' + original[original.index("\n", start):])
            ear = here / "ear.py"
            ear.write_text("import sys\nfor line in sys.stdin: pass\n")
            screen = here / "screen.json"
            width,height = map(int,os.getenv("DISK_SCREEN","1920x1080").split("x"))
            screen.write_text(json.dumps(dict(screens=[dict(name="test", width=width, height=height,
                                                          logicalDpi=96, logicalBaseDpi=96)])))
            deck = ROOT / "longboard/decks" / os.getenv("DISK_DECK", "golden-era") / "deck.json"
            env = dict(os.environ, HYPRBRO_DECK=str(here/"deck.json"), HYPRBRO_BIGBRO_PAGE="disks",
                       COUCH_EAR=str(ear), DISK_REVEALS=str(here/"reveals"),
                       HYPRBRO_MOTION="less", LIBGL_ALWAYS_SOFTWARE="1",
                       QT_QPA_PLATFORM="offscreen:configfile="+str(screen), QT_QUICK_BACKEND="software",
                       QT_QUICK_CONTROLS_STYLE="Basic")
            shutil.copyfile(deck, env["HYPRBRO_DECK"])
            if os.getenv("DISK_LIB"):
                shutil.copytree(os.environ["DISK_LIB"], here/"lib")
                env["HYPRBRO_LIB"] = str(here / "lib")
            run = subprocess.run(["qs", "-p", str(shell)], cwd=here, env=env, timeout=22, capture_output=True, text=True)
            out = run.stdout + run.stderr
            if os.getenv("DISK_SHOTS"):
                print(out)
            self.assertEqual(run.returncode, 0, out)
            for bad in ("TypeError", "ReferenceError", "Binding loop", "MISSING", "is not defined"):
                self.assertNotIn(bad, out)
            reveals = here/"reveals"
            return out, reveals.read_text().splitlines() if reveals.exists() else []

    def test_navigation_keys(self):
        out, reveals = self.glass(KEYS)
        self.assertNotIn("KEY FAILED", out)
        self.assertIn("DISK KEYS COMPLETE", out)
        self.assertFalse(reveals)

    def test_map(self):
        out, reveals = self.glass(HOOK)
        self.assertIn("TAB TO FILE true", out)
        self.assertIn("RETRY true Files didn’t respond", out)
        self.assertIn("STALE true true", out)
        self.assertIn("OVERFLOW true 47 true", out)
        self.assertEqual(reveals, ["0", "1", "47"])
        for msg in ("SEEN map nvme0n1", "SEEN count /home", "SEEN nested /home/Video projects", "SEEN back /home",
                    "SEEN parts nvme0n1", "SEEN usb sdb", "SEEN busy /media/Pocket", "SEEN stopped sdb",
                    "SEEN refresh nvme0n1", "SEEN return nvme0n1"):
            self.assertIn(msg, out)


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        unittest.main()
