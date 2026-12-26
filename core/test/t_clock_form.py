"""The clock on the bar, from an example somebody typed to the words the bar writes."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import tomllib
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
os.environ["LC_ALL"] = "C"
import clock_form as forms

NOW = datetime(2026, 12, 3, 15, 5, 9)
READS = {
    "12 WED DEC 26 12:34 PM": "3 THU DEC 26 3:05 PM",          # Mike's own
    "10:37 23 DEC": "15:05 3 DEC",
    "WED DEC 12 3:45 PM": "THU DEC 3 3:05 PM",
    "3:45 p.m.": "3:05 p.m.",
    "3 PM": "3 PM",
    "09:05": "15:05",
    "22:15:09": "15:05:09",
    "Wednesday the 12th of December": "Thursday the 3rd of December",
    "wed 12 dec": "thu 3 dec",
    "12/23/26": "12/3/26",
    "23.12.2026 10.37 Uhr": "03.12.2026 15.05 Uhr",
    "2026-12-23T10:37:22": "2026-12-03T15:05:09",
    "DEC '26": "DEC '26",
    "Week 52 · 10:37": "Week 49 · 15:05",
    "WED|12|DEC|10:37": "THU|3|DEC|15:05",
    "It is 10:37 on Wednesday": "It is 15:05 on Thursday",
    "100% 10:37": "100% 15:05",
    "%a %d %b %H:%M": "Thu 03 Dec 15:05",
    "ddd DD MMM HH:mm": "Thu 03 Dec 15:05",
}


def lua(jobs):
    """The bar's own writer, for [[tokens, moment], ...]."""
    code = ('local clock = dofile(arg[1])\n'
            'local jobs = {' + ",".join("{{%s}, %d}" % (",".join(json.dumps(t, ensure_ascii=False) for t in tokens),
                                                        at.timestamp()) for tokens, at in jobs) + '}\n'
            'for _, job in ipairs(jobs) do print(clock.text(job[1], function(code) return os.date(code, job[2]) end)) end\n'
            'print(clock.wait(false, 125000), clock.wait(true, 125250))')
    with tempfile.NamedTemporaryFile("w", suffix=".lua") as file:
        file.write(code), file.flush()
        return subprocess.run(["lua", file.name, str(ROOT / "topshelf/plugin/lib/clocktext.luau")], check=True,
                              capture_output=True, text=True).stdout.splitlines()


class Examples(unittest.TestCase):
    def test_an_example_becomes_today_in_the_same_shape(self):
        for typed, shown in READS.items():
            with self.subTest(typed):
                form = forms.read(typed)
                self.assertEqual(forms.show(forms.parts(form), NOW), shown)
                self.assertEqual(forms.read(form), form)
        for typed in ("", "hello", "x" * 200):
            with self.assertRaises(ValueError):
                forms.read(typed)

    def test_a_part_can_be_given_another_meaning(self):
        told = forms.explain("12 WED DEC 26 12:34 PM")
        day = told["lines"][0][0]
        self.assertEqual([o["label"] for o in day["options"] if o["on"]], ["Day"])
        self.assertEqual(forms.explain("12 WED DEC 26 12:34 PM", {str(day["at"]): ["year"]})["form"], "%y %^a %^b %-d %-I:%M %p")

    def test_the_bar_writes_what_the_page_shows(self):
        moments = [NOW, datetime(2026, 1, 1, 0, 0), datetime(2026, 5, 11, 12, 30, 59), datetime(2026, 8, 22, 23, 59)]
        jobs = [(forms.parts(forms.read(typed)), at) for typed in READS for at in moments]
        *written, wait = lua([(forms.tokens(some), at) for some, at in jobs])
        self.assertEqual(written, [forms.show(some, at) for some, at in jobs])
        self.assertEqual(wait, "55004\t754")          # the next minute, or the next second

    def test_a_clock_too_long_for_the_bar_keeps_the_time(self):
        long = forms.parts(forms.read("Wednesday, September 23rd, 2026 12:34 PM"))
        shown = [forms.show(forms.fit(long, room, .84)[0], NOW) for room in (30, 17, 11, 8, 1)]
        self.assertEqual(shown, ["Thursday, December 3rd, 2026 3:05 PM", "Thu, Dec 3rd, 2026 3:05 PM", "Thu, Dec 3, 3:05 PM",
                                 "Dec 3, 3:05 PM", "3:05 PM"])

    def test_two_lines(self):
        for typed, lines in {"10:37 23 DEC": ("15:05", "", "3 DEC"), "WED, 12 DEC, 3:45 PM": ("3:05", "PM", "THU, 3 DEC"),
                             "10:37": ("15:05", "", ""), "23 DEC": ("", "", "3 DEC")}.items():
            self.assertEqual(tuple(forms.show(some, NOW) for some in forms.split(forms.parts(forms.read(typed)))), lines)


