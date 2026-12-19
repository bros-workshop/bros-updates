"""Afterglow command layer: sentence routing, time and place parsing, and bro-afterglow against a fake shell.

Run: tools/testguard run python3 -I afterglow/test/test_afterglow.py
Nothing here runs a `bro` sentence or the real `noctalia`: routing goes through the lingo grammar only, and the
command talks to a fake `noctalia` script (first on PATH) that records its arguments and prints canned JSON.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "afterglow/lib"))
sys.path.insert(0, str(REPO / "lingo/lib"))
import afterglow as ag  # noqa: E402
from lingo import catalog, grammar, verify  # noqa: E402

BIN = REPO / "afterglow/bin/bro-afterglow"

# (sentence, argv it must run). The taught exemplars first, then the old night-light sentences and the quiet alternatives.
ROUTES = [
    ("bro afterglow on", ["afterglow", "on"]),
    ("bro afterglow off", ["afterglow", "off"]),
    ("bro more afterglow", ["afterglow", "warmth", "more"]),
    ("bro less afterglow", ["afterglow", "warmth", "less"]),
    ("bro afterglow all the way", ["afterglow", "warmth", "max"]),
    ("bro set afterglow to 40 percent", ["afterglow", "warmth", "40"]),
    ("bro pause afterglow for an hour", ["afterglow", "pause", "60m"]),
    ("bro afterglow off until tomorrow", ["afterglow", "off"]),
    ("bro afterglow every evening", ["afterglow", "every", "evening", "on"]),
    ("bro afterglow from 9pm to 7am", ["afterglow", "times", "9pm to 7am"]),
    ("bro afterglow at sunset in lisbon", ["afterglow", "place", "lisbon"]),
    ("bro softer afterglow", ["afterglow", "softness", "softer"]),
    ("why is my screen orange", ["afterglow", "why"]),
    ("bro what is afterglow doing", ["afterglow", "status"]),
    # the old night-light sentences now belong to Afterglow
    ("night light on", ["afterglow", "on"]),
    ("turn on the night light", ["afterglow", "on"]),
    ("warmer screen at night", ["afterglow", "on"]),
    ("night light off", ["afterglow", "off"]),
    ("turn off the night light", ["afterglow", "off"]),
    ("no night light", ["afterglow", "off"]),
    # reasonable alternatives
    ("warmer screen", ["afterglow", "warmth", "more"]),
    ("cooler screen", ["afterglow", "warmth", "less"]),
    ("more warm", ["afterglow", "warmth", "more"]),
    ("less warm", ["afterglow", "warmth", "less"]),
    ("no blue light", ["afterglow", "on"]),
    ("flux", ["afterglow", "on"]),
    ("f.lux off", ["afterglow", "off"]),
    ("why is my screen yellow", ["afterglow", "why"]),
    ("why is my screen red", ["afterglow", "why"]),
    ("why is my screen warm", ["afterglow", "why"]),
    ("turn afterglow on", ["afterglow", "on"]),
    ("turn the night light off", ["afterglow", "off"]),
    ("turn off night light", ["afterglow", "off"]),
    ("make it warmer", ["afterglow", "warmth", "more"]),
    ("make it cooler", ["afterglow", "warmth", "less"]),
    ("night light warmer", ["afterglow", "warmth", "more"]),
    ("night light every evening", ["afterglow", "every", "evening", "on"]),
    ("stop the pause", ["afterglow", "resume"]),
    ("afterglow for 2 hours", ["afterglow", "on", "120m"]),
    ("afterglow on for an hour", ["afterglow", "on", "60m"]),
    ("afterglow at set times", ["afterglow", "schedule", "evening"]),
    ("afterglow by the clock", ["afterglow", "schedule", "evening"]),
    ("bro afterglow at sunset in portland oregon", ["afterglow", "place", "portland oregon"]),
    # the deck settings stay reachable in deck wording
    ("bro this deck turns afterglow off", ["deck", "set", "noctalia.nightlight", "off"]),
    ("true colors for this deck", ["deck", "set", "noctalia.nightlight", "off"]),
    ("true colors at night", ["deck", "set", "noctalia.nightlight", "off"]),
    ("leave afterglow alone for this deck", ["deck", "set", "noctalia.nightlight", "keep"]),
    ("this deck turns afterglow on", ["deck", "set", "noctalia.nightlight", "on"]),
]


class Routing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog.load(use_cache=False)

    def test_sentences_route_to_the_expected_subcommand(self):
        for sentence, argv in ROUTES:
            with self.subTest(sentence):
                matches, status = grammar.resolve(sentence, self.cat)
                self.assertEqual(status, "ok", sentence)
                self.assertEqual(matches[0].argv, argv)

    def test_no_taught_word_is_hyphenated_or_underscored(self):
        for it in self.cat.of_kind("phrase"):
            if it.get("run", "").startswith("afterglow"):
                for pattern in it["say"][:1]:
                    self.assertNotRegex(pattern, r"[-_]")
        for it in self.cat.of_kind("command"):
            if it["path"].split()[0] == "afterglow":
                self.assertNotRegex(it.get("usage", ""), r"\w[-_]\w")
                for ex in it.get("examples", []):
                    self.assertNotRegex(ex[0], r"\w[-_]\w")

    def test_the_catalog_check_has_nothing_to_say_about_afterglow(self):
        problems = [p for p in verify.check(self.cat) if "afterglow" in p.lower()]
        self.assertEqual(problems, [])

    def test_every_command_card_names_an_action_and_a_way_back(self):
        for it in self.cat.of_kind("command"):
            if it["path"].startswith("afterglow ") and it["safety"] != "read":
                self.assertRegex(it["action"], r"^screen\.afterglow\.[a-z_]+$")
                self.assertTrue(it["undo"])
        names = {it["path"].split()[-1] for it in self.cat.of_kind("command") if it["path"].startswith("afterglow ")}
        self.assertEqual(names, set(ag.SUBCOMMANDS))


class Times(unittest.TestCase):
    def test_evening_times(self):
        for text, want in [("9pm", "21:00"), ("9 pm", "21:00"), ("21:00", "21:00"), ("9", "21:00"), ("9:30pm", "21:30"),
                           ("8:15", "20:15"), ("12am", "00:00"), ("12pm", "12:00"), ("midnight", "00:00"), ("0:00", "00:00")]:
            self.assertEqual(ag.parse_time(text, "evening"), want, text)

    def test_morning_times(self):
        for text, want in [("7am", "07:00"), ("07:00", "07:00"), ("7", "07:00"), ("6:45am", "06:45"), ("noon", "12:00")]:
            self.assertEqual(ag.parse_time(text, "morning"), want, text)

    def test_bad_times(self):
        for text in ("25:00", "9:75", "13pm", "tea time", ""):
            with self.assertRaises(ag.Stop):
                ag.parse_time(text)

    def test_two_times_from_words(self):
        for words in (["9pm to 7am"], ["from", "9pm", "to", "7am"], ["9", "pm", "7", "am"], ["21 00 to 07 00"]):
            first, second = ag.split_times(words)
            self.assertEqual((ag.parse_time(first, "evening"), ag.parse_time(second, "morning")), ("21:00", "07:00"), words)

    def test_minutes(self):
        for words, want in [(["60m"], "60"), (["an hour"], "60"), (["1h"], "60"), (["90"], "90"), (["30", "minutes"], "30"),
                            (["1.5h"], "90"), (["30s"], "1")]:
            self.assertEqual(ag.minutes(words), want, words)


class TwelveHour(unittest.TestCase):
    def test_clock_and_hhmm(self):
        import datetime
        for h, m, want in [(21, 0, "9 pm"), (21, 30, "9:30 pm"), (7, 0, "7 am"), (0, 5, "12:05 am"), (12, 0, "12 pm")]:
            self.assertEqual(ag.clock(datetime.datetime(2026, 12, 13, h, m).timestamp()), want)
            self.assertEqual(ag.hhmm(f"{h:02d}:{m:02d}"), want)

    def test_settings_line_wording(self):
        line = ag.settings_line(dict(BASE, **STATES["waiting"]))
        self.assertIn("softness follows warmth", line)
        self.assertIn("8 pm to 7 am", line)
        self.assertIn("2400 K", line)


class Places(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = ag.load_places()

    def test_list_is_small_and_clean(self):
        self.assertTrue(1000 <= len(self.rows) <= 2000)
        self.assertLess((REPO / "afterglow/data/places.tsv").stat().st_size, 120_000)
        for r in self.rows:
            self.assertTrue(-90 <= r["lat"] <= 90 and -180 <= r["lon"] <= 180)

    def test_exact(self):
        kind, r = ag.lookup("Lisbon", self.rows)
        self.assertEqual((kind, r["country"]), ("ok", "Portugal"))
        self.assertAlmostEqual(r["lat"], 38.7, delta=0.2)

    def test_accent_and_case_insensitive(self):
        for q in ("sao paulo", "SÃO PAULO", "São Paulo", "sao  paulo"):
            self.assertEqual(ag.lookup(q, self.rows)[0], "ok", q)
        self.assertEqual(ag.lookup("zurich", self.rows)[0], "ok")
        self.assertEqual(ag.lookup("ZÜRICH", self.rows)[0], "ok")

    def test_qualified_names(self):
        kind, r = ag.lookup("portland oregon", self.rows)
        self.assertEqual((kind, r["region"]), ("ok", "Oregon"))
        self.assertEqual(ag.lookup("Portland, Oregon", self.rows)[0], "ok")
        self.assertEqual(ag.lookup("portland usa", self.rows)[0], "ok")

    def test_ambiguous_lists_matches_and_asks_for_the_country(self):
        kind, found = ag.lookup("valencia", self.rows)
        self.assertEqual(kind, "ambiguous")
        self.assertGreaterEqual(len(found), 2)
        with self.assertRaises(ag.Stop) as caught:
            ag.pick_place(["valencia"])
        text = str(caught.exception)
        self.assertIn("More than one place", text)
        self.assertIn("Venezuela", text)
        self.assertIn("Add the country", text)
        self.assertEqual(ag.lookup("valencia venezuela", self.rows)[0], "ok")

    def test_unknown_and_coordinates(self):
        self.assertEqual(ag.lookup("atlantis", self.rows)[0], "none")
        self.assertEqual(ag.pick_place(["38.7", "-9.1"]), ("", 38.7, -9.1))
        with self.assertRaises(ag.Stop):
            ag.pick_place(["95", "10"])


# ------------------------------------------------------------------------------------------------ the fake shell
FAKE = r"""#!/bin/bash
# fake noctalia for tests: log argv, answer from $FAKE_DIR/answer (canned) or fail like an old shell
printf '%s\n' "$*" >> "$FAKE_DIR/argv.log"
[ "$1" = msg ] || exit 2
case "$2" in
    config-set) [ -f "$FAKE_DIR/old" ] && { echo "unknown command" >&2; exit 1; }; exit 0 ;;
    afterglow-*) [ -f "$FAKE_DIR/old" ] && { echo "unknown command: $2" >&2; exit 1; }
                 [ -f "$FAKE_DIR/silent" ] && exit 1
                 if [ "$2" = afterglow-status ] && [ -f "$FAKE_DIR/later" ]; then
                     cat "$FAKE_DIR/later"
                 else
                     cat "$FAKE_DIR/answer"
                 fi ;;
    *) exit 2 ;;
