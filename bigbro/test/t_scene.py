"""tools/testguard run python3 -IB bigbro/test/t_scene.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import copy
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from t_quiet import Switch
from t_screen import status
from lingo import grammar
from notices import quiet
import scene
import screen
import session
import words as w


class Scenes(SessionCase):
    def setUp(self):
        super().setUp()
        self.switch = Switch()
        self.colors = status(True)
        self.colors["override"]["revision"] = 22
        self.log = []
        self.after = lambda: None
        self.reject = self.offline = False
        for owner in (patch.object(quiet, "_call", self.switch), patch.object(screen.afterglow, "request", self.call)):
            owner.start()
            self.addCleanup(owner.stop)

    def reset_colors(self):
        version = self.colors["override"]["revision"] + 1
        self.colors = status(True)
        self.colors["override"]["revision"] = version

    def call(self, name, *args):
        if self.offline:
            raise screen.afterglow.Stop("")
        current = self.colors["override"]
        if current["until"] and current["until"] <= time.time():
            self.reset_colors()
            current = self.colors["override"]
        if name == "afterglow-status":
            return copy.deepcopy(self.colors)
        self.assertEqual(name, "afterglow-timer")
        mode = args[0]
        end, revision, ticket = map(int, args[1:])
        if self.reject or revision != current["revision"]:
            raise screen.afterglow.Stop("")
        self.log.append((mode, end, revision, ticket))
        if mode == "resume":
            self.assertEqual((end, ticket), (0, 0))
            self.assertGreater(current["until"], time.time())
            self.reset_colors()
        else:
            self.assertIn(mode, ("on", "off"))
            self.assertEqual(current["mode"], "none")
            self.assertGreater(end, time.time())
            self.colors.update(state="warming" if mode == "on" else "paused",
                               override=dict(mode=mode, until=end, revision=ticket), next_change=end,
                               shown=dict(warmth=.42 if mode == "on" else 0, light=.93 if mode == "on" else 1))
        answer = copy.deepcopy(self.colors)
        hook, self.after = self.after, lambda: None
        hook()
        return answer

    def hold(self, words="Hold this scene for 25 minutes"):
        result = self.approve(self.ask(words))
        self.assertIn("deadline", result, result)
        return result

    def test_review_both_once_and_return_from_reopened_window(self):
        menu = self.ask("Hold the current scene")
        card = self.pick(menu, "25 minutes")
        self.assertIn("42%", card["written"])
        self.assertIn("25 minutes", card["written"])
        self.assertIn("notifications", card["body"].lower())
        self.assertFalse(self.switch.writes or self.log)
        self.assertEqual(card["command"], "bro bigbro scene current 25")
        result = self.approve(card)
        self.assertEqual(self.log, [("on", result["deadline"], 22, self.switch.state.revision)])
        self.assertEqual(self.switch.state.until, result["deadline"])
        self.assertEqual(result["choices"][0]["text"], w.PUT_BACK)
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.send("fold")
        self.s = session.Session()
        self.addCleanup(self.s.jobs.clear)
        self.send("open")
        self.assertEqual(self.ask("Put it back")["title"], w.SCENE_BACK)
        self.assertFalse(self.switch.state.on)
        self.assertEqual(self.colors["override"]["mode"], "none")

    def test_movie_and_early_return_by_name(self):
        choices = self.ask("bro bigbro scene movie")
        self.assertEqual(len(choices["choices"]), 3)
        card = self.ask("the second one")
        self.assertIn(w.GLOW_ORIGINAL, card["body"])
        self.assertIn("2 hours", card["title"])
        result = self.approve(card)
        self.assertEqual(self.log[0][0], "off")
        self.assertEqual(result["command"], "bro bigbro scene movie 120")
        self.assertEqual(self.ask("Check my scene")["deadline"], result["deadline"])
        self.assertEqual(self.ask("End movie night")["title"], w.SCENE_BACK)
        self.assertEqual(self.log[-1][0], "resume")
        self.assertFalse(self.switch.state.until)

    def test_expiry_and_unrelated_timers(self):
        end = self.hold()["deadline"]
        with patch.object(time, "time", return_value=end + 1):
            info = self.ask("when does the scene end")
            self.assertEqual(info["title"], w.SCENE_NONE)
            self.assertIsNone(self.s.scene.active())
        self.assertEqual(len(self.log), 1)
        self.assertEqual(len(self.switch.writes), 1)
        unrelated = int(time.time()) + 3600
        self.switch.state = quiet.Status(True, unrelated, 707)
        self.colors.update(override=dict(mode="on", revision=708, until=unrelated), next_change=unrelated)
        self.assertEqual(self.ask("End the scene")["title"], w.SCENE_NONE)
        self.assertNotIn("review", self.ask("hold this scene for 30 minutes"))
        self.assertEqual(len(self.log), 1)
        self.assertEqual(len(self.switch.writes), 1)

    def test_color_replaced_even_at_same_second_and_later_quiet_switch(self):
        result = self.hold("bro bigbro scene movie 60m")
        self.colors["override"]["revision"] = 543
        self.assertEqual(self.pick(result, w.PUT_BACK)["title"], w.DND_BACK)
        self.assertFalse(self.switch.state.on)
        self.assertEqual(self.colors["override"]["revision"], 543)
        self.assertEqual(len(self.log), 1)
        self.reset_colors()
        self.hold()
        self.switch.manual(True)
        self.assertEqual(self.ask("put it back")["title"], w.SCENE_COLORS_BACK)
        self.assertEqual(self.log[-1][0], "resume")
        self.assertTrue(self.switch.state.on)

    def test_owner_refusal_or_changed_settings_roll_back_only_our_timers(self):
        self.reject = True
        result = self.approve(self.ask("bro bigbro scene movie 120m"))
        self.assertEqual(result["title"], w.SETTING_FAILED)
        self.assertFalse(self.switch.state.on)
        self.assertFalse(self.log)
        self.reject = False
        self.after = lambda: self.switch.manual(True)
        result = self.approve(self.ask("bro bigbro scene movie 120m"))
        self.assertEqual(result["title"], w.SETTING_FAILED)
        self.assertTrue(self.switch.state.on)
        self.assertEqual(self.log[-1][0], "resume")
        self.switch.manual()
        self.after = lambda: self.colors.update(outputs=[dict(name="test", ok=False)])
        result = self.approve(self.ask("hold my scene for 25 minutes"))
        self.assertEqual(result["title"], w.SETTING_FAILED)
        self.assertFalse(self.switch.state.on)
        self.assertEqual(self.log[-1][0], "resume")

    def test_unsupported_stale_or_partly_faded(self):
        card = self.ask("bro bigbro scene movie 60m")
        self.switch.manual()
        self.assertEqual(self.approve(card)["title"], w.SCENE_CHANGED)
        card = self.ask("bro bigbro scene movie 60m")
        self.colors["override"]["revision"] += 1
        self.assertEqual(self.approve(card)["title"], w.SCENE_CHANGED)
        self.colors["shown"]["warmth"] = .28
        self.assertEqual(self.ask("hold this scene for 25 minutes")["title"], w.SCENE_FADING)
        self.colors["override"].pop("revision")
        self.assertEqual(self.ask("bro bigbro scene movie")["title"], w.SCENE_GLOW)
        self.assertFalse(self.switch.writes or self.log)

    def test_owner_unavailable_during_return(self):
        result = self.hold()
        self.offline = True
        failed = self.pick(result, w.PUT_BACK)
        self.assertEqual(failed["title"], w.SETTING_FAILED)
        self.assertFalse(self.switch.state.on)
        self.offline = False
        self.assertEqual(self.pick(failed, w.PUT_BACK)["title"], w.SCENE_COLORS_BACK)
        self.assertEqual(self.colors["override"]["mode"], "none")

    def test_only_a_visible_review_can_start_a_scene(self):
        for text in ("Don't hold the current scene", "What would movie night for 2 hours look like?",
                     "hold the scene for an hour and mute the sound", "movie night for TWO minutes if I’m home",
                     "hold this scene for 30 seconds", "movie night for 2e1 hours", "movie night for -2 hours"):
            self.assertNotIn("review", self.ask(text), text)
        code = self.ask("What's the command for movie night for 2 hours?")
        self.assertEqual(code["code"], "bro movie night for 2 hours")
        self.assertIsNone(self.s.scene.review)
        with self.assertRaises(ValueError):
            self.s.plan("scene.hold", colors="current", minutes=True)
        with self.assertRaises(ValueError):
            self.s.plan("scene.hold", colors="start a command", minutes=30)
        self.assertIn("review", self.s.plan("scene.hold", colors="movie", minutes=30))
        self.assertFalse(self.switch.writes or self.log)

    def test_launcher_and_lingo_can_only_open_a_review(self):
        for text, expected in (("hold this scene for 25 minutes", ["current", "25m"]),
                               ("end my scene", ["resume"])):
            matches, state = grammar.resolve(text, cat=session.sentences(), fuzzy=False)
            self.assertEqual(state, "ok", text)
            self.assertEqual(list(matches[0].argv), ["bigbro", "scene", *expected])
        self.assertIsNone(scene.launch("current:25;bad"))
        with patch.dict(os.environ, HYPRBRO_BIGBRO_SCENE="movie:120m"):
            self.s = session.Session()
            self.addCleanup(self.s.jobs.clear)
            card = self.send("open")
            self.assertIn("review", card)
            self.assertIn("2 hours", card["title"])
            self.send("fold")
            self.assertNotIn("review", self.send("open"))
        self.assertFalse(self.log or self.switch.writes)


if __name__ == "__main__":
    unittest.main()
