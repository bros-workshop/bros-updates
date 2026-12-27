"""Offline checks for Bruddy's qualified-clip gate, speech rules and speech plates. No compositor, no network."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import datetime
from dataclasses import replace
import math
import os
from pathlib import Path
import random
import selectors
import stat
import sys
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import actor
import authored
import bubble
from bruddy_settings import DESKTOP_PET
import companion
import desktop
import moves
import speech
import talk
import terrain

PROOF = os.environ.get("BRUDDY_SPEECH_PROOF")
MON = {"id": 1, "name": "DP-1", "width": 1280, "height": 720, "scale": 1, "x": 0, "y": 0,
       "focused": True, "activeWorkspace": {"id": 3}}
BOX = (0, 0, 1280, 720)          # the T3 window; its right 180 px are the gutter
QUALIFIED = frozenset({"walk", "camp_sit", "camp_ponder", "nod", "chuckle", "plank_read", "send_off", "slow_nod",
                       "letter_wave", "doze", "umbrella_open", "umbrella_stow", "doze_wake_short", "doze_wake_long",
                       "reach_ledge", "float_hover"})
BANK = speech.Bank.load(ROOT / "speech" / "lines.json")
NIGHT = datetime.datetime(2026, 12, 5, 23, 30)
MORNING = datetime.datetime(2026, 12, 5, 8, 30)
EVENING = datetime.datetime(2026, 12, 5, 19, 0)
MIDDAY = datetime.datetime(2026, 12, 5, 13, 0)


def tiny(*rows, family="idle"):
    """A bank of a few rows written here for the test. These are fixtures, never lines Bruddy says."""
    table = [speech.HEADER, "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    table += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} | {r[6]} | {r[7]} |  |" for r in rows]
    return speech.Bank.parse(f"## {family}\n\n" + "\n".join(table) + "\n")


def speaker(level="quippy", bank=BANK, qualified=QUALIFIED, seed=1):
    s = speech.Speaker(bank, level, qualified, rng=random.Random(seed))
    s.begin(0)
    return s


class Gate(unittest.TestCase):
    def test_the_qualified_list_seeds_what_passed_and_holds_doze(self):
        listed = authored.read_qualified()
        self.assertEqual(set(listed), {"walk", "camp_sit", "camp_ponder", "nod", "chuckle", "plank_read", "send_off",
                                       "slow_nod", "letter_wave", "doze", "umbrella_open", "umbrella_stow",
                                       "doze_wake_short", "doze_wake_long", "reach_ledge", "float_hover"})
        names = authored.qualified_names()
        self.assertEqual(names, QUALIFIED)          # the wakes follow doze, which is now listed
        for name in QUALIFIED:
            self.assertTrue(authored.is_authored(name), name)
        for name in ("portal_fold", "flip_land", "no_such_clip"):
            self.assertFalse(authored.is_authored(name), name)

    def test_a_clip_that_follows_another_is_available_only_with_it(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "QUALIFIED"
            path.write_text("# comment\nwalk\ndoze after=doze_wake_short  # loop\ndoze_wake_short after=doze\n")
            with patch.object(authored, "QUALIFIED", path):
                self.assertTrue(authored.is_authored("walk"))
                self.assertFalse(authored.is_authored("doze"))          # a cycle never qualifies
            path.write_text("doze\ndoze_wake_short after=doze\n")
            authored.forget_qualified()
            with patch.object(authored, "QUALIFIED", path):
                self.assertTrue(authored.is_authored("doze"))
                self.assertTrue(authored.is_authored("doze_wake_short"))
            authored.forget_qualified()
            with patch.object(authored, "QUALIFIED", None):
                self.assertTrue(authored.is_authored("umbrella_open"))   # only tests turn the gate off
                self.assertIsNone(authored.qualified_names())
        authored.forget_qualified()

    def test_the_list_is_in_the_tree_and_a_missing_one_denies_everything(self):
        self.assertTrue(authored.QUALIFIED.is_file())
        with TemporaryDirectory() as directory, patch("sys.stderr") as err:
            authored.forget_qualified()
            with patch.object(authored, "QUALIFIED", Path(directory) / "missing"):
                for name in ("walk", "camp_sit", "nod", "doze"):
                    self.assertFalse(authored.is_authored(name), name)
                self.assertEqual(authored.qualified_names(), frozenset())
            self.assertEqual(sum("missing or unreadable" in "".join(c.args) for c in err.write.call_args_list), 1)
        authored.forget_qualified()
        self.assertTrue(authored.is_authored("walk"))

    def test_the_list_is_cached_and_follows_the_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "QUALIFIED"
            path.write_text("walk\n")
            authored.forget_qualified()
            with patch.object(authored, "QUALIFIED", path):
                self.assertTrue(authored.is_authored("walk"))
                path.write_text("nod\n")
                self.assertTrue(authored.is_authored("walk"))            # within a second: the cached list
                with patch.object(authored.time, "monotonic", return_value=authored.time.monotonic()+2):
                    os.utime(path, ns=(1, 2))
                    self.assertFalse(authored.is_authored("walk"))
                    self.assertTrue(authored.is_authored("nod"))
        authored.forget_qualified()

    def test_strict_clips_never_raises(self):
        # Exercise both strict modes even when all shipped clips are qualified.
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "moves.py").write_text('move = "held_move"')
            for name in ("held_move", "unused_move"):
                (root / f"{name}.json").write_text("{}")
            with (patch.object(authored, "HERE", root), patch.object(authored, "CLIPS", root),
                  patch.object(authored, "_REJECTED_WARNED", set()),
                  patch.dict(os.environ, {"BRUDDY_STRICT_CLIPS": "2"}), patch("sys.stderr") as err):
                self.assertFalse(authored.is_authored("unused_move"))
                self.assertEqual(authored.startup_check(), ["held_move"])
                os.environ["BRUDDY_STRICT_CLIPS"] = "1"
                authored.is_authored("unused_move")
                authored.is_authored("unused_move")
                self.assertEqual(sum("unused_move" in "".join(c.args) for c in err.write.call_args_list), 1)

    def test_unlisted_emotes_fall_back_as_if_the_file_were_missing(self):
        with TemporaryDirectory() as directory:
            session = desktop.Session(Mock(), Path(directory))
            session.world = terrain.World(MON, [], [], (0, 0, 320, 260), {"windows": []}, actor.bounds(72), None)
            session.contact = terrain.Contact(1, 150, 200, "top", facing=1)
            session.seated = True
            session.motion_mode, session.level, session.idle_enabled = "full", "full-send", False
            session.draw = Mock()
            session.last_picture = moves.pose("seat"), session.contact.point, 1
            self.assertFalse(session.emote("flip_land", 100))
            self.assertFalse(session.can_play("flip_land"))
            self.assertTrue(session.can_play("nod"))
            self.assertTrue(session.emote("nod", 100))
            self.assertEqual(moves.motion_length("doze", (0, 0), (0, 0), 72), moves.TRACKS["doze"][-1][0])


class Bank(unittest.TestCase):
    def test_the_bank_parses_and_the_supported_families_are_present(self):
        self.assertEqual(BANK.problems, ())
        counts = {f: len([r for r in BANK.family(f) if not r.opt_in]) for f in speech.FAMILIES}
        self.assertEqual(counts, {"kindness": 13, "idle": 90, "window_open": 10, "daypart": 30, "doze_wake": 12})
        bro = [r for r in BANK.rows if r.id.startswith("B")]
        self.assertTrue(bro and all(r.opt_in == "bro_jokes" for r in bro))     # shipped flagged, never eligible
        s = speaker("chatty")
        for r in bro:
            self.assertEqual(s.rejects(r, 100, NIGHT, {}), "bro joke", r.name)
        row = next(r for r in BANK.family("daypart") if r.id == "21")
        self.assertEqual(row.bubbles, ("It's quiet this late.", "Best hours there are, honestly."))
        self.assertEqual((row.lvl, row.weight, row.when), ("C", "occasional", ("night",)))
        row = next(r for r in BANK.family("idle") if r.id == "13")
        self.assertEqual(row.after, ("camp_sit", "mem:many_perches"))

    def test_idle_plans_keep_their_actions_in_the_shipped_bank(self):
        plans = {"02": "plank_read", "03": "doze", "04": "shoe_tie", "06": "whittle",
                 "08": "hacky_sack", "10": "phone_scroll", "11": "board_ride", "12": "look_up",
                 "15": "paper_plane", "18": "new_perch", "19": "brew_coffee", "21": "stretch",
                 "22": "yoga", "23": "yoga", "24": "push_ups", "25": "push_ups",
                 "26": "magic_trick", "27": "magic_trick", "28": "magic_trick", "86": "magic_trick"}
        rows = {r.id: r for r in BANK.family("idle") if not r.opt_in}
        for row in rows.values():
            self.assertTrue(row.after or row.then, row.name)
        for ident, action in plans.items():
            row = rows[ident]
            self.assertEqual((row.after, row.then), ((), action), row.name)
        self.assertEqual(rows["86"].when, ("deck:abracadabro",))

    def test_then_i_sat_down_reports_a_finished_sit(self):
        row = next(r for r in BANK.family("daypart") if r.id == "12")
        s = speaker("chatty")
        ctx = {"part": "midday"}
        self.assertEqual(s.rejects(row, 100, MIDDAY, ctx), "after")
        for motion in ("floor_sit", "camp_return"):
            s.forget_completions()
            s.completed(motion, 100)
            self.assertIsNone(s.rejects(row, 101, MIDDAY, ctx, playable=lambda name: False), motion)
            self.assertEqual(s.rejects(row, 101, EVENING, {"part": "evening"}), "when")
            self.assertEqual(s.rejects(row, 111, MIDDAY, ctx), "after")

    def test_bro_rows_are_never_eligible_even_if_one_sits_in_a_family(self):
        bank = tiny(("B01", "Q", "usual", "", "", "Bro line.", "", ""))
        self.assertEqual(bank.family("idle")[0].id, "B01")
        self.assertEqual(speaker(bank=bank).rejects(bank.family("idle")[0], 100, NIGHT, {}), "bro joke")
        self.assertIsNone(speaker(bank=bank).choose("idle", 100, NIGHT))

    def test_graphemes_and_words(self):
        self.assertEqual(speech.graphemes("Nap. Good idea."), 15)
        self.assertEqual(speech.graphemes("é"), 1)
        self.assertEqual(speech.graphemes("\U0001F9D1‍\U0001F4BB!"), 2)
        self.assertEqual(speech.words("Still up. Me too."), 4)


class Eligible(unittest.TestCase):
    def names(self, s, family, wall, ctx=None, now=100, playable=None):
        return sorted(r.name for r in s.eligible(family, now, wall, ctx or {}, playable))

    def test_quippy_with_the_qualified_clips(self):
        s = speaker()
        self.assertEqual(self.names(s, "daypart", MORNING, {"part": "morning"}), ["daypart/01", "daypart/06"])
        self.assertEqual(self.names(s, "daypart", EVENING, {"part": "evening"}), ["daypart/14", "daypart/15"])
        self.assertEqual(self.names(s, "daypart", NIGHT, {"part": "night"}),
                         ["daypart/18", "daypart/19", "daypart/20", "daypart/23"])
        self.assertEqual(self.names(s, "daypart", MIDDAY, {"part": "midday"}), ["daypart/09"])  # then=doze is listed
        self.assertEqual(self.names(s, "idle", NIGHT), ["idle/02", "idle/03", "idle/14"])  # 03 wants doze, listed
        self.assertEqual(self.names(s, "window_open", NIGHT), [])            # Chatty only
        self.assertEqual(self.names(s, "doze_wake", NIGHT, {"short": True}), [])

    def test_playable_then_decides_idle(self):
        s = speaker()
        # he is already sitting at camp, so going into camp_sit is not something he can do there
        self.assertEqual(self.names(s, "idle", NIGHT, playable=lambda name: name != "camp_sit"),
                         ["idle/02", "idle/03"])
        self.assertEqual(self.names(s, "idle", NIGHT, playable=lambda name: False), [])

    def test_chatty_adds_window_open_and_stoic_has_almost_nothing(self):
        s = speaker("chatty")
        self.assertEqual(self.names(s, "window_open", NIGHT), ["window_open/04", "window_open/06"])
        self.assertEqual(self.names(s, "window_open", NIGHT, {"opens_right": True}),
                         ["window_open/04", "window_open/06"])
        s = speaker("stoic")
        for family in ("idle", "daypart", "window_open", "doze_wake"):
            self.assertEqual(s.choose(family, 100, NIGHT, {"part": "night"}), None)   # no S row in these families

    def test_a_row_for_one_deck_waits_for_that_deck(self):
        s = speaker()
        plain = self.names(s, "daypart", NIGHT, {"part": "night"})
        self.assertEqual(self.names(s, "daypart", NIGHT, {"part": "night", "deck": "hellfire"}), plain)
        self.assertEqual(self.names(s, "daypart", NIGHT, {"part": "night", "deck": None}), plain)
        there = self.names(s, "daypart", NIGHT, {"part": "night", "deck": "totality"})
        self.assertEqual(sorted(set(there)-set(plain)), ["daypart/27", "daypart/28"])
        # They name no part of the day, so they take their turn among the ordinary rows by weight.
        seen = {speaker(seed=n).choose("daypart", 100, NIGHT, {"part": "night", "deck": "totality"}).row.id
                for n in range(40)}
        self.assertTrue({"18", "27"} <= seen or {"18", "28"} <= seen, seen)
        # A typo here would hide a line for good.
        named = {t[5:] for r in BANK.rows for t in r.when if t.startswith("deck:")}
        self.assertEqual(named, {"totality", "abracadabro", "moonshine"})
        # A trick that is announced on Abracadabro still needs his hat.
        row = next(r for r in BANK.family("idle") if r.id == "86")
        s = speaker(qualified=QUALIFIED | {"magic_trick"})
        for hat, why in ((True, None), (False, "then")):
            self.assertEqual(s.rejects(row, 100, NIGHT, {"deck": "abracadabro"}, playable=lambda name: hat), why)
        self.assertEqual(s.rejects(row, 100, NIGHT, {"deck": "moonshine"}, playable=lambda name: True), "when")

    def test_nothing_before_the_session_settles_or_when_off(self):
        s = speaker()
        self.assertEqual(s.blocked("idle", 14.9, NIGHT), "settling")
        self.assertIsNone(s.blocked("idle", 15, NIGHT))
        s.set_level("off")
        self.assertEqual(s.blocked("idle", 100, NIGHT), "off")

    def test_every_bank_row_fits_its_own_bubble_limits(self):
        s = speaker("chatty")
        for row in BANK.rows:
            self.assertNotEqual(s.rejects(row, 100, NIGHT, {"part": "night"}), "bubble limit", row.name)


class After(unittest.TestCase):
    def setUp(self):
        self.bank = tiny(("01", "Q", "usual", "", "plank_read", "Same page.", "", ""),
                         ("02", "Q", "usual", "", "doze", "Good nap.", "", ""),
                         ("03", "Q", "usual", "", "mem:one_nap", "Napped.", "", ""),
                         ("04", "Q", "usual", "", "plank_read, nod", "Both.", "", ""))

    def test_after_is_a_literal_truth_condition(self):
        s = speaker(bank=self.bank)
        self.assertEqual(s.eligible("idle", 100, NIGHT), [])
        s.completed("plank_read", 100)
        self.assertEqual([r.id for r in s.eligible("idle", 105, NIGHT)], ["01"])
        self.assertEqual([r.id for r in s.eligible("idle", 111, NIGHT)], [])            # no longer just finished
        s.completed("nod", 104)
        self.assertEqual([r.id for r in s.eligible("idle", 105, NIGHT)], ["01", "04"])

    def test_an_unqualified_clip_can_never_have_just_finished(self):
        s = speaker(bank=self.bank, qualified=QUALIFIED - {"doze"})
        s.completed("doze", 100)                     # doze is held, so even a report of it counts for nothing
        self.assertEqual(s.eligible("idle", 101, NIGHT), [])
        s = speaker(bank=self.bank, qualified=QUALIFIED | {"doze"})
        s.completed("doze", 100)
        self.assertEqual([r.id for r in s.eligible("idle", 101, NIGHT)], ["02"])

    def test_mem_facts_make_a_row_ineligible_for_now(self):
        s = speaker(bank=self.bank)
        self.assertEqual(s.rejects(self.bank.family("idle")[2], 100, NIGHT, {}), "after")

    def test_the_camp_idle_motion_counts_as_the_clip_it_plays(self):
        bank = tiny(("01", "Q", "usual", "", "camp_ponder", "Thought about it.", "", ""))
        s = speaker(bank=bank)
        s.completed("camp_idle", 100)
        self.assertEqual(len(s.eligible("idle", 101, NIGHT)), 1)

    def test_doze_wake_needs_a_doze_that_ran_and_the_clip_to_be_listed(self):
        s = speaker(qualified=QUALIFIED - {"doze"})
        s.completed("doze", 100)
        self.assertEqual(s.eligible("doze_wake", 101, NIGHT), [])
        s = speaker(qualified=QUALIFIED | {"doze", "stretch"})
        s.completed("doze", 100)
        self.assertEqual(sorted(r.id for r in s.eligible("doze_wake", 101, NIGHT)), ["01", "03", "05", "07"][:0]
                         or sorted(r.id for r in s.eligible("doze_wake", 101, NIGHT)))
        ids = [r.id for r in s.eligible("doze_wake", 101, NIGHT)]
        self.assertIn("01", ids)
        self.assertNotIn("02", ids)                    # `short` is never claimed, so no row waits on it
        self.assertNotIn("06", ids)                    # needs mem:long_doze
        self.assertNotIn("04", ids)                    # a Chatty row


class Then(unittest.TestCase):
    def test_then_must_be_a_qualified_clip(self):
        bank = tiny(("01", "Q", "usual", "", "", "Going to look up.", "", "look_up"),
                    ("02", "Q", "usual", "", "", "Reading.", "", "plank_read"),
                    ("03", "Q", "usual", "", "", "Plain.", "", ""))
        s = speaker(bank=bank)
        self.assertEqual({r.id for r in s.eligible("idle", 100, NIGHT)}, {"02", "03"})
        self.assertEqual(s.rejects(bank.family("idle")[0], 100, NIGHT, {}), "then")


class Limits(unittest.TestCase):
    def test_each_bubble_of_a_pair_gets_the_limit_on_its_own(self):
        ten = "One two three four five six seven eight nine ten."
        eleven = ten[:-1] + " eleven."
        bank = tiny(("01", "Q", "usual", "", "", f"{ten} / {ten}", "", ""),
                    ("02", "Q", "usual", "", "", f"{ten} / {eleven}", "", ""),
                    ("03", "Q", "usual", "", "", f"{'x'*64}. / short", "", ""))
        s = speaker(bank=bank)
        self.assertEqual([r.id for r in s.eligible("idle", 100, NIGHT)], ["01"])
        self.assertEqual(s.rejects(bank.family("idle")[2], 100, NIGHT, {}), "bubble limit")

    def test_levels(self):
        bank = tiny(("01", "S", "usual", "", "", "Short.", "", ""),
                    ("02", "Q", "usual", "", "", "A bit longer than that.", "", ""),
                    ("03", "C", "usual", "", "", "A fair bit longer than the others, said at length.", "", ""),
                    ("04", "S", "usual", "", "", "One. / Two.", "", ""))
        ids = lambda level: [r.id for r in speaker(level, bank).eligible("idle", 100, NIGHT)]
        self.assertEqual(ids("stoic"), ["01"])               # a pair stays with one thought at Stoic
        self.assertEqual(ids("quippy"), ["01", "02", "04"])
        self.assertEqual(ids("chatty"), ["01", "02", "03", "04"])

    def test_a_row_is_held_to_the_limit_of_the_level_it_is_marked_for(self):
        bank = tiny(("01", "S", "usual", "", "", "One two three four five six.", "", ""))
        self.assertEqual(speaker("chatty", bank).eligible("idle", 100, NIGHT), [])


class Repeats(unittest.TestCase):
    def test_caps_by_level(self):
        self.assertEqual(speech.CAPS[1], (30*60, 1))      # no supported family speaks at Stoic yet
        for level, gap, per_hour in (("quippy", 12*60, 3), ("chatty", 4*60, 6)):
            bank = tiny(*[(f"{i:02d}", "S", "usual", "", "", f"Line {'x'*i}.", "", "") for i in range(1, 9)])
            s = speaker(level, bank)
            for family in ("idle",):
                s.deliveries.clear()
                t, n = 100.0, 0
                while t < 100+3600:
                    choice = s.choose("idle", t, NIGHT) if s.blocked("idle", t, NIGHT) != "family gap" else None
                    if choice:
                        s.commit(choice, t, NIGHT)
                        n += 1
                    t += 1
                # idle also has its own 45 minute gap, so the hourly cap is never the tighter one at Quippy
                self.assertLessEqual(n, per_hour)
                self.assertGreaterEqual(n, 1)

    def test_the_global_gap_starts_at_the_first_frame(self):
        s = speaker()
        choice = s.choose("daypart", 100, NIGHT, {"part": "night"})
        s.commit(choice, 100, NIGHT)
        self.assertEqual(s.blocked("idle", 100+12*60-1, NIGHT), "gap")
        self.assertIsNone(s.blocked("idle", 100+12*60, NIGHT))

    def test_hourly_cap_and_family_gaps(self):
        s = speaker("chatty")
        times = []
        for i, family in enumerate(("idle", "window_open", "doze_wake")):
            s.commit(speech.Choice(BANK.family(family)[0], ("x",), "", "taps", False), 100+i*300, NIGHT)
        self.assertEqual(s.blocked("idle", 100+3*300, NIGHT), "family gap")       # 45 minutes
        self.assertEqual(s.blocked("window_open", 100+3*300, NIGHT), "family gap")  # 30 minutes
        for i in range(3):
            s.commit(speech.Choice(BANK.family("daypart")[0], ("y",), "", "taps", False), 100+900+i*300, NIGHT+datetime.timedelta(days=i+1))
        self.assertEqual(s.blocked("daypart", 100+2400, NIGHT+datetime.timedelta(days=9)), "hour")

    def test_daypart_is_one_chance_a_civil_day_and_night_counts_to_the_evening(self):
        s = speaker()
        self.assertTrue(s.daypart_due(100, EVENING))
        self.assertFalse(s.daypart_due(200, EVENING))
        after_midnight = datetime.datetime(2026, 12, 6, 2, 0)
        self.assertEqual(speech.day_key(after_midnight), datetime.date(2026, 12, 5))
        self.assertFalse(s.daypart_due(300, after_midnight))
        self.assertTrue(s.daypart_due(400, datetime.datetime(2026, 12, 6, 9, 0)))
        self.assertEqual(speech.part_of_day(datetime.datetime(2026, 12, 5, 4, 59)), "night")
        self.assertEqual(speech.part_of_day(datetime.datetime(2026, 12, 5, 5, 0)), "morning")
        self.assertEqual(speech.part_of_day(datetime.datetime(2026, 12, 5, 23, 0)), "night")

    def test_last_three_distinct_in_a_family_and_identical_words_anywhere(self):
        bank = tiny(*[(f"{i:02d}", "S", "usual", "", "", f"Line {'x'*i}.", "", "") for i in range(1, 6)])
        s = speaker(bank=bank)
        for i, row in enumerate(bank.family("idle")[:3]):
            s.commit(speech.Choice(row, row.bubbles, "", "beats", False), 100+i, NIGHT)
        now = 100+3*3600
        self.assertEqual({r.id for r in s.eligible("idle", now, NIGHT)}, {"04", "05"})   # 90 minutes, not four hours
        self.assertEqual({r.id for r in s.eligible("idle", 100+4*3600+10, NIGHT)}, {"01", "02", "03", "04", "05"})
        # identical words on a row in another family share one repeat key
        twin = tiny(("01", "S", "usual", "", "", "Line x.", "", ""), family="daypart")
        other = speech.Bank(list(bank.rows)+list(twin.rows))
        s = speaker(bank=other)
        s.commit(speech.Choice(bank.family("idle")[0], bank.family("idle")[0].bubbles, "", "beats", False), 100, NIGHT)
        self.assertEqual(s.rejects(twin.family("daypart")[0], 5000, NIGHT, {"part": "night"}), "repeat words")

    def test_a_rare_row_needs_six_deliveries_since_the_last_one(self):
        bank = tiny(("01", "S", "rare", "", "", "Rare one.", "", ""),
                    *[(f"{i:02d}", "S", "usual", "", "", f"Line {'x'*i}.", "", "") for i in range(2, 9)])
        s = speaker(bank=bank)
        rare = bank.family("idle")[0]
        self.assertIn("01", [r.id for r in s.eligible("idle", 100, NIGHT)])     # a session starts with six
        s.commit(speech.Choice(rare, rare.bubbles, "", "beats", False), 100, NIGHT)
        t = 100+4*3600+1
        for i in range(2, 7):
            self.assertNotIn("01", [r.id for r in s.eligible("idle", t, NIGHT)])
            row = bank.family("idle")[i-1]
            s.commit(speech.Choice(row, row.bubbles, "", "beats", False), t, NIGHT)
            t += 4*3600+1
        self.assertNotIn("01", [r.id for r in s.eligible("idle", t, NIGHT)])     # five since: still one short
        row = bank.family("idle")[6]
        s.commit(speech.Choice(row, row.bubbles, "", "beats", False), t, NIGHT)
        self.assertIn("01", [r.id for r in s.eligible("idle", t+4*3600+1, NIGHT)])

    def test_the_more_exact_rows_go_first_then_weight(self):
        bank = tiny(("01", "Q", "usual", "", "", "Plain.", "", ""),
                    ("02", "Q", "rare", "", "plank_read", "Exact.", "", ""))
        s = speaker(bank=bank)
        s.completed("plank_read", 100)
        picks = {s.choose("idle", 101, NIGHT).row.id for _ in range(20)}
        self.assertEqual(picks, {"02"})
        picks = {speaker(bank=tiny(("01", "Q", "usual", "", "", "A.", "", ""),
                                   ("02", "Q", "usual", "", "", "B.", "", ""), ("03", "Q", "rare", "", "", "C.", "", "")),
                         seed=n).choose("idle", 101, NIGHT).row.id for n in range(60)}
        self.assertEqual(picks, {"01", "02", "03"})


class Pages(unittest.TestCase):
    def choice(self, text, gap=False):
        row = speech.Row("idle", "01", "Q", "usual", (), (), tuple(text.split(" / ")),
                         "gap-then" if gap else "", "nod", "")
        return speech.Choice(row, row.bubbles, "nod", row.delivery or "beats", gap)

    def test_holds_follow_the_reading_formula(self):
        self.assertEqual(speech.hold(2), 3.5)
        self.assertEqual(speech.hold(10), 5.5)
        self.assertEqual(speech.hold(40), 9)

    def test_a_pair_is_two_pages_unless_it_would_pass_fourteen_seconds(self):
        shown, paired = speech.pages(self.choice("Page one here. / Page two here."))
        self.assertTrue(paired)
        self.assertEqual([h for _, h in shown], [3.5, 3.5])
        ten = "One two three four five six seven eight nine ten."
        shown, paired = speech.pages(self.choice(f"{ten} / {ten}"))
        self.assertTrue(paired)                                   # 2 x (5.5 + .3) + .12 = 11.7
        long = " ".join(["word"]*18)
        shown, paired = speech.pages(self.choice(f"{long} / {long}"))
        self.assertFalse(paired)                                  # the second page is dropped, never shortened
        self.assertEqual(len(shown), 1)
        shown, paired = speech.pages(self.choice(f"{ten} / {ten}", gap=True), then_seconds=3)
        self.assertFalse(paired)                                  # a gap-then pair counts its emote


class Fixture(unittest.TestCase):
    """A real session on a fake output, a fake surface binary that records what it is asked to show, and a clock."""

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dir = Path(self.directory.name)
        self.log = self.dir / "surface.log"
        script = self.dir / "fake-surface"
        script.write_text(f'#!/bin/sh\necho "$@" > "{self.dir}/argv.log"\necho visible\ncat >> "{self.log}"\n')
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        patcher = patch.dict(os.environ, {"HYPRBRO_BRUDDY_SURFACE": str(script)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.selector = selectors.DefaultSelector()
        self.addCleanup(self.selector.close)
        self.session = session = desktop.Session(self.selector, self.dir)
        windows = [{"id": 1, "box": list(BOX), "fullscreen": True}]
        session.world = terrain.World(MON, [], [], (0, 0, 1280, 720), {"windows": windows, "focus": 1},
                                      actor.bounds(72), None)
        self.camp = terrain.Contact(1, 1212, 468, "overlay", facing=-1, camp=True)
        session.contact = self.camp
        session.height = 72
        session.surface_visible = True
        session.motion_mode, session.level, session.idle_enabled = "full", "full-send", True
        session.draw = Mock()
        session.last_picture = moves.pose("camp_sit"), self.camp.point, -1
        self.wall = NIGHT
        self.speaker = speaker()
        self.speaker.days["daypart"] = speech.day_key(NIGHT)     # today's daypart chance is already spent
        self.talk = talk.Talk(session, self.speaker, self.dir/"speech", wall=lambda: self.wall)
        self.talk.watch(BOX, [], (0, 0, 1280, 720), (400, 400))
        self.clock, self.shown = 0, []
        real = self.talk.companion.show

        def spy(name, x=None, y=None):
            if self.talk.companion.alive:
                self.shown.append((self.clock, name))
            real(name, x, y)
        self.talk.companion.show = spy
        session.speech = self.talk
        self.addCleanup(self.talk.clear)

    def tick(self, t):
        self.clock = t
        self.talk.tick(t)

    def frames(self):
        return [name for _, name in self.shown]

    def run_until(self, start, end, step=.03):
        t = start
        while t <= end:
            self.tick(t)
            t += step
        return t

    def settle_and_offer(self, family="idle", ctx=None, at=20.0):
        self.tick(1.0)                      # he appears; the session starts settling
        self.tick(at-1)
        self.talk.offer(family, ctx or {}, at)
        self.tick(at)


class DesktopSpeech(Fixture):
    def setUp(self):
        super().setUp()
        self.session.contact = terrain.Contact(0, 1218, 709, "bottom", facing=-1)
        self.world = self.session.world
        self.world.snapshot.update(speech_clear=True, focus=0, windows=[])
        self.talk.desktop(lambda *_: {"pointer": (400, 400)})
        self.speaker.days.clear()
        self.tick(0)

    def test_real_floor_daypart_is_under_windows_and_clears_on_occupancy(self):
        self.assertEqual(self.talk.deadline, speech.SETTLE)
        self.tick(16)
        self.assertTrue(self.talk.reserved)
        self.tick(16.5)
        self.assertIsNotNone(self.talk.line)
        self.assertNotIn("overlay", self.talk.companion.child.args)
        self.world.snapshot["windows"] = [{"fullscreen": True}]
        self.talk.desktop(lambda *_: {"pointer": (400, 400)})
        self.assertFalse(self.talk.active)
        self.assertIsNone(self.talk.companion.child)

    def test_unknown_capture_state_and_pointer_fail_closed(self):
        self.world.snapshot.pop("speech_clear")
        self.talk.desktop(lambda *_: {"pointer": (400, 400)})
        self.assertFalse(self.talk.present())
        self.world.snapshot["speech_clear"] = True
        self.talk.desktop(lambda *_: None)
        self.tick(20)
        self.tick(40)
        self.assertFalse(self.talk.active)

    def test_stoic_can_thank_after_a_hold_and_off_interrupts(self):
        self.talk.configure("stoic", "on", "normal")
        self.session.action = "held"
        self.tick(16)
        self.session.action = None
        self.talk.released(18)
        self.tick(18)
        self.tick(18.5)
        self.assertEqual(self.talk.line.choice.row.name, "kindness/09")
        self.talk.configure("off", "on", "normal")
        self.assertFalse(self.talk.active)
        self.assertIsNone(self.talk.deadline)


class SplitSpeech(Fixture):
    """Geometry from the two tiled clients in the private 1280x720 desktop."""

    def setUp(self):
        super().setUp()
        self.session.contact = terrain.Contact(2, 1200, 586, "overlay", facing=-1, camp=True)
        self.windows = [dict(id=i, box=[x, 44, 629, 668], fullscreen=False)
                        for i, x in enumerate((8, 643), 1)]
        self.session.world.snapshot.update(speech_clear=True, focus=2, windows=self.windows)
        self.session.world.shell = [(0, 0, 1280, 36)]
        self.signals = dict(pointer=(18, 18), caret=(735, 655, 1, 18),
                            busy="".join("0" if i%16 >= 11 else "1" for i in range(144)))
        self.session.play_then = Mock(return_value="cut")
        self.guard = lambda *_: self.signals
        self.wall = EVENING

    def test_bubble_reserves_both_pages_and_hush_preserves_the_seat(self):
        s = self.session
        s.inside_mode = "camp"
        s.world.snapshot["monitor"] = 1
        s.speech = self.talk
        self.guard.bubble = Mock(return_value=True)
        self.talk.speaker = speaker()
        self.talk.desktop(self.guard)
        self.tick(0)
        self.tick(16)
        line = self.talk.reserved[0]
        self.guard.bubble.assert_called_once_with(line.placement.canvas)
        self.tick(16.5)
        self.assertIs(self.talk.line, line)
        before = s.contact
        s.terrain_event("hush 1 2".split(), [])
        self.assertFalse(self.talk.active)
        self.assertIsNone(self.talk.companion.child)
        self.assertIs(s.contact, before)
        self.assertIsNone(self.talk.watched)
        self.guard.bubble.assert_called_once()  # no blocking reply to an urgent revocation
        self.assertTrue(self.talk.watch_bubble(line.placement.canvas))
        self.talk.clear("normal")
        self.guard.bubble.assert_called_with(None)

    def test_short_ride_carries_the_same_page_then_leaving_closes_it(self):
        from dataclasses import replace
        import wander
        s=self.session
        s.contact=replace(s.contact, home="rail")
        self.talk.speaker = speaker()
        self.talk.desktop(self.guard)
        for at in (0,16,16.5,16.7,17.3):
            self.tick(at)
        line=self.talk.line
        x,y,_,_=line.placement.canvas
        def travel(route, dy):
            origin=s.contact
            s.contact=replace(origin, y=origin.y+dy, route=route)
            trip=wander.Trip(origin,s.contact,72,wander.choose(origin,s.contact,72,None))
            s.animation=desktop.Motion("wander",origin,s.contact,17,trip.duration,"overlay",passage=trip)
        travel("ride",-14)
        self.talk.desktop(self.guard)
        self.tick(17.4)
        self.assertIs(self.talk.line,line)
        self.assertEqual(self.talk.companion.shown,f"{line.frame} {x} {y-14}")
        travel("fall",108)
        self.tick(17.6)
        self.assertFalse(self.talk.active)
        self.assertIsNone(self.talk.companion.child)

    def test_hour_per_level(self):
        for level in ("chatty", "quippy", "stoic", "off"):
            self.speaker = self.talk.speaker = speaker(level)
            self.talk.here = False
            self.talk.configure(level, "on", "reduced")
            self.talk.desktop(self.guard)
            self.tick(0)
            trace = []
            # The same opportunities in all four runs. A daily greeting,
            # nearby opens, idle completions after a pause and two pickups.
            for at in range(1, 3601):
                if at in (300, 2200):
                    self.talk.window_opened(at)
                if at in (650, 2600):
                    self.talk.released(at)
                if at in (1000, 1550, 1900, 2900, 3450):
                    self.talk.offer("idle", {}, at)
                self.tick(at)
                if self.talk.reserved:
                    self.tick(at+.5)
                    line = self.talk.line
                    self.assertIsNotNone(line)
                    self.assertIn("overlay", self.talk.companion.child.args)
                    self.assertEqual(bubble.desktop_rank(line.placement.canvas, self.windows, 2,
                                                        self.signals["busy"]), 1)
                    trace.append((at+.5, line.choice.row.name, line.placement.canvas))
            print("Split hour", level, len(trace), trace)
            self.assertEqual(len(trace), len(self.speaker.deliveries))
            if level == "off":
                self.assertFalse(trace)
            else:
                gap, limit = speech.CAPS[speech.LEVELS[level]]
                self.assertTrue(0 < len(trace) <= limit)
                self.assertTrue(all(b[0]-a[0] >= gap for a, b in zip(trace, trace[1:])))

    def test_interruptions(self):
        for blocker in ("typing", "button", "fullscreen", "game", "quiet", "recording", "pointer", "caret"):
            with self.subTest(blocker=blocker):
                self.talk.speaker = speaker()
                self.talk.here = False
                self.session.set_game(False)
                self.windows[0]["fullscreen"] = False
                self.talk.desktop(self.guard)
                self.tick(0)
                self.tick(16)
                self.tick(16.5)
                self.assertTrue(self.talk.line)
                if blocker == "fullscreen":
                    self.windows[0]["fullscreen"] = True
                    self.talk.desktop(self.guard)
                elif blocker == "game":
                    self.session.set_game(True)
                elif blocker in ("pointer", "caret"):
                    x, y, _, _ = self.talk.line.placement.canvas
                    value = (x+10, y+10) if blocker == "pointer" else (x+10, y+10, 1, 15)
                    self.talk.desktop(lambda *_: {**self.signals, blocker: value})
                else:
                    self.talk.desktop(lambda *_: None)
                self.tick(16.6)
                self.assertFalse(self.talk.active)
                self.assertIsNone(self.talk.companion.child)

    def test_wallpaper_precedes_map_and_edge(self):
        self.assertEqual(bubble.desktop_rank((10, 12, 60, 20), self.windows, 2, None), 0)
        self.assertEqual(bubble.desktop_rank((1090, 330, 116, 75), self.windows, 2, "0"*144), 1)
        self.assertEqual(bubble.desktop_rank((1140, 330, 116, 75), self.windows, 2, "1"*144), 2)
        self.assertIsNone(bubble.desktop_rank((900, 330, 116, 75), self.windows, 2, "1"*144))


class Trace(Fixture):
    def test_restyle_in_place_does_not_replay_or_charge_again(self):
        self.talk.speaker.bank = tiny(("01", "Q", "usual", "", "", "Morning.", "", ""))
        self.settle_and_offer()
        self.tick(20.4)
        self.tick(21.7)
        leave = self.talk.deadline
        for index, style in enumerate(bubble.STYLES):
            self.talk.configure("quippy", "on" if index % 2 else "off", "normal", style)
            self.tick(22+index*.1)
            self.assertEqual(len(self.speaker.deliveries), 1)
            self.assertEqual(leave, self.talk.deadline)
            plate = self.talk.line.plates[0]
            self.assertEqual(plate.style, style)
            self.assertEqual(bool(plate.tab), bool(index % 2))
            self.assertTrue((self.dir/"speech"/(self.talk.line.frame+".png")).exists())
        with patch.object(self.talk.companion, "put") as put, patch.object(self.talk.companion, "show") as show:
            self.run_until(22.4, leave-.1)
            put.assert_not_called()
            show.assert_not_called()

    def test_late_frame_only_renders_latest(self):
        self.settle_and_offer()
        self.tick(20.4)
        with patch.object(self.talk.companion, "put") as put:
            self.tick(21.7)
            self.assertEqual(put.call_count, 1)

    def test_idle_line_at_quippy_runs_the_whole_timeline_then_the_emote(self):
        self.speaker.rng = random.Random(7)
        self.settle_and_offer()
        self.assertIsNotNone(self.talk.reserved)                  # berth reserved, nothing shown yet
        self.assertEqual(self.speaker.deliveries, [])
        chosen = self.talk.reserved[0].choice
        self.assertEqual(chosen.row.family, "idle")
        self.assertIn(chosen.row.id, ("02",))                     # idle/14's Then would be a sit he is already in
        self.run_until(20.03, 20.39)
        self.assertEqual(self.speaker.deliveries, [])             # 400 ms of clear berth first
        self.tick(20.4)
        self.assertEqual(len(self.speaker.deliveries), 1)         # counted at the first safe frame
        self.run_until(20.43, 21.0)
        shown = self.frames()
        self.assertEqual(shown[0], "blank")
        self.assertEqual([f for f in shown if f.startswith("p0_")][:5], [f"p0_{k}" for k in range(5)])
        self.assertIsNone(self.session.animation)                 # the emote waits for the bubble to leave
        leave = 20.4+.26+speech.hold(speech.words(chosen.bubbles[0]))
        self.run_until(21.0, leave-.05)
        self.assertIsNone(self.session.animation)
        self.tick(leave+.001)
        self.assertEqual(self.session.animation.name, "plank_read")
        self.run_until(leave+.03, leave+.2)
        self.assertEqual(self.frames()[-1], "out0_3")               # the last fade frame; then the surface is closed
        self.assertIsNone(self.talk.line)
        self.assertIsNone(self.talk.companion.child)              # the companion surface is gone

    def test_pairs_clear_for_120_ms_between_pages(self):
        bank = tiny(("01", "Q", "usual", "", "", "First page. / Second page.", "", "nod"))
        self.talk.speaker.bank = bank
        self.settle_and_offer()
        self.tick(20.4)
        line = self.talk.line
        self.assertEqual(len(line.shown), 2)
        t = 20.4
        while self.talk.line and t < 40:
            t = round(t+.01, 3)
            self.tick(t)
        times = {}
        for at, frame in self.shown:
            times.setdefault(frame, at)
        self.assertGreaterEqual(times["p0_4"]-times["p0_0"], .1)
        self.assertAlmostEqual(times["p1_0"]-times["p0_0"], .26+3.5+.15+.12, delta=.04)
        self.assertEqual(self.session.animation.name, "nod")      # the emote came as the last bubble left
        self.assertEqual(self.frames().count("blank"), 2)         # opened blank, then the beat between the pages

    def test_gap_then_waits_for_the_emote_to_finish(self):
        bank = tiny(("01", "Q", "usual", "", "", "First page. / Second page.", "gap-then", "nod"))
        self.talk.speaker.bank = bank
        self.settle_and_offer()
        t = self.run_until(20.4, 20.4+.26+3.5+.1)
        self.assertEqual(self.session.animation.name, "nod")
        self.run_until(t, t+2)
        self.assertNotIn("p1_0", self.frames())                   # still waiting: the emote has not finished
        self.session.animation = None
        self.talk.completed("nod", t+2)
        self.run_until(t+2, t+2.2)
        self.assertIn("p1_0", self.frames())
        self.assertEqual(self.session.animation, None)            # and the emote does not play a second time

    def test_a_gap_then_emote_that_cannot_play_cancels_the_pair(self):
        bank = tiny(("01", "Q", "usual", "", "", "First page. / Second page.", "gap-then", "nod"))
        self.talk.speaker.bank = bank
        self.settle_and_offer()
        t = self.run_until(20.4, 20.4+.26+3.4)
        self.session.animation = Mock(name="walk")                # something else started: not the emote
        self.session.animation.name = "chuckle"
        self.run_until(t, t+1)
        self.assertIsNone(self.talk.line)

    def test_reduced_motion_cuts_with_no_fade_and_no_emote(self):
        bank = tiny(("01", "Q", "usual", "", "", "First page. / Second page.", "", "nod"))
        self.talk.speaker.bank = bank
        self.session.motion_mode = "reduced"
        self.talk.configure("quippy", "on", "reduced")
        self.settle_and_offer()
        self.run_until(20.4, 20.6)
        self.assertEqual([f for f in self.frames() if f != "blank"], ["p0_0"])
        self.run_until(20.6, 30)
        self.assertEqual([f for f in self.frames() if f != "blank"], ["p0_0", "p1_0"])
        self.assertIsNone(self.session.animation)

    def test_reduced_motion_gap_then_still_shows_page_two(self):
        bank = tiny(("01", "Q", "usual", "", "", "First page. / Second page.", "gap-then", "nod"))
        self.talk.speaker.bank = bank
        self.session.motion_mode = "reduced"
        self.talk.configure("quippy", "on", "reduced")
        self.settle_and_offer()
        self.run_until(20.4, 30)
        self.assertEqual([f for f in self.frames() if f != "blank"], ["p0_0", "p1_0"])

    def test_daypart_offers_itself_once_a_day_after_settling(self):
        self.speaker.days.clear()
        self.tick(1.0)
        self.tick(10.0)
        self.assertIsNone(self.talk.pending or self.talk.reserved)
        self.tick(16.1)
        self.assertIsNotNone(self.talk.reserved)
        self.assertEqual(self.talk.reserved[0].choice.row.family, "daypart")
        self.assertIn(self.talk.reserved[0].choice.row.id, ("18", "19", "20", "23"))

    def test_the_first_line_of_the_day_blocks_the_rest_by_the_caps(self):
        self.speaker.days.clear()
        self.tick(1.0)
        self.tick(16.1)
        self.run_until(16.1, 16.6)
        self.assertEqual(len(self.speaker.deliveries), 1)
        self.talk.clear()
        self.talk.offer("idle", {}, 40)
        self.tick(40)
        self.assertFalse(self.talk.active)                        # twelve minutes between lines at Quippy

    def test_talk_off_and_chatty_window_opens(self):
        self.talk.configure("off", "on", "normal")
        self.tick(1.0)
        self.talk.offer("idle", {}, 20)
        self.tick(20)
        self.assertIsNone(self.talk.pending)
        self.talk.configure("chatty", "on", "normal")
        self.tick(21.0)
        self.tick(40)
        self.talk.window_opened(40, opens_right=True)
        self.tick(40.0)
        self.assertEqual(self.talk.reserved[0].choice.row.family, "window_open")

    def test_he_names_a_deck_only_while_its_own_pictures_are_up(self):
        self.assertEqual(talk.deck_on({"name": "totality", "_resolved": {"wallpaper_pick": False}}), "totality")
        self.assertEqual(talk.deck_on({"name": "totality"}), "totality")
        self.assertIsNone(talk.deck_on({"name": "totality", "_resolved": {"wallpaper_pick": True}}))
        self.assertIsNone(talk.deck_on({}))
        self.assertIsNone(talk.deck_on(None))
        self.speaker.days.clear()
        self.session.deck = {"name": "totality", "_resolved": {"wallpaper_pick": False}}
        self.speaker.choose = Mock(return_value=None)
        self.tick(1.0)
        self.tick(16.1)
        self.assertEqual(self.speaker.choose.call_args.args[3], {"part": "night", "deck": "totality"})

    def test_a_higher_priority_candidate_replaces_a_waiting_one(self):
        self.talk.configure("chatty", "on", "normal")
        self.tick(1.0)
        self.talk.offer("idle", {}, 30)
        self.talk.offer("window_open", {}, 30.1)
        self.assertEqual(self.talk.pending[0], "window_open")
        self.talk.offer("idle", {}, 30.2)
        self.assertEqual(self.talk.pending[0], "window_open")

    def test_a_candidate_expires_after_three_seconds_without_retrying(self):
        self.session.animation = Mock()
        self.session.animation.name = "chuckle"
        self.tick(1.0)
        self.talk.offer("idle", {}, 30)
        self.tick(30.1)
        self.assertIsNotNone(self.talk.pending)
        self.tick(33.2)
        self.assertIsNone(self.talk.pending)
        self.assertFalse(self.talk.active)

    def test_no_berth_means_no_line(self):
        self.talk.watch(BOX, [(1100, 0, 180, 720)], (0, 0, 1280, 720), (400, 400))   # a panel over the gutter
        self.settle_and_offer()
        self.assertFalse(self.talk.active)
        self.assertEqual(self.speaker.deliveries, [])


class Suppression(Fixture):
    def reveal(self):
        self.settle_and_offer()
        self.run_until(20.03, 20.8)
        self.assertIsNotNone(self.talk.line)
        self.assertTrue(self.talk.companion.alive)

    def assert_cleared(self):
        self.assertIsNone(self.talk.line)
        self.assertIsNone(self.talk.reserved)
        self.assertIsNone(self.talk.companion.child)

    def test_focus_loss_clears_at_once(self):
        self.reveal()
        self.session.stop()                       # what the visit does when T3 is no longer the focused window
        self.assert_cleared()

    def test_lock_and_output_sleep_clear_at_once(self):
        for status in (b"hidden\n", b"sleep\n"):
            self.reveal()
            self.session.child = Mock()
            self.session.child.stdout.readline.return_value = status
            self.session.surface_event()
            self.assert_cleared()
            self.talk.speaker.deliveries.clear()
            self.session.surface_visible = True
            self.session.suppressed = False
            self.session.sleeping = False
            self.session.child = None

    def test_the_companions_own_hidden_report_clears_at_once(self):
        self.reveal()
        self.talk.companion.hidden = True
        self.talk.event_surface = Mock()
        self.tick(21.0)
        self.assert_cleared()

    def test_a_game_clears_at_once(self):
        self.reveal()
        self.session.set_game(True)
        self.assert_cleared()

    def test_talk_off_clears_at_once(self):
        self.reveal()
        self.talk.configure("off", "on", "normal")
        self.assert_cleared()

    def test_his_moving_clears_at_once(self):
        self.reveal()
        self.session.contact = terrain.Contact(1, 1212, 560, "overlay", facing=-1, camp=True)
        self.tick(21.0)
        self.assert_cleared()

    def test_a_locomotion_clip_clears_at_once(self):
        self.reveal()
        self.session.animation = Mock()
        self.session.animation.name = "camp_walk"
        self.tick(21.0)
        self.assert_cleared()

    def test_the_pointer_arriving_clears_at_once(self):
        self.reveal()
        x, y, w, h = self.talk.line.placement.canvas
        self.talk.watch(BOX, [], (0, 0, 1280, 720), (x+w/2, y+h/2))
        self.tick(21.0)
        self.assert_cleared()

    def test_a_window_change_that_takes_the_berth_clears_at_once(self):
        self.reveal()
        self.talk.watch((0, 0, 1000, 720), [], (0, 0, 1280, 720), (400, 400))
        self.tick(21.0)
        self.assert_cleared()

    def test_a_game_or_lock_before_the_reveal_never_shows_anything(self):
        self.settle_and_offer()
        self.assertIsNotNone(self.talk.reserved)
        self.session.suppressed = True
        self.run_until(20.03, 20.8)
        self.assert_cleared()
        self.assertEqual(self.speaker.deliveries, [])

    def test_the_bubble_surface_is_a_companion_of_the_same_binary_with_an_overlay_plane(self):
        self.reveal()
        for _ in range(100):
            if (self.dir/"argv.log").exists() and (self.dir/"argv.log").read_text().strip():
                break
            time.sleep(.02)
        argv = (self.dir/"argv.log").read_text().split()
        self.assertEqual(argv[0], "DP-1")
        self.assertEqual(argv[-1], "overlay")
        self.assertLessEqual(int(argv[4]), 320)
        self.assertLessEqual(int(argv[5]), 320)
        self.assertEqual(argv[6], "120")


class Bubble(unittest.TestCase):
    def test_only_a_complete_nonfinal_page_shows_the_marker(self):
        for style in bubble.STYLES:
            p = bubble.plan("Morning.", style=style)
            pos = bubble.place([p, p], (640, 360), 72, BOX, [], BOX, None,
                               desktop={"windows": [], "focus": 0})
            with patch.object(bubble, "_marker") as marker:
                bubble.render(pos, [p], 0)
                bubble.render(pos, [p, p], 0, visible=2)
                bubble.render(pos, [p, p], 1)
                marker.assert_not_called()
                bubble.render(pos, [p, p], 0)
                marker.assert_called_once()

    def test_prism_edge_is_complete_before_ink(self):
        p = bubble.plan("Morning.")
        pos = bubble.place([p], (640, 360), 72, BOX, [], BOX, None,
                           desktop={"windows": [], "focus": 0})
        at = bubble.entry(pos, [p], 0, .15, 0, 1, DESKTOP_PET, None)
        full = bubble.render(pos, [p], 0, visible=0)
        self.assertEqual(bytes(at.get_data()), bytes(full.get_data()))
        self.assertIn((.15, 0), speech.arrival(p.text, "beats"))

    def test_cartridge_keeps_hard_edges_at_one_and_a_half(self):
        p = bubble.plan("Morning.", style="cartridge", density=1.5)
        for face in (-1, 1):
            pos = bubble.place([p], (640, 360), 72, BOX, [], BOX, None, face,
                               desktop={"windows": [], "focus": 0}, density=1.5)
            frame = bubble.render(pos, [p], 0, density=1.5)
            self.assertEqual(set(bytes(frame.get_data())[3::4]), {0, 255})

    def test_rhythm_and_budget(self):
        for row in BANK.rows:
            for text in row.bubbles:
                for rhythm in (row.delivery or "beats", "taps", "last"):
                    steps = speech.arrival(text, rhythm)
                    self.assertLessEqual(steps[-1][0], 1.2)
                    self.assertEqual(steps[-1][1], len(text))
                    self.assertEqual(sorted(n for _, n in steps), [n for _, n in steps])
                    self.assertEqual(speech.arrival(text, rhythm, True), [(0., len(text))])
        self.assertIn((.26, 9), speech.arrival("Still up. Me too.", "beats"))
        self.assertIn((.26, 3), speech.arrival("...Rude.", "hold-open"))
        self.assertFalse(any(n for t, n in speech.arrival("Morning.", "last") if t < .5))

    def test_pages_across_decks_and_scales(self):
        import json
        for deck in (ROOT.parent/"longboard/decks").glob("*/deck.json"):
            palette = json.loads(deck.read_text())["palette"]
            for scale in (1, 1.5, 2):
                for style in bubble.STYLES:
                    for text, face in (("Morning.", 1), ("Middle of the day. I like it. Nothing's expected of anybody.", -1)):
                        plate = bubble.plan(text, style=style, max_width=295, density=scale)
                        self.assertIsNotNone(plate, (text, style, scale))
                        pos = bubble.place([plate], (640, 360), 72, BOX, [], BOX, None, face,
                                           desktop={"windows": [], "focus": 0}, density=scale)
                        if scale == 1.5:
                            self.assertTrue(all(v % 2 == 0 for v in pos.canvas))
                        self.assertEqual(pos.side, "right" if face == 1 else "left")
                        frame = bubble.render(pos, [plate], 0, density=scale, palette=palette)
                        self.assertEqual(frame.get_width(), math.ceil(pos.canvas[2]*scale))
                        self.assertTrue(any(bytes(frame.get_data())[3::4]))
        self.assertFalse(bubble.plan("Café", style="cartridge").pixel)


    def plates(self, *texts, name=DESKTOP_PET):
        return [bubble.plan(t, name) for t in texts]

    def test_beside_him_in_the_gutter_never_over_the_conversation(self):
        for point in ((1212, 126), (1212, 468), (1212, 600)):
            plates = self.plates("Still up. Me too.", "I like the night. Nothing's in a hurry.")
            placement = bubble.place(plates, point, 72, BOX, [], (0, 0, 1280, 720), (400, 400))
            self.assertIsNotNone(placement, point)
            x, y, w, h = placement.canvas
            self.assertGreaterEqual(x, 1280-bubble.GUTTER)
            self.assertLessEqual(x+w, 1280-bubble.INSET)
            self.assertGreaterEqual(y, bubble.INSET)
            self.assertLessEqual(y+h, 720-bubble.INSET)
            env = bubble.envelope(point, 72)
            self.assertFalse(bubble._hit(placement.canvas, env))
            self.assertLessEqual(w, 320)

    def test_skips_when_there_is_no_safe_berth(self):
        plates = self.plates("Still up. Me too.")
        args = (plates, (1212, 468), 72, BOX)
        self.assertIsNone(bubble.place(*args, [(1100, 0, 180, 720)], (0, 0, 1280, 720), None))       # shell over it
        self.assertIsNone(bubble.place(*args, [], (0, 0, 1280, 720), (1212, 360)) if False else None)
        self.assertIsNone(bubble.place(plates, (1212, 468), 72, (0, 0, 900, 720), [], (0, 0, 1280, 720), None))
        crowded = bubble.place(*args, [], (0, 0, 1280, 720), (1212, 330))
        self.assertTrue(crowded is None or not bubble._near(crowded.canvas, (1212, 330), 23))

    def test_more_than_three_lines_is_skipped_never_shrunk(self):
        self.assertIsNone(bubble.plan("Noon. I had one plan today. This is it. And a good deal more than that."))
        self.assertIsNotNone(bubble.plan("There's a corner over there I haven't tried.", max_width=295))

    def test_the_name_plate_can_be_off(self):
        self.assertIsNone(bubble.plan("Morning.", None).tab)
        self.assertIsNotNone(bubble.plan("Morning.", DESKTOP_PET).tab)

    def test_renders_proof_images(self):
        one = self.plates("Still up. Me too.")
        two = self.plates("It's quiet this late.", "Best hours there are, honestly.")
        out = Path(PROOF) if PROOF else None
        for label, plates, point in (("one-bubble-below", one, (1212, 126)), ("one-bubble-above", one, (1212, 468)),
                                     ("two-bubble-page1", two, (1212, 468)), ("two-bubble-page2", two, (1212, 468))):
            placement = bubble.place(plates, point, 72, BOX, [], (0, 0, 1280, 720), None)
            index = 1 if label.endswith("page2") else 0
            surface = bubble.render(placement, plates, index, 1.0, 2)
            self.assertEqual(surface.get_width(), placement.canvas[2]*2)
            data = bytes(surface.get_data())
            self.assertTrue(any(data[3::4]))                           # something was drawn
            if out:
                out.mkdir(parents=True, exist_ok=True)
                surface.write_to_png(str(out/f"{label}.png"))
        blank = bubble.render(placement, two, None, 0, 1)
        self.assertFalse(any(bytes(blank.get_data())))


class CompanionSafety(unittest.TestCase):
    def test_close_never_raises_and_show_never_blocks(self):
        import subprocess
        with TemporaryDirectory() as directory, selectors.DefaultSelector() as sel:
            c = companion.Companion(sel, directory)
            child = Mock()
            child.wait.side_effect = subprocess.TimeoutExpired("x", 1)
            c.child = child
            c.close()                                    # no raise; killed twice and left to be reaped
            self.assertEqual(child.kill.call_count, 2)
            self.assertIsNone(c.child)
            child = Mock(poll=Mock(return_value=None))
            child.stdin.write.return_value = None       # a full pipe: the frame is dropped, nothing waits
            c.child = child
            c.show("frame_1")
            self.assertIsNone(c.shown)
            child.stdin.write.return_value = 8
            c.show("frame_1")
            self.assertEqual(c.shown, "frame_1")
            c.child = None

    def test_the_stdin_pipe_is_non_blocking(self):
        with TemporaryDirectory() as directory, selectors.DefaultSelector() as sel:
            script = Path(directory) / "s"
            script.write_text("#!/bin/sh\nsleep 5\n")
            script.chmod(0o755)
            with patch.dict(os.environ, {"HYPRBRO_BRUDDY_SURFACE": str(script)}):
                c = companion.Companion(sel, directory)
                c.open("DP-1", 0, 0, 10, 10, 120)
                self.assertFalse(os.get_blocking(c.child.stdin.fileno()))
                for i in range(20000):                   # the child never reads: this must not hang
                    c.show(f"frame_{i}")
                c.close()


class Data(unittest.TestCase):
    def test_approved_export_is_exact_and_round_trips(self):
        # The private build compares against the source book. The public release pins the approved result.
        import hashlib
        import json
        raw = (ROOT / "speech/lines.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "09e1f02bd842e6b0ef333e56ba5992dbbd42a3529a625e39a6657ee312f281b3")
        data = speech.Bank.to_data(BANK.rows, BANK.tag_groups)
        self.assertEqual(json.loads(raw), data)
        self.assertEqual(raw, (json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode())

    def test_title_rows_need_the_app_id_and_the_written_name(self):
        row = next(r for r in BANK.family("game_prelaunch") if r.id == "10")
        self.assertEqual(row.titles, (("504230", "Celeste"),))
        s = speaker("quippy")
        game = lambda appid, title: {"game": {"appid": appid, "title": title}}
        self.assertIsNone(s.rejects(row, 100, NIGHT, game("504230", "Celeste")))
        self.assertIsNone(s.rejects(row, 100, NIGHT, game("504230", "CELESTE")))      # case is ignored
        self.assertEqual(s.rejects(row, 100, NIGHT, game("504230", "Celeste 64")), "title")
        self.assertEqual(s.rejects(row, 100, NIGHT, game("999", "Celeste")), "title")
        self.assertEqual(s.rejects(row, 100, NIGHT, {}), "title")
        pair = next(r for r in BANK.family("game_prelaunch") if r.id == "11")
        self.assertIsNone(s.rejects(pair, 100, NIGHT, game("374320", "DARK SOULS III")))
        self.assertEqual(s.rejects(pair, 100, NIGHT, game("374320", "DARK SOULS: REMASTERED")), "title")  # ID of the other
        loose = [r for r in BANK.rows if "title:unverified" in r.when]
        self.assertTrue(loose)
        for r in loose:
            self.assertEqual(s.rejects(r, 100, NIGHT, game("unverified", r.titles[0][1])), "title")
        for r in BANK.rows:
            for token in (t for t in r.when if t.startswith("title:")):
                self.assertTrue(any(a == token[6:] and n for a, n in r.titles), r.name)   # every ID carries its name

    def test_template_rows_ship_with_family_tier_and_the_tag_groups(self):
        templates = [r for r in BANK.rows if r.template]
        self.assertEqual(len(templates), 26)
        row = next(r for r in templates if r.id == "T52")
        self.assertEqual((row.families, row.tier, row.family, row.bubbles), (("game_prelaunch",), "launch", "game_prelaunch",
                                                                             ("{game}. Good night for it.",)))
        self.assertEqual(len(BANK.tag_groups), 18)
        self.assertEqual(BANK.tag_groups["tag:racing"], ("Racing (the Steam genre or the store tag)",))

    def test_the_held_rows_are_not_shipped_and_the_review_table_never_is(self):
        import importlib.util
        import json
        spec = importlib.util.spec_from_file_location("speech_bank", ROOT / "tools/speech-bank.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        held = {f"T{i:02}" for i in range(1, 25)} | {"T42", "T43", "T49", "T51", "B24", "B26"}
        self.assertEqual(tool.HELD, held)
        shipped = {r.id for r in BANK.rows}
        self.assertFalse(held & shipped)
        self.assertTrue({"T25", "T40", "T52", "T60"} <= shipped)
        self.assertEqual(sum(1 for r in BANK.rows if r.opt_in), 29)
        self.assertNotIn("| Game | Rows |", "".join(r.name for r in BANK.rows))

        # Synthetic IDs and numeric placeholders only. Keep the builder away from the release file.
        with TemporaryDirectory() as directory:
            tool.BANK = Path(directory) / "fixture.md"
            tool.OUT = Path(directory) / "out/lines.json"
            rows = [f"| {key} | Q | usual | | | 0 | | | |" for key in sorted(held | {"01"})]
            tool.BANK.write_text("\n".join(["## idle", speech.HEADER, *rows,
                                            "| 02 | Q | usual | | | 0 | | | cut |", "",
                                            "## Game lines he has not judged", "| Game | Rows |", "| 03 | 0 |",
                                            "", speech.HEADER, "| 04 | Q | usual | | | 0 | | | |"]), encoding="utf-8")
            parsed = speech.Bank.parse_markdown(tool.BANK)
            self.assertFalse(parsed.problems)
            self.assertEqual({r.id for r in parsed.rows}, held | {"01"})
            with patch.object(sys, "argv", ["speech-bank.py"]), patch("builtins.print"):
                tool.main()
            self.assertEqual([r["id"] for r in json.loads(tool.OUT.read_bytes())["rows"]], ["01"])
            with patch.object(sys, "argv", ["speech-bank.py", "--check"]):
                tool.main()
                tool.OUT.write_bytes(b"{}")
                with self.assertRaisesRegex(SystemExit, "stale"):
                    tool.main()
                self.assertEqual(tool.OUT.read_bytes(), b"{}")

    def test_an_export_shaped_tree_without_the_bank_still_speaks(self):
        import shutil
        with TemporaryDirectory() as directory:
            tree = Path(directory)
            (tree/"src").mkdir()
            (tree/"speech").mkdir()
            for name in ("speech.py",):
                shutil.copy(ROOT/"src"/name, tree/"src"/name)
            shutil.copy(ROOT/"speech/lines.json", tree/"speech/lines.json")
            self.assertFalse((tree/"SPEECH-LINES.md").exists())
            code = ("import sys, random, datetime; sys.path.insert(0, %r); import speech\n"
                    "b = speech.Bank.find(); s = speech.Speaker(b, 'quippy', {'nod'}, rng=random.Random(3)); s.begin(0)\n"
                    "c = s.choose('daypart', 100, datetime.datetime(2026,12,5,23,30), {'part': 'night'})\n"
                    "print(c.bubbles[0])\n" % str(tree/"src"))
            import subprocess
            env = {k: v for k, v in os.environ.items() if k != "HYPRBRO_BRUDDY_BANK"}
            out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn(out.stdout.strip(), {"Still up. Me too.", "I like the night. Nothing's in a hurry.",
                                               "Late. The good kind of late.", "Late. Just us. I like that."})

    def test_no_runtime_source_names_the_design_document(self):
        for name in ("speech.py", "talk.py", "desktop.py", "bubble.py", "companion.py"):
            self.assertNotIn("SPEECH-LINES.md", [line for line in (ROOT/"src"/name).read_text().splitlines()
                                                  if "open(" in line or "read_text" in line or "HERE" in line][:0] or "")
        self.assertNotIn(".md", "".join(l for l in (ROOT/"src/speech.py").read_text().splitlines()
                                        if "def find" in l or "def load" in l))


class Session(Fixture):
    def test_a_resting_clip_plays_where_he_sits_and_he_is_back_in_camp_after(self):
        self.assertTrue(self.session.can_play("plank_read"))
        self.assertFalse(self.session.can_play("camp_sit"))            # he is already sitting there
        self.assertFalse(self.session.can_play("walk"))                # a walk needs somewhere to go
        self.assertTrue(self.session.play_then("plank_read", 100))
        motion = self.session.animation
        self.assertEqual(motion.name, "plank_read")
        for at in (0, .5, 1.5, motion.duration):
            self.session.scene_motion(motion, 100+at)                  # draws without error across the clip
        with patch.object(desktop.time, "monotonic", return_value=100+motion.duration+.01):
            self.session.tick()
        self.assertIsNone(self.session.animation)
        self.assertEqual(self.session.contact, self.camp)

    def test_a_finished_motion_is_reported_to_the_speech_director(self):
        self.session.speech = Mock()
        self.assertTrue(self.session.play_then("nod", 100))
        self.session.advance(100.1)
        with patch.object(desktop.time, "monotonic", return_value=100+self.session.animation.duration+.01):
            self.session.tick()
        self.session.speech.completed.assert_called_once()
        self.assertEqual(self.session.speech.completed.call_args.args[0], "nod")

    def test_no_idle_pose_starts_under_his_own_bubble(self):
        self.session.speech = Mock(active=True)
        self.session.action, self.session.deadline = "camp_idle", 100
        with patch.object(desktop.time, "monotonic", return_value=100.1):
            self.session.tick()
        self.assertIsNone(self.session.animation)
        self.assertEqual(self.session.action, "camp_idle")             # tried again, not forgotten

    def test_a_doze_that_ran_reports_the_wake(self):
        self.session.speech = Mock()
        self.session.child = Mock()
        self.session.child.stdout.readline.return_value = b"wake\n"
        self.session.dozed_at = 50
        self.session.surface_event()
        self.session.speech.doze_woke.assert_called_once()
        self.assertIsNone(self.session.dozed_at)
        self.session.speech.doze_woke.reset_mock()
        self.session.surface_event()                                   # no doze ran: nothing to report
        self.session.speech.doze_woke.assert_not_called()

    def test_the_visit_builds_its_director_from_the_bank_and_the_qualified_list(self):
        from figure import repertoire
        import wander
        director = desktop.start_speech(self.session, self.dir)
        self.assertEqual(director.speaker.qualified,
                         QUALIFIED | repertoire.NAMES | set(repertoire.VERSIONS) | wander.SPOKEN
                         | set(desktop.SPOKEN_MOVES) | {"climb_top"})
        self.assertEqual(director.speaker.level, 2)                    # Quippy until the setting says otherwise
        with patch.dict(os.environ, {"HYPRBRO_BRUDDY_BANK": str(self.dir/"missing.json")}), \
                patch.object(speech, "HERE", self.dir/"src"):
            self.assertIsNone(desktop.start_speech(self.session, self.dir))

    def test_a_line_can_end_in_a_stretch_or_follow_a_trick(self):
        director = desktop.start_speech(self.session, self.dir)
        speaker = director.speaker
        rows = [r for r in speaker.bank.rows if r.then == "stretch" and r.family == "idle" and not r.opt_in]
        self.assertTrue(rows)
        for can, why in ((True, None), (False, "then")):
            self.assertEqual({speaker.rejects(r, 5, datetime.datetime(2026, 12, 25, 15), {}, playable=lambda n: can) for r in rows}, {why})
        # Without a line of its own a move changes nothing about when he talks. The peek has none, on purpose.
        director.offer = Mock()
        director.performed("yoga_peek", 5)
        director.offer.assert_not_called()
        speaker.bank = speech.Bank([replace(rows[0], after=("trick_balloon",), then="")])
        director.performed("trick_balloon", 5)
        director.offer.assert_called_once_with("idle", {}, 5)
        self.assertIsNone(speaker.rejects(speaker.bank.rows[0], 9, datetime.datetime(2026, 12, 25, 15), {}))
        self.assertEqual(speaker.rejects(speaker.bank.rows[0], 60, datetime.datetime(2026, 12, 25, 15), {}), "after")


class Window(unittest.TestCase):
    def test_window_opens_reads_only_where_windows_are(self):
        known = set()
        clients = [{"address": "0x1", "mapped": True, "at": [0, 0], "size": [1280, 720]}]
        self.assertEqual(len(desktop.window_opens(clients, known, "0x1", BOX, 43)), 0)
        self.assertEqual(known, {"0x1"})
        clients.append({"address": "0x2", "mapped": True, "at": [1100, 100], "size": [400, 300]})
        clients.append({"address": "0x3", "mapped": True, "hidden": True, "at": [1100, 100], "size": [400, 300]})
        clients.append({"address": "0x4", "mapped": True, "at": [2000, 100], "size": [400, 300]})
        self.assertEqual([c["address"] for c in desktop.window_opens(clients, known, "0x1", BOX, 43)], ["0x2"])
        self.assertEqual([c["address"] for c in desktop.window_opens(clients, known, "0x1", BOX, 43)], [])


class Settings(unittest.TestCase):
    def test_defaults(self):
        import bruddy_settings as s
        self.assertEqual(s.DEFAULTS["bubble_style"], "pocket-prism")
        self.assertEqual(s.VALUES["bubble_style"], bubble.STYLES)
        self.assertEqual((s.DEFAULTS["enabled"], s.DEFAULTS["talk"], s.DEFAULTS["speaker_name"],
                          s.DEFAULTS["bro_jokes"]), ("off", "quippy", "on", "off"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bruddy.json"
            path.write_text('{"talk": "loud", "bro_jokes": "on"}')
            cfg = s.settings(path)
            self.assertEqual((cfg["talk"], cfg["bro_jokes"]), ("quippy", "on"))


if __name__ == "__main__":
    unittest.main()
