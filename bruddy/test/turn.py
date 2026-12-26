"""He feels the desktop cube turn: what the worker says and draws, with the compositor's half played by the test."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import actor
import bruddy_settings as settings
import desktop
import terrain

MON = dict(id=1, name="Mock", width=1920, height=1080, scale=1, x=0, y=0, activeWorkspace=dict(id=1))
BOX = (30, 101, 1260, 639)


def page(window, x=1140, y=488):
    """One full window with one clear spot, the way the compositor's map reports it."""
    snap = dict(monitor=1, workspace=window, focus=window, windows=[dict(id=window, box=BOX, fullscreen=False)])
    cue = f"camp 1 {window} {x} {y} rail 850 1190 fall".split()
    return snap, desktop.world_choice(cue, MON, snap, [], actor.bounds(72))


class Cube(unittest.TestCase):
    def setUp(self):
        clock = self.enterContext(patch.object(desktop.time, "monotonic"))
        self.enterContext(patch.object(desktop.subprocess, "Popen"))
        self.clock = clock
        self.s = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.s.renderer.close()
        self.said, self.drawn, self.reply = [], [], "ok"
        self.s.renderer = Mock(failed=False, close=Mock())

        def drawing(body, point, plane, facing, *_args, **_options):
            self.drawn.append((body.get("_beat", ("rest",))[:2], point, facing))
            self.s.mount(point, plane)
            self.s.last_picture = body, point, facing
        self.s.draw = drawing
        self.at(10)
        self.follow(*page(1))
        self.s.surface_visible = True
        self.run_to(16)
        self.assertTrue(self.s.contact.camp and not self.s.animation)
        self.drawn.clear()

    def at(self, now):
        self.clock.return_value = now

    def run_to(self, now, step=1/60):
        while self.clock.return_value < now:
            self.at(min(now, self.clock.return_value+step))
            self.s.tick()

    def follow(self, snap, points, **changes):
        self.s.follow(MON, points, [], terrain.monitor_bounds(MON), snap, {}, settings.DEFAULTS | changes, "full-send")

    def tell(self, command):
        self.said.append(command.split()[0])
        return self.reply if command.startswith("land") else "ok"

    def cube(self, words):
        self.s.turned(words.split(), self.tell)

    def beats(self):
        names = [beat[0] for beat, _, _ in self.drawn]
        return [name for name, last in zip(names, [None, *names]) if name != last]

    def test_a_drag_taken_back_never_leaves_the_page(self):
        self.cube("begin")
        self.assertEqual(self.drawn, [], "a drag that has not picked a side draws nothing")
        self.cube("side 1")
        self.run_to(17)
        self.assertEqual((self.said, self.beats()[-1]), (["stand"], "brace"))
        self.assertIsNone(self.s.deadline, "fingers still: nothing runs")
        still = len(self.drawn)
        self.run_to(19)
        self.assertEqual(len(self.drawn), still)
        self.cube("back")
        self.cube("over settled")
        self.assertEqual(self.beats()[-1], "look_back")
        self.run_to(20)
        self.assertIsNone(self.s.turn)
        self.assertEqual((self.said, self.s.contact.point), (["stand"], (1140, 488)))

    def test_a_slow_drag_gets_a_look_round_the_corner(self):
        self.cube("begin")
        self.cube("side 1")
        self.run_to(16.5)
        self.cube("peek 1 57 16.5 17.1 3")
        self.run_to(21)
        self.assertEqual(self.beats()[-3:], ["brace", "sidestep", "look_round"])
        self.assertIsNone(self.s.deadline, "a held look settles, and nothing runs")
        self.cube("in -57 21.18 21.78 3")
        self.run_to(22.5)
        self.assertEqual(self.beats()[-3:], ["draw_in", "sidestep", "brace"])
        self.assertIsNone(self.s.deadline)
        self.assertEqual({point for _, point, _ in self.drawn}, {(1140, 488)}, "the cube walks him, not his surface")
        self.cube("back")
        self.cube("over settled")
        self.run_to(23.5)
        self.assertEqual((self.beats()[-3:], self.s.turn), (["look_back", "turn", "rail_sit"], None))

    def test_the_cube_is_home_before_he_is(self):
        self.cube("begin")
        self.cube("side 1")
        self.run_to(16.5)
        self.cube("peek 1 60 16.5 17.1 3")
        self.run_to(18)
        self.cube("in -60 18.02 18.32 2")
        self.cube("back")
        self.run_to(18.05)
        self.drawn.clear()
        self.cube("over settled")
        self.run_to(19)
        path = [point[0] for _, point, _ in self.drawn]
        self.assertGreater(path[0], 1190, "his surface takes over where the cube left him")
        self.assertEqual(path, sorted(path, reverse=True))
        self.assertEqual(path[-1], 1140)
        self.assertIn("look_back", self.beats())

    def test_speeding_up_ends_the_look(self):
        self.cube("begin")
        self.cube("side 1")
        self.run_to(16.5)
        self.cube("peek 1 57 16.5 17.1 3")
        self.run_to(17.6)
        self.cube("lean 1")
        self.assertEqual(self.beats()[-1], "brace")
        self.cube("go flip 1 17.65 18.1 1")
        self.follow(*page(2, 1000, 400))
        self.run_to(17.8)
        self.assertEqual((self.beats()[-1], self.said.count("land")), ("kickflip", 1))

    def test_he_steps_round_and_stays_on_that_page(self):
        self.cube("begin")
        self.cube("side 1")
        self.run_to(16.5)
        self.cube("peek 1 57 16.5 17.1 3")
        self.run_to(18)
        self.cube("round 1 43.2 18 18.42")
        self.run_to(20)
        self.assertEqual(self.said, ["stand", "round"])
        self.assertEqual(self.drawn[-1][1], (43.2, 488))
        self.assertIsNone(self.s.deadline)
        self.follow(*page(2, 1000, 488))
        self.cube("over settled")
        self.assertIsNone(self.s.turn)
        self.assertEqual((self.s.animation.start.point, self.s.animation.end.point), ((43.2, 488), (1000, 488)), "on foot from there")
        self.assertNotIn("stay", self.said)

    def test_he_steps_round_and_the_drag_is_taken_back(self):
        self.cube("begin")
        self.cube("side 1")
        self.run_to(16.5)
        self.cube("peek 1 57 16.5 17.1 3")
        self.run_to(18)
        self.cube("round 1 43.2 18 18.42")
        self.run_to(19)
        self.cube("go step -1 19 19.4 0")
        self.assertEqual(self.said[-2:], ["stand", "land"])
        self.run_to(19.4)
        self.cube("over settled")
        self.run_to(21)
        self.assertEqual((self.s.turn, self.s.contact.point), (None, (1140, 488)))

    def test_a_flick_lands_on_the_next_page(self):
        self.cube("begin")
        self.cube("side 1")
        self.run_to(16.1)
        self.cube("go flip 1 16.1 16.6")
        self.follow(*page(1))       # the feed can still show the page he is leaving
        self.assertNotIn("land", self.said)
        self.run_to(16.14)
        self.follow(*page(2, 1000, 400))
        self.assertEqual((self.said.count("land"), self.s.contact.point), (1, (1000, 400)))
        self.follow(*page(2, 900, 300))
        self.assertEqual(self.said.count("land"), 1, "one landing, however the page changes in the air")
        self.run_to(16.6)
        self.cube("over settled")
        self.assertIsNotNone(self.s.turn)
        self.run_to(17.5)
        self.assertIsNone(self.s.turn)
        self.assertEqual(self.beats()[-3:], ["kickflip", "turn", "rail_sit"], "down, round to the page, and he sits")
        self.assertEqual(self.drawn[-1][2], self.s.contact.facing)

    def test_flicked_again_before_the_first_is_over(self):
        self.cube("begin")
        self.cube("side 1")
        self.cube("go flip 1 16.0 16.4")
        self.follow(*page(2, 1000, 400))
        self.run_to(16.41)
        self.cube("side 1")
        self.cube("go step 1 16.41 16.7")
        self.follow(*page(2, 1000, 400))
        self.assertEqual(self.said.count("land"), 1, "that is the page he is leaving now")
        self.follow(*page(3, 900, 300))
        self.assertEqual((self.said.count("land"), self.s.contact.point), (2, (900, 300)))
        self.cube("over settled")
        self.run_to(18)
        self.assertIsNone(self.s.turn)

    def test_reduced_motion_takes_one_step(self):
        self.follow(*page(1), motion="reduced")
        self.s.tick()
        self.drawn.clear()
        self.cube("begin")
        self.cube("side 1")
        self.run_to(16.5)
        self.assertEqual((self.said, self.drawn), (["stand"], []))
        self.cube("go step 1 16.5 16.9")
        self.follow(*page(2), motion="reduced")
        self.run_to(17)
        self.assertEqual(self.beats(), ["step_over"])

    def test_no_spot_or_too_late_goes_with_the_old_page(self):
        for name, late, spot in (("late", "late", True), ("no spot", "ok", False)):
            with self.subTest(name):
                self.said.clear()
                self.reply = late
                self.cube("begin")
                self.cube("side 1")
                began = self.clock.return_value
                self.cube(f"go step 1 {began} {began+.4}")
                if spot:
                    self.follow(*page(2 if self.s.world.windows[0]["id"] == 1 else 1))
                self.run_to(began+.45)
                self.assertEqual(self.said[-1], "stay")
                self.assertIsNone(self.s.contact)
                following = page(3 if spot else 4)
                self.follow(*following)
                self.assertIsNone(self.s.contact, "he waits for the cube to be still")
                self.cube("over settled")
                self.assertTrue(self.s.contact)
                self.s.surface_visible = True
                self.run_to(began+8)

    def test_when_busy_he_rides_along_and_carries_on(self):
        self.s.action = "held"
        self.cube("begin")
        self.cube("side 1")
        self.cube("over settled")
        self.assertEqual(self.said, [])
        self.assertNotIn("brace", self.beats())
        self.assertIsNone(self.s.turn)

    def test_the_cube_stopping_short_puts_him_back(self):
        self.cube("begin")
        self.cube("side -1")
        self.run_to(16.1)
        self.cube("go hop -1 16.1 16.5")
        self.follow(*page(2))
        self.cube("over aborted")
        self.assertIsNone(self.s.turn)
        self.assertTrue(self.s.contact)


if __name__ == "__main__":
    unittest.main()
