"""tools/testguard run python3 -IB bigbro/test/t_speech_kit.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import speech_kit
import talk
import voice_setting
import words as w


class Offer(SessionCase):
    """A PC without the kit. The download is pretend, everything that reads it is real."""

    def setUp(self):
        super().setUp()
        self.now = dict(state="none", kit="full", done=0, total=684_000_000, say="")
        kit = speech_kit.kit()
        self.asked = []
        for name, value in dict(status=lambda which: dict(self.now), get=self.get, stop=self.stop).items():
            self.enterContext(patch.object(kit, name, value))

    def get(self, which):
        self.asked.append(which)
        self.now.update(state="getting")

    def stop(self):
        self.asked.append("stop")
        self.now.update(state="paused")

    def tick(self, **event):
        return self.s.receive(dict(type="jobs", job=self.s.jobs.focus or "", **event))

    def test_size_then_one_button_then_progress_then_stop(self):
        card = self.send("choose", id="speech-kit")
        self.assertIn("684 MB", card["body"])
        self.assertEqual([item["text"] for item in card["choices"]], [w.KIT_GET])
        self.assertEqual((self.asked, self.tick()["jobs"]["poll"]), ([], False))
        reply = self.s.receive(dict(type="choose", id=card["choices"][0]["id"]))
        self.assertEqual((self.asked, reply["view"]["jobId"], reply["jobs"]["poll"]), (["full"], "speech-kit", True))
        self.now.update(done=171_000_000)
        reply = self.tick()
        self.assertEqual((reply["view"]["fraction"], reply["jobs"]["items"][0]["fraction"]), (.25, .25))
        self.assertIn("171 MB of 684 MB", reply["view"]["body"])
        reply = self.tick(stop="speech-kit")
        self.assertEqual((self.asked[-1], reply["jobs"]["poll"], reply["jobs"]["items"]), ("stop", False, []))
        self.assertEqual([item["text"] for item in reply["view"]["choices"]], [w.KIT_GO_ON])
        self.assertEqual(self.send("choose", id=reply["view"]["choices"][0]["id"])["jobId"], "speech-kit")
        self.now.update(state="ready")
        reply = self.tick()
        self.assertEqual((reply["view"]["title"], reply["jobs"]["poll"]), (w.KIT_READY, False))

    def test_another_answer_stays_while_it_goes_on(self):
        self.now.update(state="getting", done=1)
        self.ask("Hide the battery")
        reply = self.tick()
        self.assertNotIn("view", reply)
        self.assertEqual([item["id"] for item in reply["jobs"]["items"]], ["speech-kit"])
        self.assertEqual(self.send("job", id="speech-kit")["title"], w.KIT_GETTING)

    def test_why_it_stopped(self):
        self.now.update(state="failed", done=5, say="The disk is too full.")
        card = self.ask("get the full speech kit")
        self.assertEqual((card["title"], card["body"], card["choices"][0]["text"]), (w.KIT_STOPPED, "The disk is too full.", w.KIT_AGAIN))

    def test_hey_bro_asks_for_the_kit_first(self):
        for text in ("Turn on Hey Bro", "Review turn on Hey Bro"):
            self.assertIn("684 MB", self.ask(text)["body"])
        self.assertEqual(voice_setting.read(), {})
        self.assertNotIn(w.KIT_GET, [item["text"] for item in self.ask("turn off Hey Bro").get("choices", [])])
        self.assertEqual([item["id"] for item in self.ask("are you listening")["choices"]], ["speech-kit"])
        with patch.object(voice_setting, "wake_available", return_value=True):
            self.assertEqual(self.ask("Turn on Hey Bro").get("command"), "bro set bigbro hey bro on")


class Ears(unittest.TestCase):
    def test_a_hold_or_a_click_without_the_kit_opens_the_offer_and_no_microphone(self):
        said = []
        ears = talk.Talk(lambda **event: said.append(event))
        with patch.object(talk, "launch") as launch, patch.object(talk, "recorder") as recorder:
            ears.hold()
            ears.event('{"listen": true}')
        self.assertEqual([event for event in said if "kit" in event], [dict(kit=True)] * 2)
        self.assertFalse(launch.called or recorder.called or ears.held or ears.gate)


if __name__ == "__main__":
    unittest.main()
