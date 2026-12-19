"""Run under mixer/test/graph.sh. No real audio devices or recording clients."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("mixer/test", "mixer", "hardware/test")]
import graph
import mixer
from test_desk_events import Bench


class DockAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = graph.Graph()
        cls.addClassCleanup(cls.graph.close)
        cls.graph.start()

    def setUp(self):
        self.b = Bench(self.enterContext(tempfile.TemporaryDirectory()), mixer)
        self.addCleanup(self.b.events.close)
        mixer.op_default("input", "mixer-usbmic")
        self.capture = mixer.read_state()["default"]["input"]
        mixer.op_default("output", "mixer-headset")
        self.b.remember(2, speaker=True)
        self.b.unplug()
        self.b.settle()
        self.b.spaces[2] = "eDP-1"

    def assert_output(self, name, automatic=False):
        state = mixer.read_state()
        self.assertEqual(state["default"]["input"], self.capture)
        self.assertEqual(state["default"]["output"]["effective"], name)
        self.assertEqual(state["default"]["output"]["chosen_set"], not automatic)
        self.assertFalse(state["streams"])

    def test_a_later_choice_owns_the_output(self):
        b = self.b
        mixer.op_default("output", "mixer-speakers")
        b.plug()
        b.settle()
        self.assert_output("mixer-headset")
        mixer.op_default("output", "mixer-mystery")
        b.unplug()
        b.settle()
        self.assert_output("mixer-mystery")

    def test_unplug_restores_policy_as_well_as_the_previous_sink(self):
        b = self.b
        for automatic in (True, False):
            with self.subTest(automatic=automatic):
                if automatic:
                    mixer.restore_automatic_output(review=lambda state: None)
                else:
                    mixer.op_default("output", "mixer-speakers")
                self.assert_output("mixer-speakers", automatic)
                b.plug()
                b.settle()
                self.assert_output("mixer-headset")
                self.assertEqual(b.spaces[2], "DP-1")
                b.unplug()
                b.spaces[2] = "eDP-1"
                b.settle()
                self.assert_output("mixer-speakers", automatic)

    def test_a_change_during_the_final_mixer_read_wins(self):
        b = self.b
        mixer.op_default("output", "mixer-speakers")
        real = mixer.op_default

        def raced(which, name, *, review):
            real("output", "mixer-mystery")
            return real(which, name, review=review)
        with patch.object(mixer, "op_default", side_effect=raced):
            b.plug()
            b.settle()
        self.assert_output("mixer-mystery")
        self.assertEqual(b.spaces[2], "DP-1")
        self.assertIsNone(b.events.visit.sound)

    def test_a_stopped_mixer_does_not_cancel_workspaces(self):
        b = self.b
        with patch.object(mixer, "read_state", side_effect=mixer.MixerError("gone")):
            b.plug()
            b.settle()
        self.assertEqual(b.writes, [(2, "DP-1")])
        self.assertIsNone(b.events.visit.sound)


if __name__ == "__main__":
    unittest.main()
