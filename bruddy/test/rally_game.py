"""Run with tools/testguard run python3 -IB bruddy/test/rally_game.py."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from itertools import permutations
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"bruddy/src"), str(ROOT/"lingo/lib")]
import bruddy_settings
from lingo import catalog, grammar
from rally import BACK, FLOOR, G, HALF, HOME, KICKS, LANES, OUT, PADDLE, RADIUS, UNIT, Rally, arc, foot
from rally_window import Gdk, Gio, GLib, Window, appearance, blocked


class Game(unittest.TestCase):
    def test_every_kick_and_stall_meets_the_shoe(self):
        for lanes in permutations(LANES):
            game = Rally()
            game.start()
            game.lanes = lanes
            game.tick(KICKS[0])
            for i in range(4):
                self.assertEqual(game.ball(), foot(KICKS[i]))
                v = game.joints()
                ankle = 32 + (i % 2)*20
                x, y = game.ball()
                self.assertAlmostEqual(x-HOME, (v[ankle]+6.4)*UNIT, places=4)
                self.assertAlmostEqual(FLOOR-y, (v[ankle+1]+15)*UNIT, places=4)
                if i == 3:
                    break
                game.move(lanes[i]+HALF)
                game.tick(OUT[i])
                self.assertEqual(game.phase, "back")
                self.assertEqual(game.ball(), (lanes[i], PADDLE-RADIUS))
                game.tick(BACK)
            self.assertEqual(game.phase, "stall")
            game.tick(.13)
            self.assertAlmostEqual(FLOOR-game.ball()[1], (game.joints()[53]+15)*UNIT, places=4)
            game.tick(.52)
            self.assertEqual(game.joints()[72], 3)  # wink
            game.tick(1)
            self.assertFalse(game.running)
            self.assertEqual((game.phase, game.score), ("won", 3))
            game.start()
            self.assertEqual((game.phase, game.score, game.paddle), ("serve", 0, None))

    def test_flight_and_wide_miss(self):
        a, b = foot(KICKS[0]), (LANES[2], PADDLE-RADIUS)
        samples = [arc(a, b, t, OUT[0]) for t in (.4, .5, .6)]
        for axis, acceleration in enumerate((0, G)):
            p, q, r = [pt[axis] for pt in samples]
            self.assertAlmostEqual((p-2*q+r)/.01, acceleration)
        game = Rally()
        game.start()
        game.lanes = LANES[::-1]
        game.move(game.target-HALF-1)
        game.tick(KICKS[0]+OUT[0]+.01)
        self.assertEqual(game.phase, "drop")
        game.move(game.target)  # arriving after impact cannot rescue it
        for _ in range(180):
            game.tick(.01)
            self.assertLessEqual(game.ball()[1], FLOOR-RADIUS+.0001)
        self.assertAlmostEqual(game.ball()[1], FLOOR-RADIUS)
        self.assertEqual((game.phase, game.score), ("miss", 0))
        self.assertFalse(game.running)
        game.start()
        game.move(game.target)
        game.move(None)
        game.tick(5)
        self.assertEqual(game.phase, "miss")

    def test_calm_is_untimed_and_needs_three_distinct_placements(self):
        game = Rally(True)
        game.move(330)
        self.assertFalse(game.live)
        game.start()
        game.lanes = LANES
        for i in range(3):
            self.assertFalse(game.running)
            game.tick(100)
            self.assertEqual(game.ball(), (LANES[i], PADDLE-RADIUS))
            game.step(1)
            game.move(LANES[i])
            self.assertEqual(game.score, i+1)
        self.assertEqual(game.phase, "won")
        self.assertEqual(game.joints()[72], 1)

    def test_focus_loss_cancels_and_never_autostarts(self):
        window = Window.__new__(Window)
        window.area = Mock()
        window.window = Mock()
        window.game = Rally()
        window.game.start()
        window.clock = 9
        window.window.is_active.return_value = False
        window.focus()
        window.area.remove_tick_callback.assert_called_once_with(9)
        window.window.is_active.return_value = True
        window.focus()
        self.assertFalse(window.game.live)

    def test_session_and_personal_motion_policy(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", XDG_RUNTIME_DIR=tmp, HYPRBRO_MOTION="full"):
            root = Path(tmp)
            (root/"hyprbro").mkdir()
            lock = root/"hyprbro/bouncer.sock"
            self.assertFalse(blocked(root))
            lock.touch()
            self.assertTrue(blocked(root))
            lock.unlink()
            decision = root/"send-desktop.json"
            for data in ({"game": True, "mode": "auto"}, {"level": "locked-in"}):
                decision.write_text(json.dumps(data))
                self.assertTrue(blocked(root))
            decision.unlink()
            with patch.dict("os.environ", HYPRBRO_DECK=str(root/"deck.json")):
                (root/"deck.json").write_text('{"name":"business","animations":{"preset":"calm"}}')
                (root/"bruddy.json").write_text('{"head":"match","enabled":"off"}')
                self.assertEqual(appearance(root, root)[1][1:6], ("business", False, 50, True, "tie"))
                (root/"deck.json").unlink()
                (root/"bruddy.json").write_text('{"motion":"reduced"}')
                self.assertTrue(appearance(root, root)[1][4])
                (root/"bruddy.json").unlink()
                with patch.dict("os.environ", HYPRBRO_MOTION="less"):
                    self.assertTrue(appearance(root, root)[1][4])

    def test_lock_notification_and_escape_close_the_window(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", XDG_RUNTIME_DIR=tmp):
            window = Window.__new__(Window)
            window.config = window.state = Path(tmp)
            window.game = Rally()
            window.game.start()
            window.window = Mock()
            lock = Path(tmp)/"hyprbro/bouncer.sock"
            lock.parent.mkdir()
            monitor = Gio.File.new_for_path(str(lock)).monitor_file(Gio.FileMonitorFlags.NONE, None)
            monitor.connect("changed", window.changed)
            loop = GLib.MainLoop()
            window.window.destroy.side_effect = loop.quit
            timer = GLib.timeout_add(1200, loop.quit)
            try:
                lock.touch()
                loop.run()
                self.assertTrue(window.window.destroy.called)
                GLib.source_remove(timer)
            finally:
                monitor.cancel()
            window.window.destroy.reset_mock()
            window.key(window.window, Mock(keyval=Gdk.KEY_Escape))
            window.window.destroy.assert_called_once()

    def test_window_launch_does_not_enable_the_pet_or_send_a_desktop_action(self):
        with TemporaryDirectory() as tmp, patch.object(sys, "argv", ["desktop-pet", "rally"]), \
                patch.dict(os.environ, HYPRBRO_CONFIG=tmp, HYPRBRO_STATE=tmp, XDG_RUNTIME_DIR=tmp,
                           WAYLAND_DISPLAY="private", HYPRBRO_NO_LIVE="0", HYPRBRO_DRY_RUN="0"), \
                patch("bruddy_settings.subprocess.Popen") as start:
            reader, writer = os.pipe()
            with os.fdopen(reader) as ready, os.fdopen(writer, "w") as reply:
                print("ready", file=reply, flush=True)
                start.return_value.stdout = ready
                bruddy_settings.main()
            start.assert_called_once()
            self.assertEqual(Path(start.call_args.args[0][-1]).name, "rally_window.py")
            self.assertTrue(start.call_args.kwargs["start_new_session"])
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_both_invitations_and_the_studio_action(self):
        cat = catalog.load(use_cache=False)
        pet = bruddy_settings.DESKTOP_PET
        for words, action in [(f"play hacky sack with {pet}", "rally"), (f"play with {pet}", "rally"),
                              (f"ask {pet} to play hacky sack", "sack"), (f"{pet} hacky sack", "sack")]:
            matches, status = grammar.resolve(words, cat, fuzzy=False)
            self.assertEqual(status, "ok", words)
            self.assertEqual(matches[0].argv, ["desktop-pet", action])
        page = json.loads((ROOT/"bruddy/customize/bruddy.json").read_text())
        self.assertIn("rally", page["one_page"]["groups"][0]["controls"])
        option = next(o for s in page["sections"] for o in s["options"] if o["key"] == "rally")
        self.assertEqual(option["argv"], ["bro", "desktop-pet", "rally"])
        self.assertEqual(bruddy_settings.build_parser().parse_args(["rally"]).action, "rally")


if __name__ == "__main__":
    unittest.main()
