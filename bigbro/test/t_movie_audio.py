"""tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_movie_audio.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "bigbro/test"), str(ROOT / "mixer/test")]
import graph
import session
import changeset
import mixer
import playback
import players
import routines
import sound
import t_routines
import t_sound
import words as w


class MovieAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = graph.Graph()
        cls.addClassCleanup(cls.graph.close)
        cls.graph.start()
        for app, rec in (("VLC", False), ("Spotify", False), ("Discord", True)):
            player = graph.Player(app, record=rec)
            cls.addClassCleanup(player.stop)
        cls.graph.wait(lambda: len([s for s in mixer.read_state()["streams"] if s["effective"]]) == 3,
                       "three linked private streams")

    def setUp(self):
        t_routines.owners(self)
        self.addCleanup(self.clean)
        self.session = session.Session()
        self.addCleanup(self.session.jobs.clear)
        self.session.receive(dict(type="open"))
        self.media = [players.Player(":1.8", "VLC media player", "b" * 64, True, 350, 98),
                      players.Player(":1.9", "Spotify", "c" * 64, True, 420, 6)]
        mock = patch.object(players, "playing", return_value=self.media)
        mock.start()
        self.addCleanup(mock.stop)
        mixer.op_app_level(mixer.read_state(), "VLC", 81)

    def clean(self):
        with mixer.route_lock():
            mixer.op_back()
        changeset.path().unlink(missing_ok=True)

    def ask(self, text):
        return self.session.receive(dict(type="ask", text=text))["view"]

    def click(self, reply, label):
        key = next(c["id"] for c in reply["choices"] if label in c["text"])
        return self.session.receive(dict(type="choose", id=key))["view"]

    def level(self):
        st = mixer.read_state()
        return sound.snapshot(st, mixer.find_app(st["apps"], "VLC", mixer.PLAYBACK)).level

    def route(self):
        return playback.inspect(mixer.read_state(), "VLC")

    def question(self):
        q = self.ask("We’re watching a movie.")
        self.assertEqual(q["title"], w.SET_WHICH_SOUND.format(app="VLC"), q)
        self.assertEqual({c["text"] for c in q["choices"]}, {"Laptop Speakers", "Arctis Headset", w.SET_LEAVE_SOUND})
        self.assertFalse(self.zone.writes or self.switch.writes)
        return q

    def test_one_destination_question_only_the_film_moves_then_everything_returns(self):
        before = t_sound.levels()
        question = self.question()
        started = int(time.time())
        done = self.click(question, "Arctis")
        finished = int(time.time())
        self.assertEqual(done["kind"], "result", done)
        self.assertEqual([r["state"] for r in done["checklist"]], ["done"] * 6, done)
        # The shared clock starts on the choice, before the audio links settle.
        self.assertLessEqual(started, done["deadline"] - 105 * 60)
        self.assertLessEqual(done["deadline"] - 105 * 60, finished)
        self.assertEqual(done["deadline"], self.switch.state.until)
        self.assertEqual(done["deadline"], self.lamp.panel["until"])
        self.assertEqual(self.route().current.label, "Arctis Headset")
        self.assertAlmostEqual(self.route().deadline, done["deadline"], delta=2)
        self.assertEqual(self.level(), 55)
        current = t_sound.levels()
        for key, value in before.items():
            if not isinstance(key, tuple) or key[0] != "VLC":
                self.assertEqual(current[key], value)
        self.assertEqual(done["choices"][0]["text"], "Pause Spotify")
        self.assertNotIn("Pause VLC", done["written"])
        record = changeset.saved()
        self.assertEqual(set(record.proofs), set(changeset.KEYS[:6]))
        self.assertNotIn("Arctis", changeset.path().read_text())
        self.assertNotIn("VLC", changeset.path().read_text())
        self.assertIn("return-level " + record.token, Path(os.environ["MIXER_STUB_LOG"]).read_text())
        self.assertIn("Arctis Headset", self.ask("Show my checklist")["written"])
        self.assertEqual(self.ask("Put it back")["title"], w.SET_RETURNED)
        self.assertTrue(self.route().follows)
        self.assertEqual(t_sound.levels(), before)
        self.assertIsNone(changeset.saved())

    def test_later_volume_wins_without_abandoning_route(self):
        self.question()
        self.ask("Through my headphones, please.")
        self.assertEqual(self.route().current.label, "Arctis Headset")
        self.assertEqual(self.level(), 55)
        mixer.op_app_level(mixer.read_state(), "VLC", 37)
        back = self.ask("put the room back")
        self.assertEqual(self.level(), 37)
        self.assertTrue(self.route().follows)
        self.assertIn(w.SET_KEPT, back["written"])

    def test_no_timer_means_no_loud_move(self):
        q = self.question()
        with patch.dict(os.environ, MIXER_SYSTEMD_RUN="/usr/bin/false"):
            reply = self.click(q, "Arctis")
        self.assertEqual([r["state"] for r in reply["checklist"]][-2:], ["failed", "failed"])
        self.assertEqual([r["value"] for r in reply["checklist"]][-2:], [w.SET_REFUSED] * 2)
        self.assertEqual(self.level(), 81)
        self.assertTrue(self.route().follows)
        self.assertTrue(self.switch.state.on)
        self.assertNotIn("sound.set", changeset.saved().proofs)
        self.click(reply, w.PUT_BACK)

    def test_return_at_deadline_after_close_never_before_or_for_an_old_token(self):
        done = self.click(self.question(), "Laptop")
        self.assertEqual(self.level(), 55, done)
        record = changeset.saved()
        self.session.receive(dict(type="fold"))
        self.assertEqual(changeset.expire_level(record.token), 0)
        self.assertEqual(self.level(), 55)
        replace(record, until=int(time.time()) - 1).save()
        self.assertEqual(changeset.expire_level("a" * 24), 0)
        self.assertEqual(self.level(), 55)
        subprocess.run([sys.executable, "-ISB", str(ROOT / "bigbro/session.py"), "return-level", record.token],
                       check=True, timeout=15)
        self.assertEqual(self.level(), 81)
        self.assertNotIn("sound.set", changeset.saved().proofs)
        mixer.op_app_level(mixer.read_state(), "VLC", 55)
        self.assertEqual(changeset.expire_level(record.token), 0)
        self.assertEqual(self.level(), 55)

    def test_soft_film_stays_soft(self):
        mixer.op_app_level(mixer.read_state(), "VLC", 21)
        view = self.click(self.question(), "Arctis")
        self.assertEqual(self.level(), 21)
        self.assertNotIn("sound.set", changeset.saved().proofs)
        self.click(view, w.PUT_BACK)
        self.assertEqual(self.level(), 21)

    def test_player_quits_before_the_timer_returns_its_remembered_level(self):
        app = graph.Player("mpv")
        self.addCleanup(app.stop)
        self.graph.wait(lambda: playback.inspect(mixer.read_state(), "mpv"), "the other film")
        mixer.op_app_level(mixer.read_state(), "mpv", 79)
        question = self.ask("Movie night for 2 hours")
        self.assertEqual(question["title"], w.SET_WHICH_FILM)
        done = self.click(question, "mpv")
        key = playback.inspect(mixer.read_state(), "mpv").key
        self.assertEqual(mixer.memory_of(key)["level"], 55, done)
        self.assertEqual(self.level(), 81)
        app.stop()
        self.graph.wait(lambda: not any(s["app"] == "mpv" for s in mixer.read_state()["streams"]), "film stopped")
        result = self.click(done, w.PUT_BACK)
        self.assertEqual(mixer.memory_of(key)["level"], 79, result)
        self.assertEqual(self.level(), 81)

    def test_play_after_setup_adds_only_sound_to_the_same_return(self):
        with patch.object(routines, "films", return_value=[]):
            initial = self.ask("We’re watching a movie for 2 hours")
        self.assertIn(w.SET_PLAY_FIRST, initial["written"])
        older = changeset.saved()
        question = self.click(initial, w.SET_AUDIO_CHECK)
        self.assertNotIn("review", question)
        self.assertEqual(self.level(), 81)
        done = self.click(question, "Arctis")
        self.assertEqual(older.until, done["deadline"])
        self.assertEqual(older.token, changeset.saved().token)
        self.assertEqual(self.level(), 55)
        self.assertEqual(self.route().current.label, "Arctis Headset")
        self.assertEqual(len(done["checklist"]), 6)
        for writes in (self.zone.writes, self.switch.writes, self.color.log, self.lamp.writes):
            self.assertEqual(len(writes), 1)
        self.click(done, w.PUT_BACK)
        self.assertFalse(self.switch.state.on or self.zone.timer["user_s"])
        self.assertTrue(self.route().follows)
        self.assertEqual(self.level(), 81)

    def test_leave_sound_alone_keeps_the_film_at_its_current_level(self):
        done = self.click(self.question(), w.SET_LEAVE_SOUND)
        self.assertIn(w.SET_NO_MOVE, done["written"])
        self.assertNotIn(w.SET_PLAY_FIRST, done["written"])
        self.assertEqual(self.level(), 81)
        self.assertTrue(self.route().follows)
        self.assertEqual(len(self.switch.writes), 1)
        self.click(done, w.PUT_BACK)

    def test_only_an_unqualified_output_is_a_choice(self):
        for words in ("Don’t use my headphones", "Are the headphones connected?", "My headphones are broken",
                      "Headphones and quiet the notices", "The headset or the speakers", "Never use my headphones"):
            self.question()
            self.ask(words)
            self.assertTrue(self.route().follows)
            self.assertEqual(self.level(), 81)
            self.assertFalse(self.lamp.writes or self.switch.writes or self.zone.writes)
            self.assertIsNone(changeset.saved())

    def test_volume_raised_manually_before_the_move_keeps_it_off_headphones(self):
        mixer.op_app_level(mixer.read_state(), "VLC", 28)
        q = self.question()
        mixer.op_app_level(mixer.read_state(), "VLC", 94)
        done = self.click(q, "Arctis")
        self.assertEqual(done["checklist"][-2]["state"], "kept")
        self.assertEqual(done["checklist"][-1]["state"], "failed")
        self.assertEqual(self.level(), 94)
        self.assertTrue(self.route().follows)
        self.click(done, w.PUT_BACK)
        self.assertEqual(self.level(), 94)

    def test_muted_app_and_call_streams_never_move(self):
        st = mixer.read_state()
        app = mixer.find_app(st["apps"], "VLC", mixer.PLAYBACK)
        stream = app["streams"][0]
        stream["mute"] = True
        with patch.object(mixer, "read_state", return_value=st):
            done = self.ask("movie night for 2 hours")
        self.assertIn(w.SET_MOVIE_MUTED, done["written"])
        self.click(done, w.PUT_BACK)
        stream["mute"] = False
        st["_graph"].nodes[stream["id"]]["info"]["props"]["media.role"] = "Communication"
        self.assertFalse(routines.films(st, self.media))


if __name__ == "__main__":
    unittest.main()
