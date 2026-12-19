"""tools/testguard run python3 -IB bigbro/test/t_listing.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from listing import Item, ListState, REACTION_SECONDS


class Sequence(unittest.TestCase):
    def setUp(self):
        self.time = 10
        self.items = [Item(n.lower(), n, "", {}) for n in ("Ice", "Blue Bay", "Blue Sky", "Fire", "Slate", "Violet")]
        self.state = ListState(self.items, lambda: self.time)

    def test_reaction_belongs_to_the_picture_that_prompted_it(self):
        for delta, expected in ((-.001, 0), (0, 1), (.001, 1)):
            with self.subTest(delta=delta):
                s = ListState(self.items, lambda: self.time)
                self.time += 5
                s.item_started(1)
                self.time += .4
                s.presented(s.generation)
                self.time += REACTION_SECONDS + delta
                s.interrupt()
                self.time += 10
                self.assertFalse(s.advance(automatic=True))
                self.assertEqual(s.respond("ooh that one"), ("pick", expected))
                self.assertEqual(s.respond("ooh yes"), ("pick", expected))
                self.assertFalse(s.playing)

    def test_first_last_and_after_the_end(self):
        s = self.state
        self.assertEqual(s.respond("that one"), ("pick", 0))
        self.assertFalse(s.navigate("back"))
        self.assertEqual(s.respond("the one before"), ("pick", -1))  # never wrap to the end
        s.item_started(4)
        self.time += 5
        s.advance()
        self.assertEqual(s.respond("that one"), ("pick", 4))
        s.item_started(5)
        self.time += 5
        self.assertEqual(s.respond("that one"), ("pick", 5))
        self.assertEqual(s.respond("the last one"), ("pick", 4))
        s.advance()
        self.assertTrue(s.finished)
        self.time += 60
        self.assertEqual(s.respond("the last one"), ("pick", 5))
        self.assertEqual(s.respond("that one"), ("pick", 5))
        self.assertEqual(s.respond("the one before"), ("pick", 4))

    def test_names_and_ordinals(self):
        self.assertEqual(self.state.respond("the second one"), ("pick", 1))
        self.assertEqual(self.state.respond("blue sky"), ("pick", 2))
        self.assertEqual(self.state.respond("vio"), ("pick", 5))
        self.assertEqual(self.state.respond("blue"), ("clarify", [1, 2]))

    def test_short_groups_stop_resume_go_back_and_slow_down(self):
        s = self.state
        for _ in range(3):
            self.assertTrue(s.advance(automatic=True))
        self.assertEqual((s.phase, s.index), ("more", 2))
        self.assertFalse(s.advance(automatic=True))
        self.assertTrue(s.navigate("resume"))
        self.assertEqual(s.index, 3)
        self.assertTrue(s.navigate("back"))
        first = s.speed
        self.assertTrue(s.navigate("slower"))
        self.assertGreater(s.speed, first)
        self.assertEqual(s.index, 2)
        self.assertTrue(s.navigate("stop"))
        self.assertFalse(s.playing)
        for text in ("no", "not that one", "skip"):
            self.assertEqual(s.respond(text), ("skip", None))
            s.navigate("skip")
        self.assertEqual(s.index, 5)

    def test_save_owns_the_selection_until_the_check_finishes(self):
        s = self.state
        self.assertTrue(s.begin_save(1))
        self.assertIsNone(s.respond("ooh yes"))
        self.assertFalse(s.begin_save(5))
        self.assertFalse(s.item_started(4))
        self.assertFalse(s.interrupt())
        self.assertFalse(s.navigate("resume"))
        self.assertFalse(s.advance())
        s.end_save()
        self.assertEqual(s.index, 1)
        self.assertFalse(s.playing)
        self.assertTrue(s.navigate("resume"))
        self.assertEqual(s.index, 2)


if __name__ == "__main__":
    unittest.main()
