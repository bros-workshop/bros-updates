import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import select
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "mixer/test")]
os.environ["HYPRBRO_ROOT"] = str(ROOT)
import speaker
import voice_setting
from waiting import BANK, CLIPS, LINES, Chooser, Cue, intent

by_id = {line["id"]: line for line in LINES}
TURN = {"turn-over"}


class Waiting(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.c = Chooser(lambda: self.now)
        self.c.begin("What is using memory?")

    def at(self, seconds, *facts, **kwargs):
        self.now = seconds
        return self.c.tick(TURN.union(facts), **kwargs)

    def test_manifest(self):
        self.assertEqual(by_id.keys(), CLIPS.keys())
        for key, clip in CLIPS.items():
            self.assertEqual(clip["file"], key + ".opus")
            self.assertIn(b"OpusHead", (BANK / clip["file"]).read_bytes()[:80])
            self.assertTrue(0 <= min(clip["loudness"]) < max(clip["loudness"]) <= 1)
            self.assertAlmostEqual(len(clip["loudness"]) / 25, clip["seconds"], delta=.04)

    def test_intent_and_rotation(self):
        for words, tone in [("Could you disconnect my controller?", "command"),
                            ("Open Steam?", "command"), ("How much battery.", "question"),
                            ("Controller?", "neutral"), ("I’m scared", "worried"),
                            ("My sound doesn’t work!", "worried")]:
            self.assertEqual(intent(words), tone)
        bank = {l["id"] for l in LINES if l["when"] == "command"}
        played = []
        for i in range(len(bank)+1):
            self.c.begin("Turn it down")
            cue = self.at(self.now + .5)
            self.assertLess(cue.start - self.c.start, 1)
            played.append(cue.id)
        self.assertEqual(set(played[:-1]), bank)
        self.assertEqual(played[0], played[-1])
        self.assertEqual(CLIPS[played[0]]["seconds"], min(CLIPS[k]["seconds"] for k in bank))

    def test_quiet_place_is_silent_even_before_the_review(self):
        for words in ("I’m at a funeral", "at a wake", "I'm in church", "In the library",
                      "I’m in a meeting", "The baby’s asleep", "Our baby just fell asleep",
                      "Shh, the baby is sleeping", "Help, I’m in a meeting and my laptop is loud"):
            self.c.begin(words)
            for delay, fact in ((.4, "loading"), (3, "check:sound"), (9, "thinking"), (1, "failed:stalled")):
                self.assertIsNone(self.at(self.now + delay, fact, play=lambda _: self.fail(words)))
        self.c.begin("What’s using my battery?")
        self.assertIsNotNone(self.at(self.now + .4))

    def test_quiet_hold_blocks_later_requests_until_the_shell_releases_it(self):
        with patch.object(voice_setting, "enabled", return_value=True), \
             patch.object(speaker.boombox, "inhibited", return_value=False), \
             patch.object(speaker.boombox, "load", return_value={"pack": "glass", "volume": 45}), \
             patch.object(speaker.desktop, "compositor", return_value=Path.home()), \
             patch.object(speaker.desktop, "dnd_clear", side_effect=[False, None, True]), \
             patch("subprocess.Popen") as launch:
            player = speaker.Player(lambda _: None)
            cue = Cue("heard-command-01", 0, "")
            self.assertFalse(player.play(cue))
            self.assertFalse(player.play(cue))
            launch.assert_not_called()
            self.assertTrue(player.play(cue))

    def test_cancel(self):
        self.assertIsNone(self.at(.2))
        self.assertIsNone(self.at(.349, "answer"))
        self.assertIsNone(self.at(.4))
        self.c.begin("Set dark mode")
        self.assertIsNone(self.at(.55, "done:dark-on"))
        self.c.begin("Why?")
        self.assertIsNone(self.at(1, busy=True))
        self.c.cancel()
        self.assertIsNone(self.at(9, "thinking"))
        self.c.begin("Why?")
        self.assertIsNone(self.at(10.1))
        self.assertIsNone(self.at(17, "answer", "thinking"))

    def test_current_facts(self):
        self.assertIsNone(self.c.tick(set()))
        self.assertTrue(self.at(.4).id.startswith("heard-question"))
        self.assertIsNone(self.at(2, "loading", "check:wifi"))
        self.assertIsNone(self.at(4))
        self.assertTrue(self.at(5, "check:sound").id.startswith("checking-sound"))
        self.assertIsNone(self.at(10, "check:sound"))
        self.assertIsNone(self.at(20))
        cue = self.at(21, "thinking", "found:sound-playing", "topic:sound", "problem")
        self.assertIn("found:sound-playing", cue.reason)
        self.assertTrue(self.at(30, "thinking", "failed:stalled").id.startswith("stuck"))
        self.assertIsNone(self.at(50, "thinking"))

    def test_room_between_lines(self):
        first = self.at(.4)
        end = .4 + CLIPS[first.id]["seconds"]
        self.assertIsNone(self.at(end + .79, "failed:stalled"))
        second = self.at(end + .81, "failed:stalled")
        self.assertTrue(second.id.startswith("stuck"))
        # A finished line keeps its room across requests. An interrupted one does not.
        end = self.now + CLIPS[second.id]["seconds"]
        self.now = end + .1
        self.c.begin("Open Steam")
        self.assertIsNone(self.at(end + .5))
        third = self.at(end + .81)
        self.now += CLIPS[third.id]["seconds"] / 2
        self.c.begin("Open Steam")
        self.assertIsNotNone(self.at(self.now + .4))

    def test_worry(self):
        self.c.begin("I lost my files!")
        played = []
        for i in range(901):
            facts = {"loading"} if i < 75 else {"thinking", "can-reply", "topic:sound", "problem"}
            cue = self.at(i/10, *facts)
            if cue:
                line = by_id[cue.id]
                self.assertNotEqual(line["mood"], "dry")
                self.assertTrue(set(line["needs"]) <= facts | TURN)
                if played:
                    prev, end = played[-1]
                    self.assertGreaterEqual(cue.start - end, 6 if "can-reply" in prev["needs"] else 2)
                played.append((line, cue.start + CLIPS[cue.id]["seconds"]))
        self.assertEqual(sum(l["kind"] == "waking" for l, _ in played), 1)
        self.assertEqual(sum("can-reply" in l["needs"] for l, _ in played), 1)
        self.assertEqual({l["when"] for l, _ in played if l["kind"] == "working"}, {"8s","20s","40s","70s"})

    def test_settings(self):
        import session
        voice_setting.save(None)
        self.assertFalse(voice_setting.enabled())
        s = session.Session()
        self.addCleanup(s.jobs.clear)
        def send(action, **kw):
            return s.receive(dict(type=action, **kw))["view"]
        send("open")
        menu = send("choose", id="settings")
        key = next(x["id"] for x in menu["choices"] if x["text"] == "Speak while I wait")
        choice = send("choose", id=key)["choices"][0]
        result = send("choose", id=choice["id"])
        self.assertTrue(voice_setting.enabled())
        self.assertEqual(result["command"], "bro set bigbro voice on")
        send("choose", id=next(x["id"] for x in result["choices"] if x["text"] == "Put back"))
        self.assertEqual(voice_setting.read(), {})
        review = send("ask", text="Let Big Bro speak while I wait")
        self.assertFalse(voice_setting.enabled())
        send("approve", review=review["review"])
        self.assertTrue(voice_setting.enabled())
        for args, expected in [("set bigbro voice on", True), ("set bigbro voice off", False),
                               ("reset bigbro voice", False)]:
            subprocess.run([ROOT / "bin/bro", *args.split()], check=True, timeout=8)
            self.assertIs(voice_setting.enabled(), expected)

    def test_player(self):
        levels = []
        player = speaker.Player(levels.append, lambda: self.now)
        cue = Cue("heard-command-01", 0, "")
        with patch.object(speaker, "volume", return_value=0), patch("subprocess.Popen") as launch:
            self.assertFalse(player.play(cue))
            launch.assert_not_called()
        with patch.object(speaker, "volume", return_value=50), patch("subprocess.Popen") as launch:
            launch.return_value.poll.return_value = None
            self.assertTrue(player.play(cue))
            self.assertFalse(player.play(cue))
            self.now = .081
            player.update()
            self.assertEqual(levels[-1], CLIPS[cue.id]["loudness"][2])
            player.stop()
            launch.return_value.kill.assert_called_once()
            self.assertEqual(levels[-1], 0)

    def test_job_announcements_use_confirmed_receipts_only(self):
        player = speaker.Player(lambda level: None)
        with patch.object(player, "play", return_value=True) as play:
            for state in ("waiting", "running", "stopped"):
                self.assertFalse(speaker.job_line(player, state))
            play.assert_not_called()
            for state, need in (("done", "done:change"), ("failed", "failed:unconfirmed")):
                self.assertTrue(speaker.job_line(player, state))
                self.assertIn(need, by_id[play.call_args.args[0].id]["needs"])

    @unittest.skipUnless(os.getenv("MIXER_JAIL"), "private PipeWire graph only")
    def test_virtual_output(self):
        import graph
        g = graph.Graph()
        player = speaker.Player(lambda level: None)
        self.addCleanup(g.close)
        self.addCleanup(player.stop)
        g.start()
        voice_setting.save(True)
        with patch.object(speaker.desktop, "compositor", return_value=Path.home()), \
             patch.object(speaker.desktop, "dnd_clear", return_value=False) as clear, \
             patch.object(speaker.boombox, "load", return_value={"pack":"glass", "volume":45}) as sound:
            cue = Cue("working-8s-01", 0, "")
            self.assertFalse(player.play(cue))
            clear.return_value = True
            sound.return_value["pack"] = "off"
            self.assertFalse(player.play(cue))
            sound.return_value["pack"] = "glass"
            self.assertTrue(player.play(cue))
            time.sleep(.25)
            self.assertIsNone(player.process.poll())
            self.assertTrue(any("pw-play" in name or "Boombox" in name for name in graph.node_names()), graph.node_names())
            start = time.monotonic()
            player.stop()
            elapsed = time.monotonic() - start
            print(f"Virtual output player stopped in {1000*elapsed:.2f} ms")
            self.assertLess(elapsed, .1)

        # Exercise input, dispatch, sound levels and cancellation together.
        # Only the desktop policy is replaced, since this jail has no shell.
        script = ("import sys; sys.path.insert(0, 'bigbro'); import speaker; "
                  "speaker.volume = lambda: 45; speaker.main()")
        with subprocess.Popen([sys.executable, "-IB", "-c", script], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as worker:
            def write(event):
                worker.stdin.write(json.dumps(event).encode() + b"\n")

            def level(timeout):
                self.assertTrue(select.select([worker.stdout], [], [], timeout)[0])
                return float(worker.stdout.readline())

            try:
                write({"begin": "Turn on dark mode"})
                write({"facts": ["answer"]})
                self.assertFalse(select.select([worker.stdout], [], [], .55)[0])
                for interrupt in ({"typing": True}, {"speaking": True}, {"facts": ["answer"]}):
                    start = time.monotonic()
                    write({"begin": "I’m worried about my files."})
                    while level(1) == 0:
                        self.assertLess(time.monotonic() - start, 1)
                    first = time.monotonic() - start
                    self.assertLess(first, 1)
                    start = time.monotonic()
                    write(interrupt)
                    while level(.1) != 0:
                        self.assertLess(time.monotonic() - start, .1)
                    elapsed = time.monotonic() - start
                    self.assertLess(elapsed, .1)
                    print(f"First level {first:.3f}s, {interrupt} to zero {elapsed:.3f}s")
            finally:
                worker.stdin.close()
                worker.wait(timeout=2)
            self.assertEqual(worker.returncode, 0)


if __name__ == "__main__":
    unittest.main()