esac
"""

NEXT_CHANGE = int(time.time()) + 3 * 3600
BASE = {"warmth": 60, "kelvin": 2400, "light": 0.8, "softness": 50, "softness_matched": True, "every_evening": True,
        "schedule": "evening", "evening": "20:00", "morning": "07:00", "override": {"mode": "", "until": 0},
        "next_change": NEXT_CHANGE, "held_by": "", "place": "", "warm_end": "soft", "outputs": []}
STATES = {
    "off": {"state": "off", "text": "Afterglow is off.", "every_evening": False, "warmth": 30, "kelvin": 4700},
    "waiting": {"state": "waiting", "text": "Afterglow comes on at 8 pm every evening."},
    "warming": {"state": "warming", "text": "Afterglow is on at 60 percent until 7 am."},
    "paused": {"state": "paused", "text": "Afterglow is paused until 9:30 pm."},
    "held": {"state": "held", "text": "Afterglow is held off while you ride Business, which needs true colors.", "held_by": "Business"},
    "no_place": {"state": "no_place", "schedule": "sun",
                 "text": "Choose a city for sunset times. Try bro afterglow place Lisbon. This works offline."},
    "unsupported": {"state": "unsupported", "text": "BrOS cannot change the screen's color right now."},
    "refused": {"state": "refused", "text": "Afterglow couldn't adjust a display. Another app, like wlsunset, gammastep or hyprsunset, may be using it."},
}


class FakeShell(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="afterglow-test-"))
        self.made = [self.dir]
        fake = self.dir / "bin/noctalia"
        fake.parent.mkdir()
        fake.write_text(FAKE)
        fake.chmod(0o755)

    def tearDown(self):
        shutil.rmtree(self.dir)  # exactly the folder this test made

    def say(self, state, *args, env_extra=None):
        answer = dict(BASE, **STATES[state]) if state else None
        if answer is not None:
            (self.dir / "answer").write_text(json.dumps(answer))
        env = {"PATH": f"{self.dir / 'bin'}:/usr/bin:/bin", "FAKE_DIR": str(self.dir), "HYPRBRO_ROOT": str(REPO),
               "HOME": os.environ["HOME"], "LANG": "C.UTF-8"}
        env.update(env_extra or {})
        (self.dir / "argv.log").write_text("")
        r = subprocess.run([str(BIN), *args], env=env, capture_output=True, text=True, timeout=30)
        calls = [line for line in (self.dir / "argv.log").read_text().splitlines() if line]
        return r.returncode, r.stdout.strip(), r.stderr.strip(), calls

    def test_every_state_prints_the_shells_sentence(self):
        for state, spec in STATES.items():
            with self.subTest(state):
                code, out, err, calls = self.say(state, "status")
                self.assertEqual(code, 0, err)
                self.assertEqual(out.splitlines()[0], spec["text"])
                self.assertEqual(calls, ["msg afterglow-status"])

    def test_display_handshake_does_not_repeat_the_action(self):
        (self.dir / "answer").write_text(json.dumps(dict(STATES["warming"], pending=True)))
        for verdict, expected in [("refused", 1), ("warming", 0)]:
            (self.dir / "later").write_text(json.dumps(STATES[verdict]))
            code, out, err, calls = self.say(None, "on")
            self.assertEqual(code, expected, err)
            self.assertEqual(calls, ["msg afterglow-on", "msg afterglow-status"])
            self.assertEqual(out.splitlines()[0], STATES[verdict]["text"])
        (self.dir / "later").unlink()
        code, out, err, calls = self.say(None, "on")
        self.assertEqual(code, 69)
        self.assertIn("hasn't answered", err)
        self.assertEqual(calls, ["msg afterglow-on"] + ["msg afterglow-status"] * 4)
        self.assertNotIn("Afterglow is on", out)

    def test_on_exit_codes_by_state(self):
        want = {"off": 0, "waiting": 0, "warming": 0, "paused": 0, "held": 1, "no_place": 0, "unsupported": 1, "refused": 1}
        for state, code_want in want.items():
            with self.subTest(state):
                code, out, err, calls = self.say(state, "on")
                self.assertEqual(code, code_want)
                self.assertEqual(out.splitlines()[0], STATES[state]["text"])
                self.assertEqual(calls, ["msg afterglow-on"])
        _, out, _, _ = self.say("warming", "on")
        self.assertIn("Say bro less afterglow to make it cooler.", out)
        _, out, _, _ = self.say("no_place", "on")
        self.assertEqual(out.splitlines()[-1], "Say your city, like: bro afterglow at sunset in lisbon.")
        _, out, _, _ = self.say("refused", "on")
        self.assertEqual(out.splitlines()[-1], "If another app changes screen colors, close it. Afterglow retries once a minute.")
        _, out, _, _ = self.say("unsupported", "on")
        self.assertEqual(out.splitlines()[-1], "Log out and back in to the BrOS desktop, then say bro afterglow on.")

    def test_verbs_sent_to_the_shell(self):
        cases = [
            (["off"], "msg afterglow-off"), (["on", "2", "hours"], "msg afterglow-on 120"), (["on", "90m"], "msg afterglow-on 90"), (["always", "on"], "msg afterglow-always-on"),
            (["pause"], "msg afterglow-pause 60"), (["pause", "30m"], "msg afterglow-pause 30"),
            (["pause", "an", "hour"], "msg afterglow-pause 60"), (["resume"], "msg afterglow-resume"),
            (["warmth", "more"], "msg afterglow-warmth +10"), (["warmth", "less"], "msg afterglow-warmth -10"),
            (["warmth", "all", "the", "way"], "msg afterglow-warmth 100"), (["warmth", "max"], "msg afterglow-warmth 100"),
            (["warmth", "40"], "msg afterglow-warmth 40"), (["warmth", "40%"], "msg afterglow-warmth 40"),
            (["softness", "matched"], "msg afterglow-softness matched"), (["softness", "30"], "msg afterglow-softness 30"),
            (["every", "evening", "on"], "msg afterglow-every-evening on"), (["every", "evening", "off"], "msg afterglow-every-evening off"),
            (["schedule", "sun"], "msg afterglow-schedule sun"),
            (["times", "9pm", "7am"], "msg afterglow-times 21:00 07:00"), (["times", "9pm to 7am"], "msg afterglow-times 21:00 07:00"),
            (["times", "from", "21:00", "to", "6:30am"], "msg afterglow-times 21:00 06:30"),
        ]
        for args, call in cases:
            with self.subTest(args):
                code, out, err, calls = self.say("waiting", *args)
                self.assertEqual((code, calls), (0, [call]), err)
                self.assertTrue(out)

    def test_softer_steps_from_the_current_softness(self):
        _, _, _, calls = self.say("waiting", "softness", "softer")
        self.assertEqual(calls, ["msg afterglow-status", "msg afterglow-softness 70"])
        _, _, _, calls = self.say("waiting", "softness", "less", "soft")
        self.assertEqual(calls, ["msg afterglow-status", "msg afterglow-softness 30"])

    def test_why_when_warming(self):
        code, out, err, _ = self.say("warming", "why")
        self.assertEqual(code, 0, err)
        until = ag.clock(NEXT_CHANGE)
        self.assertRegex(until, r"^\d{1,2}(:\d{2})? (am|pm)$")
        self.assertNotIn("K)", out)
        self.assertEqual(out, f"Your screen is warm because Afterglow is on at 60 percent until {until}. "
                              "Say bro afterglow off to turn it off now.")

    def test_why_when_not_warming(self):
        for state in ("off", "waiting", "paused", "held", "no_place", "unsupported", "refused"):
            with self.subTest(state):
                code, out, _, _ = self.say(state, "why")
                self.assertEqual(code, 0)
                self.assertTrue(out.startswith("Afterglow is not what is coloring your screen."))
                self.assertIn(STATES[state]["text"], out)
                self.assertNotIn("Your screen is warm because", out)

    def test_shell_place_label_keeps_coordinates_private(self):
        info = {"place": {"source": "network", "latitude": 52.52, "longitude": 13.405},
                "every_evening": True, "schedule": "sun"}
        self.assertEqual(ag.place_label(info), "your network location")
        self.assertNotIn("52.52", ag.settings_line(info))
        info["place"] = {"source": "saved", "name": "private address"}
        self.assertEqual(ag.place_label(info), "your saved location")
        info["place"] = {"source": "settings", "name": "Lisbon"}
        self.assertIn("sunset in Lisbon", ag.settings_line(info))
        self.assertEqual(ag.place_label({"place": {"source": "none", "name": ""}}), "")

    def test_place_saves_name_and_coordinates_together(self):
        code, out, err, calls = self.say("waiting", "place", "Lisbon")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("msg afterglow-place "))
        place = json.loads(calls[0].split(" ", 2)[2])
        self.assertEqual(set(place), {"name", "latitude", "longitude"})
        self.assertEqual(place["name"], "Lisbon, Portugal")
        self.assertTrue(38 < place["latitude"] < 39 and -10 < place["longitude"] < -9)
        self.assertIn("Afterglow now uses sunset times for Lisbon, Portugal.", out)

    def test_evening_hours_confirm_the_times_and_leave_the_schedule_off(self):
        code, out, _, calls = self.say("off", "times", "9pm", "7am")
        self.assertEqual(code, 0)
        self.assertIn("9 pm to 7 am", out)
        self.assertIn("bro afterglow every evening", out)
        self.assertEqual(calls, ["msg afterglow-times 21:00 07:00"])

    def test_place_confirms_the_city_with_the_schedule_off(self):
        code, out, _, _ = self.say("off", "place", "Lisbon")
        self.assertEqual(code, 0)
        self.assertIn("Lisbon, Portugal", out)
        self.assertIn("bro afterglow every evening", out)
        self.assertNotIn("Afterglow is off.", out)

    def test_place_by_coordinates_and_with_a_country(self):
        _, out, _, calls = self.say("waiting", "place", "38.7", "-9.1")
        self.assertEqual(json.loads(calls[0].split(" ", 2)[2]), {"name": "", "latitude": 38.7, "longitude": -9.1})
        self.assertNotIn("38.7", out)
        _, _, _, calls = self.say("waiting", "place", "portland", "oregon")
        self.assertEqual(json.loads(calls[0].split(" ", 2)[2])["name"], "Portland, Oregon, United States")

    def test_ambiguous_or_unknown_place_writes_nothing(self):
        for query in (["valencia"], ["atlantis"]):
            with self.subTest(query):
                code, out, err, calls = self.say("waiting", "place", *query)
                self.assertEqual((code, out, calls), (1, "", []))
                self.assertTrue(err)

    def test_old_shell_and_silent_shell(self):
        (self.dir / "old").write_text("")
        code, out, err, _ = self.say("waiting", "on")
        self.assertEqual((code, out), (69, ""))
        self.assertIn("sign out", err)
        self.assertNotIn("bro update", err)
        (self.dir / "old").unlink()
        (self.dir / "silent").write_text("")
        code, out, err, _ = self.say("waiting", "on")
        self.assertEqual((code, out), (69, ""))
        self.assertIn("Log out and back in, then try again.", err)

    def test_no_shell_at_all(self):
        code, out, err, calls = self.say("waiting", "status", env_extra={"PATH": "/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1"})
        self.assertEqual((code, out, calls), (69, "", []))
        self.assertIn("not answering", err)

    def test_a_sandbox_never_reaches_a_real_shell_by_accident(self):
        # HYPRBRO_NO_LIVE=1 without HYPRBRO_NOCTALIA: the fake is on PATH but must not be called
        code, _, _, calls = self.say("waiting", "status", env_extra={"HYPRBRO_NO_LIVE": "1"})
        self.assertEqual((code, calls), (69, []))
        code, _, _, calls = self.say("waiting", "status", env_extra={"HYPRBRO_NO_LIVE": "1",
                                                                  "HYPRBRO_NOCTALIA": str(self.dir / "bin/noctalia")})
        self.assertEqual((code, calls), (0, ["msg afterglow-status"]))

    def test_bad_words_exit_64_without_calling_the_shell(self):
        for args in (["warmth", "lots"], ["warmth", "140"], ["times", "9pm"], ["pause", "soon"], ["schedule", "never"],
                     ["dance"]):
            with self.subTest(args):
                code, out, err, calls = self.say("waiting", *args)
                self.assertEqual((code, out, calls), (64, "", []))
                self.assertTrue(err)


if __name__ == "__main__":
    unittest.main(verbosity=1)
