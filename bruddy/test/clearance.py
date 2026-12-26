"""His board never cuts into him, and he never cuts into it. overlap.py measures the picture itself."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import sys
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "src")]
import moves
import overlap
from figure import beats, camp, dismount, evening, hangout, rail

# A natural touch, in his units: he is 96 of them tall. A mitten closes round a rail, so it may go deeper.
TOUCH = dict(body=2.4, feet=2.4, cloth=2.7, head=1., order=1., hands=2.9)
HEAVY_HAND = 4.3
LOOKS = [("house", 50, None), ("house", 100, None), ("house", 0, "scarf"), ("skater", 50, None), ("house", 50, "hoodie"),
         ("skater", 100, "hoodie")]


def look(body, build, costume, goofy=False, hat=False):
    return (body, "fire", False, build, False, costume, hat, goofy)


def picture(name, t, **options):
    body = moves.pose("neutral")
    body["_beat"] = name, t, dict(dict(length=700, variant=0, facing=1, target=1, direction=1), **options)
    return body


def times(a, b, count):
    return [a+(b-a)*i/(count-1) for i in range(count)]


class Clearance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = overlap.Probe()
        cls.addClassCleanup(cls.probe.close)

    def check(self, body, wearing, t, facing=1):
        found = overlap.measure(self.probe, 96, body, facing=facing, look=wearing, sample=("mapped", t, 0))
        for part, (deep, at) in found.items():
            most = HEAVY_HAND if part == "hands" and wearing[3] > 75 else TOUCH[part]
            self.assertLessEqual(deep, most, f"{part} at {at}, {body.get('_beat', ('lap',))[0]} {t:.2f} {wearing}")

    def test_the_measure_sees_a_board_through_his_legs(self):
        """Raise the board under him by a hand's width. A check that cannot fail proves nothing."""
        show = dismount.show

        def raised(v, center, turn, **options):
            show(v, (center[0], center[1]+12, center[2]), turn, **options)
        dismount.show = raised
        try:
            found = overlap.measure(self.probe, 96, picture("longboard", 4.5), look=look("house", 50, None),
                                    sample=("mapped", 4.5, 0))
        finally:
            dismount.show = show
        self.assertGreater(max(found["feet"][0], found["body"][0]), 4)

    def test_riding_and_getting_off(self):
        for n, wears in enumerate(LOOKS):
            goofy = bool(n % 2)
            for t in times(.4, rail.RIDE-.1, 46):
                self.check(picture("longboard", t+.02*n), look(*wears, goofy), t)
        for t in times(.41, rail.RIDE-.12, 40):
            self.check(picture("longboard", t, length=290), look("house", 50, None, True), t, -1)

    def test_the_kickturn_and_the_kickflip(self):
        for n, wears in enumerate(LOOKS[:4]):
            for goofy in (False, True):
                for t in times(.1, 5.7, 18):
                    self.check(picture("kickturn", t+.03*n), look(*wears, goofy), t)
                for t in times(.02, 1.45, 18):
                    self.check(picture("kickflip", t+.01*n), look(*wears, goofy), t)

    def test_across_his_lap_and_out_of_the_hat(self):
        for wears in LOOKS[:3]+LOOKS[4:5]:
            for phrase, steps in (("take", range(4, 10)), ("play", range(1, 17, 3)), ("aside", (3, 5))):
                for step in steps:
                    self.check(camp.perform(moves.pose("camp_sit"), ("tune", phrase, step)), look(*wears), step)
        options = dict(turn=2, hat=True, seed=3, deck="fire", sit=False, landed=False)
        beats.plan("magic_trick", (200, 140), (200, 140), 96, options)
        body = picture("magic_trick", 0, **options)
        for t in times(2.8, 5.6, 15):
            body["_beat"] = "magic_trick", t, options
            self.check(body, look("house", 50, None, hat=True), t)

    def along(self, name, every, start=0., wears=LOOKS, **options):
        length = hangout.of(name, options, True).length if name in hangout.JOURNEYS else options.pop("lasts")
        for n, worn in enumerate(wears):
            t = .02+.037*n
            while t < length:
                self.check(picture(name, t, **options), look(*worn, bool(n % 2)), t, 1-2*(n % 3 == 1))
                t += every

    def test_carrying_it_and_sitting_on_it(self):
        self.along("deck_sit", 1, lasts=.1)
        self.along("deck_sit", .19, lasts=1.7, rocked=1)
        self.along("deck_sit", .19, lasts=1.7, rocked=-1)
        self.along("carry", .28, length=160., more=("deck", "deck"))
        self.along("carry", .28, length=160., more=("hop", "away"), wears=LOOKS[1:4])

    def test_riding_off_from_his_seat_and_scooting(self):
        self.along("cruise", .28, length=420., more=("deck", "deck"))
        self.along("cruise", .28, length=460., more=("hop", "deck", .65), wears=LOOKS[1:4])
        self.along("scooter", .16, length=260., more=())

    def test_over_a_gap_and_up_to_a_wall(self):
        self.along("bridge", .28, length=420., more=("deck", "deck", 170.))
        self.along("lean_on", .28, length=150., more=("hop",))

    def test_surfing_and_a_quiet_minute(self):
        for lean in (-1., .9):
            self.along("surf", .22, lasts=2.4+hangout.SURF, lean=lean, over=2.4)
        self.along("evening", .45, lasts=evening.LENGTH)

    def test_when_something_breaks_in(self):
        """A window moves or the cube turns. The board goes behind him from wherever it is, clear of him."""
        for goofy, build, girth in ((False, 50, 10.7), (True, 100, 18.2)):
            wearing = look("house", build, None, goofy)
            for name, moments in (("longboard", times(1.5, 11.5, 11)), ("kickturn", (1.1, 2.45, 2.8)), ("kickflip", (.3, .5))):
                for moment in moments:
                    body = picture(name, moment)
                    held = beats.sample(name, moment, dict(length=700, side=1-2*goofy, girth=girth), 0, 1)
                    for kind in ("tuck", "settle"):
                        options = dict(variant=0, facing=1, target=1, direction=1, held=held, quick=True)
                        length = beats.plan(kind, (200, 140), (300, 140) if kind == "tuck" else (200, 140), 96, options)
                        for t in times(.03, .3 if kind == "tuck" else length-.02, 4):
                            self.check(picture(kind, t, **options), wearing, t)
                    self.assertTrue(dismount.out(held), body)

    def test_it_never_shrinks_and_never_pops(self):
        """It comes from behind him and goes back there. While any of it shows it is whole, and it never jumps."""
        for name, length in (("longboard", rail.RIDE), ("kickturn", 10.6), ("kickflip", 1.5)):
            for side in (1, -1):
                before = None
                for i in range(round(length*96)+1):
                    v = beats.sample(name, i/96, dict(length=700, side=side), 0, 1)
                    if not dismount.out(v):
                        now = None
                    else:
                        self.assertLessEqual(v[69] if v[67] == 1 else 0, 0)
                        self.assertEqual(1 if v[67] == 1 else v[87], 1)
                        now = dismount.placed(v)
                    if (now is None) != (before is None) and 0 < i:
                        # Only while all of it is out of sight: up past his head, or in past his spine.
                        board = now or before
                        ends = [dismount.spot(board, (x, 0, 0)) for x in (-54, 54)]
                        hidden = min(y for _, y, _ in ends) > v[5]-8 or min(x for x, _, _ in ends) > v[16]-4
                        self.assertTrue(hidden and max(z for *_, z in ends) < 0, (name, i/96, ends))
                    if now and before:
                        moved = max(abs(a-b) for a, b in zip(now[0], before[0]))
                        self.assertLess(moved, 28 if name == "kickflip" else 14, (name, i/96))
                    before = now


if __name__ == "__main__":
    unittest.main()
