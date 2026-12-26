"""tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_speakers.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "mixer/test")]
import graph
import session
import mixer
import speakers
import words as w

HEADSET, LAPTOP = "Arctis Headset", "Laptop Speakers"


def now():
    st = mixer.read_state()
    default = st["default"]["output"]
    return mixer.label_for(st, default["effective"]), default["chosen_set"]


def playing(app):
    st = mixer.read_state()
    return {mixer.label_for(st, s["effective"]) for s in st["streams"] if s["app"] == app}


class Speakers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = graph.Graph()
        cls.addClassCleanup(cls.graph.close)
        cls.graph.start()
        for app in ("Firefox", "Discord"):
            cls.addClassCleanup(graph.Player(app).stop)
        cls.graph.wait(lambda: len([s for s in mixer.read_state()["streams"] if s["effective"]]) == 2, "two linked streams")

    def setUp(self):
        self.worker = session.Session()
        self.addCleanup(self.worker.jobs.clear)
        self.worker.receive(dict(type="open"))
        if now()[1]:
            mixer.restore_automatic_output(review=lambda *a: None)
        mixer.op_default("output", LAPTOP)

    def ask(self, text):
        return self.worker.receive(dict(type="ask", text=text))["view"]

    def click(self, view, text):
        key = next(c["id"] for c in view["choices"] if text in c["text"])
        return self.worker.receive(dict(type="choose", id=key))["view"]

    def test_all_sound_moves_at_once_and_comes_back(self):
        for text in ("Play sound through my headphones", "Use my headset", "Can you switch the sound to my headphones?",
                     "Use my headphones for all sound", "put everything on the headset", "switch to my earbuds",
                     "play all my sound on the arctis headset", "make my headset the default output"):
            with self.subTest(text):
                card = self.ask(text)
                self.assertEqual((card["title"], now()), (w.OUTPUT_DONE.format(label=HEADSET), (HEADSET, True)), card)
                self.graph.wait(lambda: playing("Firefox") == {HEADSET}, "Firefox on the headset")
                back = self.click(card, w.PUT_BACK)
                self.assertEqual((back["title"], now()), (w.OUTPUT_DONE.format(label=LAPTOP), (LAPTOP, True)), back)
                self.assertFalse(back.get("choices"))

    def test_saying_put_it_back_works_too(self):
        for text in ("put it back", "put my sound back", "undo that"):
            self.ask("use my headphones")
            self.assertEqual(now()[0], HEADSET)
            self.ask(text)
            self.assertEqual(now()[0], LAPTOP, text)

    def test_an_automatic_output_is_automatic_again(self):
        mixer.restore_automatic_output(review=lambda *a: None)
        first = now()
        self.assertFalse(first[1])
        other = HEADSET if first[0] != HEADSET else LAPTOP
        card = self.ask("play the sound on " + other)
        self.assertEqual(now(), (other, True), card)
        self.click(card, w.PUT_BACK)
        self.assertEqual(now(), first)

    def test_a_choice_made_by_hand_since_is_left_alone(self):
        card = self.ask("use my headphones")
        mixer.op_default("output", "Mystery Box")
        self.assertEqual(self.click(card, w.PUT_BACK)["title"], w.CHANGED)
        self.assertEqual(now(), ("Mystery Box", True))
        self.assertIsNone(self.worker.actions["speakers"].undo)

    def test_an_output_that_is_not_connected_changes_nothing(self):
        card = self.ask("play my sound on the tv")
        self.assertEqual((card["title"], card["body"]), (w.OUTPUT_MISSING, w.OUTPUT_CONNECT.format(label=LAPTOP)))
        self.assertEqual(self.ask("use my speakers")["title"], w.OUTPUT_ALREADY.format(label=LAPTOP))
        self.assertEqual(now()[0], LAPTOP)

    def test_questions_only_show_it(self):
        with patch.object(mixer, "op_default", side_effect=AssertionError):
            for text in ("Can I use my headphones for all sound?", "What would use my headphones do?",
                         "Don’t use my headphones", "use my headphones if they’re connected",
                         "use my headphones and mute the sound", "review use my headphones", "use my headphones tomorrow",
                         "put everything on my backpack", "switch the sound to half"):
                self.ask(text)
        self.assertEqual(now()[0], LAPTOP)

    def test_a_muted_output_and_an_app_with_its_own_are_said(self):
        mixer.op_mute(HEADSET, "on")
        mixer.op_move("Discord", LAPTOP)
        try:
            card = self.ask("use my headphones")
            self.assertEqual(card["body"], w.OUTPUT_MUTED.format(label=HEADSET) + " " + w.OUTPUT_OWN)
            self.assertEqual(card["detail"], w.APP_OUTPUT.format(app="Discord", output=LAPTOP))
        finally:
            mixer.op_move("Discord", "default")
            mixer.op_mute(HEADSET, "off")

    def test_two_that_fit_are_a_choice(self):
        st = mixer.read_state()
        for device in st["devices"]:
            if device["label"] == "Mystery Box":
                device["type"] = "headset"
        with patch.object(mixer, "read_state", return_value=st):
            card = self.ask("use my headset")
        self.assertEqual({c["text"] for c in card["choices"]}, {HEADSET, "Mystery Box"})
        self.click(card, HEADSET)
        self.assertEqual(now()[0], HEADSET)


if __name__ == "__main__":
    unittest.main()
