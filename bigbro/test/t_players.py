"""tools/testguard run python3 -IB bigbro/test/t_players.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import players


class Players(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.values = dict(PlaybackStatus="Playing", Position=12_000_000, CanPlay=True, CanPause=True, CanControl=True,
                           Metadata={"mpris:trackid": dict(data="/track/111"), "mpris:length": dict(data=250_000_000),
                                     "xesam:title": dict(data="a personal title"), "xesam:url": dict(data="file:///private")})
        self.owner = ":1.20"
        scope = patch.object(players, "call", self.call)
        scope.start()
        self.addCleanup(scope.stop)

    def call(self, destination, path, interface, method, *args):
        if method == "ListNames":
            return ["org.mpris.MediaPlayer2.music", "org.mpris.MediaPlayer2.alias", "local.unrelated.service"]
        if method == "GetNameOwner":
            return self.owner
        if destination != self.owner:
            raise players.Unavailable
        if method == "Get":
            return {"data": "Music"}
        if method == "GetAll":
            return {k: dict(data=v) for k, v in self.values.items()}
        self.assertEqual(interface, players.PLAYER)
        self.assertEqual(path, players.PATH)
        self.calls.append((destination, method))
        self.values["PlaybackStatus"] = dict(Pause="Paused", Play="Playing")[method]

    def test_exact_player_and_readback_without_personal_metadata(self):
        only, = players.playing()
        self.assertEqual(only.remaining, 4)
        self.assertNotIn("private", repr(only))
        self.assertNotIn("personal", repr(only))
        self.assertNotIn("/track", repr(only))
        self.values["Position"] += 2_000_000
        paused = players.apply(only)
        self.assertFalse(paused.playing)
        self.assertTrue(players.apply(paused).playing)
        self.assertEqual(self.calls, [(self.owner, "Pause"), (self.owner, "Play")])

    def test_manual_pause_seek_or_track_change_wins(self):
        only, = players.playing()
        self.values["PlaybackStatus"] = "Paused"
        self.assertIsNone(players.apply(only))
        self.assertFalse(self.calls)
        self.values["PlaybackStatus"] = "Playing"
        paused = players.apply(only)
        self.values["Position"] += 2_000_000
        self.assertIsNone(players.apply(paused))
        self.values["Position"] -= 2_000_000
        self.values["Metadata"]["mpris:trackid"]["data"] = "/track/112"
        self.assertIsNone(players.apply(paused))
        self.assertEqual(self.calls, [(self.owner, "Pause")])
        self.owner = ":1.35"
        with self.assertRaises(players.Unavailable):
            players.apply(paused)
        self.assertEqual(len(self.calls), 1)

    def test_no_pause_for_uncontrollable_unknown_or_ambiguous_playback(self):
        for field, value in (("CanPlay", False), ("CanPause", False), ("CanControl", 1), ("Metadata", {}),
                             ("PlaybackStatus", "Stopped"), ("Position", -1)):
            with patch.dict(self.values, {field: value}):
                self.assertFalse(players.playing())
        for key in (None, "org.mpris.MediaPlayer2.music", ":1.2; other", "--user"):
            with self.assertRaises(players.Unavailable):
                players.inspect(key)
        self.assertFalse(self.calls)


class PrivateBus(unittest.TestCase):
    def test_player_ignoring_pause_never_counts_as_success(self):
        # A private bus, including for the real busctl client. The Top Shelf
        # fixture acknowledges Pause but deliberately keeps reporting Playing.
        check = subprocess.run(["dbus-run-session", "--", sys.executable, "-IB", __file__, "--probe"],
                               timeout=10, capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stderr)


def probe():
    assert os.getenv("HYPRBRO_TEST_SANDBOX") and os.getenv("DBUS_SESSION_BUS_ADDRESS", "").startswith("unix:")
    fixture = Path(__file__).resolve().parents[2] / "topshelf/test/fake-mpris.py"
    with subprocess.Popen([sys.executable, "-IB", fixture]) as player:
        try:
            for _ in range(24):
                found = players.playing()
                if found:
                    break
                time.sleep(.05)
            item, = found
            assert item.app == "Spotify" and item.remaining in (3, 4)
            try:
                players.apply(item)
            except players.Unavailable:
                pass
            else:
                raise AssertionError("the player kept playing")
            player.send_signal(signal.SIGUSR1)
            time.sleep(.15)
            assert players.apply(item) is None
        finally:
            player.terminate()


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        probe()
    else:
        unittest.main()
