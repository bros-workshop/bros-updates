"""tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_which_mic.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "mixer/test")]
import graph
import session
import mixer
import t_mics as cards
import words as w

BUILT_IN, HEADSET = "Built-in mic", "Headset mic"


def now():
    return mixer.current_microphone(mixer.read_state())["label"]


class Mics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cards.PROGRAM = cards.build()
        cls.graph = graph.Graph()
        cls.addClassCleanup(cls.graph.close)
        cls.graph.start()
        cls.laptop = cards.two_node_laptop()
        cls.addClassCleanup(cls.laptop.unplug)
        cls.graph.wait(lambda: now() == BUILT_IN, "the built-in microphone")

    def setUp(self):
        self.worker = session.Session()
        self.addCleanup(self.worker.jobs.clear)
        self.worker.receive(dict(type="open"))
        self.laptop.feel(phones="yes", mic2="no")
        self.graph.wait(lambda: any(d["label"] == HEADSET for d in mixer.read_state()["devices"]), "the headset")
        mixer.op_default("input", "built-in")
        mixer.op_mute(BUILT_IN, "off")
        mixer.op_mute(HEADSET, "off")

    def ask(self, text):
        return self.worker.receive(dict(type="ask", text=text))["view"]

    def click(self, view, text):
        key = next(c["id"] for c in view["choices"] if text in c["text"])
        return self.worker.receive(dict(type="choose", id=key))["view"]

    def test_a_headset_is_used_at_once_and_put_back(self):
        for text in ("Use my headset mic", "switch to the headset microphone", "Listen through my headset mic",
                     "my headset has a mic", "use the mic on my headset"):
            with self.subTest(text):
                card = self.ask(text)
                self.assertEqual((card["title"], now()), (w.MIC_USING.format(label=HEADSET), HEADSET), card)
                back = self.click(card, w.PUT_BACK)
                self.assertEqual((back["title"], now()), (w.MIC_USING.format(label=BUILT_IN), BUILT_IN), back)

    def test_put_it_back_by_name(self):
        self.ask("use my headset mic")
        self.ask("put my mic back")
        self.assertEqual(now(), BUILT_IN)

    def test_which_one_and_what_else(self):
        for text in ("Which mic are you using?", "what microphone are you listening through", "what mics do i have"):
            with self.subTest(text):
                card = self.ask(text)
                self.assertEqual(card["title"], w.MIC_USING.format(label=BUILT_IN))
                self.assertIn(w.MIC_USE.format(label=HEADSET), [c["text"] for c in card["choices"]])
        self.click(card, HEADSET)
        self.assertEqual(now(), HEADSET)

    def test_opening_a_microphone_waits(self):
        mixer.op_mute(BUILT_IN, "on")
        card = self.ask("use my headset mic")
        self.assertEqual((card["title"], now()), (w.MIC_USE_ASK.format(label=HEADSET), BUILT_IN), card)

    def test_just_headphones(self):
        self.ask("use my headset mic")
        self.ask("these are just headphones")
        self.assertEqual(now(), BUILT_IN)
        self.laptop.feel(phones="no")
        self.graph.wait(lambda: not any(j["plugged"] for j in mixer.microphones(mixer.Graph(mixer.pw_dump()))["jacks"]), "an empty jack")
        self.assertEqual(self.ask("these are just headphones")["title"], w.MIC_JACK_EMPTY)
        self.assertEqual(self.ask("use my headset mic")["title"], w.MIC_MISSING)

    def test_a_name_that_is_not_there(self):
        card = self.ask("use my yeti mic")
        self.assertEqual((card["title"], now()), (w.MIC_MISSING, BUILT_IN))


if __name__ == "__main__":
    unittest.main()
