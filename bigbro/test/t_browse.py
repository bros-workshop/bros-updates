"""tools/testguard run python3 -IB bigbro/test/t_browse.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_mouse_choices import MouseCase
from t_preferences import SessionCase
from controls import lookup, INHERIT, notices
from listing import REACTION_SECONDS
from mouse_choices import mouse
import words as w


class Browsing:
    def setUp(self):
        super().setUp()
        self.time = 82.0
        self.s.preferences.list_clock = lambda: self.time

    def event(self, reply, event="list-step"):
        shown = reply["listing"]
        return self.send(event, list=shown["id"], generation=shown["generation"])

    def tick(self, reply):
        self.time += 6
        return self.event(reply)

    def showing(self, reply):
        self.assertEqual(reply.get("kind"), "list", reply)
        self.assertTrue(reply.get("spoken"))
        self.assertIn(reply["title"], reply["written"])
        self.assertIn("image", reply["listing"]["picture"])
        self.event(reply, "list-started")


class Catalog(Browsing, SessionCase):
    def setUp(self):
        super().setUp()
        self.owner("bro deck ride golden-era --no-hooks")

    def test_deck_interrupt_two_changes_return_to_start(self):
        deck = lookup("deck", "name")
        start = deck.read()
        first = self.ask("What Decks are there?")
        self.showing(first)
        self.assertIn("Golden Era", first["spoken"])
        self.assertEqual(first["title"], "Hackerman")
        self.assertEqual(self.s.preferences.walk.state.items[-2].label, "Business in the Front")
        self.assertTrue(first["body"])
        self.assertEqual(start, deck.read())
        second = self.tick(first)
        self.showing(second)
        self.assertEqual(second["title"], "Vaporwave")
        self.assertEqual(first["nextPicture"], second["listing"]["picture"])
        self.time += REACTION_SECONDS - .01
        self.event(second, "list-interrupt")
        self.time += 7
        self.assertEqual(self.tick(second), {})
        picked = self.ask("Ooh, that one!")
        self.assertEqual(picked.get("kind"), "result", picked)
        self.assertEqual(picked["eyebrow"], "Done")
        self.assertEqual(picked["nextPicture"], second["listing"]["picture"])
        self.assertEqual(deck.label(deck.read().value), first["title"])
        self.assertIn("Keep going", picked["written"])
        again = self.ask("keep going")
        self.showing(again)
        self.assertEqual(again["title"], second["title"])
        self.time += REACTION_SECONDS + .01
        self.event(again, "list-interrupt")
        self.assertEqual(self.ask("Ooh yes")["kind"], "result")
        self.assertEqual(deck.label(deck.read().value), second["title"])
        restored = self.ask("Put it back")
        self.assertEqual(restored["kind"], "result", restored)
        self.assertEqual(deck.read().value, start.value)
        self.assertIsNone(self.s.preferences.walk)

    def test_battery_styles_and_partial_name(self):
        battery = lookup("bar", "battery-skin")
        self.assertIs(battery.read().stored, INHERIT)
        start = self.ask("What can the battery look like?")
        self.showing(start)
        self.assertEqual(start["listing"]["count"], len(battery.choices()))
        self.assertEqual({row.value for row in self.s.preferences.walk.state.items}, set(battery.choices()))
        self.assertNotEqual(start["title"], start["listing"]["now"])
        self.assertFalse(self.local.exists())
        self.assertEqual(self.ask("hea").get("kind"), "result")
        self.assertEqual(battery.read().value, "hearts")
        more = self.ask("keep going")
        picked = self.pick(more, "Use this one")
        self.assertEqual(picked.get("kind"), "result", picked)
        self.assertEqual(battery.label(battery.read().value), more["title"])
        self.assertEqual(self.pick(picked, w.PUT_BACK)["kind"], "result")
        self.assertIs(battery.read().stored, INHERIT)

    def test_current_choice_shows_the_named_picture_without_writing(self):
        self.ask("What can the battery look like?")
        battery = lookup("bar", "battery-skin")
        current = battery.label(battery.read().value)  # the Deck's own look
        same = self.ask(current)
        self.assertEqual(same["title"], current)
        self.assertTrue(same["listing"]["active"])
        self.assertFalse(same["listing"]["playing"])
        self.assertFalse(self.local.exists())
        self.assertIsNone(self.s.preferences.undo)

    def test_failed_second_try_keeps_the_original_return(self):
        battery = lookup("bar", "battery-skin")
        self.ask("What can the battery look like?")
        self.assertEqual(self.ask("hearts")["kind"], "result")
        self.ask("keep going")
        with patch.object(type(battery), "confirmed", side_effect=[False, True]):
            result = self.ask("potion")
        self.assertEqual(result["title"], w.SETTING_FAILED)
        self.assertEqual(battery.read().value, "hearts")
        self.assertEqual(self.pick(result, w.PUT_BACK)["kind"], "result")
        self.assertIs(battery.read().stored, INHERIT)

    def test_interrupt_and_resume_by_button_do_not_save(self):
        first = self.ask("What can the battery look like?")
        self.event(first, "list-interrupt")
        self.assertFalse(self.tick(first))
        second = self.event(first, "list-resume")
        self.assertEqual(second["listing"]["index"], 1)
        self.assertTrue(second["listing"]["playing"])
        self.assertFalse(self.local.exists())

    def test_labels_close_to_a_transition_still_name_the_visible_item(self):
        first = self.ask("Read me the battery styles")
        self.showing(first)
        next_one = self.tick(first)
        self.assertNotEqual(next_one["title"], first["title"])
        self.event(first, "list-interrupt")
        self.assertEqual(self.pick(first, "Use this one").get("kind"), "result")
        self.assertEqual(lookup("bar", "battery-skin").read().value, "hearts")
        self.assertFalse(self.event(first, "list-step"))
        self.assertFalse(self.event(next_one, "list-step"))

    def test_navigation_never_saves_anything(self):
        start = self.ask("list bar battery skin")
        self.showing(start)
        seen = {start["title"]}
        for text in ("no", "go back", "not that one", "slower", "stop", "keep going", "skip"):
            reply = self.ask(text)
            self.assertEqual(reply.get("kind"), "list", reply)
            self.assertNotIn("review", reply)
            self.assertFalse(self.local.exists())
            seen.add(reply["title"])
        for _ in range(start["listing"]["count"]):
            if reply["listing"]["phase"] == "finished":
                break
            reply = self.ask("skip")
            seen.add(reply["title"])
            self.assertNotIn("review", reply)
            self.assertFalse(self.local.exists())
        self.assertEqual(len(seen), start["listing"]["count"])
        self.assertEqual(reply["listing"]["phase"], "finished")
        self.assertEqual(self.ask("the one before")["kind"], "result")

    def test_same_adapter_for_notices_and_mouse_free_discovery(self):
        ordinary = self.ask("Move notices away from my subtitles")
        self.assertEqual(ordinary["category"], "notices.position")
        first = self.send("list-category")
        self.assertEqual(first["kind"], "list")
        second = self.tick(first)
        self.assertIsNone(notices.explicit("position"))
        result = self.ask("the second one")
        self.assertEqual(result["kind"], "result", result)
        self.assertIn(second["title"], result["written"])
        self.ask("Put it back")
        self.assertIsNone(notices.explicit("position"))
        self.assertEqual(self.ask("list notices duration").get("kind"), "list")
        self.assertIsNone(notices.explicit("duration"))

    def test_ambiguous_name_offers_only_matches(self):
        self.ask("list notices position")
        names = self.ask("bottom")
        self.assertEqual(names["title"], w.WHICH_ONE)
        self.assertEqual(len(names["choices"]), 2)
        for text in ("ooh yes", "this one", "third"):
            self.assertEqual(self.ask(text)["title"], w.WHICH_ONE)
        self.assertIsNone(notices.explicit("position"))
        chosen = self.ask("second")
        self.assertIn(names["choices"][1]["text"], chosen["title"])

    def test_manual_change_between_tries_wins(self):
        self.ask("What Decks are there?")
        self.assertEqual(self.ask("that one").get("kind"), "result")
        second = self.ask("keep going")
        self.owner("bro deck ride golden-era --no-hooks")
        answer = self.pick(second, "Use this one")
        self.assertEqual(answer["title"], w.SETTING_STALE)
        self.assertEqual(lookup("deck", "name").read().value, "golden-era")
        self.assertIsNone(self.s.preferences.undo)

    def test_mid_save_input_cannot_move_or_pick_the_next_item(self):
        current = self.ask("What can the battery look like?")
        c = lookup("bar", "battery-skin")
        original = type(c).write
        frames = []
        reading = threading.Event()

        def push(reply):
            frames.append((reply["frame"], threading.current_thread()))
            reading.set()

        self.s.push = push

        def save(control, before, value):
            self.assertTrue(self.s.preferences.walk.state.saving)
            self.assertTrue(reading.wait(5))
            self.assertFalse(self.ask("the second one"))
            self.assertFalse(self.tick(current))
            self.assertFalse(self.event(current, "list-interrupt"))
            return original(control, before, value)
        with patch.object(type(c), "write", save):
            picked = self.event(current, "list-pick")
        self.assertEqual(picked.get("kind"), "result", picked)
        self.assertEqual(c.read().value, "hearts")
        self.assertFalse(self.s.preferences.walk.state.saving)
        self.assertTrue(frames)
        self.assertIn("cpu", frames[0][0])
        self.assertFalse(frames[0][1].is_alive())

    def test_decline_teaching_and_two_actions_cannot_be_picks(self):
        for text in ("don't use the second one", "what's the command for hearts?", "when should I use hearts",
                     "not hearts", "hearts and potion", "hearts; turn on dark mode", "ooh; that one",
                     "ooh, that one, then hide the battery", "ooh & yes"):
            with self.subTest(text=text):
                self.ask("What can the battery look like?")
                self.ask(text)
                self.assertFalse(self.local.exists())
        self.ask("What Decks are there?")
        self.send("fold")
        self.assertIsNone(self.s.preferences.walk)


class Mouse(Browsing, MouseCase):
    def test_mouse_effects_use_shipped_previews_and_only_installed_choices(self):
        first = self.ask("Read me the mouse effects")
        self.showing(first)
        self.assertEqual(first["listing"]["count"], len(mouse.catalog()))
        self.assertEqual(first["listing"]["now"], "Plasma")
        self.assertFalse(mouse.state_file().exists())
        self.assertFalse(mouse.state_file().with_name("mouse.lock").exists())
        for _ in range(3):
            first = self.tick(first)
        self.assertEqual(first["listing"]["phase"], "more")
        self.assertTrue(self.ask("more")["listing"]["playing"])
        applied = self.ask("hacker")
        self.assertEqual(applied.get("kind"), "result", applied)
        self.assertEqual(self.effect.read().value, "hackerman")
        self.ask("keep going")
        self.assertEqual(self.ask("dry ice")["kind"], "result")
        self.assertEqual(self.effect.read().value, "dryice")
        self.assertEqual(self.ask("put it back")["kind"], "result")
        self.assertIs(self.effect.read().stored, INHERIT)


if __name__ == "__main__":
    unittest.main()
