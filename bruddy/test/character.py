"""Focused desktop interruption, contact and tile checks. Use the offscreen figure.so."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from dataclasses import replace
from io import BytesIO
from math import ceil
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import actor
import bruddy_settings
import desktop
import holes
import moves
import terrain
from figure import beats, pastimes, Renderer
from figure.heads import MATERIALS


def window():
    return terrain.World({"id": 1, "name": "fixture", "scale": 1}, [], [], (0, 0, 1280, 720),
                         {"windows": [], "focus": 0}, actor.bounds(72), None)


def setup(name, folder, reduced=False):
    s = desktop.Session(Mock(), Path(folder))
    s.motion_mode = "reduced" if reduced else "normal"
    s.world = window()
    c = s.contact = terrain.Contact(1, 1080, 716, "overlay", -1)
    end = c
    if name == "plunge":
        c = s.contact = replace(c, y=260)
    if name in {"sidestep", "scoot", "tuck"}:
        end = replace(c, x=1060 if name != "tuck" else 150)
    s.start(name, c, end, 100)
    return s


TURNS = dict(brace=.3, look_back=.31, draw_in=.2, look_round=beats.turns.LOOK, kickflip=1.3, step_over=1.2, hop_over=1.3)


class Motions(unittest.TestCase):
    def test_split_windows_with_shelf(self):
        # Window rectangles come from JSON as lists. Layer rectangles are tuples.
        mon = dict(width=1280, height=720, scale=1, x=0, y=0)
        shelf = {"2": [dict(x=0, y=0, w=1280, h=35, namespace="qoopa-bar")]}
        windows = [dict(id=i, box=[x, 45, 625, 665], fullscreen=False) for i, x in [(1, 10), (2, 645)]]
        points, _, _ = terrain.contacts(mon, shelf, dict(windows=windows, focus=1), actor.bounds(72), edges_only=True)
        self.assertEqual({p.window for p in points}, {1, 2})
        self.assertEqual(points[0].window, 1)
        self.assertEqual({p.y for p in points}, {45})
        # He sits clear of the clock, volume and power, even when the quiet
        # stretch is on the window without focus.
        self.assertEqual((points[0].x, points[0].facing), (384, 1))
        snap = dict(windows=windows, focus=2)
        canvas = actor.bounds(72)
        points, shell, bounds = terrain.contacts(mon, shelf, snap, canvas, edges_only=True)
        self.assertEqual((points[0].window, points[0].x), (1, 384))
        desk = terrain.World(mon, points, shell, bounds, snap, canvas, None)
        across = next(p for p in points if p.window == 2)
        self.assertEqual(desk.shelf_seat(across), points[0])
        start, end = desk.shelf_trick(points[0], 300, 72)
        self.assertEqual(abs(end.x-start.x), 300)
        self.assertEqual(desk.shelf_seat(end), points[0])

    def test_only_top_shelf_can_share_a_window_edge(self):
        mon = dict(id=1, width=1280, height=720, scale=1, x=-1280, y=720)
        bar = dict(x=-1280, y=720, w=1280, h=54, namespace="noctalia-bar-default")
        canvas = actor.bounds(72)

        def world(y, *panels, edges=True):
            snap = dict(windows=[dict(id=1, box=[-1270, y, 1260, 1430-y], fullscreen=False)], focus=1)
            layers = {"2": [bar], "3": list(panels)}
            return terrain.World(mon, *terrain.contacts(mon, layers, snap, canvas, edges_only=edges),
                                 snap, canvas, None)

        desk = world(784)
        quiet, left, right = desk.rails
        self.assertEqual(quiet.x, -896)
        self.assertEqual(right.y, 784)
        self.assertTrue(desk.supports(right))
        self.assertFalse(desk.route_ok("board", right, replace(right, x=left.x), 72))
        lower_right = desk.inside_rim(right)
        lower_left = replace(lower_right, x=left.x)
        self.assertTrue(desk.route_ok("board", lower_right, lower_left, 72))
        self.assertEqual(desk.refresh(lower_right, desk), lower_right)
        self.assertEqual(desk.shelf_seat(lower_left), quiet)
        menu = dict(x=-700, y=730, w=120, h=40, namespace="noctalia-panel")
        blocked = world(784, menu)
        self.assertFalse(blocked.shelf_path(lower_right, quiet))
        self.assertFalse(world(784, dict(menu, y=820)).route_ok("board", lower_right, lower_left, 72))
        self.assertIsNone(world(784, dict(menu, x=-120)).refresh(right, desk))
        lower = world(910).refresh(right, desk)
        self.assertEqual(lower.y, 910)
        self.assertIsNone(lower.shelf)
        self.assertEqual(world(784, edges=False).rails[0].plane, "overlay")

    def test_shelf_keeps_full_head_and_rim_through_sitting_and_standing(self):
        from figure import head_top
        renderer = Renderer()
        renderer.handle, renderer.gl = True, Mock()
        for height in (64, 72, 80):
            for head in MATERIALS:
                for t in (0, .4, .9, 1.25, 1.84):
                    drop = moves.seat_offset(height)*t/1.84
                    actor.render({}, height, moves.pose("seat"), renderer=renderer, look=("house", head, False),
                                 sample=("sit", t, drop), headroom=45+drop)
                    _, joints, view, *_ = renderer.gl.figure_draw.call_args.args
                    self.assertAlmostEqual(joints[3], height/96)
                    self.assertAlmostEqual(view[1], max(46, head_top(joints, height/96)+1), places=4)
                    if head == "ring" and height == 72 and t == 1.84:
                        self.assertAlmostEqual(view[1]-46, 14, delta=1)

    def test_tiled_window_reactions_and_requested_hobbies(self):
        from bruddy_settings import DEFAULTS
        mon = dict(id=1, name="private", width=1366, height=768, scale=1, x=0, y=0,
                   focused=True, activeWorkspace={"id": 1})
        shelf = {"2": [dict(x=0, y=0, w=1366, h=61, namespace="noctalia-bar-default")]}
        cfg = DEFAULTS | dict(interactivity="edges", head="match", talk="off")
        s = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(s.renderer.close)
        clock = self.enterContext(patch.object(desktop.time, "monotonic", return_value=10))
        surface = self.enterContext(patch.object(desktop.subprocess, "Popen"))
        def frame(t, width=1346, burn=0):
            clock.return_value = t
            windows = [dict(id=7, box=(10, 45, width, 713), fullscreen=False)] if width else []
            snap = dict(windows=windows, focus=7 if windows else 0, burn=burn)
            contacts = terrain.contacts(mon, shelf, snap, actor.bounds(72), edges_only=True)
            floor = None if windows else desktop.choose([mon], [], {}, 0, 72)
            s.follow(mon, *contacts, snap, {"name":"hackerman"}, cfg, "full-send", floor)
            s.tick()
        for start, burn in ((10, 7), (40, 0)):
            frame(start, 0)
            frame(start+.1)
            self.assertEqual(s.animation.name, "tuck")
            frame(start+.22, 1336)
            frame(start+.32)
            self.assertEqual(s.animation.began, start+.1)
            frame(start+.55)
            self.assertEqual(s.last_picture[1], s.animation.end.point)
            frame(start+1.1)
            frame(start+2.5)
            self.assertEqual(s.contact.window, 7)
            self.assertTrue(s.seated)
            seat = s.contact
            self.assertEqual(seat.point, (1366*.3, 45))
            self.assertEqual(surface.call_args.args[0][-1], "overlay")
            name, _, margin = s.requested.split()
            self.assertEqual(int(margin), 0)
            self.assertTrue(s.renderer.handle)
            offset, size = s.tiles.live[name]
            alpha = os.pread(s.tiles.fd, size, offset)[s.tiles.header.size+3::4]
            width = s.world.canvas[0]
            self.assertTrue(any(alpha[:35*width]))  # Head in front of Top Shelf.
            self.assertTrue(any(alpha[64*width:]))  # Full-size feet below the real edge.
            self.assertFalse(s.request_move("unknown", start+2.6))
            self.assertTrue(s.request_move("hacky sack", start+3))
            self.assertTrue(s.animation.shelf_hop)
            frame(start+3.8)
            self.assertGreater(s.last_picture[1][1], seat.y)
            frame(start+4.12)
            frame(start+5)
            self.assertEqual(s.animation.name, "sack")
            self.assertEqual(s.contact.y, 160)
            self.assertTrue(s.request_move("longboard", start+9))
            frame(start+9.1)
            self.assertEqual(s.animation.name, "board")
            x = s.last_picture[1][0]
            frame(start+14)
            self.assertGreater(abs(s.last_picture[1][0]-x), 90)
            self.assertEqual(s.last_picture[1][1], 160)
            start += 4.9                # his ride and the way off it take twelve seconds
            frame(start+16.2)
            self.assertTrue(s.animation.shelf_hop)
            frame(start+16.8)
            self.assertTrue(seat.x < s.last_picture[1][0] < s.animation.start.x)
            frame(start+18)
            self.assertEqual(s.contact, seat)
            self.assertTrue(s.seated)
            self.assertTrue(s.request_move("nod", start+18))
            frame(start+18.2)
            self.assertEqual(s.animation.name, "nod")
            frame(start+19)
            frame(start+20, 0, burn)
            self.assertEqual(s.animation.name, "plunge")
            y = s.last_picture[1][1]
            # Coyote time: one beat in midair, then the drop.
            frame(start+20.22, 0)
            self.assertEqual(s.last_picture[1][1], y)
            frame(start+20.45, 0)
            self.assertEqual(s.last_picture[1][1], y)
            frame(start+20.75, 0)
            self.assertGreater(s.last_picture[1][1], y+15)
            frame(start+21.8, 0)
            self.assertEqual(s.contact.window, 0)
            self.assertIsNone(s.animation)
            self.assertEqual(s.action, "sit")
            s.clips.schedule(s, start+22)
            self.assertIsNotNone(s.clips.next_shoe)

    def test_unpack_waits_for_empty_hands_and_never_catches_up(self):
        from figure import camp, furnish
        stay, routine = furnish.Stay(), camp.Routine()
        self.assertFalse(stay.begin(1000, routine))
        stay.started = 120
        for i, threshold in enumerate(furnish.TIMES):
            now = 120+threshold
            self.assertFalse(stay.begin(now-.001, routine))
            routine.current = ("read", "play")
            self.assertFalse(stay.begin(now, routine))
            routine.current, routine.leave = ("read", "away"), "feet"
            self.assertTrue(stay.begin(now, routine))
            self.assertEqual(stay.unpack, "feet")
            self.assertEqual(stay.stage, i)
            self.assertFalse(stay.begin(now, routine))
            self.assertEqual(furnish.scene(i, stay.unpack, 9), (i, 36))
            self.assertEqual(furnish.scene(i, stay.unpack, 25), (i+1, 36))
            stay.finish(now+4)
            self.assertEqual(stay.stage, i+1)
            if stay.stage >= furnish.CHAIR:
                self.assertEqual(stay.lounge, "feet")
                self.assertFalse(stay.begin(now+200, routine))
                stay.finish(now+8)
        self.assertFalse(stay.begin(1e6, routine))
        stay = furnish.Stay()
        stay.started = 0
        self.assertTrue(stay.begin(3600, routine))
        stay.finish(3604)
        self.assertFalse(stay.begin(3638.999, routine))
        self.assertTrue(stay.begin(3639, routine))

    def test_chair_handoffs_preserve_the_grip_and_return_to_the_same_support(self):
        from figure import camp, furnish
        body = moves.pose("camp_sit")
        for support in camp.REST:
            for item in (furnish.CHAIR, furnish.LAMP, furnish.WINDOW):
                self.assertEqual(furnish.frame(item, 1, support), camp.REST[support] or (0, None))
                end = furnish.seated(body, furnish.frame(item, 35, support))
                first = furnish.seated(body, furnish.relax_frame(support, 0))
                self.assertAlmostEqual(end["_camp"][0][5], first["_camp"][0][5], delta=.1)
                self.assertEqual(furnish.relax_frame(support, 36), camp.REST[support] or (0, None))
        for phrase in ("take", "slow", "hold", "aside", "play", "pocket"):
            for step in range(36):
                key = furnish.scroll_frame(phrase, step)
                if key[0] != "chair_phone":
                    continue
                seated = furnish.chair_phone(body, *key[1:])
                v = seated["_camp"][0]
                self.assertEqual(v[12:14], [-11, 23])
                if not seated["_props"]:
                    self.assertEqual(key[1], "lift")
                    self.assertLessEqual(key[2], 5)
                    continue
                phone, = seated["_props"]
                x, y = phone["at"]
                self.assertAlmostEqual(x-v[63], 5, delta=1e-5)
                self.assertAlmostEqual(v[59], max(26, y-2), delta=1e-5)
                if key[1] == "lift":
                    self.assertAlmostEqual(y-phone["params"]["_lip"], 28)
                else:
                    original = camp.perform(body, ("phone", *key[1:]))
                    self.assertEqual(original["_props"][0]["params"], phone["params"])

    def test_window_owns_a_whole_scroll_even_without_a_phone_in_the_queue(self):
        from figure import camp, furnish
        for support in camp.REST:
            stay = furnish.Stay()
            stay.stage, stay.unpack = furnish.LAMP, support
            stay.finish(600)
            keys = []
            for i in range(9):
                self.assertEqual(stay.lounge, support)
                keys.append([stay.lounge_frame(t) for t in range(36)])
                stay.finish(604+4*i)
            self.assertFalse(stay.lounge)
            self.assertEqual(keys[0][0], ("recline", 0, 0))
            self.assertIn(("recline", 5, 0), keys[0])
            lift = [k for k in keys[0] if k[0] == "chair_phone"]
            self.assertEqual([k[2] for k in lift[:16]], list(range(1, 17)))
            self.assertIn(("chair_phone", "play", 3), keys[1])
            self.assertIn(("chair_phone", "aside", 7), keys[3])
            self.assertEqual(keys[5][:16], lift[:16][::-1])
            self.assertTrue(all(k[0] == "cushion" for k in keys[6]+keys[7]))
            self.assertIn(("rise", 5, 0), keys[8])
            self.assertEqual(keys[8][-1], camp.rest_key(support, "knees", 1))
            self.assertLessEqual(len(set(sum(keys, []))), 70)
            stay.sit_back(support)
            stay.finish(650)
            for i in range(100):
                stay.finish(654+4*i, keep_seat=True)
                self.assertEqual(stay.lounge_frame(12), ("cushion", 4, 0))
            stay.interrupt()
            self.assertFalse(stay.phrases)
            self.assertIsNone(stay.lounge)

    def test_each_home_keeps_the_same_seat_through_its_last_scene(self):
        from figure import furnish
        seat = furnish.recline(0)
        for home in furnish.ORDERS:
            stay = furnish.Stay()
            stay.stage, stay.unpack, stay.home = furnish.LAMP, "sit", home
            stay.finish(600, camped=True)
            self.assertNotIn("rise", stay.phrases)
            if home == "cabin":
                self.assertEqual(stay.phrases, furnish.WINDOW_SEAT[:-1])
                continue
            keys = []
            for breath in range(3):
                keys.extend(stay.lounge_frame(step) for step in range(beats.BREATH_FRAMES))
                stay.finish(604+4*breath, camped=True)
            self.assertEqual(stay.lounge_frame(0), ("cushion", 0, 0))
            self.assertEqual(len(set(keys)), 54)
            frames = [desktop.camp_pose({}, k, "aurora") for k in keys[::2]]
            poses = [frame["_camp"][0] for frame in frames]
            self.assertEqual(poses[0][:], seat[:])
            self.assertEqual(poses[-1][:], seat[:])
            for v in poses:
                self.assertEqual(v[12:15], seat[12:15])
                self.assertEqual(v[24:55], seat[24:55])  # legs and the planted arm
            if home == "greenhouse":
                self.assertGreater(poses[28][59], seat[59]+6)
                self.assertLess(poses[10][10], poses[28][10])
                self.assertEqual(frames[28]["_magic"]["growth"], 1)
                self.assertTrue(all(v[11] >= .9 for v in poses))
                # Land on the saucer, release, then slide it back behind the chair.
                self.assertTrue(frames[40]["_magic"]["held"])
                self.assertEqual((poses[42][63], poses[42][59]+3), (18, 29))
                self.assertFalse(frames[42]["_magic"]["held"])
                self.assertLess(poses[46][63], 8)
                self.assertEqual(frames[46]["_magic"]["tray_x"], 18)
                self.assertLess(frames[48]["_magic"]["tray_x"], 10)
                self.assertFalse(frames[51]["_magic"]["show"])
            else:
                self.assertEqual(frames[28]["_magic"]["head"], "aurora")
                self.assertGreater(poses[10][8], .3)
                self.assertLess(poses[43][8], -.25)
                self.assertGreater(poses[28][10], .4)

    def test_chair_view_retires_after_the_scene_or_a_phone_cue(self):
        from figure import furnish
        clock = self.enterContext(patch.object(desktop.time, "monotonic"))
        for home in ("greenhouse", "orbit"):
            clock.return_value = furnish.TIMES[-1]
            s = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
            self.addCleanup(s.renderer.close)
            s.child, s.surface_visible = Mock(), True
            s.world = window()
            s.contact = terrain.Contact(1, 800, 400, "overlay", -1, camp=True, home="room")
            if home == "orbit":
                s.contact = terrain.Contact(0, 800, 720, "bottom", -1)
                s.clips.sitting = True
            s.mount = lambda p, plane: tuple(round(x) for x in terrain.box(p, *s.world.canvas)[:2])
            s.stay.started, s.stay.stage, s.stay.home = 0, furnish.LAMP, home
            s.rest()
            s.tick()
            seen = set()
            for _ in range(4*beats.BREATH_FRAMES):
                self.assertIsNone(s.deadline)
                clock.return_value = s.breath_at
                s.tick()
                if s.stay.phrases == ("rest", "rest"):
                    break
                if not s.stay.lounge:
                    continue
                key = s.tile_key(s.breath_step)
                self.assertEqual(key[:2], ("chair_view", home))
                seen.add(s.cached_frame[1][key][0])
                if home == "orbit" and key[2] >= 27:
                    before = s.clips.joints[12:15]
                    s.speech = Mock(active=True)
                    s.tick()
                    self.assertIsNone(s.breath_at)
                    self.assertEqual(s.clips.joints[12:15], before)
                    self.assertTrue(s.play_then("phone_scroll", clock.return_value))
                    clock.return_value += .1
                    s.tick()
                    self.assertEqual(s.animation.name, "phone")
                    self.assertEqual(s.clips.joints[12:15], before)
                    self.assertFalse(s.stay.lounge)
                    phone = s.animation
                    s.speech.active = False
                    for elapsed in (3.75, phone.duration+.01):
                        clock.return_value = phone.began+elapsed
                        s.tick()
                        self.assertEqual(s.clips.joints[12:15], before)
                    self.assertIsNone(s.animation)
                    self.assertEqual(s.stay.phrases, ("rest", "rise"))
                    break
            self.assertGreater(len(seen), 25)
            self.assertFalse(any(k[0] == "chair_view" for k in s.cached_frame[1]))
            self.assertFalse(seen.intersection(s.tiles.live).difference(s.retired))
            self.assertEqual(s.furniture[0][-1], home)

    def test_finished_room_keeps_the_seat_between_hobbies(self):
        from figure import camp, furnish
        routine = camp.Routine()
        stay = furnish.Stay()
        stay.stage, stay.unpack = furnish.LAMP, "sit"
        stay.finish(600, camped=True)
        self.assertNotIn("rise", stay.phrases)
        for step in range(36):
            self.assertEqual(furnish.chair_frame(routine, step)[0], "cushion")
        for name in camp.ACTIVITIES:
            routine.current = name, "take"
            into = [furnish.chair_frame(routine, t) for t in range(1, 36)]
            routine.current = name, "away"
            out = [furnish.chair_frame(routine, t) for t in range(1, 36)]
            if name == "phone":
                self.assertEqual(into[-1], out[0])
                self.assertEqual([k[2] for k in out[:16]], list(range(16, 0, -1)))
                self.assertFalse(any(k[0] == "rise" for k in into+out))
                self.assertEqual(out[-1], ("recline", 0, 0))
            else:
                self.assertEqual(into[0], ("cushion", 0, 0))
                self.assertEqual(out[28][0], "rise")
                self.assertEqual(out[-1], ("cushion", 0, 0))
                self.assertEqual(into[6], camp.REST[camp.CONTACTS[name][0]])

    def test_burger_meets_chin_then_keeps_a_bite_out(self):
        from figure import furnish
        body = moves.pose("camp_sit")
        v = furnish.pose(body, furnish.LUNCH, 20)["_camp"][0]
        x, y = furnish.burger_at(20)
        self.assertLess(abs(x+44-6-v[4]), 6)
        self.assertAlmostEqual(y+10, v[5]-v[6], delta=4)
        self.assertAlmostEqual(v[63], x+44+6)
        self.assertEqual(v[11], 0)
        self.assertGreater(furnish.pose(body, furnish.LUNCH, 22)["_camp"][0][84], .55)
        # Count bun pixels above the lettuce on both sides of the bite.
        for facing in (-1, 1):
            def crown(t):
                tile = furnish.layer((144, 136), 96, 1, facing, "fire", False, furnish.LUNCH, t)
                pixels = bytes(tile.get_data())
                return sum(pixels[row*tile.get_stride()+4*(72+facing*x)+3] > 127
                           for row in range(84, 94) for x in range(27, 55))
            self.assertLess(crown(36), .65*crown(15))

    def test_home_rotation_survives_restarts_without_repeating_at_the_boundary(self):
        from figure import furnish
        path = Path(self.enterContext(TemporaryDirectory()))/"homes.json"
        for bad in ("", "{}", '{"homes":[[]]}', '{"homes":["old"]}', '{"homes":["orbit","orbit"]}'):
            path.write_text(bad)
            previous = None
            for _ in range(3):
                cycle = [furnish.Homes(path).pick() for _ in furnish.ORDERS]
                self.assertNotEqual(previous, cycle[0])
                self.assertCountEqual(cycle, furnish.ORDERS.keys())
                self.assertEqual(bruddy_settings.read(path), {"homes": cycle})
                previous = cycle[-1]
        homes = furnish.Homes(path/"unwritable")
        self.assertCountEqual([homes.pick() for _ in furnish.ORDERS], furnish.ORDERS.keys())

    def test_each_home_has_its_own_setup_and_the_right_hand_contacts(self):
        from figure import furnish
        self.assertEqual(len(set(furnish.ORDERS.values())), len(furnish.ORDERS))
        pictures = {i: set() for i in range(1, 7)}
        for home, order in furnish.ORDERS.items():
            self.assertCountEqual(order, range(1, 7))
            self.assertEqual(order[0], furnish.RUG)
            self.assertEqual(order[3], furnish.CHAIR)
            for prop in (furnish.LUNCH, furnish.LAMP):
                self.assertLess(order.index(furnish.TABLE), order.index(prop))
            for stage, item in enumerate(order, 1):
                self.assertEqual(furnish.frame(stage, 20, "sit", home), ("unpack", item, 20))
                self.assertEqual(furnish.frame(stage, 28, "sit", home)[0],
                                 "settle_in" if stage >= 4 else "unpack")
                if item == furnish.LUNCH:
                    self.assertEqual(furnish.scene(stage-1, "sit", 21, home), (stage, 21))
                tile = furnish.layer(actor.bounds(72), 72, 1, 1, "fire", False, stage, 36, home)
                pictures[stage].add(bytes(tile.get_data()))
        for tiles in pictures.values():
            self.assertEqual(len(tiles), len(furnish.ORDERS))

    def test_furniture_tracks_a_berth_without_new_poses_or_wakeups(self):
        from bruddy_settings import DEFAULTS
        from figure import furnish
        folder = Path(self.enterContext(TemporaryDirectory()))
        s = desktop.Session(Mock(), folder)
        self.addCleanup(s.renderer.close)
        s.child, s.surface_visible = Mock(), True
        s.mount = lambda p, plane: tuple(round(v) for v in terrain.box(p, *s.world.canvas)[:2])
        clock = self.enterContext(patch.object(desktop.time, "monotonic", return_value=100))
        w = window()
        cfg = dict(DEFAULTS, height=72, getting_around="quick")

        def follow(box=(0, 0, 1120, 720), pointer=(300, 340), **changes):
            return desktop.follow_geometry(s, w.monitor, box, [], w.bounds, w.canvas, pointer, {},
                                           cfg | changes, "full-send", clock.return_value)

        c = follow()
        s.tick()
        clock.return_value += furnish.TIMES[0]
        s.tick()
        self.assertEqual(s.stay.unpack, "sit")
        self.assertIsNone(s.stay.home)
        for _ in range(35):
            clock.return_value = s.breath_at
            s.tick()
        self.assertEqual(s.stay.stage, 1)
        self.assertTrue(s.requested.startswith("+"))
        self.assertIsNone(s.deadline)
        home = s.stay.home
        self.assertIn(home, furnish.ORDERS)
        self.assertEqual(s.homes.recent, [home])
        tile, frame = s.furniture, s.frame
        sent = s.child.stdin.write.call_count
        for _ in range(30):
            follow()
        self.assertEqual(s.child.stdin.write.call_count, sent)
        for box in ((1, 5, 1120, 680), (40, 14, 900, 540), (0, 0, 1120, 720)):
            self.assertEqual(follow(box).gutter, "upper")
            self.assertEqual(s.stay.started, 100)
            self.assertIsNone(s.animation)
            self.assertEqual(s.frame, frame)
            self.assertEqual(s.furniture, tile)
            self.assertEqual(s.stay.home, home)
            self.assertEqual(s.homes.recent, [home])
        s.speech = Mock(active=True)
        s.tick()
        self.assertIsNone(s.breath_at)
        self.assertEqual(s.stay.stage, 1)
        s.speech = None
        follow(pointer=(c.x, c.y-30))
        self.assertIsNone(s.stay.started)
        self.assertIsNone(s.furniture)
        s.child, s.surface_visible = Mock(), True
        clock.return_value += 1
        lower = follow()
        self.assertEqual(lower.gutter, "lower")
        clock.return_value += 2
        s.tick()
        self.assertEqual(s.stay.stage, 0)
        self.assertEqual(follow((5, 8, 950, 560)).gutter, "lower")
        self.assertIsNone(s.animation)
        s.stay.stage, s.stay.unpack = furnish.LAMP, "sit"
        s.stay.finish(clock.return_value)
        s.breath_step = 33
        s.rest()
        self.assertEqual(s.tile_key(33), ("chair_phone", "lift", 15))
        self.assertNotEqual(s.stay.home, home)
        self.assertEqual(s.homes.recent, [home, s.stay.home])
        follow(motion="reduced")
        s.tick()
        self.assertIsNone(s.breath_at)
        self.assertIsNone(s.stay.started)
        self.assertFalse(s.requested.startswith("+"))
        follow(idle_moments="off")
        self.assertIsNone(s.stay.started)

    def test_room_support_and_occlusion(self):
        from bruddy_settings import DEFAULTS
        s = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(s.renderer.close)
        s.mount = Mock(return_value=(746, 301))
        s.child, s.surface_visible = Mock(), True
        w = window()
        cfg = dict(DEFAULTS, height=72, getting_around="quick")
        c = terrain.Contact(1, 800, 400, "overlay", -1, camp=True, home="room")

        def follow(at, box):
            snap = {"focus": at.window, "windows": [{"id": at.window, "box": box}]}
            s.follow(w.monitor, [at], [], w.bounds, snap, {}, cfg, "full-send")

        follow(c, w.bounds)
        s.stay.stage = 6
        s.rest()
        self.assertTrue(s.requested.startswith("+"))
        s.menu = ((terrain.box(c.point, *w.canvas),), None)
        s.rest()
        self.assertFalse(s.requested.startswith("+"))
        s.menu = (), None
        follow(replace(c, x=780, y=430), (-20, 30, 1280, 720))
        self.assertEqual(s.stay.stage, 6)
        follow(replace(c, x=300), w.bounds)
        self.assertEqual(s.stay.stage, 0)
        s.stay.stage = 4
        follow(c, w.bounds)
        self.assertEqual(s.stay.stage, 0)
        s.stay.stage = 3
        follow(replace(c, window=2), w.bounds)
        self.assertEqual(s.stay.stage, 0)
        follow(replace(c, home="rail"), w.bounds)
        self.assertIsNone(s.stay.started)

    def test_furnishings_stay_inside_the_existing_tile(self):
        from figure import furnish
        for h in (48, 51, 63, 72, 96):
            for density, facing, compact in ((1, -1, True), (1, 1, False), (2, 1, False)):
                size = tuple(x*density for x in actor.bounds(h))
                for stage in range(1, len(furnish.TIMES)+1):
                    for home in furnish.ORDERS:
                        for tick in (*range(10, 26), 36):
                            layer = furnish.layer(size, h, density, facing, "fire", compact, stage, tick, home)
                            pixels, stride = bytes(layer.get_data()), layer.get_stride()
                            border = pixels[3:stride:4]+pixels[3::stride]+pixels[stride-1::stride]+pixels[-stride+3::4]
                            self.assertFalse(any(border), (home, h, stage, tick))

    def test_camp_rotation_and_quiet_intervals(self):
        from figure import camp
        for on_ac in (True, False):
            available = camp.ACTIVITIES if on_ac else camp.QUIET_ACTIVITIES
            routine = camp.Routine()
            order = []
            for _ in range(3):
                seen = set()
                for _ in available:
                    routine.queue.clear()
                    routine.plan(on_ac)
                    sequence = list(routine.queue)
                    name, first = sequence[0]
                    self.assertEqual(first, "take")
                    self.assertNotIn(name, seen)
                    self.assertNotEqual(name, order[-1] if order else None)
                    seen.add(name)
                    order.append(name)
                    end = sequence.index((name, "away"))
                    self.assertIn(end+1, range(13, 20) if on_ac else range(8, 12))
                    self.assertTrue(all(beat[0] == name for beat in sequence[:end]))
                    if on_ac and None not in sequence:
                        self.assertIn(sequence[end+1][0], (*camp.RESTS, "ponder"))
                        self.assertGreaterEqual(len(sequence[end+1:]), 4)
                    else:
                        self.assertGreaterEqual(sequence.count(None), 3 if on_ac else 9)
                    self.assertIsNone(camp.frame(name, "take", 1))
                    self.assertIsNone(camp.frame(name, "away", 36))
                    for phrase in ("play", "aside", "hold"):
                        key = camp.frame(name, "take", 36)
                        self.assertEqual(camp.frame(name, phrase, 1), key)
                        self.assertEqual(camp.frame(name, phrase, 36), key)
                        self.assertEqual(camp.frame(name, "away", 1), key)
                self.assertEqual(seen, set(available))

    def test_camp_handoffs_and_rare_beats(self):
        import random
        from figure import camp
        rng = random.Random(227)
        seen, keys = set(), set()
        with (patch.object(camp.secrets, "choice", rng.choice),
              patch.object(camp.secrets, "randbelow", rng.randrange)):
            routine = camp.Routine()
            previous = None
            for _ in range(1800):
                routine.next_breath(True)
                self.assertEqual(previous, routine.tile(1))
                previous = routine.tile(0)
                if not routine.current:
                    continue
                name, phase = routine.current
                if phase in camp.RARE.values():
                    self.assertEqual(camp.RARE[name], phase)
                    seen.add(phase)
                if phase == "away" and routine.queue and routine.queue[0]:
                    self.assertIsNotNone(previous)
                for step in range(36):
                    key = routine.tile(step)
                    if key and key not in keys:
                        keys.add(key)
                        camp.perform(moves.pose("camp_sit"), key)
        self.assertEqual(seen, set(camp.RARE.values()))
        # The previous version drew 294 unique frames over a long AC visit.
        self.assertLessEqual(len(keys)+12, 294)

    def test_camp_does_not_occupy_motion_or_delay_speech(self):
        from figure import camp
        s = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(s.renderer.close)
        s.world = window()
        s.mount = Mock(return_value=(1158, 57))
        s.child = Mock()
        s.surface_visible = True
        c = s.contact = terrain.Contact(1, 1212, 156, "overlay", -1, camp=True)
        s.prepare_rest(10)
        seated = s.requested
        with patch.object(desktop.time, "monotonic", return_value=10) as clock:
            s.tick()
            for _ in range(2*desktop.BREATH_FRAMES+17):
                clock.return_value = s.breath_at
                s.tick()
            self.assertIn(s.camp.current[0], camp.ACTIVITIES)
            self.assertNotEqual(s.requested, seated)
            self.assertIsNone(s.animation)
            s.speech = Mock(active=True)
            clock.return_value += .12
            s.tick()
            self.assertIsNone(s.breath_at)
            self.assertIsNone(s.camp.current)
            self.assertEqual(s.requested, seated)
            s.speech = None
            for name in camp.ACTIVITIES:
                s.camp.current = (name, "play")
                s.breath_step = 15
                s.rest()
                self.assertNotEqual(s.requested, seated)
                self.assertFalse(s.clips.joints[67])
                s.start("notice", c, c, clock.return_value)
                self.assertIsNone(s.camp.current)
                self.assertEqual(s.deadline, clock.return_value)
                s.prepare_rest(clock.return_value)
            for option, value in (("motion_mode", "reduced"), ("level", "chill"), ("idle_enabled", False)):
                previous = getattr(s, option)
                setattr(s, option, value)
                s.tick()
                self.assertIsNone(s.breath_at)
                setattr(s, option, previous)
            for home in ("rail", "bar", "room"):
                s.contact = replace(c, home=home)
                self.assertEqual(s.camp_room(), home == "room")

    def test_camp_pickups_and_landings(self):
        from figure import camp

        def pose(name, phrase, step):
            return camp.perform(moves.pose("camp_sit"), camp.frame(name, phrase, step))

        for name in ("read", "phone", "handheld", "snack", "tune"):
            for phase, steps in (("take", range(3, 17)), ("away", range(22, 8, -1))):
                items = [item for step in steps for item in pose(name, phase, step).get("_props", ())
                         if item["layer"] == "front"]
                self.assertTrue(items)
                self.assertTrue(all("_pop" not in item["params"] for item in items))
                self.assertLess(items[0]["at"][1], 0)
                self.assertGreater(items[-1]["at"][1], 0)
                self.assertEqual(items[0]["params"].get("scale"), items[-1]["params"].get("scale"))

        def joints(name, phrase, step):
            return pose(name, phrase, step)["_camp"][0]

        crouch = joints("handheld", "take", 10)
        upright = joints("handheld", "take", 16)
        self.assertGreater(crouch[4], upright[4]+8)
        self.assertGreater(joints("handheld", "take", 14)[5], upright[5]+2)
        self.assertEqual(crouch[32:34], upright[32:34])
        self.assertEqual(crouch[52:54], upright[52:54])
        bob = [joints("hover", "aside", i) for i in range(1, 37)]
        self.assertGreaterEqual(min(min(v[33], v[53]) for v in bob), 16)
        self.assertGreater(max(v[5] for v in bob)-min(v[5] for v in bob), 4)
        self.assertEqual(joints("hover", "away", 15)[33], 5)
        self.assertLess(joints("hover", "away", 16)[13], 17)
        play = [joints("sack", "play", i) for i in range(1, 22)]
        self.assertTrue(65 <= max(v[69] for v in play) <= 80)
        self.assertGreater(play[7][10], .3)
        self.assertLess(play[7][43], -32)
        self.assertGreater(joints("sack", "miss", 13)[68], 50)
        self.assertEqual(joints("sack", "miss", 13)[69], 9)
        for i in (4, 12):
            tap = joints("sack", "play", i)
            self.assertLess(abs(tap[68]-tap[52]-8), 2)
            self.assertLess(abs(tap[69]-tap[70]-tap[53]-5), 2)
            self.assertLess(joints("sack", "play", i+1)[13], tap[13])

    def test_every_act_fits_his_tile(self):
        """The hat, the wand and everything he conjures, on every head. A cut shows as a straight line in the air."""
        from figure import camp, repertoire
        renderer = Renderer()
        self.addCleanup(renderer.close)

        def draw(pose, head, hat):
            image = actor.render({}, 72, pose, renderer=renderer, sample=("mapped", .65, 0),
                                 look=("house", head, False, 50, False, None, hat))
            self.assertTrue(renderer.handle)
            return bytes(image.get_data()), image.get_stride()

        heads = sorted(MATERIALS)
        cases = [(name, turn) for name, (versions, _) in repertoire.VERSIONS.items() for turn in versions]
        for n, (name, turn) in enumerate([*cases, *cases]):
            hat, head = name == "magic_trick" or n % 2, heads[n % len(heads)]
            opt = dict(seed=n, turn=turn, deck=head, hat=hat, facing=1, variant=1)
            length = beats.plan(name, (200, 140), (200, 140), 72, opt)
            for i in range(9):
                pose = dict(moves.pose("neutral"), _beat=(name, length*(i+.5)/9, opt))
                data, stride = draw(pose, head, hat)
                self.assertEqual(max(data[3:stride:4]+data[3::stride]+data[stride-1::stride]), 0, (name, turn, head, i))
        # The hat changes nothing below his head: his hand is still in front of the wheel it spins.
        pose = camp.perform(moves.pose("camp_sit"), ("tune", "play", 5))
        (bare, _), (hat, _) = (draw(pose, "fire", on) for on in (False, True))
        low = len(bare)*3//5
        self.assertNotEqual(bare[:low], hat[:low])
        self.assertLess(max(abs(a-b) for a, b in zip(bare[low:], hat[low:])), 25)

    def test_every_act_starts_and_ends_where_he_was(self):
        """From his feet or his seat, with nothing jumping on the way. The quickest thing he does is let go of scarves."""
        from figure import acts, packet, repertoire
        seat = dict(moves.pose("camp_sit"))
        packet(seat, actor.rig.solve(seat, actor.BODY), ("mapped", .65, 0), 0, 1, "House")
        parts = (4, 5), (12, 13), (16, 17), (32, 33), (52, 53), (43, 39), (63, 59)
        for name, (versions, _) in repertoire.VERSIONS.items():
            for turn in versions:
                for held in (None, seat["_joints"][:]):
                    with self.subTest(name=name, turn=turn, seated=bool(held)):
                        act = beats.act(name, dict(seed=turn+1, turn=turn, deck="fire", hat=True, held=held, facing=1, variant=1))
                        home = held or acts.stand()
                        frames = [act.pose(i/24)[0][:] for i in range(int(act.length*24)+1)]
                        for v in (frames[0], act.pose(act.length)[0]):
                            self.assertLess(max(abs(v[i]-home[i]) for part in parts for i in part), 2.5)
                        self.assertLess(max(((b[x]-a[x])**2+(b[y]-a[y])**2)**.5
                                            for a, b in zip(frames, frames[1:]) for x, y in parts), 40)
                        self.assertTrue(4 < act.length < 24, act.length)

    def test_he_never_does_the_same_thing_twice_in_a_row(self):
        from figure import repertoire
        for hat in (False, True):
            r = repertoire.Repertoire()
            names = [r.pick(hat, 0) for _ in range(280)]
            self.assertEqual("magic_trick" in names, hat)
            self.assertAlmostEqual(names.count("push_ups"), 280//(14 if hat else 8), delta=3)
            for name, (versions, kinds) in repertoire.VERSIONS.items():
                dealt = [r.version(name, 0) for _ in range(20*len(versions))]
                self.assertEqual(set(dealt), set(versions))
                self.assertTrue(all(a % kinds != b % kinds for a, b in zip(dealt, dealt[1:])), name)
        # Four minutes at the least, and half of that once he has sat in one place for long.
        r.patience, r.last = 240, 0
        self.assertFalse(r.due(1, "here") or r.due(239, "here"))
        self.assertTrue(r.due(240, "here"))
        r.last = 600
        self.assertFalse(r.due(660, "here"))
        self.assertTrue(r.due(730, "here"))
        self.assertFalse(r.due(731, "a new seat"))
        self.assertEqual({repertoire.moment("magic_trick", dict(hat=False, turn=3)), repertoire.moment("stretch", dict(turn=2))},
                         {"trick_no_hat", "stretched"})
        self.assertTrue(all(repertoire.MOMENTS[name].keys() == set(versions)
                            for name, (versions, _) in repertoire.VERSIONS.items() if name != "stretch"))

    def performing(self, folder, place, hat=False):
        """The real session on a pretend clock, at rest in one of the places he lives."""
        from figure import furnish
        s = desktop.Session(Mock(), Path(folder))
        self.addCleanup(s.renderer.close)
        s.world = window()
        s.play_breath = lambda now: False
        s.child, s.surface_visible = Mock(), True
        s.look = "house", "fire", False, 50, False, None, hat
        s.contact = terrain.Contact(1, 1100, 600, "overlay", -1, camp=True, home="room")
        if place == "floor":
            s.contact, s.clips.sitting = terrain.Contact(0, 600, 700, "bottom", -1), True
        elif place == "window":
            mon = dict(id=1, name="private", width=1366, height=768, scale=1, x=0, y=0, focused=True, activeWorkspace={"id": 1})
            snap = dict(windows=[dict(id=7, box=(10, 45, 1346, 713), fullscreen=False)], focus=7)
            bar = {"2": [dict(x=0, y=0, w=1366, h=35, namespace="qoopa-bar")]}
            points, shell, bounds = terrain.contacts(mon, bar, snap, actor.bounds(72), edges_only=True)
            s.world = terrain.World(mon, points, shell, bounds, snap, actor.bounds(72), None)
            s.contact = points[0]
        s.mount = lambda point, plane: (round(point[0]), round(point[1]))
        clock = patch.object(desktop.time, "monotonic", return_value=10.).start()
        self.addCleanup(patch.stopall)
        s.prepare_rest(10)
        s.stay.started = 1 if place == "chair" else 1e9
        if place == "chair":
            s.stay.stage = furnish.WINDOW
        if place == "window":
            s.seated = True
            s.rest()

        def run(until, every=None):
            while clock.return_value < until and not (every and every()):
                due = min([d for d in (s.deadline, s.breath_at) if d is not None], default=until)
                clock.return_value = max(clock.return_value, min(due, until))
                if due <= until:
                    s.tick()
            return clock.return_value
        s.tick()
        run(12)
        return s, run

    def test_he_does_what_he_is_asked_and_goes_back_to_his_seat(self):
        for place, act in (("room", "yoga"), ("chair", "magic_trick"), ("floor", "push_ups"), ("window", "stretch"),
                           ("window", "magic_trick")):
            with self.subTest(place=place, act=act), TemporaryDirectory() as folder:
                s, run = self.performing(folder, place, hat=place != "floor")
                s.speech = Mock(active=False)
                before = s.contact, s.clips.sitting, s.seated
                self.assertTrue(s.request_move(act, 12) or s.asked)
                seen = set()
                run(50, lambda: s.animation and seen.add(s.animation.name) or act in seen and not s.animation)
                self.assertIn(act, seen)
                self.assertEqual((s.contact, s.clips.sitting, s.seated), before)
                self.assertIsNone(s.asked)
                s.speech.performed.assert_called_once()

    def test_acts_wait_for_a_good_moment_and_the_hat_wants_trying(self):
        with TemporaryDirectory() as folder:
            s, run = self.performing(folder, "room")
            c = s.clips.repertoire
            for power, wanted in ((False, False), (True, True)):
                s.on_ac, c.last, c.patience = power, 0, 5
                self.assertEqual(bool(s.own_act(12)), wanted)
            self.assertIn(s.animation.name, beats.ACTS)
            # Asked in the middle of one, he finishes it first. Asked too long ago, he forgets.
            first = s.animation
            self.assertFalse(s.request_move("yoga", 12.1))
            self.assertIs(s.animation, first)
            self.assertEqual(s.asked[0], "yoga")
            run(40, lambda: s.animation is not first and s.animation)
            self.assertTrue(s.animation is None or s.animation.name == "yoga")
            s.asked = "yoga", 1
            self.assertFalse(s.answer(50))
            self.assertIsNone(s.asked)
            # "I'm going to stretch." The line can only be said where he can do it.
            s.animation = None
            self.assertTrue(s.can_play("stretch"))
            self.assertFalse(s.can_play("magic_trick"))
            s.motion_mode = "reduced"
            self.assertFalse(s.can_play("stretch") or s.play_then("stretch", 50) or s.request_move("stretch", 50))

    def test_the_longboard_shows_four_amber_wheels(self):
        """Two dark wheels side by side once read as a frog's eyes. All four have to show, in amber, clear of the deck."""
        from figure import camp
        renderer = Renderer()
        self.addCleanup(renderer.close)

        def wheels(pose, sample=("mapped", .65, 0)):
            image = actor.render({}, 96, pose, 2, renderer=renderer, sample=sample, look=("house", "fire", False))
            self.assertTrue(renderer.handle)
            data, stride, high = bytes(image.get_data()), image.get_stride(), image.get_height()
            left = {(x, y) for y in range(high) for x in range(stride//4)
                    if data[y*stride+4*x+2] > 185 and 95 < data[y*stride+4*x+1] < 200 and data[y*stride+4*x+2]-data[y*stride+4*x] > 125}
            blobs = []
            while left:
                todo, blob = [left.pop()], []
                while todo:
                    x, y = todo.pop()
                    blob.append((x, y))
                    near = {(x+i, y+j) for i in (-1, 0, 1) for j in (-1, 0, 1)} & left
                    left -= near
                    todo += near
                if len(blob) > 25:
                    x, y = (sum(n)/len(blob) for n in zip(*blob))
                    blobs.append((x/2-72, (high-4-y)/2))
            return sorted(blobs)

        def tune(step):
            return camp.perform(moves.pose("camp_sit"), ("tune", "play", step))

        pose = tune(12)
        found = wheels(pose)
        self.assertEqual(len(found), 4, found)
        # His hands go by the same turns the board is drawn with.
        for (x, y), (at, across) in zip(found, ((-41, 13.5), (-41, -13.5), (41, 13.5), (41, -13.5)), strict=True):
            hub = camp.on_board(pose["_camp"][0], at, -5.3, across)
            self.assertLess(abs(x-hub[0])+abs(y-hub[1]), 6)
        # Three marks a wheel: more than half a mark a drawing would look like it turned back.
        turns = [tune(i)["_camp"][0][70] for i in range(1, camp.PLAY["tune"])]
        self.assertLess(max(b-a for a, b in zip(turns, turns[1:])), 3.1416/3)
        riding = moves.pose("neutral")
        riding["_beat"] = "longboard", 4.2, dict(length=320)
        x = [x for x, _ in wheels(riding)]
        self.assertTrue(all(36 < abs(at) < 46 for at in x) and min(x) < 0 < max(x), x)

    def test_he_rides_regular_or_goofy_like_the_pointer(self):
        """Left foot in front or right, whichever way he goes. Read from the pose, turned back from any mirroring."""
        from math import cos, sin
        from figure import board_art, stance
        for goofy in (False, True):
            for facing in (1, -1):
                side = stance.toward(goofy, facing)
                for name, t, pushing in (("longboard", 1.9, 1), ("longboard", 5.4, 0),
                                         ("kickturn", .86, 1), ("kickturn", 1.6, 0), ("kickturn", 4.3, 0), ("kickflip", 1.05, 0)):
                    with self.subTest(name=name, t=t, goofy=goofy, facing=facing):
                        v = beats.sample(name, t, dict(length=320, side=side), 0, 1)
                        # A kickturn leaves him going the other way along the same line.
                        way = facing*(v[84] if name == "kickturn" else 1)
                        shoes = [(facing*(v[i+8]+3.65*v[88+2*j]), v[i+10]+3.65*v[89+2*j]) for j, i in enumerate((24, 44))]
                        front = max((0, 1), key=lambda j: shoes[j][0]*way)
                        toe = facing*v[88+2*front], v[89+2*front]
                        # His left is a quarter turn from where his toes point.
                        left_leads = toe[1]*way > 0
                        self.assertEqual(left_leads, not goofy)
                        # Its middle sits by the front shoulder, and the shoe is long enough to cover the bare stripe there.
                        self.assertLess(abs(shoes[front][0]*way-stance.FRONT), 3.2)
                        x, z = facing*shoes[front][0], shoes[front][1]
                        across = z*cos(stance.SWING)+x*sin(stance.SWING)
                        self.assertLess(abs(across-board_art.STRIPE[0]*way)-board_art.STRIPE[1], 7.5*abs(toe[1])+3.2*abs(toe[0]))
                        # Regular pushes with the right foot, on the toe side. Goofy pushes with the left.
                        back = 24+20*(1-front)
                        self.assertEqual(v[back+9] < 9, bool(pushing))
                        self.assertGreater(v[24+20*front+9], 15)
                        if pushing:
                            self.assertGreater(v[back+10]*side*(1 if way*facing > 0 else -1), 11)

    def test_his_board_is_one_real_object(self):
        """Drawn going left, his board turns round. It is never a mirror image, so the stripe stays by its right rail."""
        import ctypes
        import re
        from figure import board_art, stance
        shader = (Path(desktop.__file__).parent/"figure/props.glsl").read_text()
        numbers = {name: float(value) for name, value in re.findall(r"(wheelBase|axleDrop|wheelTrack|overlook|deckRide)=([\d.]+)", shader)}
        self.assertEqual(numbers, dict(wheelBase=board_art.WHEEL_BASE, axleDrop=board_art.AXLE_DROP, wheelTrack=board_art.WHEEL_TRACK,
                                       overlook=stance.OVERLOOK, deckRide=stance.DECK))
        self.assertEqual(numbers["wheelBase"], stance.AXLE)
        renderer = Renderer()
        self.addCleanup(renderer.close)
        renderer.open()
        renderer.paint_board(4)
        high = 160
        for facing in (1, -1):
            # Straight down on the grip, with only the board in the picture.
            v = (ctypes.c_float*92)()
            v[3:8], v[67:70], v[84:88] = (4, 900, 900, 20, 1), (6, 0, 20), (0, 0, 3.14159/2, 1)
            buf = (ctypes.c_uint8*(480*high*4))()
            self.assertTrue(renderer.gl.figure_draw(renderer.handle, v, (ctypes.c_float*6)(240, high, facing, 0, 0, 0),
                                                    (ctypes.c_float*96)(), 480, high, buf, None))
            def light(across):
                y = round(high/2+4*across)
                return sum(buf[4*(480*y+x)+1] for x in range(200, 280))/80
            near, far = light(5.5*facing), light(-5.5*facing)
            self.assertGreater(near, far+60, facing)

    def test_his_stance_follows_the_pointer_while_he_is_out(self):
        self.assertIn("deck.json", desktop.WATCHED)
        with TemporaryDirectory() as folder:
            session = desktop.Session(Mock(), Path(folder))
            self.addCleanup(session.renderer.close)
            cfg = bruddy_settings.DEFAULTS | {"motion": "normal"}
            screen = dict(id=0, name="fixture", width=1280, height=720, scale=1, x=0, y=0, activeWorkspace={"id": 1})
            seen = []
            for deck in ({}, {"cursor": {"stance": "goofy"}}, {"cursor": {"stance": "regular"}}, {"cursor": None}):
                session.follow(screen, [], [], (0, 0, 1280, 720), dict(monitor=0, focus=0, windows=[]), deck, cfg, "full-send")
                seen.append(session.look[7])
            self.assertEqual(seen, [False, True, False, False])
            # Studio's stage shows him the same way.
            sys.path.insert(0, str(Path(desktop.__file__).parents[1]/"tools"))
            self.addCleanup(sys.path.pop, 0)
            import stage
            path = Path(folder)/"deck.json"
            path.write_text('{"name": "golden-era", "cursor": {"stance": "goofy"}}')
            show = stage.Stage()
            self.addCleanup(show.renderer.close)
            with patch.dict(os.environ, HYPRBRO_DECK=str(path)):
                show.begin(dict(cfg=cfg, act="rest", density=1, desk=[1200, 700], rail=[0, 1000, 600], shelf=[0, 0, 0], home=500))
            self.assertTrue(show.look[7])

    def test_camp_props_fit_the_gutter(self):
        from figure import camp
        renderer = Renderer()
        self.addCleanup(renderer.close)
        for name in camp.ROUTINES:
            for body, more in (("house", False), ("skater", False), ("skater", True)):
                for i, head in enumerate(MATERIALS):
                    for build, phrase, step in ((0, "take", 16), (50, "play", 15), (100, "aside", 12)):
                        pose = camp.perform(moves.pose("camp_sit"), camp.frame(name, phrase, step))
                        image = actor.render({}, (64, 72, 80)[i % 3], pose, renderer=renderer,
                                             look=(body, head, more, build), facing=(-1)**i,
                                             sample=("mapped", .65, 0), backdrop=.94 if i % 2 else .12)
                        self.assertTrue(renderer.handle)
                        data, stride = bytes(image.get_data()), image.get_stride()
                        self.assertFalse(any(data[3:stride:4]+data[3::stride]+data[stride-1::stride]),
                                         (name, body, head, build))
                        self.assertTrue(any(data[3::4]))

    def test_camp_is_seated_even_without_a_ledge(self):
        from figure import packet
        for name in ("camp_return", "camp_idle"):
            body, _ = moves.desktop_travel(name, .3, (200, 300), (200, 300), 72)
            for build in (0, 50, 100):
                v = packet(body, actor.rig.solve(body, moves.BODY), ("mapped", 0, 0), 0, .75, "Skater", build)
                self.assertLess(v[13], 7)
                self.assertGreater(v[29]-v[13], 20)
                for i in (24, 44):
                    self.assertAlmostEqual(v[i+15], .57*v[21], places=5)
                    self.assertLess(v[i+19], v[12]-10)

    def test_divider_support_stays_put_as_the_legs_swing(self):
        from figure import packet
        for body in ("House", "Skater"):
            for build in (0, 50, 100):
                frames = []
                for phase in (0, .25, .75, 1):
                    pose = {"_beat": ("rail_sit", 1.84, {}), "_breath": (phase, False)}
                    v = packet(pose, None, ("mapped", 0, 19), 0, .75, body, build)
                    for i in (24, 44):
                        self.assertAlmostEqual(v[i+15], v[21]*.57, places=5)
                        self.assertAlmostEqual(v[i+5], v[20]*.89, places=5)
                        self.assertLess(v[i+9], 0)
                    frames.append(v[32])
                self.assertEqual(frames[0], frames[-1])
                self.assertGreater(abs(frames[1]-frames[2]), 16)

    def test_three_exits(self):
        with TemporaryDirectory() as folder:
            for name in sorted(beats.DURATION.keys()-{"settle"}):
                for reason in ("soft", "quick", "gone"):
                    with self.subTest(name=name, reason=reason):
                        s = setup(name, folder)
                        m = s.animation
                        now = 100+.47*m.duration
                        body, point, facing = s.scene_motion(m, now)
                        s.last_picture = body, point, facing
                        s.clips.joints = beats.sample(*body["_beat"], 0, .75)[:] if "_bead" not in body else None
                        s.clips.interrupt(s, now, reason)
                        if reason == "gone":
                            self.assertIsNone(s.animation)
                            self.assertIsNone(s.deadline)
                            self.assertEqual(s.frame, 0)
                        elif reason == "quick":
                            self.assertEqual(s.animation.name, "tuck")
                            # With his board out he takes a moment longer, to get it behind him.
                            self.assertLessEqual(s.animation.clip["fold"], .35 if name == "kickturn" else .15)
                            self.assertEqual(s.animation.start.point, point)
                        elif name == "plunge":
                            self.assertIs(s.animation, m)
                        else:
                            self.assertEqual(s.animation.name, "settle")
                            self.assertLessEqual(s.animation.duration, .6)

    def test_no_frames_held_or_hidden(self):
        with TemporaryDirectory() as folder:
            s = setup("floor_sit", folder)
            s.draw = Mock()
            with patch.object(desktop.time, "monotonic", return_value=102):
                s.tick()
            s.draw.assert_called_once()
            with patch.object(desktop.time, "monotonic", return_value=102.02):
                s.tick()
            s.draw.assert_called_once()
            s.start("shoe", s.contact, s.contact, 103)
            s.child = Mock(stdout=BytesIO(b"hidden\n"))
            s.surface_event()
            s.tick()
            self.assertTrue(s.suppressed)
            self.assertIsNone(s.deadline)
            s.draw.assert_called_once()

    def test_reduced_motion(self):
        with TemporaryDirectory() as folder:
            for name in beats.DURATION:
                s = setup(name, folder, True)
                if name in pastimes.LENGTH:
                    self.assertIsNone(s.animation)
                else:
                    self.assertLessEqual(s.animation.duration, .15)
                if name == "dim":
                    self.assertAlmostEqual(s.clips.light, 2/3)

    def test_rim_and_gravity(self):
        opt = dict(variant=1, facing=1, target=-1, direction=1, via=((190, 717), (640, 717)))
        a, b = (190, 710), (640, 220)
        duration = beats.plan("tuck", a, b, 72, opt)
        for i in range(101):
            body = {}
            t = .55+(duration-1.05)*i/101
            (x, y), _ = beats.place("tuck", t, opt, a, b, 72, window().bounds, body)
            dx, dy = body["_bead"][0]
            self.assertTrue(abs(x+dx-190) < .01 or abs(y+dy+3-717) < .01 or abs(x+dx-640) < .01)
        for h in (1, 100, 400, 800, 2200):
            self.assertAlmostEqual(beats.gravity(beats.fall_time(h)), h)
        self.assertAlmostEqual(beats.gravity(4)-beats.gravity(3), 520)

    def test_travel_light_at_screen_edges_and_on_reroute(self):
        with TemporaryDirectory() as folder:
            s = setup("tuck", folder)
            m = s.animation
            now = m.began+.47*m.duration
            body, point, facing = s.scene_motion(m, now)
            s.last_picture = body, point, facing
            c = replace(m.start, x=point[0], y=point[1])
            s.start("tuck", c, m.start, now)
            after, anchor, _ = s.scene_motion(s.animation, now)
            self.assertEqual(after["_bead"][0], body["_bead"][0])
            self.assertEqual(anchor, point)
        for height in (64, 72, 80):
            opt = dict(facing=1, target=-1, direction=1, via=((0, 0), (1280, 0)))
            a, b = (0, 720), (1280, 720)
            duration = beats.plan("tuck", a, b, height, opt)
            for i in range(80):
                body = moves.pose("neutral")
                t = .55+(duration-1.05)*i/80
                beats.place("tuck", t, opt, a, b, height, window().bounds, body)
                image = actor.render({}, height, body, look=("house", tuple(MATERIALS)[i % len(MATERIALS)], False))
                data, stride = bytes(image.get_data()), image.get_stride()
                self.assertFalse(any(data[3:stride:4]+data[3::stride]+data[stride-1::stride]+data[-stride+3::4]),
                                 (height, t, body["_bead"]))

    def test_grip_and_peek(self):
        for name in ("peek_over", "peek_under", "peek_around"):
            for u in (0, .2, .56, .85, 1):
                opt = dict(reveal=u, edge=name)
                pose = beats.sample(name, u, opt, 0, .75)
                duck = beats.sample("duck", u, opt, 0, .75)
                self.assertEqual(pose[:], duck[:])
        for u in (0, .1, .34, .5, .75, 1):
            up = beats.sample("edge_pull_up", u, dict(reveal=u), 0, .75)
            down = beats.sample("edge_climb_down", u, dict(reveal=1-u), 0, .75)
            self.assertEqual(up[:], down[:])
            if u <= .5:
                self.assertAlmostEqual(up[39], 48*(1-u)+1.7, places=4)
                self.assertAlmostEqual(up[59], up[39], places=4)

    def test_interrupted_board_and_night_clock(self):
        with TemporaryDirectory() as folder:
            s = setup("kickturn", folder)
            body, point, facing = s.scene_motion(s.animation, 101.1)
            s.last_picture = body, point, facing
            s.clips.joints = beats.sample(*body["_beat"], 0, .75)[:]
            s.world.shell.append((900, 640, 45, 70))
            s.clips.preflight(s, 101.1)
            self.assertEqual(s.animation.name, "tuck")
            self.assertIn("_sparks", s.scene_motion(s.animation, 101.12)[0])
            self.assertFalse(s.clips.can_play(s, 699.99))
            self.assertTrue(s.clips.can_play(s, 700))
            s = setup("floor_sit", folder, reduced=True)
            with patch("figure.clips.time.localtime") as clock:
                clock.return_value = Mock(tm_hour=23, tm_min=21, tm_sec=0)
                s.clips.schedule(s, 100)
                self.assertAlmostEqual(s.renderer.dimming, 2/3)
                self.assertEqual(s.deadline, 100+7*3600+39*60)
                clock.return_value = Mock(tm_hour=7, tm_min=0, tm_sec=0)
                s.clips.schedule(s, s.deadline)
                self.assertEqual(s.renderer.dimming, 0)

    def test_geometry_rechecks_the_seam(self):
        with TemporaryDirectory() as folder:
            s = setup("floor_sit", folder)
            s.contact = replace(s.contact, x=560)
            s.world.snapshot["windows"] = [dict(box=(8, 44, 628, 668)), dict(box=(644, 44, 628, 668))]
            s.clips.seam = s.clips.split(s)
            self.assertTrue(s.clips.play(s, "last_inch", 102))
            self.assertEqual(s.animation.clip["destination"], 644-30*.75)
            s.world.snapshot["windows"].pop()
            s.clips.preflight(s, 103)
            self.assertEqual(s.animation.name, "tuck")

    def test_breath_keeps_feet_and_grips_for_every_head(self):
        renderer = Renderer()
        self.addCleanup(renderer.close)
        for body, more in (("house", False), ("skater", False), ("skater", True)):
            for head in MATERIALS:
                with self.subTest(body=body, head=head, more=more):
                    poses = [dict(moves.pose("neutral"), _breath=(amount, False),
                                  _beat=("peek_around", .38, dict(reveal=1, look=(0, 0), inset=12)))
                             for amount in (0, .4)]
                    frames = [bytes(actor.render({}, 72, p, renderer=renderer, look=(body, head, more),
                                                 sample=("mapped", 0, 0)).get_data()) for p in poses]
                    self.assertTrue(frames[0] != frames[1])
                    a, b = (p["_joints"] for p in poses)
                    self.assertGreater(b[5], a[5])
                    for i in (24, 44):
                        self.assertEqual(a[i:i+12], b[i:i+12])
                        self.assertEqual((a[i+15], a[i+19]), (b[i+15], b[i+19]))

    def test_breath_travel_at_desktop_size(self):
        for shift in (False, True):
            frames = []
            for step in range(desktop.BREATH_FRAMES):
                v = beats.pose(0, 0, 0, .75)
                beats.breathe(v, step/desktop.BREATH_FRAMES, shift, standing=True, free=True)
                frames.append(v)
            def travel(i):
                return .75*(max(v[i] for v in frames)-min(v[i] for v in frames))
            for i in (37, 57):
                self.assertTrue(4 <= travel(i) <= 6)
            self.assertGreater(max(range(len(frames)), key=lambda i: frames[i][5]),
                               max(range(len(frames)), key=lambda i: frames[i][37]))
            self.assertEqual(bool(travel(12)), shift)
            for i in (32, 33, 52, 53):
                self.assertEqual(travel(i), 0)

    def test_stretch_opens_free_hands_but_keeps_a_bezel_grip(self):
        renderer = Renderer()
        self.addCleanup(renderer.close)
        for leaning in (True, False):
            pose = moves.pose("neutral" if leaning else "camp_sit")
            if leaning:
                pose["_beat"] = ("peek_around", .38, dict(reveal=1, look=(-1, -1), inset=12))
            def joints(move, step):
                pose["_idle"] = beats.idle_pose(move, step)
                actor.render({}, 72, pose, renderer=renderer, look=("skater", "aurora", False), sample=("mapped", 0, 0))
                return pose["_joints"]
            normal, wide = joints("stretch", 1), joints("stretch", 5)
            if leaning:
                for i in (39, 43, 59, 63):
                    self.assertEqual(normal[i], wide[i])
                self.assertGreaterEqual(joints("lookout", 7)[10], -.4)
            else:
                self.assertGreater(abs(wide[43]-wide[63]), 60)

    def test_idle_gestures_stay_inside_the_tile(self):
        renderer = Renderer()
        self.addCleanup(renderer.close)
        for body, more in (("house", False), ("skater", False), ("skater", True)):
            for head in MATERIALS:
                for name, step in (("lookout", 3), ("lookout", 7), ("stretch", 6), ("nod", 5)):
                    pose = dict(moves.pose("neutral"), _idle=beats.idle_pose(name, step), _breath=(step/12, False))
                    image = actor.render({}, 72, pose, renderer=renderer, look=(body, head, more),
                                         sample=("idle", 0, 0))
                    self.assertTrue(renderer.handle)
                    data, stride = bytes(image.get_data()), image.get_stride()
                    self.assertEqual(max(data[3:stride:4] + data[3::stride] + data[stride-1::stride]), 0,
                                     (body, more, head, name, step))

    def test_costume_follows_the_deck_and_stays_on(self):
        from figure import costume, packet
        self.assertEqual([costume.resolve("match", {"name": n}) for n in ("hyperborea", "zalgo", "business", "custom")],
                         ["scarf", "hoodie", "tie", None])
        self.assertEqual([costume.resolve(c, {"name": "zalgo"}) for c in ("none", "tie", ["scarf"])], [None, "tie", None])
        pose = moves.pose("neutral")
        v = packet(pose, actor.rig.solve(pose, actor.BODY), ("idle", .23, 0), 0, 1, "House")
        for v[66] in (0, 1):  # off the ground is not folded away
            self.assertEqual(costume.gathered(v), 0)
        v[16:18] = v[4:6]
        self.assertEqual(costume.gathered(v), 1)

        renderer = Renderer()
        self.addCleanup(renderer.close)

        def draw(name):
            image = actor.render({}, 72, "standing", renderer=renderer, sample=("mapped", .65, 0),
                                 look=("house", "fire", False, 50, False, name))
            self.assertTrue(renderer.handle)
            return bytes(image.get_data())

        bare = draw(None)
        for name in costume.COSTUMES:
            rest = draw(name)
            self.assertNotEqual(rest, bare)
            for i in range(12):
                renderer.moving = 200+9*i, 300, i/24, 2
                streaming = draw(name)
            self.assertNotEqual(streaming, rest)
            self.assertTrue(draw(name) == rest, name)  # the kept drawing never depends on how he got there

    def test_head_clocks(self):
        renderer = Renderer()
        self.addCleanup(renderer.close)

        def still(head, t, reduced=False, pose="standing"):
            image = actor.render({}, 72, pose, renderer=renderer, sample=("mapped", t, 0),
                                 look=("house", head, False, 50, reduced))
            self.assertTrue(renderer.handle)
            return bytes(image.get_data())

        for head in MATERIALS:
            self.assertNotEqual(still(head, 0), still(head, 0, pose="sleep"), head)
        for head in ("zalgo", "hackerman", "moonshine"):
            self.assertNotEqual(still(head, 0), still(head, 1.85), head)
            self.assertTrue(still(head, 0, True) == still(head, 1.85, True), head)
            self.assertTrue(still(head, 0, True, "sleep") == still(head, 1.85, True, "sleep"), head)
        self.assertTrue(still("zalgo", 0, pose="sleep") == still("zalgo", 1.85, pose="sleep"))

        # His breath brings the wings and the dust back to where they were, so a standing drawing can be kept.
        self.assertLessEqual(max(abs(a-b) for a, b in zip(still("moonshine", 0), still("moonshine", 4))), 3)

        # Only two slow columns continue through dozing. The mirrorball rests.
        def changed(pose):
            frames = [still("hackerman", t, pose=pose) for t in (0, .5, 1, 1.5, 2)]
            return sum(a != b for before, after in zip(frames, frames[1:])
                       for a, b in zip(before, after))

        drops = changed("sleep")
        self.assertGreater(drops, 0)
        self.assertLess(drops, changed("standing") // 4)

    def test_head_build_contacts_and_quick(self):
        renderer = Renderer()
        self.addCleanup(renderer.close)
        for body in ("house", "skater"):
            for build in (0, 50, 100):
                for head in MATERIALS:
                    for backdrop in (.12, .94):
                        for name in ("peek_over", "edge_pull_up", "edge_climb_down", "board", "kickturn", "tuck"):
                            opt = dict(variant=0, facing=1, target=1, direction=1, quick=True)
                            duration = beats.plan(name, (200, 140), (224, 714), 72, opt) if name in beats.DURATION else 1.
                            times = {"tuck": (.07, duration-.23), "board": (1.9, 4.2)}.get(name, (.38*duration, .73*duration))
                            for t in times:
                                pose = moves.pose("neutral")
                                if name != "board":
                                    pose["_beat"] = (name, t, dict(opt, reveal=t/duration))
                                image = actor.render({}, 72, pose, facing=1 if backdrop < .5 else -1,
                                                     renderer=renderer, look=(body, head, False, build),
                                                     sample=("board" if name == "board" else "mapped", t, 0),
                                                     backdrop=backdrop)
                                self.assertTrue(renderer.handle)
                                data, stride = bytes(image.get_data()), image.get_stride()
                                self.assertFalse(any(data[3:stride:4]+data[3::stride]+data[stride-1::stride]),
                                                 (body, build, head, backdrop, name, t))

    def test_tile_png_preserves_premultiplied_edges(self):
        import cairo
        renderer = Renderer()
        self.addCleanup(renderer.close)
        renderer.open()
        # Exercise every valid color/alpha pair and both transparent and solid pixels.
        data = bytearray()
        for a in range(256):
            for c in range(256):
                data.extend((min(c, a), a // 2, max(0, a-c), a))
        tile = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, 256, 256)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "tile.png"
            renderer.save_tile(tile, path)
            decoded = cairo.ImageSurface.create_from_png(str(path))
            self.assertEqual(bytes(decoded.get_data()), bytes(data))

    def test_bezel(self):
        import cairo
        renderer = Renderer()
        self.addCleanup(renderer.close)
        width, height = actor.bounds(72)

        def column(scale, facing, reveal, inset):
            pose = moves.pose("neutral")
            pose["_beat"] = ("peek_around", reveal*.38,
                             dict(inset=10/.75, reveal=reveal, look=(1, 0)))
            image = actor.render({}, 72, pose, ceil(scale), facing=facing,
                                 offset_x=facing*(inset-width/2), renderer=renderer,
                                 look=("house", "fire", False), sample=("mapped", 0, 0))
            self.assertTrue(renderer.handle)
            # Match the Wayland client's resampling of the worker's PNG.
            w, h = ceil(width*scale), ceil(height*scale)
            buffer = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            ctx = cairo.Context(buffer)
            ctx.scale(w/image.get_width(), h/image.get_height())
            ctx.set_source_surface(image)
            ctx.paint()
            x = round(inset*scale)
            if facing < 0:
                x = w-1-x
            return bytes(buffer.get_data())[4*x+3::buffer.get_stride()]

        for scale in (1, 1.25, 1.5):
            for facing in (-1, 1):
                for reveal in (.4, 1.):
                    # Shift the same pose into the tile to find rows crossing the bezel.
                    reference = column(scale, facing, reveal, 12)
                    edge = column(scale, facing, reveal, 0)
                    crossing = [a for a, b in zip(edge, reference) if b >= 250]
                    self.assertTrue(crossing, (scale, facing, reveal))
                    self.assertGreaterEqual(min(crossing), 245, (scale, facing, reveal))

    def test_no_tile_cut(self):
        self.uncut("house", False)

    def test_no_tile_cut_as_a_skater(self):
        self.uncut("skater", False)

    def test_no_tile_cut_as_a_skater_in_all_of_it(self):
        self.uncut("skater", True)

    def uncut(self, *wears):
        # What he does on the turning cube, to its last moment.
        self.assertEqual(TURNS.keys(), beats.turns.NAMES)
        renderer = Renderer()
        frames = 0
        for body, more in (wears,):
            for head in MATERIALS:
                for name in sorted(beats.DURATION.keys() | beats.edges.NAMES | TURNS.keys() | {"board"}):
                    opt = dict(variant=0, facing=1, target=1, direction=1)
                    if name in beats.DURATION:
                        duration = beats.plan(name, (200, 140), (224, 714), 72, opt)
                    else:
                        duration = moves.PASTIMES["board"] if name == "board" else TURNS.get(name, 1.)
                    count = 43 if name in ("kickturn", "board") else 21 if name in ("kickflip", "look_round") else 9
                    for i in range(count):
                        t = duration*i/(count-1)
                        h = (64, 72, 80)[i%3]
                        pose = moves.pose("neutral")
                        if name != "board":
                            pose["_beat"] = (name, t, dict(opt, reveal=i/(count-1)) if name in beats.edges.NAMES else opt)
                        image = actor.render({}, h, pose, facing=1 if i%2 else -1,
                                             renderer=renderer, look=(body, head, more),
                                             sample=("board" if name == "board" else "mapped", t, 0),
                                             backdrop=.12 if i%2 else .94)
                        self.assertTrue(renderer.handle, "build the offscreen renderer for this check")
                        data, stride = bytes(image.get_data()), image.get_stride()
                        maximum = max(max(data[3:stride:4]), max(data[3::stride]), max(data[stride-1::stride]))
                        self.assertEqual(maximum, 0, (body, more, head, name, h, t, maximum))
                        frames += 1
        print(f"{frames} native-size frames with transparent top and sides")
        renderer.close()

    def visit(self, clock, kind, *, comes=None, **options):
        """One kept place beside or above his neighbors, from the news of it until he is home again."""
        session = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(session.renderer.close)
        cfg = bruddy_settings.DEFAULTS | {"motion": "normal"} | options
        screen = dict(id=0, name="fixture", width=1920, height=1080, scale=1, x=0, y=0, activeWorkspace={"id": 1})
        box = (963, 44, 949, 511)
        windows = [dict(id=1, box=[8, 44, 949, 1028], fullscreen=False), dict(id=2, box=[963, 561, 949, 511], fullscreen=False)]
        canvas = actor.bounds(72)

        def follow(windows):
            snap = dict(monitor=0, focus=1, windows=windows)
            rims, shell, bounds = terrain.contacts(screen, {}, snap, canvas)
            points = desktop.world_choice("camp 0 1 867 1062 -1".split(), screen, snap, rims, canvas, shell)
            session.follow(screen, points, shell, bounds, snap, {}, cfg, "full-send")

        looked = holes.spots
        phases = []
        morning = desktop.time.struct_time((2026, 12, 25, 9, 0, 0, 4, 359, 0))  # at night he'd see to his light first
        with (patch.object(holes, "spots", lambda *a: [s for s in looked(*a) if s.kind == kind]),
              patch.object(desktop.time, "localtime", return_value=morning)):
            clock.return_value = 0
            follow(windows)
            for frame in range(27*12):
                now = clock.return_value = frame/12
                if frame == 12:
                    session.hear_places([dict(place=1, screen=0, box=box, since=1, until=21)], now)
                    session.hole = session.hole[0], 4, 0
                if comes and now == comes:
                    session.hear_places([], now)
                    follow([*windows, dict(id=3, box=list(box), fullscreen=False)])
                session.surface_visible = bool(session.child)
                session.tick()
                if session.peek:
                    self.assertGreater(session.deadline, now)  # never a frame without a rest after it
                phases.append((now, session.peek and session.peek.phase))
        return session, phases

    @patch.object(desktop.subprocess, "Popen")
    @patch.object(desktop.time, "monotonic")
    def test_he_is_out_of_a_kept_place_before_it_fills_or_closes(self, clock, surface):
        there = {"rise", "climb", "sit", "hold", "sigh", "stand"}
        for kind in ("lean", "sit"):
            for comes in (12, None):
                with self.subTest(kind=kind, comes=comes):
                    session, phases = self.visit(clock, kind, comes=comes)
                    inside = [now for now, phase in phases if phase in there]
                    self.assertTrue(inside, phases[45:65])
                    out = next(now for now, phase in phases if now > inside[-1] and phase not in there | {"duck", "slip"})
                    self.assertLess(out, comes+.45 if comes else 21)
                    self.assertIsNone(session.peek)
                    self.assertTrue(session.contact.camp)

    @patch.object(desktop.subprocess, "Popen")
    @patch.object(desktop.time, "monotonic")
    def test_he_stays_home_when_calm_or_told_to_be_still(self, clock, surface):
        for options in ({"motion": "reduced"}, {"idle_moments": "off"}, {"getting_around": "quick"}):
            with self.subTest(**options):
                _, phases = self.visit(clock, "lean", **options)
                self.assertEqual({phase for _, phase in phases}, {None})

    def test_login_opens_only_the_program_he_wears(self):
        import figure
        import runpy
        import json
        from figure import costume
        with TemporaryDirectory() as home, patch.object(bruddy_settings, "paths", return_value=(Path(home), Path(home))):
            path = Path(home)
            (path / "deck.json").write_text(json.dumps({"bruddy": {"hat": True}}))
            for choice, changed in (("match", False), ("off", False), ("on", True)):
                with self.subTest(choice=choice), patch.object(figure, "_open", return_value=(Mock(), 1)) as opened, \
                        patch.dict(os.environ, HYPRBRO_DECK=str(path / "deck.json")):
                    (path / "bruddy.json").write_text(json.dumps({"enabled": "on", "hat": choice}))
                    runpy.run_path(str(Path(desktop.__file__).with_name("start.py")))
                    worker = Renderer()
                    hat = costume.hat(choice, bruddy_settings.read(path / "deck.json"))
                    worker.hat = not hat if changed else hat
                    worker.open()
                    worker.close()
                    self.assertEqual([c.args for c in opened.call_args_list], [(hat,), (not hat,)] if changed else [(hat,)])

    def test_login_warms_his_renderer(self):
        warm = Path(__file__).resolve().parents[2] / "core/session/warm-shaders.py"
        done = subprocess.run([sys.executable, "-IB", warm, "--figure"], capture_output=True, text=True, timeout=90)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
