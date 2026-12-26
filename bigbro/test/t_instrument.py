"""Guarded checks for the instrument's local observations, questions and playback reviews."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
os.environ["HYPRBRO_ROOT"] = str(ROOT)
sys.path.insert(0, str(ROOT / "bigbro"))
import session
import app_names
from process_catalog import Catalog
import home_sizes
import readings
from lingo import grammar
import words


class Samples(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        for directory in ("proc/5", "proc/net", "sys/class/drm/card0/device/power", "sys/class/hwmon/hwmon0"):
            (self.root / directory).mkdir(parents=True)
        self.reader = readings.Readings(self.root / "proc", self.root / "sys")
        self.session = session.Session()
        self.session.readings = self.reader

    def write(self, path, text):
        (self.root / path).write_text(text)

    def test_worker_identity_survives_a_wrapper(self):
        self.assertEqual(app_names.identify(Path("/proc") / str(os.getpid()), "python3"), words.UI["name"])

    def test_a_window_wake_is_not_the_answer_to_a_slowdown(self):
        frame = self.sample(10, 45, 55, 0)
        frame["tasks"] = [dict(name=words.UI["name"], cpu=130), dict(name="Music", cpu=73)]
        with patch.object(session.investigate.stats, "pressure", return_value={}):
            _, selected, _ = session.investigate.result([frame], "slow", session.size)
        self.assertEqual(selected[1]["name"], "Music")

    def sample(self, time, user, idle, rx=0, start=20):
        self.write("proc/stat", f"cpu {user} 0 0 {idle} 0 0 0 0 0 0\n")
        self.write("proc/net/dev", f"header\nfields\n lo: 17 1 1 1 1 1 1 1 17\neth0: {rx} 0 0 0 0 0 0 0 99\n")
        self.write("proc/5/stat", f"5 (A task)) S " + "0 " * 10 + f"{user} 0 " + "0 " * 6 + f"{start} 0 300\n")
        with patch.object(readings, "clock", return_value=time):
            return self.reader.sample()

    def test_no_earlier_data_and_gaps(self):
        first = self.sample(10, 45, 55)
        self.assertIsNone(first["cpu"])
        self.assertIsNone(first["tasks"][0]["cpu"])
        self.assertIsNone(first["traffic"])
        self.assertIsNone(first["temp"])
        self.assertNotIn("busy", first["gpu"])
        second = self.sample(11, 70, 130, 350)
        self.assertEqual(second["cpu"], 25)
        self.assertEqual(second["tasks"][0]["name"], "A task)")
        self.assertEqual(second["tasks"][0]["rss"], 300 * readings.PAGE)
        self.assertEqual(second["tasks"][0]["cpu"], round(2500 / readings.stats.HZ, 1))
        self.assertEqual(second["traffic"], [350, 0])
        self.assertIsNone(self.sample(12, 75, 135, 200)["traffic"])
        self.assertIsNone(self.sample(18, 80, 140)["cpu"])
        self.assertIsNone(self.sample(19, 115, 150, start=22)["tasks"][0]["cpu"])
        self.sample(80, 125, 180)
        self.assertIsNone(self.reader.find(0))
        self.assertEqual(len(self.reader.frames), 1)

    def test_active_counters_and_missing_coverage(self):
        path = "sys/class/drm/card0/device/"
        self.write(path + "vendor", "0x1002")
        self.write(path + "power/runtime_status", "suspended")
        self.write(path + "gpu_busy_percent", "68")
        self.write("sys/class/hwmon/hwmon0/name", "coretemp")
        self.write("sys/class/hwmon/hwmon0/temp1_input", "42000")
        self.write("sys/class/hwmon/hwmon0/temp2_input", "51000")
        self.assertTrue(self.sample(10, 45, 55)["gpu"]["asleep"])
        self.write(path + "power/runtime_status", "active")
        frame = self.sample(11, 60, 75)
        self.assertEqual(frame["temp"], 51)
        self.assertEqual(frame["gpu"], {"name": "AMD card0", "busy": 68})
        self.write(path + "gpu_busy_percent", "101")
        self.assertNotIn("busy", self.sample(12, 75, 85)["gpu"])

    def test_memory_matches_the_subject_even_before_the_first_cpu_rate(self):
        frame = self.sample(10, 0, 0)
        task = frame["tasks"][0]
        task.update(rss=2**20, name="Music")
        self.assertIn("It held 1 MiB of memory.", self.session.inspect(frame, 5)["body"])
        task["name"] = words.HELPERS
        self.assertIn("They held 1 MiB of memory.", self.session.inspect(frame, 5)["body"])
        task.update(name="Music", cpu=15)
        task["members"].append(("player", 6))
        self.assertIn("They held 1 MiB of memory.", self.session.inspect(frame, 5)["body"])

    def test_groups_use_component_and_desktop_names_and_keep_raw_detail(self):
        def process(pid, comm, args, ticks, pages):
            path = self.root / "proc" / str(pid)
            path.mkdir(exist_ok=True)
            (path / "stat").write_text(f"{pid} ({comm}) S " + "0 " * 10 + f"{ticks} 0 " + "0 " * 6 + f"20 0 {pages}\n")
            (path / "cmdline").write_bytes(("\0".join(args) + "\0").encode())

        desktop = self.root / "music.desktop"
        desktop.write_text("[Desktop Entry]\nName=Acorn Music\nExec=/opt/acorn-player %F\n")
        app_names.launchers_by_name.cache_clear()
        self.addCleanup(app_names.launchers_by_name.cache_clear)
        with patch.object(app_names.launchers, "scan", return_value={"music.desktop": [desktop]}):
            for i in range(2):
                process(42, "qs", ["qs", "-p", str(ROOT / "bigbro/ui/shell.qml")], 12 * i, 90)
                process(43, "python3", ["python3", "-ISB", str(ROOT / "bigbro/session.py")], 4 * i, 80)
                process(44, "python3", ["python3", "-IB", str(ROOT / "mixer/mixer.py"), "route", "hidden"], 0, 50)
                process(45, "noctalia", ["noctalia"], 0, 40)
                process(46, "acorn-player", ["acorn-player"], 0, 80)
                process(47, "python3", ["python3", "/work/render.py", "hidden"], 0, 10)
                process(48, "python3", ["python3", "-c", "hidden"], 0, 10)
                process(49, "python3", ["python3", "-I", "/path/noctalia/plugins/topshelf/bin/watch-updates.py"], 0, 19)
                process(50, "crystal", ["crystal"], 25 * i, 66)
                if not i:
                    (self.root / "proc/50/exe").symlink_to(app_names.env.lib_dir() / "bigbro/crystal")
                frame = self.sample(10 + i, 10, 90)
        groups = {p["name"]: p for p in frame["tasks"]}
        self.assertTrue({"Big Bro", "Mixer", "Top Shelf", "Acorn Music", "render.py"} <= groups.keys())
        self.assertNotIn("hidden", str(frame))
        self.assertNotIn("/work", str(frame))
        self.assertEqual(groups["Big Bro"]["cpu"], round(4100 / readings.stats.HZ, 1))
        self.assertEqual(groups["Big Bro"]["rss"], 236 * readings.PAGE)
        self.assertEqual(groups["Top Shelf"]["rss"], 59 * readings.PAGE)
        result = self.session.inspect(frame, groups["Big Bro"]["pid"])
        self.assertIn("qs  ·  PID 42", result["detail"])
        self.assertIn("python3  ·  PID 43", result["detail"])
        self.assertIn("crystal  ·  PID 50", result["detail"])
        self.assertNotEqual(app_names.identify(self.root, "crystal"), words.UI["name"])
        self.assertEqual(self.session.ask("why?")["detail"], result["detail"])
        self.assertTrue(self.session.ask("What are you using, Big Bro?")["showSelf"])
        self.reader.clear()
        self.assertFalse(self.reader.names)

    @patch.object(app_names, "catalog", lambda: Catalog([]))
    def test_helpers_still_have_names_when_the_catalog_is_missing(self):
        self.assertEqual(app_names.identify(self.root, "pw-cat"), "Sound Runner")
        self.assertEqual(app_names.identify(self.root, "pw-dump"), "Volume Assistants")
        self.assertEqual(app_names.identify(self.root, "unidentified-task"), words.HELPERS)
        (self.root / "cmdline").write_bytes(b"bash\0/bed/display-inner\0private-argument\0")
        self.assertEqual(app_names.identify(self.root, "bash"), words.HELPERS)
        (self.root / "exe").symlink_to("/usr/bin/bash")
        self.assertEqual(app_names.identify(self.root, "display-inner"), words.HELPERS)

    def test_selection_keeps_the_original_reading_across_turns(self):
        self.sample(10, 0, 0)
        f = self.sample(11, 22, 78)
        self.sample(12, 96, 104)
        result = self.session.receive(dict(type="inspect", sample=f["id"], pid=5))["view"]
        self.assertIn("5", result["eyebrow"])
        self.assertEqual(self.session.ask("what is this?")["body"], result["body"])
        answer = self.session.receive(dict(type="inspect", sample=f["id"]))["view"]
        self.assertIn("22.0%", answer["title"])
        self.assertEqual(answer["spoken"], answer["title"])
        self.assertIn(answer["body"], answer["written"])
        self.assertIn(words.NO_EARLIER, self.session.ask("what about ten minutes ago?")["body"])
        self.session.receive(dict(type="fold"))
        self.assertFalse(self.reader.frames)
        self.assertIsNone(self.session.selected)

    def test_spaced_and_compact_entry_and_safe_teaching(self):
        for text in ("big bro", "big-bro", "bigbro", "open big bro", "bring up big bro"):
            matches, status = grammar.resolve(text, fuzzy=False)
            self.assertEqual(status, "ok")
            self.assertEqual(matches[0].argv, ["bigbro"])
        self.sample(11, 22, 78)
        self.sample(12, 60, 140)
        turn = lambda text: self.session.receive(dict(type="ask", text=text))["view"]
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")), \
                patch.object(readings.stats, "pressure", return_value={}):
            self.assertIn("CPU", turn("why is it slow?")["title"])
            self.assertEqual(turn("what’s the command for that?")["code"], "bro load")
            self.assertNotIn("review", turn("run this arbitrary command"))
            self.assertEqual(turn("show the temperatures")["command"], "bro heat")
            choice = turn("what can you do?")["choices"][0]
            self.assertEqual(choice["id"], "load")
            self.assertIn("CPU", turn("do the first one")["title"])

    def test_evidence_for_slow_loud_and_followup(self):
        self.sample(10, 0, 0)
        f = self.sample(11, 90, 10)
        f["ram"] = {"total": 100000, "used": 42000}
        ask = lambda text: self.session.receive(dict(type="ask", text=text))["view"]
        with patch.object(readings.stats, "pressure", return_value={"io": 23.5}), \
                patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")):
            report = ask("why has this been lagging?")
            self.assertEqual(report["title"], words.WAIT_IO)
            self.assertIn("23.5%", report["written"])
            self.assertIn(words.PAUSE_IO, report["body"])
            self.assertEqual(report["command"], "bro load")
            f["ram"]["used"] = 95000
            self.assertEqual(ask("check again")["title"], words.MEMORY_TIGHT)
            app = self.session.receive(dict(type="choose", id="app"))["view"]
            self.assertIn("PID 5", app["detail"])
        with patch.object(readings.stats, "fans", return_value=[("one", 0), ("two", 3100), ("bad", -7)]):
            report = ask("why are the fans so loud?")
            self.assertIn("3,100", report["spoken"])
            self.assertIn("90.0%", report["body"])
            self.assertEqual(report["command"], "bro heat")
        with patch.object(readings.stats, "fans", return_value=[("two", 2200)]):
            report = ask("how about now?")
            self.assertIn("2,200", report["title"])
            self.assertIn("3,100", report["body"])
        with patch.object(readings.stats, "fans", return_value=[]):
            report = ask("why is it loud?")
            self.assertEqual(report["title"], words.NO_FAN)
            self.assertIn(words.PAUSE_HEAT, report["body"])
            self.assertNotIn("rpm", report["written"])
        self.assertEqual(ask("why was it slow yesterday?")["title"], words.HISTORY)

    def test_cpu_comparison_drops_gaps_and_distinguishes_gpu(self):
        ask = lambda text: self.session.receive(dict(type="ask", text=text))["view"]
        with patch.object(readings.stats, "pressure", return_value={"cpu": 0, "io": 0, "memory": 0}):
            self.sample(10, 0, 0)
            high = self.sample(11, 99, 1)
            high["ram"] = None
            self.assertEqual(ask("my game stutters")["title"], words.CPU_HIGH)
            self.sample(16, 100, 200)
            current = self.sample(17, 106, 294)
            current["gpu"] = {"name": "Intel", "mhz": 1200}
            current["ram"] = None
            comparison = ask("compare")
            self.assertEqual(comparison["title"], words.NO_STALL)
            self.assertIn("6.0%", comparison["body"])
            self.assertIn("99.0%", comparison["body"])
            current["gpu"]["busy"] = 97
            self.assertIn("GPU", ask("why is it sluggish?")["title"])

    def test_fixed_reading_labels_dont_compile_sentences(self):
        self.sample(10, 0, 0)
        session.sentences.cache_clear()
        with patch.object(session.catalog, "load", side_effect=AssertionError("compiled the catalog")):
            self.assertEqual(self.session.ask("why is it slow")["command"], "bro load")
            self.assertEqual(self.session.ask("why is it loud")["command"], "bro heat")


class Storage(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name) / "home"
        self.home.mkdir()
        change_home = patch.object(Path, "home", return_value=self.home)
        change_home.start()
        self.addCleanup(change_home.stop)
        self.session = session.Session()
        self.session.readings.frames.append(dict(id=1, stamp="12:34", disk=dict(total=1000000, used=300000, free=600000),
                                                 temp=None))
        self.addCleanup(self.session.receive, dict(type="fold"))

    def ask(self, text):
        return self.session.receive(dict(type="ask", text=text))["view"]

    def finish(self):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(.02)
            reply = self.session.receive(dict(type="scan"))["view"]
            if not reply.get("scan"):
                return reply
        self.fail("worker did not finish")

    def choose(self, key):
        return self.session.receive(dict(type="choose", id=key))["view"]

    def test_metadata_only_same_mount_no_links_no_private_names(self):
        folders = ["Downloads", "Pictures", ".ssh", "Other drive", ".cache"]
        for folder in folders:
            (self.home / folder).mkdir()
        a = self.home / "Downloads/secret document"
        a.write_bytes(b"a" * 26000)
        (self.home / "Downloads/another").hardlink_to(a)
        (self.home / "Pictures/link").symlink_to(a)
        (self.home / "Pictures/loop").symlink_to(self.home)
        (self.home / "Pictures/picture").write_bytes(b"b" * 1000)
        (self.home / ".ssh/key").write_bytes(b"c" * 8000)
        other = self.home / "Other drive"
        (other / "remote").write_bytes(b"d" * 90000)
        os.mkfifo(self.home / "Pictures/fifo")
        table = home_sizes.mount_info()
        table[other] = ("ext4", "0:99", 0)
        counter = home_sizes.Counter(table)
        original = Path.open

        def metadata_only(path, *args, **kwargs):
            self.assertTrue(path.is_relative_to("/proc/self/fdinfo"))
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", metadata_only), \
                patch.object(counter, "report"):
            counter.run(self.home, [], False)
        self.assertEqual(counter.files, 3)
        self.assertNotIn("Other drive", counter.rows)
        self.assertEqual(counter.rows["Downloads"][2],
                         (a.stat().st_blocks + a.parent.stat().st_blocks) * 512)
        chart = self.ask("how much space is free? show a pie chart")
        self.assertIn("30%", chart["diskLabel"])
        self.assertIn("aside", chart["body"])
        self.assertTrue(self.ask("what’s taking up the most?")["scan"])
        answer = self.finish()
        self.assertNotIn("secret", str(answer))
        self.assertNotIn(".ssh", str(answer))
        self.assertIn("Downloads", answer["spoken"])
        self.assertIn("Other drive", answer["spoken"])
        self.assertEqual(answer["choices"][0]["fraction"], 1)
        self.assertNotIn("review", answer)
        self.ask("first")
        self.assertFalse(self.session.folders)

    def test_open_only_by_observed_row_and_after_rechecking_identity(self):
        folder = self.home / "Music & art"
        folder.mkdir()
        (folder / "song").write_bytes(b"s" * 2000)
        with patch.object(home_sizes.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.ask("what's filling my disk?")
            row = self.finish()["choices"][0]
            self.choose(row["id"])
            self.assertIn(folder.name, self.finish()["detail"])
            self.assertFalse(run.called)
            self.choose("open-folder")
            self.assertEqual(run.call_args.args[0][-5:], ["ShowFolders", "ass", "1", folder.as_uri(), ""])
            self.assertNotIn("shell", run.call_args.kwargs)
            run.reset_mock()
            folder.rename(self.home / "old")
            folder.symlink_to(self.home / "old")
            self.assertEqual(self.choose("open-folder")["storage"]["notice"], words.FOLDER_FAILED)
            self.assertFalse(run.called)
            self.assertEqual(self.choose("folder-back")["title"], words.HOME)
            self.choose(self.session.options[0])
            self.assertEqual(self.finish()["title"], words.SIZE_FAILED)
            self.assertFalse(run.called)

    def test_cancel_unavailable_and_remote_homes(self):
        for action in (dict(type="choose", id="stop"), dict(type="fold"),
                       dict(type="ask", text="how much free space?")):
            if not self.session.readings.frames:
                self.session.readings.frames.append(dict(id=1, stamp="12:34", disk={}, temp=None))
            self.ask("which folders take up space?")
            worker = self.session.survey.scan.worker
            self.session.receive(action)
            self.assertIsNotNone(worker.poll())
            self.assertFalse(self.session.receive(dict(type="scan")))
        with self.assertRaises(OSError):
            home_sizes.Counter({self.home: ("nfs", "0:1", 1)}).run(self.home, [], False)
        self.session.readings.frames[-1]["disk"] = {}
        self.assertEqual(self.ask("how much free space?")["title"], words.NO_DISK)

    def dictate(self, text, **fields):
        return self.session.receive(dict(type="dictate", text=text, **fields))["view"]

    def test_spoken_drill_during_count_and_back_to_overview(self):
        for name, length in (("Documents", 8192), ("Downloads", 131072)):
            (self.home / name).mkdir()
            (self.home / name / "clip").write_bytes(b"x" * length)
        (self.home / "loose").write_bytes(b"x" * 262144)
        with patch.object(home_sizes.Survey, "advance"):
            self.dictate("What's filling my disc?")
        browser = self.session.survey
        self.assertIsInstance(browser, session.storage.Browser)
        # Deliver just the real worker's first report of all three files, keeping the
        # system count in flight even on a very fast test machine.
        pipe = browser.scan.worker.stdout
        os.set_blocking(pipe.fileno(), True)
        first = b"{}"
        while json.loads(first).get("files", 0) < 3:
            first = pipe.readline()
        with patch.object(pipe, "read", return_value=first):
            view = self.session.receive(dict(type="scan"))["view"]
        self.assertTrue(view["scan"])
        self.assertEqual(view["storage"]["rows"][0]["id"], "loose")
        nested = self.dictate("Open the biggest one.")
        self.assertEqual(nested["detail"], "~/Downloads")
        self.assertIs(self.session.survey, browser)
        back = self.dictate("Go back.")
        self.assertEqual(back["detail"], "~")
        self.assertFalse(back["storage"]["nested"])
        self.assertEqual(self.dictate("Go back.")["kind"], "home")
        self.assertIsNone(self.session.survey)

    def test_spoken_pick_uses_held_display_order_and_current_page(self):
        for group in ("Downloads", "Pictures"):
            (self.home / group / "subfolder").mkdir(parents=True)
        self.dictate("What's filling my disk?")
        view = self.finish()
        second = view["choices"][1]
        nested = self.dictate("Open the biggest one", firstFolder=second["id"])
        self.assertEqual(nested["detail"], "~/" + second["label"])
        self.finish()
        stale = self.dictate("Open the biggest one", firstFolder=second["id"])
        self.assertEqual(stale["detail"], nested["detail"])
        self.assertEqual(self.dictate("Open the biggest one")["detail"], nested["detail"] + "/subfolder")
        self.assertEqual(self.dictate("Go back")["detail"], nested["detail"])

    def test_app_data_drill_and_back(self):
        dest = self.home / ".local/share/Steam"
        dest.mkdir(parents=True)
        (dest / "game").write_text("a")
        (dest.parent / "bros-models").mkdir()
        self.ask("what's using my disk")
        view = self.finish()
        for expected in ("App data", "Apps and games", "Steam games"):
            self.assertEqual(view["choices"][0]["label"], expected)
            self.choose(view["choices"][0]["id"])
            view = self.finish()
        self.assertEqual(view["detail"], "~/.local/share/Steam")
        back = self.choose("folder-back")
        self.assertIn("Downloaded models", back["written"])
        self.assertFalse(back["scan"])

    def test_odd_names_unreadable_and_disappearing(self):
        weird = self.home / "weird\n\udcff"
        weird.mkdir()
        (weird / "file").write_bytes(b"abc")
        locked = self.home / "locked"
        locked.mkdir(mode=0)
        gone = self.home / "gone"
        gone.mkdir()
        enter = home_sizes.descend

        def change(fd, name, stamp):
            if name == "gone":
                gone.rmdir()
            return enter(fd, name, stamp)

        counter = home_sizes.Counter(home_sizes.mount_info())
        with patch.object(home_sizes, "descend", change), patch.object(counter, "report"):
            counter.run(self.home, [], False)
        self.assertEqual(counter.skipped, 2)
        self.assertEqual(counter.files, 1)
        self.ask("what's filling my disk")
        result = self.finish()
        self.assertEqual(result["choices"][0]["label"], "weird��")
        self.assertTrue(result["storage"]["partial"])

    def test_separate_roots_and_used_balance(self):
        from types import SimpleNamespace
        table = {Path("/"): ("btrfs", "0:10", 1), Path("/home"): ("btrfs", "0:10", 2),
                 Path("/var/cache"): ("ext4", "8:1", 3)}
        roots = dict(home_sizes.sources(Path("/home/example"), table))
        self.assertIn(Path("/usr"), roots)
        self.assertNotIn(Path("/var/cache/pacman/pkg"), roots)
        scan = SimpleNamespace(total=500, done=True, shared=True,
                               outside={"packages": [True, False, 50], "system": [True, True, 100]})
        disk = dict(used=900, free=100, total=1000)
        rows = session.storage.breakdown(scan, disk, session.size)
        self.assertEqual(rows[0]["amount"], "At least 100 B")
        self.assertEqual(rows[-1], dict(label="Other", amount="250 B"))
        scan.total = 800
        rows = session.storage.breakdown(scan, disk, session.size)
        self.assertEqual(rows[-1]["amount"], "−50 B")

    def test_many_small_files_progress_and_du(self):
        folder = self.home / "Videos"
        folder.mkdir()
        for n in range(60100):  # enough for several progress reports
            fd = os.open(folder / str(n), os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)
        (folder / "movie").write_bytes(b"x" * 5000)
        self.ask("what's filling my disk")
        progress = []
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(.04)
            view = self.session.receive(dict(type="scan"))["view"]
            if not view["scan"]:
                break
            if view["storage"]["rows"]:
                progress.append(self.session.survey.scan.files)
        self.assertFalse(view["scan"])
        self.assertTrue(progress)
        self.assertEqual(sorted(progress), progress)
        self.assertEqual(self.session.survey.scan.files, 60101)
        expected = int(subprocess.check_output(["du", "-sx", "-B1", self.home]).split()[0])
        self.assertEqual(self.session.survey.scan.total, expected)


if __name__ == "__main__":
    unittest.main()
