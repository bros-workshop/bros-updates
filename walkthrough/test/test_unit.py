"""Walk Through unit tests (offline: no compositor, no Dolphin, no kitty). Run by test/run.sh in a throwaway HOME."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from walkthrough import anatomy, chapters, director, env, facts, safety, state, text  # noqa: E402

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


class State(unittest.TestCase):
    def test_settings_roundtrip(self):
        self.assertEqual(state.settings(), {"pace": "normal", "turns": True})
        state.put("pace", "relaxed")
        state.put("turns", False)
        self.assertEqual(state.settings(), {"pace": "relaxed", "turns": False})
        with self.assertRaises(ValueError):
            state.put("pace", "ludicrous")
        state.unset(None)
        self.assertEqual(state.settings(), {"pace": "normal", "turns": True})

    def test_position(self):
        state.save_position("terminal", "pipe")
        self.assertEqual(state.position()["beat"], "pipe")
        state.mark_done("terminal")
        self.assertEqual(state.position()["done"], ["terminal"])
        self.assertEqual(state.position()["chapter"], "")


if __name__ == "__main__":
    unittest.main()