class Bar(unittest.TestCase):
    """topshelf/tools/gen-noctalia.py, with a laptop and a wide screen."""
    @classmethod
    def setUpClass(cls):
        cls.generator = runpy.run_path(str(ROOT / "topshelf/tools/gen-noctalia.py"))

    def made(self, mine, deck=None, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in {"local": mine, "deck": {"topshelf": deck or {}}, "rig": {"monitors": [
                    {"connector": "eDP-1", "preferred_mode": "1920x1080", "scale": 1.6},
                    {"connector": "DP-1", "preferred_mode": "2560x1440", "scale": 1}]}}.items():
                Path(tmp, name).write_text(json.dumps(data))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.generator["main"](["--deck", tmp + "/deck", "--rig", tmp + "/rig", "--local", tmp + "/local", *flags])
        return json.loads(out.getvalue()) if "--clock" in flags else tomllib.loads(out.getvalue())

    def test_a_clock_in_a_fixed_width_font_says_so(self):
        """There a thin space is as wide as a letter, so clockface.luau leaves them out of the date."""
        mine = {"profile": "arcade", "workspaces": "numbers", "clock_style": "two-lines", "clock_form": "10:37 23 DEC"}
        self.assertEqual(self.made(mine)["widget"]["ts_clock"]["family"], "monospace")
        self.assertNotIn("family", self.made({**mine, "profile": "cockpit"})["widget"]["ts_clock"])

    def test_nobody_typed_one(self):
        self.assertNotIn("ts_clock", self.made({})["widget"])

    def test_the_narrow_screen_gets_a_shorter_one(self):
        made = self.made({"clock_form": "%~A, %~B %o, %Y %-I:%M %p"})
        wide, narrow = made["widget"]["ts_clock"], made["widget"]["ts_clock_edp_1"]
        self.assertIn("Wednesday", str(wide["top"]))
        self.assertNotIn("Wednesday", str(narrow["top"]))
        self.assertIn("Wednesday", str(narrow["full"]))
        self.assertIn("ts_clock", made["bar"]["default"]["start"])
        self.assertIn("ts_clock_edp_1", made["bar"]["default"]["monitor"]["ts_edp_1"]["start"])
        self.assertEqual(made["bar"]["default"]["widget_spacing"], 3)
        made = self.made({"clock_form": "%H:%M %-d %^b"})
        self.assertNotIn("ts_clock_edp_1", made["widget"])
        # one no wider than the bar's own leaves the rest of the bar as it was
        self.assertNotEqual(self.made({"clock_form": "%-I:%M"})["bar"]["default"]["widget_spacing"], 3)

    def test_a_dot_for_pm_is_only_for_a_clock_of_12_hours(self):
        def dots(**mine):
            return sum(value is True for widget in self.made({"clock_style": "two-lines", "clock_pm": "dot", **mine})["widget"].values()
                       for key, value in widget.items() if key in ("dot", "clock_dot"))
        for profile in ("cockpit", "hud", "island", "arcade", "neon"):
            with self.subTest(profile):
                self.assertTrue(dots(profile=profile, clock_format="12h"))
                self.assertTrue(dots(profile=profile, clock_form="3:45:10 PM"))
                self.assertFalse(dots(profile=profile, clock_format="24h"))
                self.assertFalse(dots(profile=profile, clock_form="WED 12 DEC 15:45"))
                self.assertFalse(dots(profile=profile, clock_format="12h", clock_style="one-line"))
                self.assertFalse(dots(profile=profile, clock_format="12h", clock_pm="letters"))
                # and nothing else about the bar is different
                bar = {"profile": profile, "clock_style": "two-lines", "clock_format": "12h"}
                lit = self.made({**bar, "clock_pm": "dot"})
                for widget in lit["widget"].values():
                    widget.pop("dot", None), widget.pop("clock_dot", None)
                self.assertEqual(lit, self.made(bar))
        self.assertIn("24 hours", self.made({"clock_style": "two-lines", "clock_format": "24h"}, None, "--clock")["dot_note"])
        self.assertIn("two lines", self.made({"clock_format": "12h"}, None, "--clock")["dot_note"])
        self.assertEqual(self.made({"clock_style": "two-lines", "clock_format": "12h"}, None, "--clock")["dot_note"], "")

    def test_the_dot_is_there_from_noon(self):
        code = ('local clock = dofile(arg[1])\nfor _, hour in ipairs({"00", "09", "11", "12", "15", "23"}) do '
                'print(clock.dot("#38d9de", function() return hour end)) end')
        with tempfile.NamedTemporaryFile("w", suffix=".lua") as file:
            file.write(code), file.flush()
            said = subprocess.run(["lua", file.name, str(ROOT / "topshelf/plugin/lib/clocktext.luau")], check=True,
                                  capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(said, ["", "", ""] + ["#38d9de"] * 3)

    def test_the_dot_shows_on_every_bar(self):
        """Each Deck's color on its own bar and on each of the shell's, dark and light: never lost against it."""
        sets = json.loads((ROOT / "longboard/customize/plates/builtin.json").read_text())
        bars = [(roles["surface"], roles["secondary"]) for one in sets.values() for roles in one.values()]
        jobs = []
        for deck in sorted((ROOT / "longboard/decks").glob("*/deck.json")):
            colors = json.loads(deck.read_text()).get("palette") or {}
            if "accent" in colors:
                jobs += [(deck.parent.name, colors["accent"], *bar) for bar in [(colors["bg"], colors["accent2"]), *bars]]
        code = "local clock = dofile(arg[1])\n" + "\n".join(
            f'print(clock.dot("{color}", function() return "15" end, "{bar}", "{own}"))' for _, color, bar, own in jobs)
        with tempfile.NamedTemporaryFile("w", suffix=".lua") as file:
            file.write(code), file.flush()
            said = subprocess.run(["lua", file.name, str(ROOT / "topshelf/plugin/lib/clocktext.luau")], check=True,
                                  capture_output=True, text=True).stdout.splitlines()
        rgb = lambda color: [int(color[i:i + 2], 16) for i in (1, 3, 5)]
        changed = set()
        for (deck, color, bar, own), dot in zip(jobs, said, strict=True):
            self.assertGreater(sum((a - b) ** 2 for a, b in zip(rgb(dot), rgb(bar))) ** .5, 90, (deck, color, bar))
            if dot != color:
                changed.add(deck)
        self.assertIn("business", changed)

    def test_going_back_leaves_the_bar_as_it_was(self):
        for profile in ("cockpit", "hud", "island", "arcade", "neon"):
            size = "large" if profile == "arcade" else "normal"        # the size each one starts with
            back = {"clock_style": "one-line", "clock_size": size, "clock_position": "layout"}
            self.assertEqual(self.made({"profile": profile, **back}), self.made({"profile": profile}), profile)

    def test_a_persons_choice_wins_over_a_decks(self):
        deck = {"clock_form": "WED 12 DEC 10:37"}
        for mine, form, own in (({}, "%^a %-d %^b %H:%M", False), ({"clock_form": "%-I:%M %p"}, "%-I:%M %p", True),
                                ({"clock_format": "12h"}, "%~a %d %~b  %I:%M %p", True)):
            now = self.made(mine, deck, "--clock")
            self.assertEqual((now["form"].replace("%a", "%~a").replace("%b", "%~b"), now["own"]), (form, own))

    def test_there_is_one_clock_among_the_choices(self):
        change = self.generator["clock_choice"]
        for before, key, after in (
                ({"clock_format": "12h", "clock_date": "hide", "clock_form": "10:37 23 DEC"}, "clock_form", {"clock_form": "%H:%M %-d %^b"}),
                ({"clock_format": "12h", "clock_form": "%^a %H:%M"}, "clock_format", {"clock_form": "%^a %-I:%M %p"}),
                ({"clock_date": "hide", "clock_form": "%^a, %-d %H:%M"}, "clock_date", {"clock_form": "%H:%M"}),
                ({"clock_format": "12h"}, "clock_format", {"clock_format": "12h"})):
            change(before, key)
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
