"""tools/testguard run python3 -IB bigbro/test/t_processes.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bigbro"))
import session
import app_names as names
import process_catalog
import readings
import words as w


SAMPLE = """
[[process]]
match = ["acorn", "acorn-player"]
name = "Acorn Music"
what = "Plays your music."
group = "Acorn Music"

[[process]]
match = ["acorn-worker*"]
name = "Acorn helper"
what = "Helps play music."
group = "Acorn Music"

[[process]]
match = ["acorn-worker-store"]
name = "Album covers"
what = "Saves album art."
plural = true

[[process]]
match = ["acorn-worker-edit*"]
name = "Song editor"
what = "Edits a song."

[[process]]
match = ["brush.py"]
name = "Brush"
what = "Paints the picture."
"""


class Processes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.proc = self.root / "proc"
        self.proc.mkdir()
        self.reader = readings.Readings(self.proc, self.root)
        path = self.root / "sample.toml"
        path.write_text(SAMPLE)
        self.catalog = process_catalog.read(path)
        self.entries = {}
        for fn in (names.component, names.unit_program, names.launchers_by_name):
            fn.cache_clear()
            self.addCleanup(fn.cache_clear)
        for ctx in (patch.object(names, "catalog", return_value=self.catalog),
                    patch.object(names.launchers, "scan", return_value=self.entries),
                    patch.object(names, "unit_dirs", return_value=[self.root])):
            ctx.start()
            self.addCleanup(ctx.stop)

    def desktop(self, identifier, name, binary, details=""):
        entry = self.root / (identifier + ".desktop")
        entry.write_text(f"[Desktop Entry]\nName={name}\nExec={binary} %U\n{details}\n")
        self.entries[entry.name] = [entry]

    def procfile(self, pid, raw, ticks=0, pages=1, cgroup="", cmd=(), start=7, exe=None, parent=0):
        folder = self.proc / str(pid)
        folder.mkdir(exist_ok=True)
        (folder / "stat").write_text(f"{pid} ({raw}) S {parent} " + "0 " * 9 + f"{ticks} 0 " + "0 " * 6 + f"{start} 0 {pages}\n")
        if exe:
            (folder / "exe").symlink_to(exe)
        (folder / "cmdline").write_bytes(("\0".join(cmd) + "\0").encode())
        (folder / "cgroup").write_text("0::/" + cgroup + "\n")
        return folder

    def shipped(self):
        book = process_catalog.read(ROOT / "bigbro/processes.toml")
        names.catalog.return_value = book
        return book

    def test_shipped_catalog_keeps_long_helper_names_beside_their_short_system_names(self):
        self.shipped()
        for pid, suffix in enumerate(("", "-hyprland", "-gtk"), start=20):
            self.procfile(pid, "xdg-desktop-por", exe="/usr/lib/xdg-desktop-portal" + suffix)
        frame = self.worker_for_reading()
        self.assertEqual(len(frame["tasks"]), 1)
        self.assertEqual(frame["tasks"][0]["name"], "App Permissions Clerk")
        for ask, name in (("What is xdg-desktop-portal-hyprland?", "Screen Sharing Operator"),
                          ("Tell me about PID 22", "File Picker Attendants"),
                          ("What is xdg-desktop-por?", "App Permissions Clerk")):
            answer = self.ask(ask)
            self.assertEqual(answer["title"], name, ask)
            self.assertIn("xdg-desktop-por  ·  PID 21", answer["detail"])
            self.assertNotIn("/usr/lib", answer["written"])

    def test_former_product_names_are_only_question_aliases_for_a_live_group(self):
        book = self.shipped()
        examples = {"GameMode": "gamemoded", "DisplayLink": "displaylinkmana", "llama.cpp": "llama-cli",
                    "Whisper": "whisper-server", "Music Player Daemon": "mpd", "GnuPG": "gpg-agent",
                    "CachyOS": "cachyos-hello"}
        for pid, raw in enumerate(examples.values(), start=101):
            self.procfile(pid, raw)
        self.worker_for_reading()
        for alias, raw in examples.items():
            with self.subTest(alias=alias):
                answer = self.ask(f"What is {alias}?")
                self.assertEqual(answer["title"], book.match(raw).name)
                self.assertIn(raw + "  ·  PID", answer["detail"])
                self.assertNotIn("review", answer)
                self.assertIsNone(book.match(alias))
        self.reader.frames[-1]["tasks"] = []
        self.assertEqual(self.ask("What is process GameMode?")["title"], w.PROCESS_MISSING)

    def test_sound_crew_can_still_be_found_by_the_program_name(self):
        book = self.shipped()
        for pid, raw in enumerate(("pipewire", "pipewire-pulse", "wireplumber"), start=51):
            self.procfile(pid, raw, pages=pid)
        frame = self.worker_for_reading()
        for ask in ("What is PipeWire?", "What is Sound Crew?", "Tell me about PID 51"):
            answer = self.ask(ask)
            self.assertEqual(answer["title"], "Sound Crew")
            self.assertEqual(answer["purpose"], book.match("pipewire").what)
            self.assertIn("They held", answer["body"])
            for raw in ("pipewire", "pipewire-pulse", "wireplumber"):
                self.assertIn(raw + "  ·  PID", answer["detail"])
            self.assertEqual(answer["processFrame"], session.readings_summary(frame))
            self.assertNotIn("pipewire", str(answer["processFrame"]))
        helper = self.ask("What is WirePlumber?")
        self.assertEqual(helper["title"], book.member("wireplumber").name)
        self.assertIn("Part of Sound Crew", helper["eyebrow"])
        self.reader.frames.clear()
        held = self.worker.receive(dict(type="inspect", sample=frame["id"], pid=helper["processId"]))["view"]
        self.assertEqual(held["title"], "Sound Crew")
        self.assertEqual(held["processFrame"], session.readings_summary(frame))
        self.worker.receive(dict(type="fold"))
        self.assertIsNone(self.worker.selected)

    def test_shipped_catalog_needs_the_right_installation_for_a_private_helper(self):
        self.shipped()
        owners = {"surface": "Little Bro", "rain": "Rain Check", "crystal": "Big Bro",
                  "presenter": "Show Off", "stagehand": "Show Off"}
        lib = self.root / "lib"
        with patch.object(names.env, "lib_dir", return_value=lib):
            for pid, (raw, owner) in enumerate(owners.items(), start=11):
                program = lib / names.PRIVATE_TOOLS[raw] / raw
                app = names.describe(self.procfile(pid, raw, exe=program), raw)
                self.assertEqual(app.name, owner)
                self.assertTrue(app.what)
                self.desktop(raw, raw, "/opt/" + raw, "Comment=Unrelated.")
                names.launchers_by_name.cache_clear()
                for wrong in (self.procfile(pid + 50, raw, exe="/opt/" + raw),
                              self.procfile(pid + 100, raw)):
                    self.assertEqual(names.describe(wrong, raw).what, "Unrelated.")
        self.assertEqual(names.describe(self.procfile(90, "bash", cmd=("bash", "/bin/bro-mixer")), "bash").name,
                         "Mixer")
        self.assertEqual(names.describe(self.procfile(91, "python3", cmd=("python3", "-IB", str(ROOT / "mixer/mixer.py"))),
                                        "python3").name, "Mixer")
        send = self.procfile(92, "python3", cmd=("bro-sendd", "-IB", "-c", "private", str(ROOT / "send/lib")))
        self.assertEqual(names.describe(send, "python3"), names.component("send"))

    def test_steam_reaper_and_music_reaper_are_different_apps(self):
        self.shipped()
        self.desktop("cockos-reaper", "REAPER", "/opt/REAPER/reaper", "Comment=Record your band.")
        self.procfile(8, "reaper", exe="/games/Steam/ubuntu12_32/reaper")
        self.procfile(9, "reaper", exe="/opt/REAPER/reaper")
        tasks = {p["name"]: p for p in self.worker_for_reading()["tasks"]}
        self.assertEqual(set(tasks), {"Steam", "REAPER"})
        self.assertEqual(tasks["REAPER"]["what"], "Record your band.")
        self.assertIn("Steam", self.ask("What is process 8?")["title"])
        self.assertEqual(self.ask("What is process 9?")["title"], "REAPER")

    def test_shared_firefox_helpers_follow_their_real_parent(self):
        self.shipped()
        for i, (exe, title) in enumerate((("firefox", "Firefox"), ("thunderbird", "Thunderbird"),
                                          ("zen", "Zen Browser"), ("librewolf", "LibreWolf")), 1):
            parent = self.procfile(i*10, exe, exe="/usr/bin/" + exe)
            fork = self.procfile(i*10+1, "forkserver", parent=i*10)
            child = self.procfile(i*10+2, "Isolated Web Co", parent=i*10+1)
            for path, raw in ((parent, exe), (fork, "forkserver"), (child, "Isolated Web Co")):
                self.assertEqual(names.describe(path, raw).name, title)
        rows = self.worker_for_reading()["tasks"]
        self.assertEqual([len(p["members"]) for p in rows], [3, 3, 3, 3])
        self.assertEqual(self.ask("What is process 22?")["title"], "Thunderbird")
        self.assertNotEqual(names.describe(self.procfile(88, "Web Content"), "Web Content").name, "Firefox")

    def test_exact_before_prefix_then_longest_prefix(self):
        self.assertEqual(self.catalog.match("AcOrN").what, "Plays your music.")
        self.assertEqual(self.catalog.match("acorn-worker-editor").name, "Song editor")
        self.assertTrue(self.catalog.match("acorn-worker-store").plural)
        self.assertEqual(self.catalog.match("acorn-worker2").name, "Acorn Music")
        reverse = process_catalog.Catalog(list(reversed(tomllib.loads(SAMPLE)["process"])))
        self.assertEqual(reverse.match("acorn-worker2").what, "Plays your music.")
        self.assertIsNone(self.catalog.match("new-acorn"))
        self.assertIsNone(self.catalog.match("acorn2"))
        for bad in ("*", "ac*rn", "two**", "Capital"):
            with self.assertRaises(ValueError):
                process_catalog.Catalog([dict(match=[bad], name="X", what="Y")])

    def test_separate_apps_with_the_same_name_do_not_win_by_adding_their_loads(self):
        first = dict(name="Acorn", group="first", pid=1, cpu=23)
        second = dict(first, group="second", pid=2)
        third = dict(name="Album covers", group="third", pid=3, cpu=35, plural=True)
        frame = dict(tasks=[first, second, third], at=10, stamp="11:23", cpu=80, ram=None, gpu={})
        with patch.object(readings.stats, "pressure", return_value={}):
            _, selected, _ = session.investigate.result([frame], "slow", session.size)
        self.assertEqual(selected, (frame, third))
        _, line = session.investigate.busy([frame, dict(frame, at=9)])
        self.assertIn("Album covers have been using", line)

    def test_shared_group_without_conflating_equal_titles(self):
        self.desktop("org.bros.Other", "Acorn Music", "/bin/another", "Comment=Shows scores.")
        for i in range(2):
            self.procfile(7, "Acorn", 5*i, 3)
            self.procfile(12, "acorn-worker2", 15*i, 2)
            self.procfile(14, "another", 4*i, 8)
            with patch.object(readings, "clock", return_value=11+i):
                frame = self.reader.sample()
        app, other = frame["tasks"]
        self.assertEqual([app["name"], other["name"]], ["Acorn Music"] * 2)
        self.assertEqual(app["rss"], readings.PAGE * 5)
        self.assertEqual(app["cpu"], round(2000 / readings.stats.HZ, 1))
        self.assertEqual(sorted(app["members"]), [("Acorn", 7), ("acorn-worker2", 12)])
        self.assertEqual(app["what"], "Plays your music.")
        self.assertEqual(other["what"], "Shows scores.")
        self.assertEqual(other["rss"], readings.PAGE * 8)
        self.assertEqual(self.reader.names[7, 7, "Acorn"].name, app["name"])
        worker = session.Session()
        worker.readings = self.reader
        result = worker.receive(dict(type="inspect", sample=frame["id"], pid=app["pid"]))["view"]
        self.assertEqual(result["spoken"], result["purpose"])
        self.assertIn("Plays your music.", result["written"])
        self.assertIn(f"These 2 processes used {app['cpu']:g}% of one core.", result["body"])
        self.assertIn("They held", result["body"])
        self.assertIn("acorn-worker2  ·  PID 12", result["detail"])
        self.assertNotIn("Shows scores", result["written"])
        why = worker.receive(dict(type="ask", text="Why?"))["view"]
        self.assertEqual(why["body"], "Plays your music.")

    def test_desktop_id_from_app_scope_can_identify_an_unknown_child(self):
        self.desktop("org.bros.Studio-Pro", "Paint Box", "/opt/paint", "Comment=Draw pictures.\nStartupWMClass=paintbox")
        base = "user.slice/user-1000.slice/user@1000.service/app.slice/"
        for unit in (r"app-flatpak-org.bros.Studio\x2dPro-142.scope", "app-org.bros.Studio-Pro@1.service",
                     "app-gnome-org.bros.Studio-Pro-185.scope"):
            folder = self.procfile(8, "bubble", cgroup=base + unit + "/child")
            with patch("subprocess.Popen", side_effect=AssertionError("read only")):
                owner = names.describe(folder, "bubble")
                self.assertEqual(owner, names.describe(self.root, "paintbox"))
                self.assertEqual(owner, names.describe(self.root, "paint"))
                self.assertEqual((owner.name, owner.what), ("Paint Box", "Draw pictures."))
        self.assertEqual(names.desktop_names()["paint"], "Paint Box")

    def ask(self, subject):
        return self.worker.receive(dict(type="ask", text=subject))["view"]

    def worker_for_reading(self):
        self.worker = session.Session()
        self.worker.readings = self.reader
        return self.reader.sample()

    def test_every_row_can_be_explained_by_label_system_name_or_member_number(self):
        for i in range(24):
            self.procfile(i + 400, "Task " + str(i), pages=20 + i)
        self.procfile(7, "acorn")
        self.procfile(8, "acorn-worker2")
        frame = self.worker_for_reading()
        summary = session.readings_summary(frame)
        self.assertEqual(len(summary["tasks"]), 25)
        self.assertNotIn("acorn-worker2", str(summary))
        self.assertNotIn("Plays your music", str(summary))
        for request in ("What is Acorn Music?", "What does Acorn do?",
                        "What is process 7?", "What does this process do?"):
            view = self.ask(request)
            self.assertEqual(view["title"], "Acorn Music", request)
            self.assertIn("Plays your music.", view["written"])
            self.assertNotIn("review", view)
        for request in ("Why is acorn-worker2 running?", "Tell me about PID 8", "What is Acorn helper?"):
            view = self.ask(request)
            self.assertEqual(view["title"], "Acorn helper", request)
            self.assertIn("Part of Acorn Music", view["eyebrow"])
            self.assertEqual(view["spoken"], "Helps play music.")
            self.assertIn(w.NO_PROCESS_RATE, view["body"])
            self.assertIn("They held", view["body"])
        self.assertEqual(self.ask("What is PID 999?")["title"], w.PROCESS_MISSING)

    def test_rank_using_app_totals_and_handle_an_unknown_process(self):
        for n in range(2):
            self.procfile(1, "acorn", pages=30, ticks=2*n)
            self.procfile(2, "acorn-worker3", pages=25, ticks=5*n)
            self.procfile(3, "Mystery", pages=50, ticks=8*n)
            with patch.object(readings, "clock", return_value=10+n):
                self.worker_for_reading()
        view = self.ask("Which app is using the most memory?")
        self.assertEqual(view["title"], "Acorn Music")
        self.assertEqual(view["processOrder"], "memory")
        self.assertIn("PID 2", view["detail"])
        view = self.ask("Which process uses the most CPU?")
        self.assertEqual(view["title"], "Mystery")
        self.assertEqual(view["purpose"], w.UNKNOWN_PROCESS)
        self.assertEqual(view["processOrder"], "cpu")

    def test_shared_name_asks_about_the_original_reading_without_confusing_reused_pids(self):
        self.desktop("org.bros.Other", "Acorn Music", "/bin/another", "Comment=Shows scores.")
        self.procfile(7, "acorn")
        self.procfile(8, "another")
        self.worker_for_reading()
        choice = self.ask("What is Acorn Music?")
        self.assertEqual(choice["title"], w.PROCESS_WHICH)
        key = next(c["id"] for c in choice["choices"] if "PID 8" in c["text"])
        self.procfile(8, "acorn", start=33)
        self.reader.sample()
        card = self.worker.receive(dict(type="choose", id=key))["view"]
        self.assertEqual(card["purpose"], "Shows scores.")
        self.assertEqual(card["processBirth"], 7)
        self.assertNotIn(key, self.worker.actions["process"].options)

    def test_ambiguous_hidden_and_missing_metadata_do_not_make_up_a_purpose(self):
        self.desktop("music", "Acorn Music", "common", "Comment=Play music.")
        self.desktop("painter", "Paint Box", "common", "Comment=Draw pictures.")
        self.desktop("hid", "Secret", "hiddenapp", "Hidden=true")
        self.desktop("bad", "Web", "browserfoo", "Comment=https://private.invalid/secret")
        folder = self.procfile(13, "common", cgroup="user.slice/user@1000.service/session-9.scope")
        for raw in ("common", "hiddenapp", "unfamiliar"):
            app = names.describe(folder, raw)
            self.assertEqual(app.name, w.HELPERS)
            self.assertFalse(app.what)
        self.assertFalse(names.describe(folder, "browserfoo").what)
        self.assertFalse(names.describe(self.root / "vanished", "missing").what)

    def test_unit_description_only_in_unit_section_never_expand_or_launch_it(self):
        folder = self.procfile(2, "background", cgroup="system.slice/paper.service")
        (self.root / "paper.service").write_text("[Unit]\nDescription=Manages your print queue.\n"
                                                 "[Service]\nDescription=Wrong\nExecStart=secret\n")
        app = names.describe(folder, "background")
        self.assertEqual(app.what, "Manages your print queue.")
        self.assertNotIn("secret", str(app))
        (self.root / "secret.service").write_text("[Unit]\nDescription=Started by %u")
        self.assertIsNone(names.unit_program("secret.service", True))
        self.assertIsNone(names.unit_program("../paper.service", False))

    def test_wrapped_script_does_not_reveal_arguments_and_reused_pid_is_rechecked(self):
        self.procfile(9, "python3", cmd=("python3", "-IB", "/private/brush.py", "https://private.invalid/"))
        first = self.reader.sample()
        self.assertEqual(first["tasks"][0]["name"], "Brush")
        self.assertNotIn("private", str(first))
        self.procfile(9, "python3", start=8, cmd=("python3", "-c", "secret"))
        second = self.reader.sample()["tasks"][0]
        self.assertEqual(second["name"], w.PYTHON_TASKS)
        self.assertNotIn("secret", str(second))
        self.assertIsNone(second["cpu"])


if __name__ == "__main__":
    unittest.main()
