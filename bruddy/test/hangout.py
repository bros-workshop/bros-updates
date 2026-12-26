"""Where his board goes with him: along a line, over a gap, up to a wall, on a dragged window, and under him when he sits.
Everything starts and ends on the picture he rests in. Use the offscreen figure.so."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import actor
import bruddy_settings
import desktop
import terrain
import wander
from figure import beats, dismount, evening, hangout, rail, stance

H = 72
UNIT = H/96
SCREEN = dict(id=0, name="fixture", width=1920, height=1080, scale=1, x=0, y=0, activeWorkspace={"id": 1})


def spot(x, home="rail", span=(200, 1700), y=500, **more):
    return terrain.Contact(1, x, y, "overlay", 1, camp=True, home=home, span=span, **more)


def places(frame, side=1, girth=10.7):
    """His head, his feet and the board, on the screen, in his units."""
    body, point, facing = frame
    if "_camp" in body or "_beat" not in body or body.get("opacity") == 0:
        return {}
    name, t, options = body["_beat"]
    if name in stance.RIDES:
        options = dict(options, side=side, girth=girth)
    v = beats.sample(name, t, options, 0, 1)
    ink = dict(head=(v[4], v[5]), left=(v[32], v[33]), right=(v[52], v[53]))
    if v[67] == 1 and v[69] == 0:
        ink["board"] = v[70], v[71]
    return {k: (point[0]/UNIT+facing*x, y-point[1]/UNIT) for k, (x, y) in ink.items()}


def jump(a, b):
    return max(max(abs(p-q) for p, q in zip(a[k], b[k])) for k in a.keys() & b.keys())


class Trips(unittest.TestCase):
    def follow(self, start, end, name, board, side=1, girth=10.7):
        """One trip at 48 frames a second. He never jumps, and neither does the board."""
        trip = wander.Trip(start, end, H, name, board)
        motion = SimpleNamespace(start=start, end=end)
        count = round(trip.duration*48)
        told = name, board, side, girth, end.route
        before = places(wander.seat(start, H, board=board if trip.holds else 0), side, girth)
        for i in range(count+1):
            now = places(trip.frame(motion, trip.duration*i/count), side, girth)
            self.assertLess(jump(before, now), 22 if name in ("line_hop", "climb_box") else 15, (*told, i/48))
            if ("board" in now) != ("board" in before):
                self.assertTrue(name in ("carry", "cruise", "bridge", "climb_box", "line_hop"), (*told, i/48))
            before = now
        rests = places(wander.seat(end, H, board=trip.board), side, girth)
        self.assertLess(jump(before, rests), 1, told)
        self.assertEqual("board" in before, bool(trip.board), told)
        return trip

    def test_every_way_along_a_line_ends_where_he_rests(self):
        kinds, sat = set(), set()
        for side, girth in ((1, 10.7), (-1, 19)):
            for to in (290, 480, 720, 1100):
                start, end = spot(200), spot(to, route="run")
                for board in (0, 1):
                    for name in sorted(set(wander.with_board(start, end, H, None, board))):
                        trip = self.follow(start, end, name, board, side, girth)
                        kinds.add((name, bool(board)))
                        sat.add(bool(trip.board))
            start, end = spot(400), spot(760, route="gap", feature=580)
            for board in (0, 1):
                self.assertIn("bridge", wander.with_board(start, end, H, None, board))
                self.follow(start, end, "bridge", board, side, girth)
        self.assertEqual(kinds, {("carry", False), ("cruise", False), ("cruise", True), ("scooter", True)})
        self.assertEqual(sat, {True, False})
        # With the room behind him he also carries it from where he sat.
        self.follow(spot(500), spot(900, route="run"), "carry", 1)

    def test_he_only_takes_it_where_there_is_room(self):
        roomy = spot(500), spot(900, route="run")
        self.assertIn("carry", wander.with_board(*roomy, H, None, 1))
        # His back is to the end of the line, and getting off takes him that way.
        self.assertNotIn("carry", wander.with_board(spot(210), spot(600, route="run"), H, None, 1))
        # Never turns round with it under him.
        self.assertEqual(wander.with_board(*roomy, H, None, -1), [])
        for home in ("room", "column"):
            self.assertEqual(wander.with_board(spot(500), spot(900, home, route="run"), H, None, 0), [])
        # The board spans the gap with both ends on the line, or he jumps as ever.
        for start, gap, end in ((540, 580, 900), (300, 580, 620)):
            self.assertEqual(wander.with_board(spot(start), spot(end, route="gap", feature=gap), H, None, 0), [])
        self.assertFalse(wander.room_to_sit(spot(620, feature=580), H))
        # The widest gap there is between his wheels.
        self.assertLess(.65*96, 2*dismount.AXLE-10)

    def test_what_comes_next_may_need_his_hands(self):
        down = spot(560, y=620, route="drop")
        for start, puts_away in ((spot(500), True), (spot(500, span=(480, 520)), False)):
            trip = wander.Trip(start, down, H, "line_hop", 1)
            self.assertEqual((trip.holds, trip.board), (puts_away, 0))
            if puts_away:
                self.follow(start, down, "line_hop", 1)
        gone = wander.Trip(spot(500), spot(560, y=620, route="fall"), H, "line_hop", 1)
        self.assertFalse(gone.holds)        # no time for any of that
        self.assertEqual(wander.Trip(spot(500), spot(530, route="ride"), H, "ride", 1).board, 1)
        self.follow(spot(500), spot(500, route="ride"), "ride", 1)

    def test_he_leans_it_on_the_wall_he_climbs(self):
        start, end = replace(spot(700, y=640), facing=-1), spot(420, y=500, route="climb_box", feature=470)
        with patch.object(wander.secrets, "randbelow", return_value=0):
            for board in (0, -1):
                trip = self.follow(start, end, "climb_box", board)
                self.assertEqual(trip.steps[0][1], "lean_on")
            near = wander.Trip(spot(530, y=640), end, H, "climb_box")
        self.assertNotIn("lean_on", [step[1] for step in near.steps])
        # The end of it comes to rest on the wall, and nothing of it goes through.
        opts, a = trip.steps[0][4], trip.steps[0][2]
        nearest = []
        for i in range(400):
            t = trip.steps[0][0]*i/399
            v = beats.sample("lean_on", t, opts, 0, 1)
            if v[67] == 1 and v[69] == 0:
                held = dismount.placed(v)
                tip = max(dismount.spot(held, (x, 0, 0))[0] for x in (-55.5, 55.5))
                nearest.append((470-(a[0]-hangout.eye("lean_on", opts, t)*UNIT-tip*UNIT))/UNIT)
        self.assertLess(max(nearest), 1.5)
        self.assertGreater(max(nearest), -1.5)

    def test_the_picture_holds_all_of_him_and_all_of_the_board(self):
        trips = [(name, dict(length=length, more=more)) for name, length, more in (
            ("carry", 215., ("deck", "deck")), ("carry", 215., ("hop", "away")), ("cruise", 420., ("deck", "deck")),
            ("cruise", 460., ("hop", "deck", .6)), ("scooter", 260., ()), ("bridge", 420., ("deck", "deck", 170.)),
            ("bridge", 300., ("hop", "away", 150.)), ("lean_on", 150., ("hop",)))]
        for name, opt in trips:
            for i in range(round(hangout.of(name, opt, True).length*30)):
                v = beats.sample(name, i/30, opt, 0, 1)
                edges = [v[4]-25, v[4]+25]
                if v[67] == 1 and v[69] == 0:
                    edges += [dismount.spot(dismount.placed(v), (x, 0, 0))[0] for x in (-55.5, 55.5)]
                self.assertLess(max(map(abs, edges)), 72.5, (name, opt, i/30))

    def test_both_stances(self):
        for name, more in (("cruise", ("hop", "deck")), ("surf", None)):
            pictures = []
            for side in (1, -1):
                opt = dict(length=400., more=more, side=side, lean=0.)
                pictures.append(beats.sample(name, rail.MOUNT+.2, opt, 0, 1))
            self.assertGreater(max(abs(a-b) for a, b in zip(pictures[0][24:64], pictures[1][24:64])), 4, name)


class Surfing(unittest.TestCase):
    def test_he_leans_away_from_the_way_it_goes_until_it_stops(self):
        seat = terrain.Contact(1, 600, 300, "top", 1)
        for way in (1, -1):
            ride = wander.Surf(None, H, 0.)
            motion = SimpleNamespace(began=0., start=seat, duration=3600.)
            leans, before = [], None
            for i in range(48*20):
                now = i/48
                if now < 4:
                    ride.push(way*12, now)
                if now >= motion.duration:
                    break
                frame = ride.frame(motion, now)
                leans.append(ride.lean)
                here = places(frame)
                if before:
                    self.assertLess(jump(before, here), 15, now)
                before = here
            self.assertLess(way*leans[48*3], -.5)
            self.assertLess(abs(leans[-1]), .01)
            self.assertLess(motion.duration, 10)
            self.assertNotIn("board", before)
            self.assertLess(jump(before, dict(head=before["head"], left=(600/UNIT-9, 5-300/UNIT))), 6)


class Rarely(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))/"days.json"
        self.rare = evening.Rare(self.path)

    def seen(self, days):
        """The days it comes, with one chance in one and three sittings a day."""
        found = []
        with patch.object(evening.secrets, "randbelow", return_value=0):
            for day in days:
                evening.Rare(self.path).arrived(day)     # a new start every morning
                for _ in range(3):
                    if self.rare.due(day) and self.rare.had(day):
                        found.append(day)
        return found

    def test_not_in_the_first_days_and_never_soon_after(self):
        self.assertFalse(self.rare.due(100))         # nobody has said when he came
        found = self.seen(range(100, 200))
        self.assertGreaterEqual(found[0], 105)
        self.assertTrue(all(b-a >= 12 for a, b in zip(found, found[1:])))
        self.assertEqual(set(json.loads(self.path.read_text())), {"first", "last"})
        # A clock set back starts the wait again.
        self.assertEqual(self.seen([50]), [])

    def test_hardly_ever(self):
        self.rare.arrived(0)
        self.assertGreaterEqual(self.rare.ONE_IN, 10)
        hits = sum(self.rare.due(10) for _ in range(3000))
        self.assertLess(hits, 2.2*3000/self.rare.ONE_IN)
        self.assertGreater(hits, 0)

    def test_a_lost_note_means_not_at_all(self):
        self.path.write_text("{")
        self.assertFalse(self.rare.due(400))
        self.assertFalse(evening.Rare(self.path.parent/"gone"/"days.json").had(400))

    def test_it_begins_and_ends_where_he_sits(self):
        rests = places(wander.seat(spot(500), H, board=1))
        for t in (0, evening.LENGTH):
            self.assertLess(jump(rests, places((dict(_beat=("evening", t, {})), (500, 500), 1))), .3, t)
        before = None
        for i in range(round(evening.LENGTH*48)):
            v = beats.sample("evening", i/48, {}, 0, 1)
            hands = v[43], v[39], v[63], v[59]
            if before:
                self.assertLess(max(abs(a-b) for a, b in zip(hands, before)), 6, i/48)
            before = hands


class Living(unittest.TestCase):
    """The whole of him, on a window with one long line in it."""
    def setUp(self):
        clock = self.enterContext(patch.object(desktop.time, "monotonic"))
        self.enterContext(patch.object(desktop.subprocess, "Popen"))
        self.clock, clock.return_value = clock, 0.
        self.session = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.session.renderer.close)
        self.cfg = bruddy_settings.DEFAULTS | {"motion": "normal"}
        self.windows = [dict(id=1, box=[8, 44, 1904, 1028], fullscreen=False)]
        self.shared = False

    def follow(self, cue):
        canvas = actor.bounds(72)
        windows = [dict(w, box=list(w["box"])) for w in self.windows]
        snap = dict(monitor=0, focus=1, windows=windows, speech_clear=not self.shared)
        rims, shell, bounds = terrain.contacts(SCREEN, {}, snap, canvas)
        points = desktop.world_choice(cue.split(), SCREEN, snap, rims, canvas, shell) if cue else rims
        self.session.follow(SCREEN, points, shell, bounds, snap, {}, self.cfg, "full-send")

    def run_until(self, until, step=1/12):
        beats_seen = []
        while self.clock.return_value < until:
            self.clock.return_value += step
            self.session.surface_visible = bool(self.session.child)
            self.session.tick()
            beats_seen.append((self.session.last_beat or [None])[0])
        return beats_seen

    def settle(self):
        """He carries his board along the line and sits down on it."""
        self.follow("camp 0 1 500 500 rail 200 1700 hide")
        self.run_until(8)
        with (patch.object(wander, "choose", return_value="carry"), patch.object(wander.secrets, "randbelow", return_value=0)):
            self.follow("camp 0 1 760 500 rail 200 1700 run")
        seen = self.run_until(30)
        self.assertIn("carry", seen)
        self.assertEqual(self.session.board, 1)
        self.assertEqual(seen[-1], "deck_sit")

    def test_he_sits_on_it_and_goes_on_from_there(self):
        self.settle()
        # The same word from the page again changes nothing.
        self.follow("camp 0 1 760 500 rail 200 1700 run")
        self.assertEqual(self.session.board, 1)
        with patch.object(wander, "choose", return_value="scooter"):
            self.follow("camp 0 1 960 500 rail 200 1700 run")
        self.assertTrue(self.session.animation.passage.holds)
        seen = self.run_until(40)
        self.assertEqual(set(seen[2:]), {"scooter", "deck_sit"})
        # The line shifts and he with it.
        self.follow("camp 0 1 960 460 rail 200 1700 ride")
        self.run_until(43)
        self.assertEqual((self.session.board, self.session.last_picture[1]), (1, (960, 460)))
        # Somewhere he can't take it. He puts it away before he goes.
        self.follow("camp 0 1 400 900 rail 200 1700 hide")
        seen = self.run_until(56)
        self.assertEqual(seen[2], "carry")
        self.assertEqual((self.session.board, seen[-1]), (0, "rail_sit"))

    def test_what_he_did_with_it_can_earn_a_line_and_nothing_else_about_it_does(self):
        said = self.session.speech = Mock(active=False)
        self.settle()
        with patch.object(wander, "choose", return_value="scooter"):
            self.follow("camp 0 1 960 500 rail 200 1700 run")
        self.run_until(40)
        self.quietly()
        with patch.object(evening.secrets, "randbelow", return_value=0):
            self.run_until(200)
        self.assertEqual([call.args[0] for call in said.performed.call_args_list], ["board_sit", "board_scoot"])

    def test_the_names_of_what_he_did(self):
        from types import SimpleNamespace as Trip
        lean = [(1., "lean_on", (0, 0), (1, 0), {}, -1), (1., "stroll", (1, 0), (2, 0), {}, 1)]
        for trip, name in ((Trip(name="carry", board=1, steps=[]), "board_sit"),
                           (Trip(name="cruise", board=-1, steps=[]), "board_sit"),
                           (Trip(name="carry", board=0, steps=[]), "board_carry"),
                           (Trip(name="cruise", board=0, steps=[]), None),
                           (Trip(name="scooter", board=1, steps=[]), "board_scoot"),
                           (Trip(name="bridge", board=0, steps=[]), "board_bridge"),
                           (Trip(name="bridge", board=1, steps=[]), "board_bridge"),
                           (Trip(name="climb_box", board=0, steps=lean), "board_slip"),
                           (Trip(name="climb_box", board=0, steps=lean[1:]), None),
                           (Trip(name="ride", board=1), None), (Trip(name="stroll", board=0, steps=[]), None),
                           (wander.Surf(None, 72, 0.), "board_surf"), (wander.Settle(72), None), (None, None)):
            self.assertEqual(wander.moment(trip), name, trip)
            self.assertIn(name, wander.SPOKEN | {None})

    def test_when_the_page_changes_under_him_it_goes_behind_his_back(self):
        self.settle()
        self.follow("camp 0 1 760 700 rail 200 1700 fall")
        self.assertEqual(self.session.board, 0)
        self.run_until(30.3)
        self.assertTrue(self.session.animation.left)
        self.run_until(36)
        self.assertEqual(self.session.last_beat[0], "rail_sit")

    def quietly(self, **changed):
        session = self.session
        session.days, session.alone = evening.Rare(session.storage/"days.json"), Mock(return_value=True)
        session.days.write({"first": 0})
        for name, value in changed.items():
            setattr(session, name, value)

    def test_a_quiet_minute(self):
        self.settle()
        self.quietly()
        with patch.object(evening.secrets, "randbelow", return_value=0):
            seen = self.run_until(180)
        self.assertEqual(seen.count("evening"), sum(name == "evening" for name in seen))
        self.assertGreater(seen.count("evening"), 200)
        self.assertEqual((self.session.board, seen[-1]), (1, "deck_sit"))
        self.session.alone.assert_called_once()

    def test_never_with_anybody_looking(self):
        self.settle()
        for changed in (dict(alone=Mock(return_value=False)), dict(alone=None), dict(on_ac=False), dict(days=None),
                        dict(idle_enabled=False), dict(sleeping=True)):
            with self.subTest(**changed), patch.object(evening.secrets, "randbelow", return_value=0):
                self.quietly(**changed)
                self.session.evening_at = self.clock.return_value
                self.assertNotIn("evening", self.run_until(self.clock.return_value+12, 1/6))
                self.session.on_ac = self.session.idle_enabled = True
                self.session.sleeping = False
        self.quietly()
        self.session.days.write({"first": int(desktop.time.time()//86400)-3})
        self.session.evening_at = self.clock.return_value
        with patch.object(evening.secrets, "randbelow", return_value=0):
            self.assertNotIn("evening", self.run_until(self.clock.return_value+12, 1/6))

    def test_it_is_gone_at_once_when_the_screen_is_shared(self):
        self.settle()
        self.quietly(evening_at=self.clock.return_value)
        with patch.object(evening.secrets, "randbelow", return_value=0):
            self.run_until(self.clock.return_value+12)
        self.assertEqual(self.session.last_beat[0], "evening")
        self.shared = True
        self.follow("camp 0 1 760 500 rail 200 1700 run")
        now = self.clock.return_value
        self.run_until(now+.2)
        self.assertEqual(self.session.last_beat[0], "rail_sit")
        self.run_until(now+3)
        self.assertIsNone(self.session.animation)
        self.assertEqual(self.session.board, 0)

    def test_a_dragged_window_is_a_wave(self):
        session = self.session
        said = session.speech = Mock(active=False)
        self.windows = [dict(id=1, box=[500, 400, 700, 500], fullscreen=False)]
        self.follow(None)
        self.run_until(9)
        self.assertTrue(session.seated)
        with patch.object(desktop.secrets, "randbelow", return_value=1):
            for i in range(60):
                self.windows[0]["box"][0] += 5
                self.follow(None)
                self.run_until(self.clock.return_value+1/24, 1/24)
        self.assertEqual(session.animation.name, "surf")
        self.assertEqual(session.last_picture[1][0], session.contact.x)
        self.assertLess(session.animation.passage.lean*session.contact.facing, 0)
        self.run_until(self.clock.return_value+14)
        self.assertTrue(session.seated)
        self.assertEqual(session.contact.plane, "top")
        self.assertEqual([call.args[0] for call in said.performed.call_args_list], ["board_surf"])


if __name__ == "__main__":
    unittest.main()
