"""Walk Through unit tests (offline: no compositor, no Dolphin, no kitty). Run by test/run.sh in a throwaway HOME."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from walkthrough import anatomy, chapters, cli, director, env, facts, house, safety, state, text, voice  # noqa: E402

FACTS = {"user": "tester", "home": "/home/tester", "hostname": "testbox", "usr_bin": "3,100", "proc_count": "280",
         "pkg_count": "1,200", "tmp_kind": "", "disk": "nvme0n1", "parts": "nvme0n1p1, nvme0n1p2",
         "battery_dir": "/sys/class/power_supply/BAT0", "battery_tilde": "/sys/class/power_supply/BAT0",
         "battery": "77%", "steam": "/home/tester/.local/share/Steam", "steam_tilde": "~/.local/share/Steam",
         "shell_path": "/usr/bin/fish", "shell": "fish", "top": "top", "os_name": "BrOS"}


class Anatomy(unittest.TestCase):
    def roles(self, line):
        return [(t["t"], t["role"]) for t in anatomy.explain(line)]

    def test_shape(self):
        self.assertEqual(self.roles("ls -l notes"), [("ls", "command"), ("-l", "option"), ("notes", "word")])

    def test_operators_and_quotes(self):
        r = self.roles("tr '\\0' '\\n' < /proc/self/environ | grep '^PATH='")
        self.assertIn(("<", "redirect"), r)
        self.assertIn(("/proc/self/environ", "file"), r)
        self.assertIn(("|", "pipe"), r)
        self.assertIn(("grep", "command"), r)
        self.assertIn(("'VGA|3D'", "quote"), self.roles("grep -E 'VGA|3D'"))   # a | inside quotes is not a pipe

    def test_sudo_and_chains(self):
        self.assertEqual(self.roles("sudo pacman -Syu")[:2], [("sudo", "admin"), ("pacman", "command")])
        r = self.roles("mkdir demo && cd demo ; ls nothing || echo no")
        self.assertEqual([x for x in r if x[1] in ("and", "then", "or")], [("&&", "and"), (";", "then"), ("||", "or")])
        self.assertIn(("2>", "redirect"), self.roles("ls nothing 2> /dev/null"))
        self.assertIn(("<<'CHECK'", "heredoc"), self.roles("bash <<'CHECK'"))
        self.assertIn(("-1", "value"), self.roles("journalctl -b -1"))

    def test_explain_override(self):
        t = anatomy.explain("ls -l notes", {"notes": "the folder to list"})
        self.assertEqual(t[2]["label"], "the folder to list")


class Safety(unittest.TestCase):
    def test_refuses(self):
        for line, practice in (("rm -rf /", True), ("sudo pacman -Syu", True), ("echo hi > /etc/x", True),
                               ("find . -delete", True), ("mkdir x", False), ("pacman -S kitty", False),
                               ("systemctl restart sddm", False), ("kill 1", True), ("cd ~ ; rm -r x", True)):
            self.assertTrue(safety.check_line(line, practice=practice), line)

    def test_allows(self):
        for line, practice in (("ls -l notes", True), ("rm -r trip", True), ("cat /etc/os-release", False),
                               ("journalctl -b -p err --no-pager | tail -n 6", False), ("kill %1", True),
                               ("systemctl --user show-environment | grep PATH", False), ("pacman -Qi kitty", False),
                               ("ls nothing 2> /dev/null", False), ("bro doctor", False)):
            self.assertEqual(safety.check_line(line, practice=practice), [], line)

    def test_every_chapter_is_safe(self):
        for cid in env.CHAPTERS:
            self.assertEqual(safety.check_chapter(chapters.build(cid, FACTS)), [], cid)


class Chapters(unittest.TestCase):
    def test_build_and_fill(self):
        ch = chapters.build("files", FACTS)
        ids = [b["id"] for b in ch["beats"]]
        self.assertEqual(ids[0], "intro")
        self.assertEqual(ids[-1], "end")
        home = next(b for b in ch["beats"] if b["id"] == "home")
        self.assertIn("/home/tester", home["body"])
        self.assertNotRegex(json.dumps(ch), r"\{(usr_bin|proc_count|battery|disk|parts|hostname)\}")

    def test_needs_drop_beats(self):
        f = dict(FACTS, battery_dir="", battery="", steam="")
        ids = [b["id"] for b in chapters.build("files", f)["beats"]]
        self.assertNotIn("sys", ids)
        self.assertIn("sysnobattery", ids)
        self.assertNotIn("steam", ids)

    def test_reading_time(self):
        for cid in env.CHAPTERS:
            for b in chapters.build(cid, FACTS)["beats"]:
                if b["kind"] != "quiet":
                    self.assertGreaterEqual(b["seconds"], chapters.MIN_LINGER, b["id"])
                    self.assertLess(b["seconds"], 30, b["id"])
        b = {"title": "x", "body": "one two three"}
        self.assertLess(chapters.linger(b, "quick"), chapters.linger(b, "relaxed"))

    def test_every_beat_has_words(self):
        for cid in env.CHAPTERS:
            for b in chapters.load_raw(cid)["beat"]:
                k = chapters.kind_of(b)
                self.assertIn(k, chapters.KINDS)
                if k not in ("quiet",):
                    self.assertTrue(b.get("title"), f"{cid}/{b['id']}")

    def test_no_hyphenated_sentences_taught(self):
        # "Commands are spoken, not looked up": the sentences the tutorial teaches are plain words
        for cid in env.CHAPTERS:
            say = chapters.load_raw(cid)["chapter"]["say"]
            self.assertRegex(say, r"^bro [a-z' ]+$")

    def test_aliases(self):
        self.assertEqual(chapters.resolve("where"), "files")
        self.assertEqual(chapters.resolve("commands"), "terminal")
        self.assertEqual(chapters.resolve("troubleshooting"), "fixing")


class Layout(unittest.TestCase):
    def test_rects_fit_and_do_not_overlap(self):
        for w, h in ((1280, 720), (1366, 768), (1920, 1080), (2560, 1440), (1280, 800)):
            mon = {"w": w, "h": h}
            for stage, other in (("files", "map"), ("terminal", "card")):
                lay = director.layout(mon, stage)
                app, o = lay["app"], lay[other]
                for r in (app, o):
                    self.assertGreaterEqual(r[0], 0)
                    self.assertLessEqual(r[0] + r[2], w)
                    self.assertGreaterEqual(r[1], lay["lb"])           # never under the top bar
                    self.assertLessEqual(r[1] + r[3], h - lay["lb"])   # nor the bottom one
                left, right = sorted((app, o))
                self.assertLessEqual(left[0] + left[2], right[0], f"{stage} {w}x{h}")


class Scaling(unittest.TestCase):
    """A 1920x1080 panel at scale 1.5 is 1280x720 logical: the bars hold their subtitles at every size, and the
    windows are laid out around exactly those bars (the overlay never grows them)."""
    def test_bar_follows_the_screen(self):
        self.assertEqual(director.bar_height(1080), 124)
        self.assertLess(director.bar_height(720), director.bar_height(1080))
        for h in (600, 720, 768, 864, 900, 1080, 1440, 2160):
            lb = director.bar_height(h)
            self.assertGreater(lb, h * 0.08, h)
            self.assertLess(lb, h * 0.15, h)
            self.assertGreater(director.bar_height(h, big=True), lb)

    def test_windows_clear_the_bars(self):
        for w, h in ((1280, 720), (1536, 864), (1920, 1080), (1280, 800), (2560, 1440)):
            for big in (False, True):
                lay = director.layout({"w": w, "h": h}, "files", big)
                self.assertEqual(lay["lb"], director.bar_height(h, big))
                for key in ("map", "app"):
                    x, y, rw, rh = lay[key]
                    self.assertGreaterEqual(y, lay["lb"] + 8)
                    self.assertLessEqual(y + rh, h - lay["lb"] - 8)
                self.assertGreaterEqual(lay["app"][2], 600, f"Dolphin stays usable at {w}x{h}")


class Peek(unittest.TestCase):
    def test_peek_reads_and_filters(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("# comment\nNAME=BrOS\nVERSION_ID=2026.12.0\n\nother=1\n")
        p = director.peek({"file": f.name, "match": "^(NAME|VERSION_ID)=", "lines": 4})
        self.assertEqual(p["lines"], ["NAME=BrOS", "VERSION_ID=2026.12.0"])
        p = director.peek({"file": f.name, "skip": r"^\s*(#|$)", "tail": 2})
        self.assertEqual(p["lines"], ["VERSION_ID=2026.12.0", "other=1"])
        os.unlink(f.name)
        self.assertIsNone(director.peek({"file": "/nonexistent/x"}))

    def test_map_facts_drop_when_unknown(self):
        m = director.map_data(dict(FACTS, battery=""))
        homes = {h["id"]: h for d in m["districts"] for h in d["homes"]}
        self.assertEqual(homes["sys"]["fact"], "")
        self.assertEqual(homes["usr"]["fact"], "3,100 commands")


class Text(unittest.TestCase):
    def test_text_version(self):
        s = text.render(env.CHAPTERS, width=90, color=False)
        for cid in env.CHAPTERS:
            self.assertIn(chapters.load_raw(cid)["chapter"]["title"], s)
        self.assertIn("Next: bro explain linux terminal commands", s)
        self.assertIn("shown, not run", s)
        self.assertNotIn("\033[", s)


class Screen(unittest.TestCase):
    def test_the_screensaver_waits_while_a_lesson_plays(self):
        scene = (Path(__file__).resolve().parents[1] / "ui/shell.qml").read_text()
        self.assertIn("IdleInhibitor { window: win; enabled: !root.paused }", scene)


class State(unittest.TestCase):
    def test_settings_roundtrip(self):
        self.assertEqual(state.settings(), {"pace": "normal", "turns": True, "voice": True})
        state.put("pace", "relaxed")
        state.put("turns", False)
        self.assertEqual(state.settings(), {"pace": "relaxed", "turns": False, "voice": True})
        with self.assertRaises(ValueError):
            state.put("pace", "ludicrous")
        state.unset(None)
        self.assertEqual(state.settings(), {"pace": "normal", "turns": True, "voice": True})

    def test_position(self):
        state.save_position("terminal", "pipe")
        self.assertEqual(state.position()["beat"], "pipe")
        state.mark_done("terminal")
        self.assertEqual(state.position()["done"], ["terminal"])
        self.assertEqual(state.position()["chapter"], "")

    def test_what_its_page_says(self):
        def said(**now):
            return cli.page({"playing": False, "chapter": "", "done": [], **now})
        self.assertEqual((said()["title"], said()["lamps"]), ("Nothing watched yet", [1, 0]))
        self.assertEqual(said(done=["terminal"])["title"], f"Watched 1 of {len(env.ALL)}")
        self.assertIn("Terminal commands", said(chapter="terminal")["title"])
        self.assertEqual(said(playing=True, chapter="terminal")["title"], "Playing now")
        self.assertEqual(said(done=list(env.ALL))["lamps"], [1, 1])


class HouseTour(unittest.TestCase):
    """Show Me Around: the practice rooms, the keys it teaches, and Linux 101 left alone."""
    def tour(self, table=None, sides=3):
        t = house.shipped_keys() if table is None else table
        t = {n: t.get(s, "") for n, s in house.ACTIONS.items()}
        return chapters.build("house", dict(FACTS, **house.facts(t, sides))), house.House(t)

    def test_shipped_keys_are_taught(self):
        ch, _ = self.tour()
        titles = " ".join(b.get("title", "") for b in ch["beats"])
        for key in ("Super+Ctrl+Right", "Super+S", "Super+T", "Super+Shift+H"):
            self.assertIn(key, titles)
        self.assertNotRegex(json.dumps(ch), r"\{\w+\}|Big Bro")

    def test_other_maps(self):
        own = dict(house.shipped_keys(), **{"apps.files": "SUPER + E", "studio.open": "", "toggles.open": "SUPER + F9"})
        ch, _ = self.tour(own)
        ids = [b["id"] for b in ch["beats"]]
        self.assertIn("keys_own", ids)          # the Super and Alt rule isn't true here, so it isn't taught
        self.assertNotIn("keys", ids)
        titles = {b["id"]: b.get("title", "") for b in ch["beats"]}
        self.assertIn("press Enter", titles["studio_open"])
        self.assertIn("press Super+F9", titles["toggles_open"])
        self.assertIn("kick_one", [b["id"] for b in self.tour(sides=1)[0]["beats"]])

    def test_turns(self):
        ch, h = self.tour()
        beats = {b["id"]: b for b in ch["beats"]}
        h.set(beats["studio_open"])
        self.assertTrue(h.heard("SUPER + S"))
        self.assertFalse(h.heard("SUPER + SHIFT + S"))
        h.set(beats["studio_try"])
        self.assertFalse(h.accepts())
        h.move(1)
        self.assertTrue(h.accepts() and h.view()["palette"])
        h.finish(beats["studio_try"])
        self.assertIsNone(h.view()["palette"])  # your own Deck goes back on
        h.set(beats["output_move"])
        self.assertEqual(h.view()["out"], "speakers")
        h.point(1)
        h.finish(beats["output_move"])
        self.assertEqual(h.view()["out"], "headset")

    def test_linux_place_is_left_alone(self):
        state.save_position("terminal", "pipe")
        state.save_position("house", "keys")
        state.mark_done("house")
        self.assertEqual((state.position()["chapter"], state.position()["beat"]), ("terminal", "pipe"))
        state.forget()

    def test_welcome_opens_again_after_the_tour(self):
        # "BrOS tour" on Welcome's first page once closed Welcome for good.
        pid = env.hb_state() / "welcome/ui.pid"
        pid.parent.mkdir(parents=True, exist_ok=True)
        for running in (True, False):
            pid.write_text(str(os.getpid()) if running else "")
            with mock.patch.object(director.subprocess, "run") as quits, \
                    mock.patch.object(director.subprocess, "Popen") as opens, mock.patch.object(director.Director, "start_ui"):
                self.assertEqual(director.Director([], ui=False).run(), 0)
            self.assertEqual([c.args[0][1:] for c in quits.call_args_list if "welcome" in c.args[0]],
                             [["welcome", "quit"]] * running)
            self.assertEqual([c.args[0][1:] for c in opens.call_args_list], [["welcome"]] * running)

    def test_text(self):
        s = text.render(["house"], width=90, color=False)
        self.assertIn("Super is for BrOS. Alt is for apps.", s)
        self.assertNotIn("practice", s.lower())  # the text version points at the real panels
        self.assertNotIn("house", env.CHAPTERS)  # `bro tutorial` is still the three Linux parts


class Spoken(unittest.TestCase):
    """Bruddy out loud: every moment has its recording, the right one is picked, and the clock follows him."""
    def setUp(self):
        self.sent = []
        self.shipped = {n: house.shipped_keys().get(s, "") for n, s in house.ACTIONS.items()}
        p = mock.patch.object(voice, "audible", lambda: True)
        p.start()
        self.addCleanup(p.stop)

    def voice(self, keys=None, sides=3, on=True):
        return voice.Voice(lambda **m: self.sent.append(m), on, dict(self.shipped, **(keys or {})), self.shipped,
                           {"spaces": sides > 1})

    def test_every_moment_is_recorded(self):
        v = self.voice()
        names = [x["id"] for x in v.lines]
        self.assertIn(chapters.TUTORIAL_GUIDE, v.pick("intro", "room")["words"])
        self.assertEqual(sorted(names), sorted(p.stem for p in voice.CLIPS.glob("*.opus")))
        self.assertEqual(len(names), len(set(names)))
        self.assertLess(sum(p.stat().st_size for p in voice.CLIPS.glob("*.opus")), 1_500_000)
        for x in v.lines:
            self.assertTrue(0.5 < voice.seconds(voice.CLIPS / f"{x['id']}.opus") < 14, x["id"])
            self.assertLessEqual(set(x.get("usual", [])), set(house.ACTIONS), x["id"])
            if x["part"] not in ("help",):      # a line that names a key says whose: the rest never do
                said = any(k in x["words"] for k in ("Hold Super", "Super and", "arrow"))
                self.assertEqual(said, bool(x.get("usual")), x["id"])
        for keys, sides in ({}, 3), ({}, 1), ({"files": "SUPER + E", "next": "SUPER + N", "studio": ""}, 3):
            v = self.voice(keys, sides)
            beats = chapters.build("house", dict(FACTS, **house.facts(dict(self.shipped, **keys), sides)))["beats"]
            for b in beats:
                for part in (["turn"] + ["done"] * bool(b.get("done")) + ["miss"] * bool(b.get("miss"))
                             if b["kind"] == "turn" else ["room"]):
                    self.assertIsNotNone(v.pick(b["id"], part), (b["id"], part))

    def test_it_only_names_keys_you_have(self):
        v = self.voice()
        self.assertEqual(v.pick("studio_open", "turn")["id"], "studio_open_usual")
        self.assertEqual(v.pick("studio_open", "turn", enter_only=True)["id"], "studio_open")
        self.assertEqual(self.voice({"studio": "SUPER + F2"}).pick("studio_open", "turn")["id"], "studio_open")
        self.assertEqual(self.voice(sides=1).pick("studio_open", "turn")["id"], "studio_open_first")
        self.assertEqual(self.voice({"overlay": "SUPER + F1"}).pick("keys_files", "done")["id"], "keys_files_done")

    def test_one_at_a_time_and_the_clock(self):
        v = self.voice()
        long = v.say("intro", "room")
        self.assertTrue(long > 5 and v.talking() and v.left() > long)
        v.pause(True)
        left = v.left()
        time.sleep(0.05)
        self.assertEqual(v.left(), left)                # pausing stops his clock too
        v.pause(False)
        v.say("kickflip", "room")
        v.said({"id": 1, "ok": True})                   # late news about the first clip changes nothing
        self.assertGreater(v.left(), 5)
        v.said({"id": 2, "ok": True})
        self.assertLessEqual(v.left(), voice.BREATH)
        self.assertEqual([m["ev"] for m in self.sent], ["say", "hush", "say"])
        self.assertGreater(self.sent[-1]["delay"], 0)
        self.assertLessEqual(self.sent[-1]["delay"], voice.CUT * 1000)

    def test_reply_respects_natural_end(self):
        v = self.voice()
        with mock.patch.object(voice.time, "monotonic", return_value=10):
            v.say("intro", "room")
            v.said({"id": v.serial, "ok": True})
            length = v.say("kickflip", "room")
            self.assertEqual(self.sent[-1]["delay"], round(voice.BREATH * 1000))
            self.assertAlmostEqual(length, voice.seconds(voice.CLIPS / "kickflip.opus") + voice.BREATH)
            self.assertGreaterEqual(director.Director.turn_time(length), length + director.TRY_WAIT)

    def test_wait_for_cube_after_the_normal_beat(self):
        d = mock.Mock()
        with mock.patch.object(director.hypr, "query", side_effect=[{"spinning": True}, {"spinning": False}]):
            director.Director.land_cube(d)
        self.assertEqual(d.wait.call_args_list, [mock.call(.8), mock.call(.1), mock.call(.15)])

    def test_delayed_turn_still_leaves_time_to_try(self):
        d = mock.Mock(turns=True, held=True, paused=False, switched=False)
        d.house.enter_only = False
        d.house.pick = ""
        d.look_at_spaces.return_value = 1
        d.say.return_value = 10
        d.turn_time = director.Director.turn_time
        d._keys.return_value = ""
        d.beat_msg.return_value = {}
        d.voice.serial = 1
        d.voice.talking.return_value = False
        clock = [0]

        def poll(timeout):
            clock[0] += 1
            return [{"ev": "said", "ok": True, "id": 1}] if clock[0] == 13 else []

        d._poll.side_effect = poll
        beat = dict(id="kick_go", press="workspace.next", title="Your turn: turn it")
        with mock.patch.object(director, "SPEED", 1), mock.patch.object(director.hypr, "dispatch"), \
                mock.patch.object(director.time, "monotonic", side_effect=lambda: clock[0]):
            director.Director.house_turn(d, beat, 0, 1)
        self.assertEqual(clock[0], 13 + director.TRY_WAIT)
        d.say.assert_called_once_with(beat, "turn")
        d.land_cube.assert_called_once()

    def test_off_on_and_no_sound(self):
        v = self.voice()
        v.say("intro", "room")
        v.switch()
        self.assertFalse(v.talking())
        self.assertEqual([m["ev"] for m in self.sent], ["say", "voice", "hush"])
        self.assertEqual(v.say("kickflip", "room"), 0)
        v.switch()                                      # on again: the line for this moment, from its start
        self.assertTrue(v.talking() and self.sent[-1]["file"].endswith("kickflip.opus"))
        v.said({"id": v.serial, "ok": False})           # no player here: the tour goes on at its usual pace
        self.assertFalse(v.talking())
        self.assertEqual(v.say("end", "room"), 0)
        with mock.patch.object(voice, "audible", lambda: False):
            self.assertEqual(self.voice().say("intro", "room"), 0)      # muted

    def test_muted(self):
        mock.patch.stopall()
        for out, rc, want in ("Volume: 0.40", 0, True), ("Volume: 0.40 [MUTED]", 0, False), ("Volume: 0.00", 0, False), ("", 1, False):
            with mock.patch.object(voice.subprocess, "run", return_value=mock.Mock(stdout=out, returncode=rc)):
                self.assertEqual(voice.audible(), want)
        with mock.patch.object(voice.subprocess, "run", side_effect=FileNotFoundError):
            self.assertFalse(voice.audible())


if __name__ == "__main__":
    unittest.main()
