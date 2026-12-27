"""Offline slice checks without a compositor or desktop commands."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import redirect_stdout
import json
import math
import os
from io import BytesIO, StringIO
from pathlib import Path
import secrets
import selectors
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import actor
import authored
import awareness
import desktop
import edges
import bruddy_settings as settings
import motion_events
import moves
import terrain

TOOLS = ROOT / "tools"
MON = {"id": 1, "name": "DP-1", "width": 1920, "height": 1080, "scale": 1.5,
       "x": 20, "y": 30, "focused": True, "activeWorkspace": {"id": 3}}
APP = {"at": [20, 30], "size": [1270, 710], "monitor": 1,
       "workspace": {"id": 3}, "address": "0x1", "mapped": True}


class Slice(unittest.TestCase):
    def setUp(self):
        # These checks cover clips that have not passed review. The qualified list has its own tests in speech.py.
        patcher = patch.object(authored, "QUALIFIED", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tiles_recycle_slots_without_reusing_frame_ids(self):
        import cairo
        tiles = desktop.Tiles()
        self.addCleanup(tiles.close)
        image = cairo.ImageSurface(cairo.FORMAT_ARGB32, 108, 102)
        first = tiles.put(image)
        offset, size = tiles.live[first]
        live = tiles.put(image)
        tiles.release(first)
        recycled = tiles.put(image)
        self.assertEqual(tiles.live[recycled], (offset, size))
        self.assertNotEqual(tiles.live[live][0], offset)
        self.assertNotEqual(first, recycled)
        self.assertEqual(os.fstat(tiles.fd).st_size, 2 * size)

    @patch.object(desktop.subprocess, "Popen")
    def test_studio_changes_reach_one_running_session(self, surface):
        root = Path(self.enterContext(TemporaryDirectory()))
        session = desktop.Session(Mock(), root)
        self.addCleanup(session.renderer.close)
        path = root / "bruddy.json"
        for value in ("64", "72", "80"):
            settings.save(path, {"height": value})
            self.assertEqual(settings.settings(path)["height"], int(value))
        snap = dict(monitor=1, focus=0, windows=[])
        for height, head, build, wandering in ((48, "aurora", 0, "off"), (71, "fire", 47, "little"),
                                               (96, "hellfire", 100, "lot")):
            settings.save(path, dict(height=height, head=head, build=build, wandering=wandering, motion="reduced"))
            cfg = desktop.motion_settings(root)
            points, shell, bounds = terrain.contacts(MON, {}, snap, actor.bounds(height))
            ground = desktop.choose([MON], [], {}, 0, height)
            session.follow(MON, points, shell, bounds, snap, {}, cfg, "full-send", ground)
            session.tick()
            self.assertEqual(session.look[1:4], (head, False, build))
            self.assertEqual(session.wandering, wandering)
            self.assertEqual(session.key[2:4], actor.bounds(height))
            self.assertEqual(session.key[-2], session.look)

    def test_a_display_unplugged_as_he_moves_does_not_stop_him(self):
        session = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(session.renderer.close)
        session.child = Mock()
        session.child.stdin.write.side_effect = BrokenPipeError
        session.send_pose("s pose 1 2")
        self.assertEqual(session.requested, "s pose 1 2")

    @patch.object(desktop.subprocess, "Popen")
    @patch.object(desktop.time, "monotonic")
    def test_breath_reuses_tiles_and_stops_while_saving_frames(self, clock, surface):
        session = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(session.renderer.close)
        rect = (30, 101, 1260, 639)
        snap = dict(monitor=1, focus=1, windows=[dict(id=1, box=rect, fullscreen=False)])
        canvas = actor.bounds(72)
        rims, shell, bounds = terrain.contacts(MON, {}, snap, canvas)
        plans = desktop.world_choice("lean 1 1 1290 390 -6 1".split(), MON, snap, rims, canvas, shell)

        def follow(*, level="full-send", animations=True, deck=None, **options):
            session.follow(MON, plans, shell, bounds, dict(snap, animations=animations),
                           deck or {}, settings.DEFAULTS | options, level)
            session.surface_visible = True
            session.tick()

        clock.return_value = 10
        follow()
        clock.return_value = 10.5
        session.tick()
        self.assertTrue(session.lean)
        initial = session.frame
        while not session.breath:
            last = session.requested
            self.assertTrue(1/12 <= session.breath_at-clock.return_value <= 1/8)
            clock.return_value = session.breath_at
            session.tick()
            self.assertNotEqual(last, session.requested)
        self.assertEqual(session.frame-initial, desktop.BREATH_FRAMES-1)
        # Once every step is drawn he breathes without waking the worker for each one.
        clock.return_value = session.breath_at
        session.tick()
        self.assertEqual(session.breath_step, 0)
        clock.return_value = session.breath_at
        session.tick()
        self.assertEqual(session.breath_step, 1)
        began = clock.return_value
        line = session.child.stdin.write.call_args.args[0]
        self.assertTrue(line.startswith(b"*"))
        self.assertEqual(sum(int(run.split(b":")[1]) for run in line.split()[4:]), desktop.BREATH_FRAMES-1)
        writes = session.child.stdin.write.call_count
        clock.return_value = began+10.5*session.breath.period
        session.rest()
        self.assertEqual((session.breath_step, session.child.stdin.write.call_count), (11, writes))
        self.assertEqual(session.frame-initial, desktop.BREATH_FRAMES-1)
        # Anything that stops a breath holds the step on screen, then carries on from there.
        playing, name = session.breath, session.breath.frames[10][0]
        session.end_breath(clock.return_value)
        self.assertIn(name.encode(), session.child.stdin.write.call_args.args[0])
        self.assertAlmostEqual(session.breath_at, playing.began+11*playing.period)
        clock.return_value = session.breath_at
        session.tick()
        self.assertEqual((session.breath_step, session.breath.step), (12, 12))
        clock.return_value = session.breath_at
        session.tick()
        # A look around borrows a normal breath. A new pointer cue wins immediately.
        session.next_idle = 0
        with patch.object(desktop.secrets, "choice", return_value="lookout"):
            clock.return_value = session.breath_at
            session.tick()
        self.assertEqual(session.idle_move, "lookout")
        plans = desktop.world_choice("lean 1 1 1290 390 -1 -5".split(), MON, snap, rims, canvas, shell)
        follow()
        self.assertIsNone(session.idle_move)
        for case in (dict(level="chill"), dict(animations=False), dict(idle_moments="off"),
                     dict(motion="reduced"), dict(deck={"animations": {"preset": "calm"}}),
                     dict(deck={"_resolved": {"less_motion": True}})):
            follow(**case)
            self.assertIsNone(session.breath_at, case)
            follow()
            self.assertIsNotNone(session.breath_at, case)
        session.set_game(True)
        session.tick()
        self.assertIsNone(session.breath_at)
        session.set_game(False)
        session.child.stdout.readline.side_effect = [b"hidden", b"visible", b"sleep", b"wake"]
        for expected in (False, True, True, True):
            session.surface_event()
            session.tick()
            self.assertEqual(session.breath_at is not None, expected)
        # Plugging in while input is idle must resume him without a wake event.
        follow(level="chill")
        session.child.stdout.readline.side_effect = [b"sleep"]
        session.surface_event()
        follow()
        self.assertIsNotNone(session.breath_at)

    @patch.object(desktop.subprocess, "Popen")
    def test_unplug_cancels_the_long_move_but_keeps_breathing(self, surface):
        session = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(session.renderer.close)
        floor = desktop.choose([MON], [], {}, 0, 72)
        snap = dict(monitor=1, focus=0, windows=[])
        for on_ac in (True, False, True):
            session.follow(MON, [], [], terrain.monitor_bounds(MON), snap, {},
                           settings.DEFAULTS, "full-send", floor, on_ac=on_ac)
            session.surface_visible = True
            session.tick()
            self.assertEqual(session.action, "sit" if on_ac else None)
            self.assertIsNotNone(session.breath_at)

    def test_divider_cues_follow_the_line_and_yield_when_typing(self):
        box = (30,101,1260,639)
        snap = dict(monitor=1,focus=1,windows=[dict(id=1,box=box,fullscreen=False)])
        canvas = actor.bounds(72)
        s = desktop.Session(Mock(),ROOT)
        s.draw, s.unmount = Mock(), Mock()
        def follow(x,y,kind,route):
            cue = f"camp 1 1 {x} {y} {kind} 850 1190 {route}".split()
            points = desktop.world_choice(cue,MON,snap,[],canvas)
            s.follow(MON, points, [], terrain.monitor_bounds(MON), snap, {}, settings.DEFAULTS,"full-send")
        follow(1140,365,"rail","hide")
        s.advance(s.animation.began+s.animation.duration+.1)
        self.assertEqual(s.draw.call_args.args[0]["_beat"][0],"rail_sit")
        follow(1140,342,"rail","ride")
        glance=s.animation
        self.assertEqual(glance.passage.name,"ride")
        body, point, _=s.scene_motion(glance,glance.began+.25)
        self.assertEqual(body["_beat"][0],"rail_sit")
        self.assertLess(body["_idle"]["gaze_y"],0)
        self.assertEqual(point,(1140,342+round(s.height*.25)))
        s.advance(glance.began+glance.duration)
        follow(1140,342,"rail","ride")
        self.assertIsNone(s.animation)
        self.assertEqual(s.contact.y,342)
        follow(1140,488,"rail","fall")
        fall=s.animation
        self.assertEqual(fall.passage.name,"line_hop")
        self.assertLess(fall.passage.rise,.3)
        self.assertEqual(s.scene_motion(fall,fall.began+.55)[0]["_beat"][0],"line_hop")
        s.advance(fall.began+fall.duration)
        self.assertEqual(s.contact.y,488)
        follow(1140,342,"rail","fold")
        fold=s.animation
        self.assertEqual(s.scene_motion(fold,fold.began+.2)[0]["_beat"][0],"tuck")
        s.advance(fold.began+fold.duration)
        follow(864,342,"rail","run")
        self.assertNotEqual(s.animation.passage.name,"hide")
        s.advance(s.animation.began+2.6)
        self.assertIn("_beat",s.draw.call_args.args[0])
        follow(1140,612,"bar","hide")
        s.yield_camp()
        self.assertIsNone(s.animation)
        self.assertTrue(s.waiting_for_camp)
        s.unmount.assert_called()
        self.assertFalse(desktop.world_choice("camp 1 1 864 365 bar -500 1190 run".split(),MON,snap,[],canvas))

    def test_ride_cannot_cross_a_resized_split_or_dangle_under_a_bar(self):
        cue = "camp 1 1 570 365 rail 180 580 ride".split()
        snap = dict(monitor=1, focus=1, windows=[
            dict(id=1, box=(30,101,620,610), fullscreen=False),
            dict(id=2, box=(665,101,610,610), fullscreen=False)])
        canvas = actor.bounds(72)
        self.assertTrue(desktop.world_choice(cue, MON, snap, [], canvas))
        self.assertFalse(desktop.world_choice(cue, MON, snap, [], canvas, [(500,372,120,30)]))
        snap["windows"][0]["box"] = (30,101,500,610)
        snap["windows"][1]["box"] = (545,101,730,610)
        self.assertFalse(desktop.world_choice(cue, MON, snap, [], canvas))

    def test_column_travel_and_immediate_revocation(self):
        canvas = actor.bounds(72)
        box = (30, 101, 1260, 639)
        snap = dict(monitor=1, focus=1, windows=[dict(id=1, box=box, fullscreen=False)])
        session = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
        session.draw = Mock()
        self.addCleanup(session.renderer.close)

        def follow(cue, shell=()):
            points = desktop.world_choice(cue.split(), MON, snap, [], canvas, shell)
            session.follow(MON, points, shell, terrain.monitor_bounds(MON), snap, {},
                           settings.DEFAULTS, "full-send")

        first = "camp 1 1 210 650 column 180 240 hide 30"
        high = "camp 1 1 210 280 column 180 240 float 30"
        follow(first)
        session.advance(session.animation.began+session.animation.duration+.01)
        self.assertTrue(session.camp_room())
        self.assertEqual(session.draw.call_args.args[0]["_beat"][0], "floor_sit")
        follow(high)
        flight = session.animation
        self.assertEqual(flight.passage.name, "float")
        for i in range(180):
            _, point, _ = session.scene_motion(flight, flight.began+flight.duration*i/180)
            self.assertTrue(terrain.clear(point, canvas, (120, 175, 180, 554), ()))
        # A newly opened shell panel midway along the corridor aborts
        # travel even if both endpoints remain clear.
        follow(high, [(160, 410, 110, 30)])
        self.assertEqual(session.animation.passage.name, "hide")
        self.assertEqual(session.animation.start, session.animation.end)
        self.assertEqual(session.contact.point, (210, 280))
        follow("camp 1 1 320 550 column 301 346 float 30")
        self.assertEqual(session.animation.passage.name, "hide")
        for cue in ("camp 1 1 248 365 column 180 240 hide 30",
                    "camp 1 1 95 365 column 34 108 hide 30",
                    "camp 1 1 210 365 column 180 240 run 30"):
            self.assertFalse(desktop.world_choice(cue.split(), MON, snap, [], canvas))
        session.terrain_event("yield 1 1".split(), high.split())
        self.assertIsNone(session.animation)
        self.assertIsNone(session.contact)
        self.assertEqual(session.terrain_event("yield 1 1".split(), high.split()), "yield 1 1".split())

    def test_same_rectangle_change_clears_every_visible_layer_before_next_tick(self):
        canvas = actor.bounds(72)
        window = dict(id=1, box=(30, 101, 1260, 639), fullscreen=False)
        snap = dict(monitor=1, focus=1, windows=[window])
        for case in ("sleep", "speech", "lean", "peek", "furnished", "in transit", "generic"):
            with self.subTest(case=case):
                s = desktop.Session(Mock(), Path(self.enterContext(TemporaryDirectory())))
                s.draw = Mock()
                s.world = terrain.World(MON, [], [], terrain.monitor_bounds(MON), snap, canvas, None)
                s.contact = terrain.Contact(1, 210, 650, "overlay", camp=True, home="column")
                s.surface_visible = True
                child = s.child = Mock()
                s.speech = Mock(active=case == "speech")
                if case == "sleep":
                    s.sleeping = True
                if case == "lean":
                    s.lean = edges.Lean(1)
                    s.contact = None
                if case == "peek":
                    s.peek = Mock()
                if case == "furnished":
                    s.stay.started, s.stay.stage, s.stay.unpack = 1, 5, "sit"
                    s.stay.finish(600, camped=True)
                    s.breath_step = 34
                    self.assertEqual(s.tile_key(34), ("chair_phone", "lift", 16))
                    s.furniture = ("tile", 1)
                if case == "generic":
                    s.contact = terrain.Contact(1, 700, 500, "overlay", camp=True)
                if case == "in transit":
                    s.animation = desktop.Motion("passage", s.contact, s.contact, 1, 5, "overlay")
                    s.contact = None
                previous = "camp 1 1 210 650 column 180 240 hide 30".split()
                self.assertEqual(s.terrain_event("yield 2 1".split(), previous), previous)
                self.assertIs(s.child, child)
                self.assertEqual(s.terrain_event("hush 1 1".split(), previous), previous)
                s.speech.clear.assert_called_once_with("terrain")
                self.assertIs(s.child, child)
                s.terrain_event("yield 1 1".split(), previous)
                child.terminate.assert_called_once()
                self.assertIsNone(s.child)
                self.assertIsNone(s.animation)
                self.assertIsNone(s.lean)
                self.assertIsNone(s.peek)
                self.assertIsNone(s.stay.started)
                self.assertIsNone(s.furniture)
                s.tick()
                s.draw.assert_not_called()

    def test_workspace_geometry_uses_sticky_clear_gutter_and_avoids_pointer(self):
        bounds = (0, 0, 1280, 720)
        window = (14, 14, 1100, 692)
        canvas = actor.bounds(72)
        start = desktop.geometry_camp(window, [], bounds, canvas, (590, 628))
        self.assertEqual(start.plane, "bottom")
        self.assertFalse(terrain.intersects(terrain.box(start.point, *canvas), window))
        self.assertIsNone(desktop.geometry_camp(bounds, [], bounds, canvas, (590, 628)))
        self.assertEqual(desktop.geometry_camp(window, [], bounds, canvas, (700, 628), start.point), start)
        pointer = start.x, start.y-canvas[1]/2
        alternate = desktop.geometry_camp(window, [], bounds, canvas, pointer, start.point)
        self.assertEqual(alternate.x, start.x)
        self.assertGreater(alternate.y-start.y, canvas[1])
        self.assertEqual(desktop.geometry_camp(window, [], bounds, canvas, (590, 628), alternate.point),
                         alternate)
        self.assertIsNone(desktop.geometry_camp(window, [(1100, 0, 180, 720)], bounds, canvas, pointer))
        self.assertIsNone(desktop.geometry_camp((0, 0, 720, 480), [], bounds, canvas, pointer))

    def test_awareness_packets_are_bounded_leases(self):
        metadata = {"class": "com.t3tools.T3Code", "title": "A\nproject\u202e", "contentType": "none",
                    "pid": 54, "address": "0x123"}
        context = awareness.context(7, 2, metadata)
        self.assertEqual(context, {"window": 7, "output": 2, "app": "com.t3tools.T3Code",
                                   "title": "A project", "kind": "conversation"})
        self.assertIsNone(awareness.context(7, 2, {**metadata, "contentType": "game"}))
        self.assertEqual(len(awareness.context(7, 2, {**metadata, "title": "é"*1000})["title"]), 192)
        stream = Mock()
        state = awareness.Awareness(stream)
        state.update(context, 3)
        stream.emit.assert_called_once_with("window_context", 3, expires=4.25, **context)
        state.update(context, 3.5)
        self.assertEqual(stream.emit.call_count, 1)
        state.update(context, 3.9)
        self.assertEqual(stream.emit.call_count, 2)
        state.clear(4)
        stream.emit.assert_called_with("window_context_clear", 4)
        state.clear(4.1)
        self.assertEqual(stream.emit.call_count, 3)

    def test_workspace_yields_gradually_before_pointer_reaches_camp(self):
        bounds = (0, 0, 1280, 720)
        monitor = MON | {"x": 0, "y": 0, "width": 1280, "height": 720, "scale": 1}
        cfg = settings.DEFAULTS | {"getting_around": "quick"}
        canvas = actor.bounds(72)
        session = desktop.Session(Mock(), ROOT)
        session.draw = Mock()
        session.unmount = Mock()

        def follow(t, pointer):
            with patch.object(desktop.time, "monotonic", return_value=t):
                desktop.follow_geometry(session, monitor, (0, 0, 1100, 720), [], bounds, canvas,
                                        pointer, {}, cfg, "full-send", t)

        follow(100, (575, 614))
        first = session.contact
        follow(101, (first.x-115, first.y-40))
        self.assertEqual(session.animation.name, "camp_depart")
        fade, point, _ = session.scene_motion(session.animation, 101.16)
        self.assertEqual(point, first.point)
        self.assertTrue(0 < fade["opacity"] < 1)
        follow(101.2, (first.x, first.y-40))
        self.assertIsNone(session.contact)
        self.assertTrue(session.waiting_for_camp)
        follow(101.56, (first.x, first.y-40))
        self.assertEqual(session.animation.name, "camp_return")
        self.assertNotEqual(session.animation.end.point, first.point)

    def test_authored_event_uses_the_existing_marker_time(self):
        name = "test_cued_clip"
        marker = {"t": .54, "name": "heel_on_rail", "event": "land", "data": {"impact": .62}}
        with TemporaryDirectory() as directory:
            clips = Path(directory)
            spec = {"keys": [], "duration": .6, "markers": [marker]}
            (clips / f"{name}.json").write_text(json.dumps(spec))
            with patch.object(moves.authored, "CLIPS", clips), patch.dict(moves.authored._CACHE):
                self.assertEqual(moves.authored.markers(name), [(.54, "heel_on_rail")])
                self.assertEqual(list(moves.authored.events(name)),
                                 [motion_events.Cue(.54, "land", {"impact": .62})])
        for name, data in (("land", {"impact": float("nan")}), ("land", {"surface": "window"}),
                           ("prop_out", {}), ("board_roll", {"phase": "update", "speed": 1.1}),
                           ("effect_reaction", {"effect": "unknown"})):
            with self.subTest(name=name, data=data), self.assertRaises(ValueError):
                motion_events.authored_cue(.54, name, data)

    def test_motion_events_follow_the_tick_and_cancel_when_a_game_starts(self):
        start = terrain.Contact(0, -100, 250, "bottom")
        end = terrain.Contact(7, -60, 230, "top")
        bounds = (-200, 30, 1280, 720)
        with TemporaryDirectory() as directory, selectors.DefaultSelector() as selector:
            signature = "test-" + secrets.token_hex(12)
            stream = motion_events.EventStream(selector, signature)
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as receiver:
                    receiver.settimeout(.2)
                    receiver.connect(motion_events.address(signature))
                    stream.ready(stream.listener)
                    session = desktop.Session(selector, Path(directory), foley=Mock(), events=stream)
                    session.world = terrain.World(MON, [end], [], bounds, {}, actor.bounds(72), start)
                    session.draw = Mock()
                    session.start("jump", start, end, 100)
                    for when in (100.50, 100.83, 100.87):
                        # Takeoff is stale at the first tick; only touchdown crosses.
                        with patch.object(desktop.time, "monotonic", return_value=when):
                            session.tick()
                    landing = json.loads(receiver.recv(1024))
                    self.assertEqual(landing, {"v": 1, "seq": 1, "t": 100.81, "name": "land",
                                              "surface": "window", "output": 1, "window": 7,
                                              "x": 140, "y": 200, "impact": .45})
                    session.foley.emit.assert_called_once_with("land", surface="window")
                    session.set_game(True)
                    self.assertEqual(json.loads(receiver.recv(1024))["name"], "cancel")
                    session.start("jump", start, end, 102)
                    session.motion_events(session.animation, 102.32)
                    session.set_game(False)
                    session.motion_events(session.animation, 102.34)
                    self.assertEqual(stream.sequence, 2)
                    receiver.send(b"unexpected request")
                    stream.ready(next(iter(stream.peers)))
                    self.assertFalse(stream.peers)
            finally:
                stream.close()

    @unittest.skipUnless(moves.authored.CLIPS.joinpath("reach_ledge.json").exists(), "ledge-catch motion study is absent")
    def test_authored_catch_follows_a_moving_rail(self):
        start = terrain.Contact(0, 84, 225, "bottom")
        ledge = terrain.Contact(2, 186, 123, "top")
        window = {"id": 2, "box": [120, 123, 174, 95], "fullscreen": False}
        world = terrain.World(MON, [ledge], [], (0, 0, 320, 260), {"windows": [window]}, actor.bounds(72), start)
        self.assertTrue(world.route_ok("reach_ledge", start, ledge, 72))
        self.assertFalse(world.route_ok("reach_ledge", terrain.Contact(0, 92, 225, "bottom"), ledge, 72))
        with TemporaryDirectory() as directory:
            session = desktop.Session(Mock(), Path(directory), foley=Mock(), events=Mock())
            session.world = world
            session.contact = start
            session.draw = Mock()
            session.start("reach_ledge", start, ledge, 100)
            self.assertIsNone(session.contact)
            self.assertEqual(session.animation.plane, "overlay")
            with patch.object(desktop.time, "monotonic", return_value=101.31):
                session.tick()
            self.assertEqual(session.contact, ledge)
            session.foley.emit.assert_called_once_with("ledge_grab", surface="window")
            before = session.scene_motion(session.animation, 101.75)[1]
            shifted = terrain.Contact(2, 193, 126, "top")
            self.assertTrue(session.retarget(shifted, 101.75))
            after = session.scene_motion(session.animation, 101.75)[1]
            self.assertEqual((after[0]-before[0], after[1]-before[1]), (7, 3))
            session.motion_events(session.animation, 101.75)
            session.events.emit.assert_called_once_with("catch", 101.3, surface="window",
                                                       output=1, window=2, x=186, y=123)

    def channel_gap(self, a, b):
        return max(abs(a[key]-b[key]) for key in actor.rig.DEFAULTS
                   if isinstance(a.get(key), (int, float)) and isinstance(b.get(key), (int, float)))

    def joint_gap(self, a, b):
        """Largest distance between solved joints. Raw FK channels can differ while an IK target (weight 1) owns the limb."""
        one, two = (actor.rig.solve(p, actor.BODY) for p in (a, b))
        return max(math.dist(getattr(one, name), getattr(two, name))
                   for name in ("hand_n", "hand_f", "elbow_n", "elbow_f", "head", "pelvis", "ankle_n", "ankle_f"))

    def emote_session(self, directory):
        windows = [{"id": 5, "box": [0, 100, 40, 80], "fullscreen": False},
                   {"id": 6, "box": [260, 100, 40, 80], "fullscreen": False}]
        session = desktop.Session(Mock(), Path(directory))
        session.world = terrain.World(MON, [], [], (0, 0, 320, 260), {"windows": windows}, actor.bounds(72), None)
        session.contact = terrain.Contact(1, 150, 200, "top", facing=1)
        session.seated = True
        session.motion_mode, session.level, session.idle_enabled = "full", "full-send", False
        session.draw = Mock()
        session.last_picture = moves.pose("seat"), session.contact.point, 1
        return session

    def test_emotes_blend_over_the_held_pose_and_back_without_a_pop(self):
        with TemporaryDirectory() as directory:
            session = self.emote_session(directory)
            held = moves.pose("seat")
            # send_off faces the window it waves toward, and he stays there and stays seated
            self.assertTrue(session.emote("send_off", 100, window=5))
            self.assertEqual(session.animation.end.facing, -1)
            self.assertFalse(session.emote("nod", 100))      # one at a time
            duration = session.animation.duration
            start, _, face = session.scene_motion(session.animation, 100)
            self.assertEqual(face, -1)
            self.assertLess(self.channel_gap(start, held), 1e-6)
            middle = session.scene_motion(session.animation, 100+.5)[0]
            self.assertGreater(self.channel_gap(middle, held), 10)
            last = session.scene_motion(session.animation, 100+duration)[0]
            self.assertLess(self.channel_gap(last, held), 1e-6)
            with patch.object(desktop.time, "monotonic", return_value=100+duration+.01):
                session.tick()
            self.assertIsNone(session.animation)
            self.assertTrue(session.seated)
            self.assertEqual(session.contact.facing, -1)
            self.assertLess(self.channel_gap(session.draw.call_args.args[0], held), 1e-6)
            # a window to the right turns him the other way; no window leaves him as he is
            self.assertTrue(session.emote("nod", 200, window=6))
            self.assertEqual(session.animation.end.facing, 1)
            session.animation = None
            self.assertTrue(session.emote("nod", 300))
            self.assertEqual(session.animation.end.facing, -1)

    def test_a_held_umbrella_blends_back_to_the_pose_under_it(self):
        with TemporaryDirectory() as directory:
            session = self.emote_session(directory)
            host = moves.pose("seat")
            self.assertTrue(session.emote("umbrella_open", 100))
            with patch.object(desktop.time, "monotonic", return_value=100+session.animation.duration+.01):
                session.tick()
            self.assertEqual(session.held_clip, "umbrella_open")
            self.assertLess(self.channel_gap(session.held_base, host), 1e-6)
            held = session.draw.call_args.args[0]
            self.assertGreater(self.channel_gap(held, host), 5)     # the arm is up under the canopy
            self.assertFalse(session.emote("chuckle", 110))         # only its own stow plays over it
            self.assertTrue(session.emote("umbrella_stow", 110))
            # The stow's first key sets arm_n 102 / elbow_n 1.6 while the grip (weight 1) pins the same hand
            # target, so the FK channels differ by design; the solved skeleton must match the open frame.
            self.assertLess(self.joint_gap(session.scene_motion(session.animation, 110)[0], held), .01)
            with patch.object(desktop.time, "monotonic", return_value=110+session.animation.duration+.01):
                session.tick()
            self.assertIsNone(session.held_clip)
            self.assertIsNone(session.held_base)
            self.assertTrue(session.seated)
            self.assertLess(self.channel_gap(session.draw.call_args.args[0], host), 1e-6)

    def test_whole_turns_are_wrapped_only_when_a_clip_hands_off(self):
        keys = [{"t": 0, "set": {"root_rot": 0.0}}, {"t": .5, "set": {"root_rot": -270.0}},
                {"t": 1.0, "set": {"root_rot": -360.0}}]
        with TemporaryDirectory() as directory:
            Path(directory, "test_flip.json").write_text(json.dumps(
                {"keys": keys, "duration": 1.0, "base": "quarter", "markers": []}))
            body = actor.BODY
            with patch.object(authored, "CLIPS", Path(directory)), patch.dict(authored._CACHE):
                run = lambda t: authored.travel("test_flip", t, (0, 0), (0, 0), 72, body, moves.pose("quarter"))[0]
                self.assertEqual(run(.5)["root_rot"], -270.0)      # deliberate turns inside a clip are untouched
                self.assertEqual(run(.75)["root_rot"], -315.0)
                self.assertEqual(run(1.0)["root_rot"], 0.0)        # handed off at the end: no spin into the rest pose
        self.assertEqual([authored.wrap_turn(v) for v in (-360, -460, 540, 90, 180, -180)], [0, -100, 180, 90, 180, -180])
        self.assertEqual(authored.normalize_turns({"root_rot": -360.0, "head_spin": 720.0, "arm_n": 200.0}),
                         {"root_rot": 0.0, "head_spin": 0.0, "arm_n": 200.0})

    def test_clip_lint_finds_wraps_late_first_keys_and_bad_final_turns(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("clip_lint", TOOLS / "clip-lint.py")
        lint = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lint)
        poses = {"quarter": {"turn": .62}}

        def found(keys, **fields):
            return {(sev, rule) for sev, rule, _ in lint.lint("x", {"keys": keys, "base": "quarter", **fields}, poses)}

        flip = [{"t": 0, "set": {"root_rot": 0.0}}, {"t": .4, "set": {"root_rot": -200.0}},
                {"t": .5, "set": {"root_rot": -360.0}}]
        self.assertEqual(found(flip), set())                                       # a clean full turn
        self.assertEqual(found(flip + [{"t": 1, "set": {"root_rot": 0.0}}]), {("warning", "big-step")})
        self.assertEqual(found(flip + [{"t": 1, "set": {"root_rot": -360.4}}]), set())   # within a degree
        roll = [{"t": 0, "set": {"head_spin": 0.0}}, {"t": .5, "set": {"head_spin": -230.0}},
                {"t": 1, "set": {"head_spin": -460.0}}]
        self.assertEqual(found(roll), {("error", "turn-final")})
        # a channel with no key at t = 0 whose first value differs from the base applies from frame 0
        late = [{"t": 0, "set": {"spine": 0}}, {"t": 1.5, "set": {"uarm_n": 1.15}, "ease": "out"}]
        self.assertEqual(found(late), {("warning", "late-first")})
        self.assertEqual(found([{"t": 0, "set": {"spine": 0}}, {"t": 1.5, "set": {"uarm_n": 1.0}}]), set())
        self.assertEqual(found([{"t": 0, "set": {"spine": 0}}, {"t": 1.5, "set": {"ik_hand_n": [3, 4]}}]), set())
        with TemporaryDirectory() as directory:
            bad = Path(directory, "bad.json")
            bad.write_text(json.dumps({"keys": roll, "duration": 1, "base": "quarter"}))
            with patch.object(lint.sys, "stdout", new=StringIO()):
                self.assertEqual(lint.main([str(bad)]), 1)

    def test_letter_and_portal_are_known_props(self):
        for prop in ("letter", "portal"):
            self.assertEqual(motion_events.authored_cue(.2, "prop_out", {"prop": prop}).data, {"prop": prop})

    def test_slow_event_subscriber_is_disconnected(self):
        with selectors.DefaultSelector() as selector:
            signature = "test-" + secrets.token_hex(12)
            stream = motion_events.EventStream(selector, signature)
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as receiver:
                    receiver.connect(motion_events.address(signature))
                    stream.ready(stream.listener)
                    peer, = stream.peers
                    peer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024)
                    for tick in range(100):
                        stream.emit("cancel", tick)
                    self.assertFalse(stream.peers)
            finally:
                stream.close()

    def test_late_frame_still_stops_sustained_events(self):
        anchor = terrain.Contact(0, 100, 250, "bottom")
        session = desktop.Session(Mock(), ROOT, foley=Mock())
        motion = desktop.Motion("roll", anchor, anchor, 100, 2, "bottom")
        cues = [motion_events.Cue(.1, "board_roll", {"phase": "start", "speed": .4}),
                motion_events.Cue(.7, "board_stop")]
        with patch.object(moves, "event_cues", return_value=cues):
            session.motion_events(motion, 101.5)
        session.foley.emit.assert_called_once_with("roll_stop", surface="floor")

    @unittest.skipUnless(moves.authored.CLIPS.joinpath("wall_kick.json").exists(), "wall-kick motion study is absent")
    def test_wall_kick_keeps_headset_inside_sprite_at_the_apex(self):
        for height in (64, 72, 80):
            scale = height/96
            body, _ = moves.travel("wall_kick", .66, (150-44*scale, 225), (150+10*scale, 149), height)
            for deck in ("golden-era", "gamergirl"):
                sprite = actor.draw.surface_to_pil(actor.render({"name": deck}, height, body))
                self.assertGreaterEqual(sprite.getbbox()[1], 2)

    def test_perch_look_moves_eyes_and_tilt_rotates_head(self):
        seat = moves.pose("seat")
        glance, _ = moves.sample("perch_look", .4)
        tilt, _ = moves.sample("perch_tilt", .5)
        head_at_rest = actor.rig.solve(seat, actor.BODY)
        glancing_head = actor.rig.solve(glance, actor.BODY)
        self.assertEqual(glancing_head.head, head_at_rest.head)
        self.assertEqual(glancing_head.head_rot, head_at_rest.head_rot)
        self.assertGreater(abs(glance["gaze_x"]), 1.6)
        self.assertEqual((tilt["gaze_x"], tilt["gaze_y"]), (0, 0))
        self.assertGreater(abs(actor.rig.solve(tilt, actor.BODY).head_rot - head_at_rest.head_rot), 15)

    def test_berths(self):
        for size in (64, 72, 80):
            berth = desktop.choose([MON], [], {}, None, size)
            self.assertEqual((berth.width, berth.height), actor.bounds(size))
            self.assertEqual((berth.output, berth.scale), ("DP-1", 180))
            self.assertEqual(berth.y + berth.height, 720 - desktop.EDGE)
        top = {"x": 20, "y": 30, "w": 1280, "h": 36, "namespace": "noctalia-bar-main"}
        bottom = {**top, "y": 714}
        self.assertEqual(desktop.choose([MON], [], {"DP-1": {"levels": {"2": [bottom]}}}, None, 72).y,
                         bottom["y"]-MON["y"]-actor.bounds(72)[1])
        self.assertEqual(desktop.choose([MON], [], {"DP-1": {"levels": {"2": [top]}}}, None, 72).y,
                         desktop.choose([MON], [], {}, None, 72).y)
        self.assertIsNone(desktop.choose([MON], [APP], {}, "0x1", 72))
        self.assertIsNone(desktop.choose([MON], [{**APP, "fullscreen": 2, "size": [90, 90]}], {}, None, 72))
        floating = {**APP, "size": [180, 180]}
        self.assertEqual(desktop.choose([MON], [floating], {}, "0x1", 72).gaze, "left")
        self.assertIsNone(desktop.choose([MON], [], {"DP-1": {"levels": {"3": [
            {**top, "namespace": "hyprbro-zone"}]}}}, None, 72))

    def test_board_runs_only_on_a_clear_supported_ledge(self):
        from figure import rail
        top = {"id": 3, "box": [290, 209, 662, 366], "fullscreen": False}
        tiled = {"id": 2, "box": [8, 44, 1264, 668], "fullscreen": False}
        world = terrain.World(MON, [], [], (0, 0, 1280, 720), {"windows": [tiled, top]}, actor.bounds(72), None)
        a = terrain.Contact(3, 860, 209, "top", -1)
        b = terrain.Contact(3, 860-rail.LEDGE*.75, 209, "top", -1)
        self.assertTrue(world.route_ok("board", a, b, 72))
        self.assertEqual(moves.travel("board", moves.PASTIMES["board"], a.point, b.point, 72)[1], b.point)
        self.assertEqual(moves.PASTIMES["board"], round(rail.RIDE, 2))
        world.snapshot["windows"].reverse()
        self.assertFalse(world.route_ok("board", a, b, 72))
        world.snapshot["windows"] = [top]
        top["box"][2] = 240
        self.assertFalse(world.route_ok("board", a, b, 72))

    def test_figure_is_lazy_and_fails_over_once(self):
        from figure import Renderer
        renderer = Renderer()
        self.assertIsNone(renderer.handle)
        options = dict(renderer=renderer, sample=("idle", 0, 0), look=("house", "fire", False))
        with patch.object(renderer, "open", side_effect=OSError("missing GL")) as attempt:
            for _ in range(2):
                fallback = actor.render({}, 72, "standing", **options)
            attempt.assert_called_once()
        self.assertEqual(bytes(fallback.get_data()), bytes(actor.render({}, 72, "standing").get_data()))

    def test_match_my_deck(self):
        from figure.heads import DECK_HEADS, MATERIALS, resolve
        self.assertEqual(set(settings.VALUES["head"]), set(MATERIALS) | {"match"})
        self.assertEqual(set(DECK_HEADS), {"golden-era", "hyperborea", "hellfire", "hackerman",
                                          "vaporwave", "zalgo", "gamergirl", "business",
                                          "abracadabro", "moonshine"})
        for name in DECK_HEADS:
            deck = {"name": name}
            self.assertEqual(resolve("match", deck), "aurora" if name == "hyperborea" else name)
            for head in MATERIALS:
                self.assertEqual(resolve(head, deck), head)
        self.assertEqual(resolve("match", {}), "fire")
        self.assertEqual(resolve("match", {"name": "custom"}), "fire")

        session = desktop.Session(Mock(), ROOT)
        bounds = terrain.monitor_bounds(MON)
        cfg = dict(settings.DEFAULTS, head="match")
        with patch.object(session, "stop"), patch.object(session, "mount"):
            for name in ("hyperborea", "gamergirl", "business"):
                session.follow(MON, [], [], bounds, {"windows": [], "focus": 0},
                               {"name": name}, cfg, "full-send")
                self.assertEqual(session.look[1], DECK_HEADS[name])

    def test_appearance_defaults_and_persistence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bruddy.json"
            defaults = settings.settings(path)
            self.assertEqual([defaults[k] for k in ("body", "head", "more_skater")], ["house", "fire", "off"])
            settings.save(path, {"body": "stick-figure", "head": "aurora", "more_skater": "on"})
            self.assertEqual(settings.settings(path), {**defaults, "head": "aurora", "more_skater": "on"})
            self.assertEqual(settings.VALUES["body"], ("house", "skater"))
            settings.save(path, {"body": "skater"})
            self.assertEqual(settings.settings(path)["body"], "skater")
            settings.save(path, {"body": "unknown", "head": "old-arc"})
            self.assertEqual(settings.settings(path), defaults)

    def test_a_costume_is_saved_and_says_when_it_cannot_show(self):
        from figure.costume import COSTUMES
        self.assertEqual(set(settings.VALUES["costume"]), {*COSTUMES, "match", "none"})
        self.assertEqual(settings.DEFAULTS["costume"], "match")
        with TemporaryDirectory() as directory, \
                patch.dict(os.environ, HYPRBRO_CONFIG=directory, HYPRBRO_STATE=directory):
            def say(*words):
                with patch.object(sys, "argv", ["desktop-pet", *words]), redirect_stdout(StringIO()) as said:
                    settings.main()
                return said.getvalue()
            self.assertEqual(say("set", "costume", "tie"), "")
            self.assertEqual(say("get", "costume"), "tie\n")
            settings.flat_mark().touch()
            self.assertIn("needs 3D graphics", say("set", "costume", "scarf"))
            self.assertEqual(say("set", "costume", "none"), "")
            say("unset", "costume")
            self.assertEqual(say("get", "costume"), "match\n")

    def test_a_moving_wallpaper_is_ground_to_stand_on(self):
        rain = {"namespace": "hyprbro-rain", "x": 20, "y": 30, "w": 1280, "h": 720}
        panel = dict(rain, namespace="a-panel")
        feed = {"windows": [], "focus": 0}
        still, moving, covered = (terrain.contacts(MON, {"1": layers}, feed, actor.bounds(72))
                                  for layers in ([], [rain], [panel]))
        self.assertEqual((still[1], moving), ([], still))     # nothing in his way, or he would be cut out of the picture
        self.assertTrue(covered[1])

    def test_a_deck_brings_the_hat_until_somebody_chooses(self):
        magic = json.loads((ROOT.parent / "longboard/decks/abracadabro/deck.json").read_text())
        session = desktop.Session(Mock(), ROOT)

        def worn(deck, **chosen):
            with patch.object(session, "stop"), patch.object(session, "mount"):
                session.follow(MON, [], [], terrain.monitor_bounds(MON), {"windows": [], "focus": 0}, deck,
                               dict(settings.DEFAULTS, **chosen), "full-send")
            return session.look[6]
        self.assertEqual([worn(deck) for deck in ({"name": "hellfire"}, magic, {"name": "hellfire"})], [False, True, False])
        self.assertEqual([worn(magic, hat="off"), worn({}, hat="on"), worn({"bruddy": "?"})], [False, True, False])

        with TemporaryDirectory() as directory, \
                patch.dict(os.environ, HYPRBRO_CONFIG=directory, HYPRBRO_DECK=directory + "/deck.json"):
            def say(*words):
                with patch.object(sys, "argv", ["desktop-pet", *words]), redirect_stdout(StringIO()) as said:
                    settings.main()
                return said.getvalue().strip()
            deck = Path(directory) / "deck.json"
            for picked, on in ((magic, "on"), ({"name": "hellfire"}, "off")):
                deck.write_text(json.dumps(picked))
                self.assertEqual(say("get", "hat"), on)
            self.assertFalse((Path(directory) / "bruddy.json").exists())     # changing Decks writes nothing down
            deck.write_text(json.dumps(magic))
            say("set", "hat", "off")
            self.assertEqual(say("get", "hat"), "off")
            say("unset", "hat")
            self.assertEqual(say("get", "hat"), "on")

    def test_build_preserves_contacts_and_center_pose(self):
        from figure.build import reshape
        from figure.motion import evaluate
        for body in ("House", "Skater"):
            for move in ("idle", "walk", "sit", "board", "sack"):
                base = evaluate(1.2, move, 0, 1, body=body)
                original = bytes(base)
                self.assertEqual(bytes(reshape(base, 0)), original)
                for amount in (-1, 1):
                    shaped = reshape(evaluate(1.2, move, 0, 1, body=body), amount)
                    for index in (15, 19, 20, 21):
                        self.assertGreater(amount * (shaped[index] - base[index]), 0)
                    self.assertEqual(shaped[4:12], base[4:12])
                    for i in (24, 44):
                        self.assertEqual(shaped[i+8:i+12], base[i+8:i+12])
                        self.assertEqual(shaped[i+15], base[i+15])
                        self.assertEqual(shaped[i+19], base[i+19])

    def test_build_steps_are_relative_and_bounded(self):
        with TemporaryDirectory() as directory, patch.object(settings, "paths", return_value=(Path(directory), None)):
            path = Path(directory) / "bruddy.json"
            settings.save(path, {"body": "skater", "head": "aurora"})
            for value, expected in (("chunkier", 75), ("chunkier", 100), ("chunkier", 100),
                                    ("thinner", 75), ("lean", 0), ("thinner", 0), ("83", 83)):
                with patch.object(sys, "argv", ["bro", "set", "build", value]):
                    settings.main()
                self.assertEqual(settings.settings(path)["build"], expected)
            with patch.object(sys, "argv", ["bro", "unset", "build"]):
                settings.main()
            self.assertEqual(settings.settings(path)["build"], 50)
            self.assertEqual(settings.read(path), {"body": "skater", "head": "aurora"})
            for invalid in (True, -1, 101, "large", 35.5):
                settings.save(path, {"build": invalid})
                self.assertEqual(settings.settings(path)["build"], 50)

    def test_local_settings_and_send(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cfg = root / "bruddy.json"
            self.assertEqual(settings.settings(cfg), settings.DEFAULTS)
            settings.save(cfg, {"enabled": "on", "height": "300", "extra": "ignore"})
            self.assertEqual(settings.settings(cfg), {**settings.DEFAULTS, "enabled": "on"})
            self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)
            self.assertEqual(desktop.send_policy(root), "full-send")
            settings.save(root / "send-desktop.json", {"level": "full-send", "power_saver": True})
            self.assertEqual(desktop.send_policy(root), "chill")
            (root / "send-desktop.json").unlink()
            (root / "send").write_text("chill")
            self.assertEqual(desktop.send_policy(root), "chill")
            settings.save(root / "send-desktop.json", {"mode": "pinned", "game": True})
            self.assertEqual(desktop.send_policy(root), "locked-in")
            self.assertEqual(desktop.send_policy(root, "show"), "locked-in")
            settings.save(root / "send-desktop.json", {"mode": "auto", "game": True})
            self.assertEqual(desktop.send_policy(root, "show"), "chill")
            (root / "bailed").touch()
            (root / "send-desktop.json").unlink()
            self.assertEqual(desktop.send_policy(root), "locked-in")

    def test_poses_and_deck_heads(self):
        decks = ROOT.parent / "longboard/decks"
        for name in actor.heads.HEADS["decks"]:
            data = json.loads((decks/name/"deck.json").read_text())
            data["name"] = name
            for pose in ("standing", "left", "eye_right", "sleep", "rising", "held", "idle_36"):
                with self.subTest(deck=name, pose=pose):
                    sprite = actor.render(data, 80, pose)
                    image = actor.draw.surface_to_pil(sprite)
                    self.assertIsNotNone(image.getbbox())
                    self.assertEqual(image.size, actor.bounds(80))
        deck = {"name": "golden-era", "motif": "ring"}
        def bottom(pose):
            return actor.draw.surface_to_pil(actor.render(deck, 72, pose)).getbbox()[3]
        self.assertGreaterEqual(bottom("standing") - bottom("held"), 14)

    def test_head_rim_treatment_adapts_to_the_backdrop(self):
        import numpy as np
        def alpha(name, backdrop, treat=True):
            keep = actor.legible.halo
            actor._HALOS.clear()
            if not treat:
                actor.legible.halo = lambda *a, **k: None
            try:
                return np.asarray(actor.draw.surface_to_pil(
                    actor.render({"name": name}, 72, "standing", backdrop=backdrop)))[..., 3].astype(float) / 255
            finally:
                actor.legible.halo = keep
                actor._HALOS.clear()
        # fog on a white page: a soft spill appears around it, bounded, and it does not step at the edge
        extra = alpha("hyperborea", 1.0) - alpha("hyperborea", 1.0, False)
        self.assertGreater((extra > 0.05).sum(), 150)
        self.assertLessEqual(extra.max(), 0.5)
        self.assertLess((np.abs(np.diff(extra, axis=1)) > 0.12).sum(), 12)
        # ... but not on a page where the fog already reads
        self.assertLess(np.abs(alpha("hyperborea", 0.0) - alpha("hyperborea", 0.0, False)).max(), 0.01)
        # heads that read everywhere are left alone, and an unknown backdrop draws nothing at all
        for name in ("golden-era", "business", "hellfire", "zalgo"):
            for page in (0.0, 0.5, 1.0):
                self.assertEqual(float(np.abs(alpha(name, page) - alpha(name, page, False)).max()), 0.0)
        for name in actor.heads.HEADS["decks"]:
            self.assertEqual(float(np.abs(alpha(name, None) - alpha(name, None, False)).max()), 0.0)
        # the body gets nothing: no change below the neck on any page
        below = slice(66, None)
        for name, page in (("gamergirl", 0.0), ("hackerman", 0.0), ("vaporwave", 1.0)):
            self.assertLess(float(np.abs(alpha(name, page) - alpha(name, page, False))[below].max()), 0.02)

    def test_rim_treatment_is_cheap(self):
        import time
        def best(deck, backdrop, cold):
            times = []
            for _ in range(5):
                if cold:
                    actor._HALOS.clear()
                start = time.process_time()
                actor.render({"name": deck}, 72, "standing", 2, backdrop=backdrop)
                times.append(time.process_time() - start)
            return min(times) * 1000
        plain = best("hackerman", None, False)
        # a deck/backdrop with no rule draws nothing and costs nothing; a resting frame reuses its halo
        self.assertEqual(actor.legible.applies("hackerman", 0.9), False)
        self.assertEqual(actor.legible.applies("golden-era", 0.0), False)
        self.assertEqual(actor.legible.applies("hackerman", None), False)
        for deck, page in (("hyperborea", 1.0), ("vaporwave", 1.0), ("gamergirl", 0.0), ("hackerman", 0.12)):
            with self.subTest(deck=deck):
                cold = best(deck, page, True) - best(deck, None, False)
                self.assertLess(cold, 25, "an uncached treated frame must stay well inside the frame budget")
        actor._HALOS.clear()
        actor.render({"name": "hackerman"}, 72, "standing", 2, backdrop=0.12)
        self.assertEqual(len(actor._HALOS), 1)
        self.assertLess(best("hackerman", 0.12, False) - plain, 12)

    def test_every_deck_has_a_judged_rim_treatment(self):
        # a new deck must be looked at and given a SPECS entry (None = reads everywhere), never silently measured
        decks = json.loads((ROOT / "heads/heads.json").read_text())["decks"]
        self.assertEqual(sorted(set(decks) - set(actor.legible.SPECS)), [])

    def test_menu_masks_the_complete_actor_and_chases_him_to_a_second_side(self):
        # A glow at fractional scale must not leak into a menu or its submenu.
        import cairo
        image = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 200)
        ctx = cairo.Context(image)
        ctx.set_source_rgba(1, 1, 1, 1)
        ctx.paint()
        edges.behind(image, (-20, 40), 2, ((-10, 50, 30, 40), (20, 60, 26, 20)))
        alpha = bytes(image.get_data())[3::4]
        for y in range(200):
            for x in range(200):
                masked = 20 <= x < 80 and 20 <= y < 100 or 80 <= x < 132 and 40 <= y < 80
                if alpha[y*200+x] != (0 if masked else 255):
                    self.fail((x, y))

        s = desktop.Session(Mock(), ROOT)
        s.contact = home = terrain.Contact(1, 72, 704, "overlay", camp=True)
        s.world = terrain.World(MON, [home], [], (0, 0, 1280, 720), {}, actor.bounds(72), None)
        s.last_picture = moves.pose("camp_sit"), home.point, 1
        def draw(body, point, plane, facing, *args, **kwargs):
            s.last_picture, s.last_beat = (body, point, facing), body.get("_beat")
        s.draw = draw
        cue = "menu 1 1 4 6 12 520 216 190".split()
        snap = {"monitor": 1, "focus": 1}
        s.menu = edges.menu_cue(cue, snap)
        self.assertFalse(edges.menu_cue(cue, dict(snap, focus=2))[0])
        s.peek = edges.Peek(s.menu[0][0], s.last_picture, 0)
        for t in (0, .3, .8):
            s.peek_frame(t)
        self.assertEqual(s.last_beat[0], "peek_around")
        self.assertIsNone(s.deadline)
        s.menu = edges.menu_cue(cue+"228 542 160 120".split(), snap)
        for t in (1, 1.2, 1.5, 2):
            s.peek_frame(t)
        self.assertEqual(s.last_beat[0], "peek_over")
        s.menu = (), None
        s.peek_frame(2.1)
        self.assertEqual(s.last_beat[0], "peek_over")
        s.peek_frame(3)
        self.assertIsNone(s.peek)
        self.assertEqual(s.contact, home)

    def test_visible_routes_only_change_sides_out_of_sight(self):
        session = desktop.Session(Mock(), ROOT)
        start = terrain.Contact(1, 160, 704, "overlay", camp=True)
        end = terrain.Contact(1, 370, 704, "overlay", camp=True)
        bounds = (0, 0, 1280, 720)
        session.world = terrain.World(MON, [end], [], bounds, {}, actor.bounds(72), None)
        session.transfer(start, end, 10)
        motion = session.animation
        self.assertEqual(motion.name, "passage")
        previous = start.point
        for frame in range(1, math.ceil(motion.duration*24)+1):
            _, point, _ = session.scene_motion(motion, 10+frame/24)
            if math.dist(point, previous) > 32:
                self.assertTrue(all(terrain.box(p, *session.world.canvas)[1] >= 720 for p in (point, previous)))
            previous = point
        self.assertEqual(point, end.point)
        session.transfer(start, terrain.Contact(1, 1110, 704, "overlay", camp=True), 15)
        self.assertEqual(session.animation.name, "tuck")
        body, _, _ = session.scene_motion(session.animation, 16)
        self.assertIn("_bead", body)
        session.on_foot = False
        session.transfer(start, end, 18)
        self.assertEqual(session.animation.name, "quiet_magic")

    def test_same_camp_returns_before_the_withdrawal_finishes(self):
        session = desktop.Session(Mock(), ROOT)
        snap = {"monitor": 1, "focus": 1, "windows": [{"id": 1, "box": [20, 30, 1280, 720]}]}
        bounds = terrain.monitor_bounds(MON)
        home = terrain.Contact(1, 200, 730, "overlay", camp=True)
        session.world = terrain.World(MON, [], [], bounds, snap, actor.bounds(72), None)
        session.last_picture = moves.pose("neutral"), home.point, 1
        session.transfer(home, None, 10)
        with patch.object(desktop.time, "monotonic", return_value=10.02):
            session.follow(MON, [home], [], bounds, snap, {}, settings.DEFAULTS, "full-send")
        self.assertIsNotNone(session.animation.passage.into)
        self.assertEqual(session.animation.end, home)

    def test_typing_interrupts_the_climb_at_the_last_drawn_point(self):
        session = desktop.Session(Mock(), ROOT)
        snap = {"monitor": 1, "focus": 1, "windows": [{"id": 1, "box": [0, 0, 640, 720]}]}
        cue = "camp 1 1 315 640 ledge 20 640 367 55".split()
        canvas = actor.bounds(72)
        ledge, = desktop.world_choice(cue, MON, snap, [], canvas)
        session.world = terrain.World(MON, [ledge], [], (0, 0, 640, 720), snap, canvas, None)
        base = terrain.Contact(1, 580, 712, "overlay", -1, camp=True)
        session.transfer(base, ledge, 10)
        climb = session.animation
        self.assertEqual(climb.name, "climb")
        t = 10+climb.duration-.48
        body, point, facing = session.scene_motion(climb, t)
        self.assertEqual(body["_beat"][0], "edge_pull_up")
        self.assertEqual(body["_behind"], (ledge.ledge,))
        session.last_picture = body, point, facing
        with patch.object(desktop.time, "monotonic", return_value=t):
            session.follow(MON, [base], [], session.world.bounds, snap, {}, settings.DEFAULTS, "full-send")
        body, released, _ = session.scene_motion(session.animation, t)
        self.assertEqual(released, point)
        self.assertEqual(body["_beat"][0], "edge_drop")
        self.assertEqual(body["_behind"], (ledge.ledge,))

    def test_busy_workspace_uses_the_bezel_and_honors_explicit_yields(self):
        monitor = MON | {"x": 1280, "y": 1080}  # 1280 x 720 logical
        layers = {"2": [dict(namespace="qoopa-bar", x=1280, y=1080, w=1280, h=61)]}
        canvas = actor.bounds(72)
        storage = Path(self.enterContext(TemporaryDirectory()))
        surface = self.enterContext(patch.object(desktop.subprocess, "Popen"))
        session = desktop.Session(Mock(), storage)

        def follow(boxes, cue=(), fullscreen=False):
            windows = [dict(id=i, box=box, fullscreen=fullscreen) for i, box in enumerate(boxes, 1)]
            snapshot = dict(monitor=1, focus=len(boxes), windows=windows)
            rims, shell, bounds = terrain.contacts(monitor, layers, snapshot, canvas)
            points = desktop.world_choice(cue, monitor, snapshot, rims, canvas, shell)
            session.follow(monitor, points, shell, bounds, snapshot, {}, settings.DEFAULTS, "full-send")
            return rims

        # The laptop's inset client reproduces the originally reported standing tile.
        rims = follow([(1296, 1157, 1248, 627)])
        self.assertEqual(len(rims), 2)
        self.assertEqual(terrain.box(rims[0].point, *canvas), (2430, 1677, 108, 102))
        self.assertEqual(session.contact.gap, 16)
        app = [(1290, 1151, 1260, 639)]
        follow(app, ["featureless"])
        self.assertEqual(session.contact.gap, 10)
        follow(app, ["yield", "1", "1"])
        peek = session.contact
        self.assertEqual((peek.plane, peek.gap), ("bottom", 10))
        # The actual layer and its high-density drawing both stop at the app.
        self.assertEqual(surface.call_args.args[0][3:8], ["1156", "710", "108", "10", "180"])
        import cairo
        def read_tile():
            tiles = session.tiles
            name = session.requested.split()[0]
            offset, size = tiles.live[name]
            raw = os.pread(tiles.fd, size, offset)
            ident, width, height = tiles.header.unpack_from(raw)
            self.assertEqual(name, f"terrain_{ident}")
            self.assertEqual(ident & 0xffffffff, offset)
            self.assertEqual(list(storage.glob("*.png")), [])
            return cairo.ImageSurface.create_for_data(bytearray(raw[tiles.header.size:]),
                                                      cairo.FORMAT_ARGB32, width, height)
        strip = read_tile()
        self.assertEqual((strip.get_width(), strip.get_height()), (162, 15))  # the output's own pixels
        self.assertIsNotNone(actor.draw.surface_to_pil(strip).getbbox())
        self.assertIsNone(session.deadline)
        with patch.object(desktop.time, "monotonic") as clock:
            clock.return_value = 10
            follow(app, "lean 1 1 2550 1451 -6 1".split())
            clock.return_value = 10.5
            session.tick()
            self.assertIsNone(session.deadline)
            self.assertEqual(session.contact.x, 2560)
            self.assertEqual(session.contact.lean, (10, (1, 1/6)))
            follow(app, "lean 1 1 2550 1331 0 -6".split())
            clock.return_value = 10.8
            session.tick()
            hidden = read_tile()
            self.assertIsNone(actor.draw.surface_to_pil(hidden).getbbox())
            clock.return_value = 11.6
            session.tick()
            self.assertEqual(session.contact.point, (2560, 1379))
            self.assertIsNone(session.deadline)
            follow(app, "lean 1 1 2550 1331 -6 2".split())
            self.assertIsNone(session.deadline)  # eye contact does not restart the entrance
        follow(app, "camp 1 1 2480 1520 fold".split())
        self.assertEqual(session.animation.name, "camp_return")
        self.assertTrue(session.animation.end.camp)
        split = [(1290, 1151, 625, 639), (1925, 1151, 625, 639)]
        follow(split, "lean 1 2 1925 1451 6 0".split())  # the split seam is not a bezel
        self.assertEqual((session.contact.window, session.contact.gap), (2, 10))
        self.assertIsNone(session.animation)
        follow([(1280, 1080, 1280, 720)], ["featureless"], fullscreen=True)
        self.assertIsNone(session.contact)
        self.assertIsNone(session.world)
        self.assertIsNone(session.child)

    def test_edges_stands_above_send_even_without_the_sampler(self):
        app = {"id": 1, "box": [30, 101, 1260, 639], "fullscreen": False}
        canvas = actor.bounds(72)
        points, _, _ = terrain.contacts(MON, {}, {"windows": [app]}, canvas, edges_only=True)
        self.assertEqual(len(points), 2)
        self.assertTrue(all(p.y+3 < 101+.75*639 for p in points))

    def test_terrain_uses_visible_rails_on_the_focused_output(self):
        monitor = {**MON, "x": -1280, "y": 0}
        app = {"id": 3, "box": [-1190, 241, 430, 270], "fullscreen": False}
        overlay = {"id": 4, "box": [-1280, 0, 1280, 720], "fullscreen": True}
        canvas = actor.bounds(72)
        points, _, bounds = terrain.contacts(monitor, {}, {"windows": [app], "focus": 3}, canvas)
        self.assertEqual([p.window for p in points], [3, 3])
        self.assertEqual(points[0].y, 241)
        points, sides, bounds = terrain.contacts(monitor, {}, {"windows": [app, overlay], "focus": 4}, canvas)
        self.assertTrue(all(p.plane == "overlay" for p in points))
        self.assertTrue(all(p.x < 0 for p in points))
        a = terrain.Contact(3, points[0].x, 250, "top")
        self.assertTrue(terrain.route_clear("drop", a, points[0], canvas, bounds, sides, 72, floor=True))
        self.assertFalse(terrain.route_clear("drop", a, points[0], canvas, bounds, [overlay["box"]], 72, floor=True))
        blocker = {"0": [{"namespace": "hyprbro-zone", "x": -1280, "y": 0, "w": 1280, "h": 720}]}
        self.assertFalse(terrain.contacts(monitor, blocker, {"windows": [overlay]}, canvas)[0])

    def test_weight_shift_preserves_plants(self):
        start, end = (0, 0), (120, -15)
        for name, times in (("rig", (0, .15, .33, .6, .98, 1.25)), ("jump", (0, .10, .19))):
            pinned = None
            for t in times:
                pose, position = moves.travel(name, t, start, end)
                bones = actor.rig.solve(pose, actor.BODY)
                feet = (bones.ankle_n, bones.ankle_f)
                if pinned is None:
                    pinned = feet
                for foot, fixed in zip(feet, pinned):
                    for value, expected in zip(foot, fixed):
                        self.assertAlmostEqual(value, expected, places=4)
                self.assertEqual(position, start)

    def test_monitor_focus_only_changes_after_the_pause(self):
        active, pending = terrain.output_focus(1, None, 2, 10)
        self.assertEqual(active, 1)
        self.assertEqual(terrain.output_focus(active, pending, 1, 10.15), (1, None))
        self.assertEqual(terrain.output_focus(active, pending, 2, 10.41), (2, None))

    def test_drag_resize_menu_and_close_keep_a_real_support(self):
        monitor = MON | {"x": 0, "y": 0, "width": 960, "height": 540, "scale": 1}
        canvas = actor.bounds(72)
        cfg = settings.DEFAULTS | {"interactivity": "edges", "getting_around": "quick"}
        floor = desktop.choose([monitor], [], {}, None, 72)
        session = desktop.Session(Mock(), ROOT)
        session.unmount = Mock()
        session.mount = session.show = Mock()

        def draw(body, point, plane, facing, *args, **kwargs):
            session.last_picture = body, point, facing
            self.assertTrue(terrain.clear(point, canvas, session.world.bounds, session.world.shell))

        session.draw = draw

        def feed(now, box, menus=()):
            windows = [{"id": 1, "box": box, "fullscreen": False}] if box else []
            snapshot = {"windows": windows, "focus": 1}
            layers = {"3": [dict(namespace="menu", x=x, y=70, w=w, h=145) for x, w in menus]}
            points, shell, bounds = terrain.contacts(monitor, layers, snapshot, canvas)
            with patch.object(desktop.time, "monotonic", return_value=now):
                session.follow(monitor, points, shell, bounds, snapshot, {}, cfg, "full-send", floor)
                session.tick()

        feed(10, (40, 180, 510, 300))
        feed(12, (40, 180, 510, 300))
        for i in range(1, 35):
            feed(12+i*.04, (40+i*5, 180+i, 510, 300))
            self.assertEqual(session.contact.point, (106+i*5, 180+i))
        self.assertEqual(session.animation.name, "move")
        feed(15, (210, 214, 510, 300))
        self.assertTrue(session.seated)
        # Both corners occluded. Stay in the free middle when the menus leave.
        feed(16, (210, 214, 510, 300), [(190, 150), (570, 160)])
        self.assertTrue(394 <= session.contact.x <= 516)
        chosen = session.contact
        feed(18, (210, 214, 510, 300))
        self.assertEqual(session.contact, chosen)
        feed(20, (210, 214, 130, 300))
        self.assertTrue(232 <= session.animation.end.x <= 318)
        feed(22, (210, 214, 130, 300))
        feed(24, None)
        self.assertEqual(session.animation.name, "close")
        feed(26, None)
        self.assertEqual(session.contact.point, (session.last_picture[1][0], 529))
        self.assertEqual(session.contact.window, 0)

    def test_floor_gap_and_floating_window_over_a_filled_app(self):
        left = APP | {"size": [530, 710]}
        right = APP | {"at": [700, 30], "size": [590, 710]}
        gap = desktop.choose([MON], [left, right], {}, None, 72)
        self.assertTrue(530 <= gap.x <= 680-gap.width)
        back = {"id": 1, "box": [20, 30, 1280, 720], "fullscreen": False}
        front = {"id": 2, "box": [200, 300, 300, 180], "fullscreen": False}
        snapshot = {"windows": [back, front], "focus": 1}
        points, _, _ = terrain.contacts(MON, {}, snapshot, actor.bounds(72))
        self.assertEqual([p.window for p in points], [2, 2])
        stale = "camp 1 1 250 370 fold".split()
        self.assertEqual(desktop.world_choice(stale, MON, snapshot, points, actor.bounds(72)), points)
        snapshot["windows"].reverse()
        self.assertTrue(all(p.window == 1 for p in terrain.contacts(MON, {}, snapshot, actor.bounds(72))[0]))

    def test_floor_landing_survives_further_geometry_events(self):
        monitor = {**MON, "width": 480, "height": 360, "scale": 1, "x": 0, "y": 0}
        source = {"id": 8, "box": [28, 136, 174, 130], "fullscreen": False}
        distant = {"id": 9, "box": [340, 165, 134, 126], "fullscreen": False}
        cfg = {**settings.DEFAULTS, "enabled": "on", "idle_moments": "off", "getting_around": "quick"}
        floor = desktop.choose([monitor], [], {}, None, 72)
        canvas = actor.bounds(72)

        def surface(*_args, **_kwargs):
            return Mock(stdin=BytesIO(), stdout=BytesIO())

        with TemporaryDirectory() as directory, patch.object(desktop.subprocess, "Popen", side_effect=surface):
            session = desktop.Session(Mock(), Path(directory))

            def feed(now, windows, focus):
                snapshot = {"windows": windows, "focus": focus}
                points, shell, bounds = terrain.contacts(monitor, {}, snapshot, canvas)
                with patch.object(desktop.time, "monotonic", return_value=now):
                    session.follow(monitor, points, shell, bounds, snapshot, {}, cfg, "full-send", floor)
                    session.tick()

            feed(10, [source, distant], 8)
            self.assertEqual(session.contact.window, 8)
            feed(12, [distant], 9)
            with patch.object(desktop.time, "monotonic", return_value=14):
                session.tick()
            self.assertEqual(session.key[-1], "bottom")
            landing = session.key
            for time, dx in ((14.1, 0), (14.25, 2), (16.5, -2)):
                moved = {**distant, "box": [340 + dx, 165, 134, 126]}
                feed(time, [moved], 9)
                self.assertEqual(session.key, landing)


def load_tests(loader, tests, pattern):
    """Run the actor and rally scenarios with the other offline desktop checks."""
    with patch.object(sys, "path", [*sys.path, str(ROOT / "test")]):
        tests.addTests(loader.loadTestsFromNames(["spoken_intent", "rally_game"]))
    return tests


if __name__ == "__main__":
    unittest.main()
