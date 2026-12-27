"""Follow a real line to the desktop actor. Fake clock, private socket pairs, no display or GPU."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import datetime
from dataclasses import replace
from pathlib import Path
import selectors
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import actor
import bruddy_settings
import cairo
import desktop
import figure
from figure import conjure
import speech
import talk
import terrain


class IntentFixture(unittest.TestCase):
    def setUp(self):
        self.clock = 0.
        self.enterContext(patch.object(desktop.time, "monotonic", lambda: self.clock))
        self.enterContext(patch.object(desktop.secrets, "randbits", lambda _: 12))
        self.enterContext(patch.object(desktop.secrets, "choice", lambda seq: seq[0]))
        self.enterContext(patch.object(desktop.subprocess, "Popen", self.surface))
        path = Path(self.enterContext(TemporaryDirectory()))
        self.s = s = desktop.Session(self.enterContext(selectors.DefaultSelector()), path)
        self.addCleanup(s.stop)
        self.frames = []
        s.renderer.frame = self.capture
        self.t = s.speech = desktop.start_speech(s, path)
        self.t.wall = lambda: datetime.datetime(2026, 12, 27, 13)
        self.t.speaker.days["daypart"] = speech.day_key(self.t.wall())
        self.rows = {r.name: r for r in self.t.speaker.bank.rows}
        self.stage()

    def surface(self, argv, **kwargs):
        sock, other = socket.socketpair()
        other.settimeout(1)
        self.addCleanup(sock.close)
        self.addCleanup(other.close)
        return Mock(stdin=sock.makefile("wb", buffering=0), stdout=sock.makefile("rb", buffering=0),
                    peer=other, poll=Mock(return_value=None))

    def capture(self, ctx, pose, bones, sample, look, facing, ox, oy, scale, density, backdrop, **kwargs):
        # Run the actual 3D pose solver up to the GPU boundary, then use the Cairo fallback.
        joints = figure.packet(pose, bones, sample, 0, scale*density, look[0].title())
        self.frames.append((pose, sample, tuple(joints)))
        if pose.get("_beat", (None,))[0] == "look_up":
            dress = pose["_beat"][2]["dress"]
            layer = ctx.get_target().create_similar_image(cairo.FORMAT_ARGB32, *self.s.world.canvas)
            conjure.paint(layer, dress["show"], joints, dress, ox, oy, facing, scale)
            x, y, _ = dress["light_at"]
            pixel = int(oy-scale*y)*layer.get_stride()+4*int(ox+facing*scale*x)
            self.light = layer.get_data()[pixel+3]

    def stage(self, home="room"):
        s = self.s
        monitor = dict(id=1, name="test", scale=1, width=1280, height=720, x=0, y=0,
                       focused=True, activeWorkspace={"id": 1})
        windows = [dict(id=1, box=[0, 0, 1280, 720], fullscreen=False)] if home else []
        snap = dict(windows=windows, speech_clear=True, focus=int(bool(home)))
        bounds = (0, 0, 1280, 720)
        floor = s.ground(bounds, desktop.choose([monitor], [], {}, 0, 72)) if not home else None
        s.contact = floor or terrain.Contact(1, 1100, 520, "overlay", -1, camp=True, home=home)
        s.world = terrain.World(monitor, [] if floor else [s.contact], [], bounds, snap, actor.bounds(72), floor)
        s.rest()
        s.child.peer.sendall(b"visible\n")
        s.surface_event()
        self.t.desktop(lambda *_: dict(pointer=(10, 10), busy="0"*144))
        self.tick(0)

    def tick(self, at):
        self.clock = at
        self.s.tick()
        self.t.tick(at)


class SpokenIntent(IntentFixture):
    def offer(self, ident, now=20):
        self.t.speaker.bank = speech.Bank([self.rows["idle/"+ident]])
        self.t.offer("idle", {}, now)
        self.tick(now)

    def announce(self, ident, now=20):
        self.offer(ident, now)
        self.tick(now+talk.CLEARANCE)
        self.assertIsNotNone(self.t.line)
        self.assertIn(b"p0_", self.t.companion.child.peer.recv(1024))
        at = next(at for at, kind, _ in self.t.line.steps if kind == "then")
        self.tick(at-.05)
        self.assertIsNone(self.s.animation)
        return at

    def test_no_stretch_on_a_narrow_bar(self):
        self.stage("bar")
        self.offer("21", 60)
        self.assertFalse(self.t.active)

    def test_windows_already_there_on_startup_or_resume_are_not_new(self):
        self.t.configure("chatty", "on", "normal")
        client = dict(address=5, mapped=True, at=[1095, 462], size=[180, 100])
        self.s.observe_windows([client], 20)
        self.assertIsNone(self.t.pending)
        self.s.observe_windows([], 20.5)
        self.t.configure("off", "on", "normal")
        self.s.observe_windows([], 21)
        self.t.configure("chatty", "on", "normal")
        self.s.observe_windows([client], 22)
        self.assertIsNone(self.t.pending)
        self.s.observe_windows([], 23)
        self.s.child.peer.sendall(b"hidden\nvisible\n")
        self.s.surface_event()
        self.s.surface_event()
        self.s.observe_windows([client], 24)
        self.assertIsNone(self.t.pending)

    def test_a_truly_empty_first_snapshot_can_be_followed_by_a_new_window(self):
        self.t.configure("chatty", "on", "normal")
        self.s.observe_windows([], 20)
        self.s.observe_windows([dict(address=5, mapped=True, at=[1112, 462], size=[160, 100])], 21)
        family, ctx, _ = self.t.pending
        self.assertEqual((family, ctx["opens_right"]), ("window_open", True))

    def test_a_fresh_seat_is_too_soon_for_been_sitting_a_while(self):
        self.offer("21")
        self.assertFalse(self.t.active)
        self.assertTrue(self.s.can_play("stretch"))
        self.assertTrue(self.s.request_move("stretch", self.clock))

    def test_a_waking_stretch_does_not_require_sitting_first(self):
        self.t.speaker.bank = speech.Bank([self.rows["doze_wake/01"]])
        self.t.doze_woke(20)
        self.tick(20)
        self.tick(20+talk.CLEARANCE)
        self.tick(next(at for at, kind, _ in self.t.line.steps if kind == "then"))
        self.assertEqual(self.s.animation.name, "stretch")

    def test_time_on_his_feet_cannot_earn_the_seated_stretch(self):
        self.stage("")
        self.offer("21", 60)
        self.assertFalse(self.t.active)
        self.s.clips.sitting = True
        self.s.rest()
        self.offer("21", 62)
        self.assertFalse(self.t.active)

    def test_a_standing_hobby_breaks_the_sitting_streak(self):
        self.s.camp.current = ("sack", "play")
        self.tick(32)
        self.s.camp.cancel()
        self.offer("21", 35)
        self.assertFalse(self.t.active)

    def test_idle_breath_offers_a_line_and_a_new_measurement_keeps_the_act(self):
        s = self.s
        self.t.speaker.bank = speech.Bank([self.rows["idle/24"]])
        s.child.peer.sendall(b"sleep\n")
        s.surface_event()
        s.breath_step, s.breath_at, s.idle_move = desktop.BREATH_FRAMES-1, 20, "nod"
        self.tick(20)
        self.tick(20+talk.CLEARANCE)
        at = next(at for at, kind, _ in self.t.line.steps if kind == "then")
        self.tick(at-.1)
        self.tick(at)
        move = s.animation
        self.assertEqual(move.name, "push_ups")
        self.tick(at+.5)
        world = s.world
        cfg = dict(bruddy_settings.DEFAULTS, height=72, getting_around="quick")
        s.follow(world.monitor, [replace(s.contact, span=(1000, 1180))], [], world.bounds,
                 world.snapshot, {}, cfg, "full-send")
        self.assertIs(s.animation, move)
        self.tick(at+move.duration/2)
        self.assertEqual(self.frames[-1][0]["_beat"][0], "push_ups")
        self.tick(at+move.duration+.01)
        self.assertIn("push_ups_give_up", self.t.speaker.completions)

    def test_lost_power_before_reveal_spends_no_line(self):
        self.offer("24")
        self.assertTrue(self.t.reserved)
        self.s.on_ac = False
        self.tick(20.5)
        self.assertFalse(self.t.active)
        self.assertFalse(self.t.speaker.deliveries)

    def test_sit_timer_cannot_replace_the_announced_yoga(self):
        self.stage("")
        self.s.action, self.s.deadline = "sit", 21
        at = self.announce("22")
        self.tick(at)
        self.assertEqual(self.s.animation.name, "yoga")

    def test_a_seated_idle_breath_can_still_offer_and_finish_the_stretch(self):
        self.stage("")
        s = self.s
        s.clips.sitting = True
        s.rest()
        s.child.peer.sendall(b"sleep\n")
        s.surface_event()
        self.tick(.1)
        self.t.speaker.bank = speech.Bank([self.rows["idle/21"]])
        s.breath_step, s.breath_at, s.idle_move = desktop.BREATH_FRAMES-1, 35, "nod"
        self.tick(35)
        self.tick(35+talk.CLEARANCE)
        at = next(at for at, kind, _ in self.t.line.steps if kind == "then")
        self.tick(at-.05)
        self.assertIsNone(s.animation)
        self.tick(at)
        move = self.s.animation
        self.assertEqual(move.name, "stretch")
        self.assertAlmostEqual(move.began, at)
        self.tick(at+.05)
        self.assertEqual(self.frames[-1][0]["_beat"][0], "stretch")
        first = self.frames[-1][2]
        self.tick(at+move.duration/2)
        self.assertNotEqual(first[4:64], self.frames[-1][2][4:64])
        self.tick(at+move.duration+.01)
        self.assertIn("stretched", self.t.speaker.completions)
        self.assertIn("stretch", self.t.speaker.completions)

    def check_phone(self):
        at = self.announce("10")
        s = self.s
        self.tick(at)
        move = s.animation
        self.assertEqual(move.then, "phone_scroll")
        self.assertAlmostEqual(move.began, at)
        seen = []
        for i in range(1, int(move.duration*12)):
            self.tick(at+i/12)
            self.assertIs(s.animation, move)
            self.assertNotIn(move.then, self.t.speaker.completions)
            props = self.frames[-1][0].get("_props", ())
            if props:
                phone, = props
                self.assertEqual((phone["prop"], phone["layer"]), ("phone", "front"))
                seen.append(phone["params"])
        self.assertFalse(props)
        self.assertEqual(seen[0]["_scroll"], 0)
        self.assertGreater(max(p["thumb"] for p in seen), .8)
        self.assertGreater(max(p["_scroll"] for p in seen), 3)
        self.assertGreater(seen[-1]["pocket"], 0)
        self.tick(at+move.duration+.01)
        self.assertIsNone(s.animation)
        self.assertIn(move.then, self.t.speaker.completions)
        self.assertFalse(self.frames[-1][0].get("_props"))

    def test_eyes_follow_a_painted_light_then_return_to_the_same_seat(self):
        at = self.announce("12")
        s = self.s
        seat = s.requested
        self.tick(at)
        move = s.animation
        self.assertEqual((move.name, move.began), ("look_up", at))
        self.tick(at+.6)
        self.assertEqual(self.light, 0)
        samples = []
        for elapsed in (2, 4, 6.7):
            self.tick(at+elapsed)
            self.assertGreater(self.light, 150)
            joints = self.frames[-1][2]
            self.assertGreater(joints[10], .2)
            samples.append((move.clip["dress"]["light_at"][0], joints[8]))
            self.assertNotIn("look_up", self.t.speaker.completions)
        for (x, gaze), (next_x, next_gaze) in zip(samples, samples[1:]):
            self.assertGreater(x, next_x)
            self.assertGreater(gaze, next_gaze)
        self.tick(at+move.duration-.3)
        self.assertEqual(self.light, 0)
        self.tick(at+move.duration+.01)
        self.assertEqual(s.requested, seat)
        self.assertIn("look_up", self.t.speaker.completions)

    def test_night_pair_waits_for_the_last_page(self):
        self.t.configure("chatty", "on", "normal")
        self.t.wall = lambda: datetime.datetime(2026, 12, 27, 23)
        self.t.speaker.days.clear()
        self.t.speaker.bank = speech.Bank([self.rows["daypart/24"]])
        self.tick(20)
        self.tick(20+talk.CLEARANCE)
        line = self.t.line
        self.assertEqual(len(line.shown), 2)
        at = next(when for when, kind, _ in line.steps if kind == "then")
        self.tick(at-.1)
        self.assertTrue(line.frame.startswith("p1_"))
        self.assertIsNone(self.s.animation)
        self.tick(at)
        self.assertEqual(self.s.animation.then, "look_up")

    def test_the_light_and_gaze_must_both_have_been_seen_moving(self):
        at = self.announce("12")
        self.tick(at)
        self.tick(at+2)
        self.assertGreater(self.light, 150)
        with patch.object(conjure, "paint"):
            self.tick(at+6)
            self.assertEqual(self.light, 0)
        self.tick(at+self.s.animation.duration+.01)
        self.assertNotIn("look_up", self.t.speaker.completions)

    def test_no_sky_when_standing_on_a_bar_or_without_headroom(self):
        self.stage("")
        self.assertFalse(self.s.can_play("look_up"))
        self.s.clips.sitting = True
        self.assertTrue(self.s.can_play("look_up"))
        self.stage("bar")
        self.assertFalse(self.s.can_play("look_up"))
        self.stage()
        self.s.world.shell.append((1080, 430, 50, 30))
        self.offer("12")
        self.assertFalse(self.t.active)
        self.s.world.shell.clear()
        self.s.motion_mode = "reduced"
        self.assertFalse(self.s.can_play("look_up"))

    def test_losing_power_before_the_sky_line_preserves_it(self):
        self.offer("12")
        self.assertTrue(self.t.reserved)
        self.s.on_ac = False
        self.tick(20+talk.CLEARANCE)
        self.assertFalse(self.t.active)
        self.assertFalse(self.t.speaker.deliveries)

    def test_watching_from_the_floor_ends_in_the_original_sit(self):
        self.stage("")
        s = self.s
        s.clips.sitting, s.clips.variant = True, 2
        s.rest()
        at = self.announce("12")
        self.tick(at)
        self.tick(at+2)
        self.tick(at+5)
        self.tick(at+s.animation.duration+.01)
        self.assertEqual((s.clips.sitting, s.clips.variant), (True, 2))
        self.assertIn("look_up", self.t.speaker.completions)

    def test_reduced_motion_during_the_watch_revokes_credit(self):
        at = self.announce("12")
        self.tick(at)
        self.tick(at+2)
        self.tick(at+5)
        self.s.motion_mode = "reduced"
        self.tick(at+5.1)
        self.tick(at+12)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("look_up", self.t.speaker.completions)

    def test_a_new_obstacle_stops_even_an_already_visible_light(self):
        at = self.announce("12")
        self.tick(at)
        self.tick(at+2)
        self.tick(at+5)
        self.assertTrue(self.s.animation.shown)
        self.s.world.shell.append((1080, 430, 50, 30))
        self.tick(at+5.1)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("look_up", self.t.speaker.completions)

    def test_a_request_interrupts_stargazing(self):
        at = self.announce("12")
        self.tick(at)
        self.tick(at+2)
        self.assertTrue(self.s.request_move("yoga", self.clock))
        self.assertEqual(self.s.animation.name, "yoga")
        self.assertNotIn("look_up", self.t.speaker.completions)

    def test_hidden_during_stargazing_cannot_earn_credit(self):
        at = self.announce("12")
        self.tick(at)
        self.tick(at+2)
        self.tick(at+5)
        self.s.child.peer.sendall(b"hidden\n")
        self.s.surface_event()
        self.tick(at+12)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("look_up", self.t.speaker.completions)

    def test_stargazing_plants_both_palms_without_moving_the_seat_or_heels(self):
        for body in ("House", "Skater"):
            for build in (0, 50, 100):
                opt = dict(sit=True, variant=2)
                def solve(name, t):
                    return figure.packet({"_beat": (name, t, opt)}, None, ("mapped", t, 0), 0, .75, body, build)
                seat = solve("floor_sit", 1.5)
                for t in (0, 1.6, 3.5, 6.8, 9.4):
                    v = solve("look_up", t)
                    self.assertEqual(v[12:15], seat[12:15])
                    for i in (24, 44):
                        for k in range(i, i+11):
                            self.assertAlmostEqual(v[k], seat[k], places=4)
                        if 1 < t < 7:
                            self.assertLess(v[i+19], v[12])
                            self.assertAlmostEqual(v[i+15], v[21], places=5)
                        else:
                            self.assertEqual(v[i+11:i+20], seat[i+11:i+20])

    def test_phone_actually_scrolls_and_goes_back_in_his_pocket(self):
        self.check_phone()

    def test_phone_uses_his_chair_when_furnished(self):
        self.s.stay.stage = desktop.furnish.CHAIR
        self.check_phone()

    def test_a_fully_furnished_room_keeps_the_phone_in_reach(self):
        self.s.stay.stage = desktop.furnish.WINDOW
        self.check_phone()

    def test_phone_on_the_floor_returns_to_the_same_seat(self):
        self.stage("")
        self.s.clips.sitting = True
        self.s.rest()
        self.check_phone()
        self.assertTrue(self.s.clips.sitting)

    def test_phone_is_not_promised_while_standing(self):
        self.stage("")
        self.offer("10")
        self.assertFalse(self.t.active)

    def test_losing_the_seat_during_clearance_preserves_the_line(self):
        self.stage("")
        self.s.clips.sitting = True
        self.s.rest()
        self.offer("10")
        self.assertTrue(self.t.reserved)
        self.s.clips.sitting = False
        self.tick(20+talk.CLEARANCE)
        self.assertFalse(self.t.active)
        self.assertFalse(self.t.speaker.deliveries)

    def test_hidden_during_the_scroll_cancels_the_phone(self):
        at = self.announce("10")
        self.tick(at)
        self.tick(at+2.05)
        self.assertTrue(self.s.animation.shown)
        self.s.child.peer.sendall(b"hidden\n")
        self.s.surface_event()
        self.tick(at+10)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("phone_scroll", self.t.speaker.completions)

    def test_a_pickup_without_the_scroll_earns_no_credit(self):
        at = self.announce("10")
        self.tick(at)
        self.tick(at+1.2)
        self.assertTrue(self.frames[-1][0].get("_props"))
        self.tick(at+self.s.animation.duration+1)
        self.assertNotIn("phone_scroll", self.t.speaker.completions)

    def test_losing_power_puts_the_phone_away_without_credit(self):
        at = self.announce("10")
        seat = self.s.requested
        self.tick(at)
        self.tick(at+1.2)
        self.assertTrue(self.frames[-1][0].get("_props"))
        self.s.on_ac = False
        self.tick(at+1.4)
        self.assertIsNone(self.s.animation)
        self.assertEqual(self.s.requested, seat)
        self.tick(at+20)
        self.assertNotIn("phone_scroll", self.t.speaker.completions)

    def test_reading_actually_has_a_book(self):
        at = self.announce("02")
        self.tick(at)
        self.tick(at+2)
        self.assertEqual(self.s.animation.name, "plank_read")
        self.assertEqual({p["prop"] for p in self.frames[-1][0].get("_props", ())}, {"plank", "book"})

    def test_doze_keeps_the_curled_stance_and_wakes_on_its_own(self):
        at = self.announce("03")
        self.tick(at)
        end = at+self.s.animation.duration
        self.tick(at+2.5)
        self.assertEqual(self.frames[-1][0].get("_stance"), "doze")
        self.tick(end+.01)
        self.assertIn("doze", self.t.speaker.completions)
        self.assertIsNone(self.s.dozed_at)

    def test_no_frames_no_completion_or_after_line(self):
        at = self.announce("24")
        self.tick(at)
        self.assertEqual(self.s.animation.name, "push_ups")
        self.tick(at+self.s.animation.duration+1)
        self.assertFalse(self.t.speaker.completions)

    def test_barely_getting_up_does_not_count_as_tying_his_shoes(self):
        at = self.announce("04")
        self.tick(at)
        self.tick(at+.2)
        self.tick(at+self.s.animation.duration)
        self.assertEqual(self.s.animation.name, "shoe")
        self.tick(self.clock+self.s.animation.duration+.1)
        self.assertNotIn("shoe_tie", self.t.speaker.completions)

    def test_losing_the_stage_during_the_reading_hold_cancels_without_replay(self):
        at = self.announce("22")
        self.s.contact = replace(self.s.contact, home="bar")
        self.tick(at)
        self.assertFalse(self.t.active)
        self.s.contact = replace(self.s.contact, home="room")
        self.tick(at+1)
        self.assertIsNone(self.s.animation)
        self.assertFalse(self.t.speaker.completions)

    def test_command_wins_during_the_reading_hold(self):
        at = self.announce("21", 35)
        self.assertTrue(self.s.request_move("yoga", self.clock))
        self.tick(at)
        self.assertFalse(self.t.active)
        self.assertEqual(self.s.animation.name, "yoga")
        self.assertFalse(self.s.animation.then)

    def test_reduced_motion_and_missing_hat_exclude_the_trick(self):
        self.offer("26")
        self.assertFalse(self.t.active)
        self.s.look = (*self.s.look[:6], True, False)
        self.stage()
        self.s.motion_mode = "reduced"
        self.offer("26")
        self.assertFalse(self.t.active)
        self.s.motion_mode = "normal"
        at = self.announce("26")
        self.tick(at)
        move = self.s.animation
        self.tick(at+move.duration/2)
        self.assertEqual(self.frames[-1][0]["_beat"][0], "magic_trick")
        self.assertTrue(move.clip["hat"])
        self.tick(at+move.duration+.1)
        self.assertIn("magic_trick", self.t.speaker.completions)

    def hobby(self, ident, move):
        name = self.rows["idle/"+ident].then
        at = self.announce(ident)
        self.tick(at)
        self.assertEqual(self.s.animation.name, "get_up")
        start = at+self.s.animation.duration
        self.tick(at+.2)
        self.tick(start)
        self.assertNotIn(name, self.t.speaker.completions)
        self.assertEqual(self.s.animation.name, move)
        end = start+self.s.animation.duration
        surface = self.s.child
        self.tick(start+.5)
        self.tick(start+2)
        self.assertIs(self.s.child, surface)
        pose, sample, joints = self.frames[-1]
        self.assertEqual(pose.get("_beat", sample)[0], move)
        self.tick(end+.05)
        self.assertIn(name, self.t.speaker.completions)
        return joints

    def test_promised_shoe_tying(self):
        self.hobby("04", "shoe")

    def test_promised_hacky_sack(self):
        self.hobby("08", "sack")

    def test_promised_board_rides_on_one_floor_surface(self):
        self.stage("")
        self.s.clips.sitting = True
        self.assertEqual(self.hobby("11", "kickturn")[67], 3)

    def test_a_new_obstacle_while_standing_cancels_the_ride(self):
        self.stage("")
        self.s.clips.sitting = True
        at = self.announce("11")
        self.tick(at)
        self.tick(at+.2)
        self.s.world.shell.append((1100, 660, 12, 40))
        self.tick(at+2)
        self.assertNotEqual(getattr(self.s.animation, "name", None), "kickturn")
        self.assertNotIn("board_ride", self.t.speaker.completions)

    def test_idle_notification_is_not_a_lock(self):
        at = self.announce("22")
        self.s.child.peer.sendall(b"sleep\n")
        self.s.surface_event()
        self.tick(at)
        self.assertEqual(self.s.animation.name, "yoga")
        self.tick(at+.25)
        self.s.child.peer.sendall(b"hidden\n")
        self.s.surface_event()
        self.tick(at+15)
        self.assertIsNone(self.s.animation)
        self.assertFalse(self.t.speaker.completions)



class WindowClimb(IntentFixture):
    # A floating pane in front of a newly mapped, lower-stacked window.
    # A normal foreground opening at this distance covers his seat instead.
    monitor = dict(id=1, name="test", scale=1, width=1600, height=900, x=0, y=0,
                   focused=True, activeWorkspace={"id": 1})
    source = dict(id=1, box=[646, 480, 400, 300], fullscreen=False)
    target = dict(id=2, box=[1020, 400, 530, 420], fullscreen=False)
    below = dict(id=2, box=[452, 514, 498, 306], fullscreen=False)
    cover = dict(id=4, box=[1050, 335, 160, 180], fullscreen=False)

    def stage(self):
        self.t.configure("chatty", "on", "normal")
        self.observe([self.source], 0, focus=1)
        self.assertIsNone(self.t.pending)
        for at in (0, .1, 1, 2, 13, 14, 15, 19):
            self.tick(at)
        self.assertEqual(self.s.contact.point, (980, 480))

    def observe(self, windows, at, focus=2, power=True):
        self.clock = at
        snap = dict(windows=windows, speech_clear=True, focus=focus, animations=True)
        clients = [dict(at=w["box"][:2], size=w["box"][2:], monitor=1, workspace=self.monitor["activeWorkspace"],
                        mapped=True, fullscreen=2 if w["fullscreen"] else 0, address=w["id"]) for w in windows]
        points, shell, bounds = terrain.contacts(self.monitor, {}, snap, actor.bounds(72), edges_only=True)
        floor = desktop.choose([self.monitor], clients, {}, focus, 72)
        cfg = dict(bruddy_settings.DEFAULTS, height=72, interactivity="edges", motion="normal", idle_moments="on")
        self.s.follow(self.monitor, points, shell, bounds, snap, {}, cfg, "full-send", floor, on_ac=power)
        self.visible()
        self.t.desktop(lambda *_: dict(pointer=(10, 10)))
        self.s.observe_windows(clients, at)

    def visible(self):
        if self.s.child and not self.s.surface_visible:
            self.s.child.peer.sendall(b"visible\n")
            self.s.surface_event()

    def announce_climb(self, focus=2, ident="07"):
        self.observe([self.target, self.source], 20, focus)
        self.assertEqual(self.t.pending[1]["window_plan"].target.window, 2)
        return self.window_line(ident)

    def window_line(self, ident):
        for i in range(61):
            self.tick(20+i*.05)
            if self.t.line:
                break
        self.assertIsNotNone(self.t.line)
        self.assertEqual(self.t.line.choice.row.name, "window_open/"+ident)
        self.assertIn(b"p0_", self.t.companion.child.peer.recv(1024))
        return next(t for t, kind, _ in self.t.line.steps if kind == "then")

    def depart(self, ident="07"):
        at = self.announce_climb(ident=ident)
        self.tick(at-.1)
        self.tick(at)
        stand = self.s.animation
        self.assertEqual(stand.name, "stand_up")
        self.tick(at+.25)
        self.tick(at+stand.duration)
        self.assertNotIn("climb_top", self.t.speaker.completions)
        self.assertEqual(self.s.animation.name, "reach_ledge")
        return self.s.animation

    def test_dibs_uses_the_same_route(self):
        # Shotgun wins the more specific right-hand match in the full bank.
        # Exercise the two other real rows without changing any of their gates.
        self.t.speaker.bank = speech.Bank([self.rows["window_open/02"]])
        self.assertEqual(self.depart("02").end.window, 2)

    def test_want_to_see_the_top(self):
        self.t.speaker.bank = speech.Bank([self.rows["window_open/03"]])
        self.assertEqual(self.depart("03").end.window, 2)

    def test_shotgun_reaches_the_announced_corner_and_stays_there(self):
        move = self.depart()
        self.assertEqual((move.end.window, move.end.point), (2, (1086, 400)))
        for dt in (.1, .5, 1, 1.35, 2, 3, 4, 5, move.duration+.01):
            self.tick(move.began+dt)
            self.visible()
            if dt in (.5, 2):
                self.observe([self.target, self.source], self.clock)
                self.assertIs(self.s.animation, move)
        self.assertIn("climb_top", self.t.speaker.completions)
        self.observe([self.target, self.source], self.clock+.1)
        self.assertEqual(self.s.contact, move.end)

    def test_same_rectangle_different_window_is_not_the_destination(self):
        self.announce_climb(focus=1)
        self.observe([dict(self.target, id=3), self.source], 22, focus=1)
        self.tick(22.1)
        self.assertFalse(self.t.active)
        self.assertEqual(self.s.contact.window, 1)

    def test_foreground_open_preserves_the_existing_tuck(self):
        self.observe([self.source, self.target], 20)
        self.assertEqual(self.s.animation.name, "tuck")
        self.assertFalse(self.t.pending and self.t.pending[1].get("window_plan"))

    def test_obscured_corner_allows_only_commentary(self):
        self.observe([self.target, self.source, self.cover], 20)
        for i in range(60):
            self.tick(20+i*.05)
        self.assertIsNotNone(self.t.line)
        self.assertIn(self.t.line.choice.row.id, ("04", "06"))

    def test_blocked_path_with_two_clear_endpoints(self):
        self.announce_climb()
        plan = self.t.line.window_plan
        world = self.s.world
        world.shell.append((1040, 430, 15, 15))
        self.assertTrue(world.supports(plan.source) and world.supports(plan.target))
        self.assertFalse(world.route_ok("reach_ledge", plan.source, plan.target, 72))
        self.tick(22)
        self.assertFalse(self.t.active)

    def test_close_during_stand_does_not_count_as_a_climb(self):
        at = self.announce_climb()
        self.tick(at)
        self.observe([self.source], at+.1, focus=1)
        self.assertEqual(self.s.contact.window, 1)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("climb_top", self.t.speaker.completions)

    def test_power_loss_in_flight_returns_to_the_same_support(self):
        move = self.depart()
        self.tick(move.began+.1)
        self.visible()
        self.observe([self.target, self.source], move.began+1, power=False)
        self.assertEqual(self.s.contact, move.start)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("climb_top", self.t.speaker.completions)

    def test_window_resize_during_the_reading_hold(self):
        self.announce_climb()
        self.observe([dict(self.target, box=[1020, 400, 540, 420]), self.source], 22)
        self.tick(22.1)
        self.assertFalse(self.t.active)

    def test_foreground_obstruction_during_the_reading_hold(self):
        self.announce_climb()
        self.observe([self.target, self.source, self.cover], 22)
        self.tick(22.1)
        self.assertFalse(self.t.active)

    def test_fullscreen_revokes_the_plan(self):
        self.announce_climb()
        self.observe([dict(self.target, fullscreen=True), self.source], 22)
        self.assertFalse(self.t.active)

    def test_two_new_neighbors_do_not_get_a_destination(self):
        self.observe([self.target, dict(self.target, id=3, box=[1022, 401, 370, 250]), self.source], 20)
        self.assertIsNone(self.t.pending[1]["window_plan"])

    def test_request_replaces_the_announcement(self):
        self.announce_climb()
        self.s.request_move("stretch", self.clock)
        self.assertFalse(self.t.active)
        self.assertNotIn("climb_top", self.t.speaker.completions)

    def test_unsafe_or_ambiguous_climbs_are_unavailable(self):
        self.announce_climb()
        plan = self.t.line.window_plan
        for key, value in (("motion_mode", "reduced"), ("idle_enabled", False), ("on_foot", False),
                           ("level", "chill"), ("events_allowed", False), ("asked", ("stretch", 30))):
            with patch.object(self.s, key, value):
                self.assertFalse(self.s.can_play("climb_top", plan=plan), key)
        self.s.world.rails.append(plan.target)
        self.assertFalse(self.s.can_play("climb_top", plan=plan))
        self.s.world.rails.pop()
        self.s.world.rails = [replace(p, shelf=(0, 0, 1600, 30)) if p.window == 2 else p for p in self.s.world.rails]
        self.assertFalse(self.s.can_play("climb_top", plan=plan))

    def announce_inspection(self):
        self.t.speaker.rng.seed(1)  # full bank, including ordinary commentary
        self.observe([self.source, self.below], 20)
        at = self.window_line("01")
        plan = self.t.line.window_plan
        self.assertEqual(plan.window, 2)
        self.assertFalse(self.s.can_play("climb_top", plan=plan))
        return at

    def approach(self):
        at = self.announce_inspection()
        self.tick(at-.1)
        self.assertIsNone(self.s.animation)
        self.tick(at)
        stand = self.s.animation
        self.assertEqual(stand.name, "stand_up")
        self.tick(at+.25)
        self.tick(at+stand.duration)
        walk = self.s.animation
        self.assertEqual(walk.name, "walk")
        self.tick(walk.began+1.1)
        x, y = self.s.last_picture[1]
        self.assertTrue(walk.end.x < x < walk.start.x and y == walk.start.y)
        return walk

    def study(self):
        walk = self.approach()
        self.observe([self.source, self.below], self.clock)
        self.tick(walk.began+walk.duration)
        move = self.s.animation
        self.assertEqual(move.name, "window_study")
        self.assertEqual((move.start.window, move.start.point), (1, (914, 480)))
        self.assertNotIn("inspect", self.t.speaker.completions)
        return move

    def test_go_look_walks_to_the_new_corner_leans_nods_and_sits(self):
        move = self.study()
        self.tick(move.began+1.4)
        lean = self.frames[-1][2]
        self.assertTrue(lean[4] > 20 and lean[10] < -.3)   # head forward, eyes down
        self.assertTrue(lean[43] < lean[12] and abs(lean[43]-lean[63]) < 1)  # hands together behind
        self.observe([self.source, self.below], self.clock)
        self.tick(move.began+2.56)
        self.assertLess(self.frames[-1][2][5], lean[5]-6)
        self.assertNotIn("inspect", self.t.speaker.completions)
        self.tick(move.began+move.duration)
        self.assertIn("inspect", self.t.speaker.completions)
        self.assertEqual(self.s.animation.name, "perch")
        self.tick(self.clock+self.s.animation.duration)
        self.assertTrue(self.s.seated)
        self.assertEqual(self.s.contact, move.end)

    def test_unseen_study_cannot_be_completed_by_a_nod(self):
        move = self.study()
        self.tick(move.began+2.56)
        self.tick(move.began+move.duration)
        self.assertNotIn("inspect", self.t.speaker.completions)

    def test_inspection_yields_to_a_request_on_the_ledge(self):
        self.approach()
        x = self.s.last_picture[1][0]
        self.assertTrue(self.s.request_move("nod", self.clock))
        self.assertEqual((self.s.animation.name, self.s.contact.x), ("nod", x))
        self.assertNotIn("inspect", self.t.speaker.completions)

    def test_reduced_motion_during_the_lean_stops_the_inspection(self):
        move = self.study()
        self.tick(move.began+1.4)
        self.s.motion_mode = "reduced"
        self.tick(move.began+2.56)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("inspect", self.t.speaker.completions)

    def test_inspection_needs_a_clear_path_and_an_exposed_corner(self):
        self.announce_inspection()
        plan = self.t.line.window_plan
        for rect in ((864, 430, 9, 9), (880, 525, 10, 10)):
            self.s.world.shell.append(rect)
            self.assertFalse(self.s.can_play("inspect", plan=plan))
            self.s.world.shell.pop()
        self.observe([self.source, dict(self.below, id=3)], self.clock+.1)
        self.tick(self.clock+.1)
        self.assertFalse(self.t.active)

    def test_inspection_loses_its_window_mid_walk(self):
        walk = self.approach()
        self.observe([self.source, dict(self.below, box=[450, 514, 498, 306])], self.clock+.1)
        self.assertIsNone(self.s.animation)
        self.assertTrue(walk.end.x < self.s.contact.x < walk.start.x)
        self.assertNotIn("inspect", self.t.speaker.completions)

    def test_inspection_does_not_follow_a_replacement_in_the_same_spot(self):
        self.approach()
        self.observe([self.source, dict(self.below, id=3)], self.clock+.1, focus=3)
        self.assertIsNone(self.s.animation)
        self.assertEqual(self.s.contact.window, self.source["id"])
        self.assertNotIn("inspect", self.t.speaker.completions)

    def test_window_closes_as_he_studies_it(self):
        move = self.study()
        self.tick(move.began+1.4)
        self.observe([self.source], self.clock+.1, focus=1)
        self.assertIsNone(self.s.animation)
        self.assertEqual(self.s.contact.window, self.source["id"])
        self.assertNotIn("inspect", self.t.speaker.completions)

    def test_new_cover_during_the_nod_revokes_the_inspection(self):
        move = self.study()
        self.tick(move.began+1.4)
        self.tick(move.began+2.56)
        cover = dict(id=4, box=[860, 520, 150, 180], fullscreen=False)
        self.observe([self.source, self.below, cover], self.clock+.1)
        self.assertIsNone(self.s.animation)
        self.assertNotIn("inspect", self.t.speaker.completions)


if __name__ == "__main__":
    unittest.main()
