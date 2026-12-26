"""tools/testguard run python3 -IB bigbro/test/t_deck_choices.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from controls import lookup, INHERIT
from longboard import deck, env
import words as w


class Looks(SessionCase):
    def setUp(self):
        super().setUp()
        os.environ["GSETTINGS_BACKEND"] = "memory"
        self.owner("bro deck ride golden-era --no-hooks")

    def apply_and_return(self, card, key, target, previous=INHERIT):
        control = lookup(*key.split(".", 1))
        original = control.read()
        self.assertEqual(original.stored, previous)
        self.assertIn("review", card, card)
        self.assertIn(card["target"], card["spoken"])
        self.assertTrue(card["command"].startswith("bro set "))
        result = self.approve(card)
        self.assertEqual(result.get("kind"), "result", result)
        self.assertEqual(control.read().stored, target)
        back = self.review("put it back")
        self.assertIn("review", back, back)
        self.assertEqual(control.read().stored, target)
        self.assertEqual(self.approve(back).get("kind"), "result")
        restored = control.read()
        self.assertEqual((restored.stored, restored.value), (previous, original.value))
        self.assertIsNone(self.s.preferences.undo)

    def test_pointer_applies_real_fit_choice(self):
        # Use the installed Adwaita theme so Fit need not build an animated set in every sandbox.
        self.owner("bro deck set cursor.theme Adwaita --all")
        menu = self.ask("Make the pointer bigger")
        self.assertEqual([c["text"] for c in menu["choices"][:3]], ["64 px", "72 px", "96 px"])
        self.assertTrue(all(c["image"].startswith("file:") for c in menu["choices"][:3]))
        card = self.review("second")
        self.assertEqual(card["command"], "bro set cursor size 72")
        self.assertEqual(self.owner("bro cursor get size").strip(), "48")
        self.apply_and_return(card, "cursor.size", 72)
        self.assertEqual(self.owner("bro cursor get size").strip(), "48")
        self.assertEqual(deck.read_overrides()["all"], {"cursor": {"theme": "Adwaita"}})

    def test_device_cap_excludes_unusable_pointer_sizes(self):
        Path(os.environ["HYPRBRO_RIG"]).write_text('{"caps":{"displaylink":true}}')
        choices = self.ask("Make my pointer bigger")["choices"]
        self.assertEqual([c["text"] for c in choices], ["64 px"])
        self.assertNotIn("review", self.ask("set cursor size 96"))
        self.assertNotIn("review", self.ask("set cursor displaylink cap false"))

    def test_fonts_are_independent_across_decks(self):
        for goal, key, mono in (("Make the text easier to read everywhere", "font-ui-size", False),
                                ("Make the terminal easier to read without enlarging everything", "font-mono-size", True)):
            with self.subTest(key=key):
                proposal = self.ask(goal)
                self.assertEqual([(p["fontSize"], p["mono"]) for p in proposal["choices"]],
                                 [(12, mono), (13, mono), (15, mono)])
                card = self.review("second")
                self.assertIn("across Decks", card["body"])
                self.assertNotIn("-", card["command"])
                self.apply_and_return(card, "style." + key, 13)

    def test_precise_text_step_is_one_verified_point_and_returns_to_inherited(self):
        control = lookup("style", "font-ui-size")
        for near in ("Don't make the text bigger", "What would make the text bigger look like?",
                     "Make the text bigger and turn on dark mode"):
            self.ask(near)
            self.assertEqual(control.read().stored, INHERIT)
        self.assertEqual(self.ask("Make the text bigger").get("changed"), control.id)
        self.assertEqual(control.read().stored, 12)
        self.assertEqual(self.ask("Put it back")["kind"], "result")
        self.assertEqual(control.read().stored, INHERIT)

    def test_relative_text_step_reviews_only_the_next_point(self):
        self.ask("Make the text bigger")
        card = self.ask("A little more")
        self.apply_and_return(card, "style.font-ui-size", 13, previous=12)

    def test_appearance_keeps_a_saved_preference(self):
        self.owner("bro set style color scheme light")
        card = self.review("Switch apps to a dark appearance")
        self.assertIn("image", card["preview"])
        self.apply_and_return(card, "style.color-scheme", "dark", "light")

    def test_deck_preview_is_local_and_undo_reuses_the_same_owner(self):
        menu = self.ask("Use a different Deck")
        self.assertEqual(menu["ability"], "settings.choices")
        self.assertTrue(all(c.get("swatches") and c["image"].startswith("file:") for c in menu["choices"][:3]))
        self.assertNotIn("Zalgo", menu["written"])
        card = self.review("first")
        self.assertIn("wallpaper", card["body"])
        self.assertEqual(card["source"], "Golden Era")
        self.apply_and_return(card, "deck.name", "business", "golden-era")
        self.assertIn("golden-era", (env.state_dir() / "longboard/current").read_text())

    def test_deck_scope_and_preview(self):
        for goal, key, target in (("Give the windows square corners", "rounding", 0),
                                  ("Turn off the blur behind windows", "blur", False)):
            with self.subTest(key=key):
                card = self.review(goal)
                self.assertIn("Golden Era only", card["body"])
                self.assertTrue(card["preview"])
                self.apply_and_return(card, "windows." + key, target)
        self.ask("I can’t read text through transparent windows")
        card = self.review("third")
        self.assertEqual(card["target"], "100% opaque")
        before = lookup("windows", "opacity-inactive").read().value
        self.apply_and_return(card, "windows.opacity-active", 1)
        self.assertEqual(lookup("windows", "opacity-inactive").read().value, before)
        menu = self.ask("Help me tell the active window from the others")
        self.assertEqual(menu["choices"][0]["window"], "border")
        self.apply_and_return(self.review("second"), "windows.border", 4)

    def test_lingo_teaching_does_not_change_the_deck(self):
        before = deck.review_id()
        for text, expected in (("switch my deck to golden era", "bro set deck name golden era"),
                               ("turn off the blur behind windows", "bro set windows blur false"),
                               ("set windows opacity active 0.8", "bro set windows opacity active 0.8"),
                               ("set style font ui size 15", "bro set style font ui size 15")):
            reply = self.ask("What's the command to " + text)
            self.assertEqual(reply.get("code"), expected, reply)
            self.assertIsNone(self.s.preferences.review)
        self.assertEqual(deck.review_id(), before)
        self.owner("bro set windows opacity active 0.8")
        self.assertEqual(lookup("windows", "opacity-active").read().stored, .8)
        self.owner("bro set deck name golden era")

    def test_the_deck_in_use_is_named_as_such(self):
        for request in ("ride the golden era deck", "switch my deck to the golden era deck", "ride golden era"):
            self.assertEqual(self.ask(request)["body"], w.SETTING_SAME, request)
        self.assertEqual(self.review("ride the business deck")["source"], "Golden Era")

    def test_later_changes_and_hidden_local_overrides_win(self):
        card = self.review("Give the windows square corners")
        self.owner("bro deck ride business --no-hooks")
        self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.owner("bro deck set cursor.size 42")
        self.assertNotIn("review", self.ask("set cursor size 63"))
        self.assertEqual(self.owner("bro cursor get size").strip(), "42")
        result = self.ask("set windows border 4")
        self.assertEqual(result.get("kind"), "result")
        card = self.review("put it back")
        self.owner("bro deck set window.border 7")
        self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.assertEqual(lookup("windows", "border").read().stored, 7)

    def test_reject_opt_in_custom_paths_and_broken_ride(self):
        for request in ("set deck name zalgo", "set deck name ../custom", "set deck name /tmp",
                        "set windows border 50000", "set cursor size -20", "reset deck name",
                        "set deck name business; do more", "set style font mono size 17; run me"):
            self.assertNotIn("review", self.ask(request), request)
        (env.state_dir() / "longboard/current").write_text("business\n")
        self.assertNotIn("review", self.ask("set deck name business"))
        self.assertNotIn("review", self.ask("set windows rounding 0"))
        self.assertEqual(json.loads(env.deck_file().read_text())["name"], "golden-era")

    def test_partial_write_goes_back_to_the_original_choice(self):
        from deck_choices import run_owner
        def partial(args, **options):
            self.assertTrue(run_owner(args, **options))
            if args[1] == "set":
                raise subprocess.TimeoutExpired(args, 12)
            return True
        card = self.review("set windows border 5")
        with patch("deck_choices.run_owner", side_effect=partial):
            failed = self.approve(card)
        self.assertEqual(failed["title"], w.SETTING_FAILED)
        self.assertIn("put 2 px back", failed["body"])
        self.assertIsNone(self.s.preferences.undo)
        self.assertIs(lookup("windows", "border").read().stored, INHERIT)


if __name__ == "__main__":
    unittest.main()
