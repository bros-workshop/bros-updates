"""tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_playback.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import shlex
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "mixer/test")]
import graph
import session
import playback
import words
import mixer


MOVE = "Move Discord to my headset for twenty minutes"


class Playback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = graph.Graph()
        cls.addClassCleanup(cls.graph.close)
        cls.graph.start()
        for name, record in [("Discord", False), ("Discord", False), ("Firefox", False), ("Discord", True)]:
            p = graph.Player(name, record=record)
            cls.addClassCleanup(p.stop)
        cls.graph.wait(lambda: len([s for s in mixer.read_state()["streams"] if s["effective"]]) == 4, "private streams")

    def setUp(self):
        self.s = session.Session()
        self.addCleanup(self.s.jobs.clear)
        self.view("open")

    def view(self, kind, **fields):
        return self.s.receive(dict(type=kind, **fields))["view"]

    def ask(self, text):
        return self.view("ask", text=text)

    def choose(self, view, label):
        choice = next(c for c in view["choices"] if label in c["text"])
        return self.view("choose", id=choice["id"])

    def approve(self, card):
        return self.view("approve", review=card["review"])

    def test_explicit_review_stays_read_only_until_one_current_card_is_approved(self):
        with patch.object(mixer, "op_override_start", side_effect=AssertionError("unexpected move")):
            card = self.ask("review " + MOVE)
            self.assertIn("20 minutes", card["title"])
            taught = self.ask("What’s the command for that?")
            self.assertEqual(taught["code"], "bro mixer move Discord 'Arctis Headset' for 20 minutes")
            self.assertEqual(self.approve(card)["title"], words.EXPIRED)
            for text in ("yes", "do it", "move Discord to my headset for a year", "sudo reboot",
                         "yes; rm -rf /", "$(touch example)", "move Discord to my microphone"):
                card = self.ask("review " + MOVE)
                self.assertNotIn("review", self.ask(text))
                self.assertEqual(self.approve(card)["title"], words.EXPIRED)
            self.assertFalse(session.command("mixer route", "--recording"))
            self.assertFalse(session.command("mixer move", "$(echo hello)"))
            card = self.ask("review " + MOVE)
            self.view("home")
            self.assertEqual(self.approve(card)["title"], words.EXPIRED)
            card = self.ask("review " + MOVE)
            with patch.object(playback, "clock", return_value=playback.clock() + 46):
                self.assertEqual(self.approve(card)["title"], words.EXPIRED)
            card = self.ask("review " + MOVE)
            self.s.receive(dict(type="fold"))
            self.assertEqual(self.approve(card)["title"], words.EXPIRED)

    def test_changed_after_timer_arming_makes_no_route_write(self):
        card = self.ask("review " + MOVE)
        fresh = mixer.fresh_app

        def replaced(ak, kind):
            st, app, side = fresh(ak, kind)
            app["streams"][0]["serial"] += 1
            return st, app, side

        with patch.object(mixer, "fresh_app", replaced), patch.object(mixer, "apply_route", side_effect=AssertionError("write")):
            result = self.approve(card)
        self.assertEqual(result["title"], words.CHANGED)
        self.assertFalse(mixer.load_overrides())
        self.assertEqual(self.approve(card)["title"], words.EXPIRED)

    def test_follow_up_keeps_app_and_duration_and_asks_between_two_headsets(self):
        with patch.object(mixer, "op_override_start", side_effect=AssertionError("unexpected move")):
            first = self.ask("review move Discord to Mystery Box for ten minutes")
            self.assertIn("review", first)
            other = self.ask("Do that for the headphones too")
            self.assertEqual(other["command"], "bro mixer move Discord 'Arctis Headset' for 10 minutes")
            self.assertIn("review", other)
            st = mixer.read_state()
            target = mixer.find_device(st["devices"], "headset", "output")
            st["devices"].append(dict(target, label="Headphones", name="other", serial=target["serial"] + 100))
            with patch.object(mixer, "read_state", return_value=st):
                ask = self.ask("Use the headphones")
                self.assertNotIn("review", ask)
                self.assertEqual(len(ask["choices"]), 2)
                self.assertIn("review", self.choose(ask, "Arctis"))
            self.assertFalse(mixer.load_overrides())

    def test_changed_before_approval_and_ambiguous_output(self):
        card = self.ask("review " + MOVE)
        st = mixer.read_state()
        target = mixer.find_device(st["devices"], "headset", "output")
        target["serial"] += 1
        with patch.object(mixer, "read_state", return_value=st), patch.object(mixer, "arm_timer") as timer:
            self.assertEqual(self.approve(card)["title"], words.CHANGED)
            timer.assert_not_called()
            st["devices"].append(dict(target, name="other-headset"))
            self.assertNotIn("review", self.ask("review " + MOVE))
        self.assertFalse(mixer.load_overrides())

    def test_busy_mixer_and_unavailable_timer(self):
        card = self.ask("review " + MOVE)
        with mixer.route_lock():
            self.assertEqual(self.approve(card)["title"], words.UI["error"])
        with patch.object(mixer, "arm_timer", side_effect=mixer.MixerError("unavailable")):
            self.assertEqual(self.approve(self.ask("review " + MOVE))["title"], words.UI["error"])
        self.assertFalse(mixer.load_overrides())
        self.assertTrue(playback.inspect(mixer.read_state(), "Discord").follows)

    def test_manual_change_wins_over_old_put_back_card(self):
        moved = self.approve(self.ask("review " + MOVE))
        undo = self.ask("review put my sound back")
        with mixer.route_lock():
            mixer.op_move("Discord", "Mystery Box")
        try:
            self.assertNotEqual(self.approve(undo).get("kind"), "result")
            self.assertEqual(playback.inspect(mixer.read_state(), "Discord").current.label, "Mystery Box")
        finally:
            with mixer.route_lock():
                mixer.op_move("Discord", "default")

    def test_no_unverified_success(self):
        card = self.ask("review " + MOVE)
        with patch.object(mixer, "op_override_start", return_value={"ok": True, "remembered_saved": True}):
            self.assertEqual(self.approve(card)["title"], words.UI["error"])
        with patch.object(mixer, "read_state", side_effect=mixer.MixerError("internal detail")):
            self.assertEqual(self.ask("where is Discord playing?")["title"], words.NO_AUDIO)

    def test_taught_command_matches_the_existing_cli(self):
        self.ask("review " + MOVE)
        line = self.ask("What's the command for that?")["code"]
        self.assertFalse(mixer.load_overrides())
        # Exercise the independently specified command in this private graph.
        # Neither the card nor the test executes generated text.
        expected = ["mixer", "move", "Discord", "Arctis Headset", "for", "20", "minutes"]
        self.assertEqual(shlex.split(line), ["bro", *expected])
        subprocess.run([ROOT / "bin/bro", *expected], check=True, capture_output=True, timeout=20)
        record, = mixer.load_overrides()
        try:
            self.assertEqual(record["deadline"] - record["created"], 1200)
            self.assertEqual(playback.inspect(mixer.read_state(), "Discord").current.label, "Arctis Headset")
        finally:
            with mixer.route_lock():
                mixer.op_expire(record["id"], "back")
        self.assertTrue(playback.inspect(mixer.read_state(), "Discord").follows)

    def test_clear_move_and_early_return_without_review(self):
        before = mixer.read_state()
        firefox = playback.inspect(before, "Firefox")
        original = playback.inspect(before, "Discord")
        try:
            moved = self.ask(MOVE)
            self.assertEqual(moved.get("kind"), "result", moved)
            self.assertNotIn("review", moved)
            current = mixer.read_state()
            self.assertEqual(playback.inspect(current, "Firefox"), firefox)
            self.assertEqual(playback.inspect(current, "Discord").current.label, "Arctis Headset")
            self.assertEqual(self.choose(moved, words.PUT_BACK).get("kind"), "result")
            self.assertEqual(playback.inspect(mixer.read_state(), "Discord"), original)
            finding = self.ask("Where is Discord playing?")
            again = self.choose(finding, "Arctis")
            self.assertEqual(again.get("kind"), "result", again)
            self.assertEqual(self.ask("put my sound back").get("kind"), "result")
            self.assertEqual(playback.inspect(mixer.read_state(), "Discord"), original)
        finally:
            self.stop_overrides()

    def stop_overrides(self):
        with mixer.route_lock():
            for r in mixer.load_overrides():
                mixer.op_expire(r["id"], "back")

    def test_sound_questions_and_multi_part_requests_are_read_only(self):
        with patch.object(mixer, "op_override_start", side_effect=AssertionError("unexpected move")):
            reply = self.ask("Is the sound loud?")
            self.assertEqual(reply.get("ability"), "playback.level")
            self.assertIn("Laptop Speakers", reply["title"])
            self.assertIn("Laptop Speakers", self.ask("I can't hear anything")["title"])
            for text in ("Why can't I hear Discord?", "Discord is not playing sound", "I cannot hear Discord"):
                result = self.ask(text)
                self.assertIn("Discord", result["title"])
                self.assertIn("Laptop Speakers", result["title"])
                self.assertIn("Arctis Headset", result["written"])
                self.assertNotIn("review", result)
            for text in ("don't " + MOVE, "what if I " + MOVE, "what's the command to " + MOVE,
                         MOVE + " and hide the battery", "turn on dark mode, then " + MOVE,
                         MOVE + "; play something", MOVE + " or move Firefox to my headset"):
                with self.subTest(text=text):
                    answer = self.ask(text)
                    self.assertNotIn("review", answer)
                    self.assertIsNone(self.s.playback.review)
        self.assertFalse(mixer.load_overrides())

    def test_two_app_names_are_offered_and_the_selected_move_keeps_its_length(self):
        try:
            reply = self.ask("Move o to my headset for ten minutes")
            self.assertEqual(reply.get("title"), words.WHICH_APP_MOVE, reply)
            self.assertEqual({c["text"] for c in reply["choices"]}, {"Firefox", "Discord"})
            self.assertFalse(mixer.load_overrides())
            result = self.choose(reply, "Firefox")
            self.assertEqual(result.get("kind"), "result", result)
            entry, = mixer.load_overrides()
            self.assertEqual(entry["deadline"] - entry["created"], 600)
            self.assertEqual(playback.inspect(mixer.read_state(), "Firefox").current.label, "Arctis Headset")
            self.assertEqual(playback.inspect(mixer.read_state(), "Discord").current.label, "Laptop Speakers")
        finally:
            self.stop_overrides()

    def test_two_outputs_with_the_same_role_are_named(self):
        st = mixer.read_state()
        target = mixer.find_device(st["devices"], "headset", "output")
        st["devices"].append(dict(target, name="second-headset", serial=300042, label="Spare Headset"))
        with patch.object(mixer, "read_state", return_value=st), patch.object(mixer, "arm_timer") as timer:
            reply = self.ask(MOVE)
        timer.assert_not_called()
        self.assertNotIn("review", reply)
        self.assertEqual(set(c["text"] for c in reply["choices"]), {"Arctis Headset", "Spare Headset"})

    def test_undo_asks_when_two_results_can_be_put_back(self):
        from controls import notices
        self.assertIsNone(notices.explicit("duration"))
        try:
            self.assertEqual(self.ask("set notices duration 150").get("kind"), "result")
            self.assertEqual(self.ask(MOVE).get("kind"), "result")
            question = self.ask("Put it back")
            self.assertEqual(question["title"], words.WHICH_RETURN)
            self.assertIn("Discord", question["written"])
            self.assertIn("Notice duration", question["written"])
            self.assertTrue(mixer.load_overrides())
            self.assertEqual(notices.explicit("duration"), 150)
            self.assertEqual(self.choose(question, "Discord").get("kind"), "result")
            self.assertFalse(mixer.load_overrides())
            self.assertEqual(notices.explicit("duration"), 150)
            self.assertEqual(self.ask("put it back").get("kind"), "result")
            self.assertIsNone(notices.explicit("duration"))
        finally:
            self.stop_overrides()
            notices.reset("duration")

    def test_failed_move_check_restores_only_the_live_override(self):
        original = playback.inspect(mixer.read_state(), "Discord")
        start = mixer.op_override_start
        def incomplete(*args, **kwargs):
            return dict(start(*args, **kwargs), remembered_saved=False)
        try:
            with patch.object(mixer, "op_override_start", side_effect=incomplete):
                reply = self.ask(MOVE)
            self.assertEqual(reply["title"], words.UI["error"], reply)
            self.assertIn("back on Laptop Speakers", reply["body"])
            self.assertFalse(mixer.load_overrides())
            self.assertEqual(playback.inspect(mixer.read_state(), "Discord"), original)
        finally:
            self.stop_overrides()

    def test_move_and_return_only_one_apps_playback(self):
        st = mixer.read_state()
        def other(data):
            return sorted((s["serial"], s["effective"], s["chosen"]) for s in data["streams"]
                          if s["app"] != "Discord" or s["kind"] == mixer.RECORDING)
        help_card = self.ask("What can you do?")
        self.assertIn("sound", [c["id"] for c in help_card["choices"]])
        apps = self.choose(help_card, "sound")
        finding = self.choose(apps, "Discord")
        self.assertIn("Laptop Speakers", finding["title"])
        self.assertIn("Laptop Speakers", self.ask("where is Discord playing?")["title"])
        card = self.ask("review " + MOVE)
        self.assertEqual(card["source"], "Laptop Speakers")
        self.assertEqual(card["target"], "Arctis Headset")
        self.assertEqual(card["body"], "All of Discord's sound moves. Other apps and your mic stay put. "
                         "It goes back by itself after 20 minutes, or sooner if you choose Put back.")
        self.assertFalse(mixer.load_overrides())
        self.s.receive(dict(type="sample"))
        result = self.approve(card)
        self.assertEqual(result.get("kind"), "result", result)
        self.assertEqual(result["body"], words.MOVED.format(end=playback.ends(result["deadline"])))
        moved = mixer.read_state()
        self.assertEqual(other(moved), other(st))
        self.assertEqual(moved["default"], st["default"])
        app = mixer.find_app(moved["apps"], "Discord")
        self.assertEqual([s["effective"] for s in app["streams"]], ["mixer-headset"] * 2)
        self.assertEqual(app["remembered"]["route"], "mixer-headset")
        record, = moved["overrides"]
        self.assertEqual(record["deadline"] - record["created"], 1200)
        undo = self.ask("review put my sound back")
        self.assertEqual(undo["command"], "bro mixer back " + record["id"])
        self.assertTrue(mixer.load_overrides())
        self.assertEqual(undo["target"], "Laptop Speakers")
        self.assertTrue(mixer.load_overrides())
        undone = self.ask("put my sound back")
        self.assertEqual(undone.get("kind"), "result", undone)
        final = mixer.read_state()
        self.assertFalse(final["overrides"])
        self.assertEqual(other(final), other(st))
        self.assertEqual(final["default"], st["default"])
        self.assertTrue(playback.inspect(final, "Discord").follows)
        self.assertEqual(self.approve(card)["title"], words.EXPIRED)


if __name__ == "__main__":
    unittest.main()
