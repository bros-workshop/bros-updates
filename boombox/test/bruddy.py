"""File-only tests for marker, mixer, configuration, and admission behavior."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from functools import partial
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "boombox"), str(ROOT / "bruddy/src")]
import bruddy_foley as foley
from daemon import Watcher
from foley import Foley, authored_events, markers
from settings import load, play_args, set_value


class BruddyTest(unittest.TestCase):
    def test_settings_and_preview_gate(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "boombox.toml"
            with patch.multiple("settings", CONFIG=root, CONFIG_FILE=config, LIB=root,
                                UI_FILE=root / "customize-values.json", load=partial(load, config)):
                set_value("pack", "glass")
                self.assertNotIn("bruddy-level", config.read_text())
                self.assertEqual(load(config)["bruddy-level"], foley.DEFAULTS["bruddy-level"])
                data = set_value("bruddy-level", "hushed")
                self.assertEqual(data["bruddy-level"], "hushed")
                self.assertAlmostEqual(foley.gain(data, "land-soft"), 20 * foley.LEVELS["hushed"])
                self.assertIn("--volume=0.1125", play_args("draft", foley.gain(data, "land-soft"), precision=4))
                # The old names still work and mean the quietest step.
                for old in ("very soft", "very-soft", "soft"):
                    self.assertEqual(set_value("bruddy-level", old)["bruddy-level"], "hushed")
                config.write_text('pack = "glass"\nbruddy-level = "soft"\n')
                self.assertEqual(load(config)["bruddy-level"], "hushed")
                data = set_value("bruddy-level", "gentle")
                data = set_value("bruddy-moves", "off")
                self.assertEqual(foley.gain(data, "land-soft"), 0)
                self.assertAlmostEqual(foley.gain(data, "fold-in"), 20 * foley.LEVELS["gentle"])
                # No level asks the player for gain above Boombox's master.
                self.assertEqual(max(foley.LEVELS.values()), 1)
                self.assertEqual(foley.SHIPPING_LEVEL, "gentle")
                for name, db in (("hushed", -5), ("gentle", -2), ("clear", 0)):
                    self.assertAlmostEqual(20 * math.log10(foley.LEVELS[name]), db, delta=.01)
                self.assertEqual(list(foley.LEVELS), ["off", "hushed", "gentle", "clear"])
                for bad in ("quiet", "loud", ""):
                    with self.assertRaises(ValueError):
                        foley.setting("bruddy-level", bad)
                set_value("bruddy-level", "off")
                set_value("volume", "10")
                self.assertIn('bruddy-level = "off"', config.read_text())
                set_value("bruddy-level", "default")
                self.assertNotIn("bruddy-level", config.read_text())

    def test_fourth_pass_cues_and_level_steps(self):
        import array

        def take(name, number=1):
            with wave.open(str(foley.BANK / f"{name}-{number}.wav"), "rb") as asset:
                data = array.array("h", asset.readframes(asset.getnframes()))
            return [x / 32768 for x in data]

        def rms(x):
            return (sum(v * v for v in x) / len(x)) ** .5

        def db(x):
            return 20 * math.log10(max(x, 1e-9))

        # The petal is almost nothing: far under the most frequent cue, and short.
        for number in (1, 2, 3):
            self.assertLess(db(rms(take("petal-catch", number))) - db(rms(take("step-floor", number))), -6)
            self.assertLess(len(take("petal-catch", number)), 24000 * .16)
        # The floor step never starts abruptly: every take takes at least 12 ms to reach a
        # quarter of its peak, and the takes differ in onset so a run of steps does not tire.
        onsets = []
        for number in (1, 2, 3):
            samples = take("step-floor", number)
            peak = max(map(abs, samples))
            onsets.append(next(i for i, v in enumerate(samples) if abs(v) >= peak / 4) / 24.0)
            self.assertLessEqual(db(peak / rms(samples)), 8.5)
        self.assertGreaterEqual(min(onsets), 12)
        self.assertGreaterEqual(max(onsets) - min(onsets), 3)
        # The wall walk is the sticky plop, one 128 ms contact.
        self.assertEqual(len(take("wall-walk")), round(.128 * 24000))
        # Level steps are stated in dB and the audition tool refuses to build if a mix strays.
        try:
            sys.path.insert(0, str(ROOT / "boombox/tools"))
            import bruddy_audition as audition
        except ImportError:
            self.skipTest("the audition tool needs NumPy")
        finally:
            sys.path.remove(str(ROOT / "boombox/tools"))
        audition.check_steps({"hushed": -44.4, "gentle": -41.4, "clear": -39.4})
        for stems in ({"hushed": -44.4, "gentle": -41.0, "clear": -39.0}, {"hushed": -43.4, "gentle": -41.4, "clear": -39.4}):
            with self.assertRaises(AssertionError):
                audition.check_steps(stems)

    def test_the_review_page_applies_no_gain_of_its_own(self):
        try:
            sys.path.insert(0, str(ROOT / "boombox/tools"))
            import bruddy_review as review
        except ImportError:
            self.skipTest("the review tool needs NumPy")
        finally:
            sys.path.remove(str(ROOT / "boombox/tools"))
        page = (ROOT / "tools/review/page.html").read_text()
        document = {"items": [{"id": "mix-quiet", "takes": [{"id": "gentle", "audio": "a.wav"}]}]}
        review.assert_page_applies_no_gain(document, page)
        review.assert_page_applies_no_gain(document, "audio.volume = 1;")
        for bad_document, bad_page in (
                ({"items": [{"volume": .5}]}, ""), ({"gain_dB": -2}, ""), ({}, "audio.volume = .5;"),
                ({}, "const g = ctx.createGain();")):
            with self.assertRaises(AssertionError):
                review.assert_page_applies_no_gain(bad_document, bad_page)

    def test_named_events_and_real_clip_fixture(self):
        self.assertEqual(foley.event_cue("step", "floor"), "step-floor")
        self.assertEqual(foley.event_cue("step", "bar"), "step-ledge")
        self.assertEqual(foley.event_cue("land", "window"), "land-edge")
        self.assertEqual(foley.event_cue("ledge_grab", ""), "ledge-catch")
        self.assertIsNone(foley.event_cue("step", "air"))
        self.assertIsNone(foley.event_cue("guess", "floor"))
        path = ROOT / "bruddy/src/terrain-clips/walk.json"
        clip = json.loads(path.read_text()) if path.exists() else {"duration": .64, "cycle": {}}
        # A fixture uses the authored cycle length with explicit test markers.
        length = clip["duration"]
        clip |= {"loop": True, "foley": [{"t": 0, "event": "step"},
                                       {"t": length/2, "event": "step"}]}
        self.assertEqual(list(markers(clip, -.01, 0)), [(0, "step")])
        self.assertEqual(list(markers(clip, length-.04, length+.02)), [(length, "step")])
        self.assertEqual(list(markers(clip, length, length+.04)), [])
        self.assertEqual(list(markers(clip, -.01, length+.15)), [])
        self.assertEqual(list(markers(clip, length-.02, length+.02, play_until=length-.01)), [])

    def test_authored_contacts_use_designer_times(self):
        reach = [(0.76, "crouch_low"), (0.95, "toe_off"), (1.30, "catch_hands"),
                 (3.48, "knee_hook_f"), (3.84, "foot_plant_f"), (4.20, "foot_plant_n")]
        self.assertEqual(authored_events("reach_ledge", reach),
                         [(.95, "jump_takeoff"), (1.30, "ledge_grab"), (3.48, "mantle"),
                          (3.84, "land"), (4.20, "step")])
        self.assertEqual(authored_events("camp_sit", [(.72, "hands_plant"), (1.05, "hips_land")]),
                         [(1.05, "perch_sit")])
        self.assertEqual(authored_events("walk", [(.54, "heel_f"), (.86, "heel_n")]),
                         [(.54, "step"), (.86, "step")])
        self.assertEqual(authored_events("unknown", reach), [])

    def test_sender_ignores_bad_speed_and_only_stops_once(self):
        sender = Foley()
        with patch.object(sender, "_post", return_value=True) as post:
            sender.emit("roll_start", speed=float("nan"))
            post.assert_not_called()
            sender.emit("roll_start", speed=.5)
            sender.stop()
            sender.stop()
            self.assertEqual([call.args for call in post.call_args_list],
                             [("roll_start", "0.500"), ("stop",)])

    def test_file_selector_and_wheel_speed(self):
        takes = foley.Takes(seed=21)
        paths = [takes.sample("jump")[0] for _ in range(30)]
        self.assertEqual(len(set(paths)), 3)
        self.assertTrue(all(a != b for a, b in zip(paths, paths[1:])))
        for path in paths:
            with wave.open(str(path), "rb") as asset:
                self.assertEqual((asset.getnchannels(), asset.getsampwidth(), asset.getframerate()), (1, 2, 24000))
        wheel = foley.Wheel(foley.BANK / "board-roll-2.wav", .20)
        first = wheel.render(480)
        self.assertEqual(len(first), 960)
        wheel.target = 1.
        second = wheel.render(480)
        self.assertNotEqual(first, second)
        self.assertLess(.20, wheel.speed)
        self.assertLess(wheel.speed, 1)

    def test_daemon_bursts_and_quiet_states(self):
        watcher = Watcher.__new__(Watcher)
        watcher.locked = False
        watcher.directory = Path.cwd()
        watcher.foley_cooldown = 0
        watcher.player = None
        watcher.wheel = None
        watcher.settings = SimpleNamespace(data=foley.DEFAULTS | {
            "pack": "glass", "volume": 20, "bruddy-level": "gentle"})
        watcher.foley_cue = None
        watcher.start_foley = Mock()
        watcher.cancel = Mock()
        with (patch("daemon.dnd_clear", return_value=True) as dnd,
              patch("daemon.inhibited", return_value=False) as inhibited,
              patch("daemon.foley.game_active", return_value=False) as game):
            def emit(name="land", parameter="floor", stale=0):
                watcher.bruddy_event(str(time.monotonic()-stale), name, parameter)

            emit(stale=.25)
            watcher.start_foley.assert_not_called()
            for _ in range(100):
                emit()
            watcher.start_foley.assert_called_once_with("land-soft", 20 * foley.LEVELS["gentle"], None, beat=None)
            self.assertEqual(dnd.call_count, 1)

            watcher.foley_cooldown = 0
            watcher.start_foley.reset_mock()
            for patcher, field, value in ((watcher, "locked", True),
                                          (watcher, "locked", None),
                                          (watcher, "player", object())):
                with patch.object(patcher, field, value):
                    emit()
            for key, value in (("pack", "off"), ("volume", 0), ("bruddy-level", "off"),
                               ("bruddy-moves", False)):
                with patch.dict(watcher.settings.data, {key: value}):
                    emit()
            for predicate, value in ((dnd, None), (dnd, False), (inhibited, True), (game, True)):
                original = predicate.return_value
                try:
                    predicate.return_value = value
                    emit()
                finally:
                    predicate.return_value = original
            watcher.start_foley.assert_not_called()
            watcher.foley_cue = "board-roll"
            watcher.wheel = foley.Wheel(foley.BANK / "board-roll-2.wav", .1)
            emit("roll_update", ".6")
            self.assertEqual(watcher.wheel.target, .6)
            emit("stop", stale=1)
            watcher.cancel.assert_called_once()

    def test_float_is_a_lift_then_a_bed_that_follows_its_beats(self):
        watcher = Watcher.__new__(Watcher)
        watcher.locked = False
        watcher.directory = Path.cwd()
        watcher.foley_cooldown = 0
        watcher.player = None
        watcher.wheel = None
        watcher.wheel_due = 0
        watcher.settings = SimpleNamespace(data=foley.DEFAULTS | {
            "pack": "glass", "volume": 20, "bruddy-level": "clear"})
        watcher.foley_cue = None
        watcher.start_foley = Mock()
        watcher.cancel = Mock()
        with (patch("daemon.dnd_clear", return_value=True), patch("daemon.inhibited", return_value=False),
              patch("daemon.foley.game_active", return_value=False)):
            def emit(name):
                watcher.bruddy_event(str(time.monotonic()), name, "")

            for beat in ("float_swell", "float_stop"):
                emit(beat)
            watcher.start_foley.assert_not_called()
            emit("float_start")
            watcher.start_foley.assert_called_once_with("float", 20., None, beat=None)
            # The lift is still sounding when the cruise beat hands over to the bed.
            watcher.player, watcher.foley_cue = object(), "float"
            emit("float_continue")
            watcher.cancel.assert_called_once()
            watcher.start_foley.assert_called_with("float-bed", 20., None, beat="cruise")
            bed = foley.Drift(foley.BANK / "float-bed-1.wav")
            watcher.wheel, watcher.foley_cue = bed, "float-bed"
            watcher.start_foley.reset_mock()
            emit("float_swell")
            self.assertEqual(bed.bump, 1)
            self.assertGreater(watcher.wheel_due, time.monotonic() + foley.DRIFT_LEASE - .1)
            emit("roll_update")
            emit("float_stop")
            self.assertEqual(bed.target, 0)
            watcher.start_foley.assert_not_called()
            # A bed nobody stopped lets itself go when its lease runs out.
            bed.mark("cruise")
            watcher.wheel_due = 0
            self.assertTrue(watcher.check_foley())
            self.assertEqual(bed.target, 0)
            watcher.cancel.assert_called_once()

    def test_live_stream_queues_under_a_tenth_of_a_second_and_a_hard_stop_kills_the_player(self):
        import fcntl
        import os
        watcher = Watcher.__new__(Watcher)
        watcher.directory = Path.cwd()
        watcher.takes = foley.Takes(seed=3)
        watcher.player = watcher.wheel = watcher.wheel_fd = watcher.wheel_writer = None
        watcher.foley_policy = watcher.watchdog = watcher.foley_cue = None
        launcher = Mock()
        launcher.spawnv.return_value = player = Mock()
        with (patch("daemon.Gio.SubprocessLauncher.new", return_value=launcher),
              patch("daemon.GLibUnix.fd_add_full", return_value=11),
              patch("daemon.GLib.timeout_add", return_value=12), patch("daemon.GLib.source_remove")):
            for cue, speed, beat in (("float-bed", None, "cruise"), ("board-roll", .5, None)):
                watcher.start_foley(cue, 20., speed, beat=beat)
                # The pipe is the only queue ahead of the ear. 24 kHz s16 is 48000 bytes a second.
                capacity = fcntl.fcntl(watcher.wheel_fd, fcntl.F_GETPIPE_SZ)
                self.assertLessEqual(capacity / 48000, .10, cue)
                self.assertIn("--latency=8ms", launcher.spawnv.call_args.args[0])
                # Hide, game, mute and teardown cut the player. They never wait for it to drain.
                watcher.cancel()
                player.force_exit.assert_called_once()
                player.reset_mock()
                self.assertIsNone(watcher.wheel_fd)

    def test_faded_bed_closes_its_stream_and_arms_the_watchdog(self):
        import os
        watcher = Watcher.__new__(Watcher)
        watcher.wheel = foley.Drift(foley.BANK / "float-bed-3.wav")
        read_fd, watcher.wheel_fd = os.pipe()
        watcher.wheel_writer, watcher.player, watcher.cancel = 7, object(), Mock()
        watcher.wheel.mark("stop")
        received = b""
        with patch("daemon.GLib.timeout_add", return_value=41) as timer:
            for _ in range(200):
                more = watcher.fill_wheel(None, None)
                received += os.read(read_fd, 4096)
                if not more:
                    break
        self.assertFalse(more)
        self.assertIsNone(watcher.wheel_fd)
        self.assertIsNone(watcher.wheel_writer)
        self.assertEqual(os.read(read_fd, 4096), b"")  # end of stream reaches the player
        os.close(read_fd)
        self.assertEqual(len(received) % 960, 0)
        self.assertLess(len(received), 2 * 24000)  # gone within half a second
        timer.assert_called_once_with(1500, watcher.player_timeout, watcher.player)
        self.assertEqual(watcher.watchdog, 41)
        watcher.cancel.assert_not_called()

    def test_float_bed_swells_then_fades_to_silence(self):
        def level(pcm):
            samples = memoryview(pcm).cast("h")
            return (sum(x*x for x in samples) / len(samples)) ** .5

        bed, steady = (foley.Drift(foley.BANK / "float-bed-2.wav") for _ in range(2))
        for drift in (bed, steady):
            drift.render(12000)
        bed.mark("swell")
        for drift in (bed, steady):
            drift.render(2400)
        # The same stretch of air, with and without the bob crest.
        self.assertGreater(level(bed.render(4800)), level(steady.render(4800)) * 1.3)
        bed.mark("hover")
        for drift in (bed, steady):
            drift.render(36000)
        self.assertLess(level(bed.render(12000)), level(steady.render(12000)) * .8)
        bed.mark("stop")
        self.assertFalse(bed.done)
        tail = bed.render(12000)
        self.assertTrue(bed.done)
        self.assertLessEqual(max(map(abs, memoryview(tail).cast("h")[-240:])), 1)


if __name__ == "__main__":
    unittest.main()
