"""tools/testguard run python3 -IB bigbro/test/t_routines.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from dataclasses import replace
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import t_awake
import t_backlight
import t_battery
import t_quiet
import t_scene
import t_screen
from lingo import grammar
from notices import quiet
import awake
import backlight
import changeset
import playback
import players
import routines
import screen
import session
import words as w


def owners(test):
    """Only replace the desktop IPC. Exercise the same owner checks as single changes."""
    z = test.zone = t_awake.Awake()
    z.timer = dict(revision=7, ticket=0, user_s=0)
    z.data = dict(inhibit=z.timer, locked=False, saver_pid=0, screens_off=False)
    z.writes = []
    z.missing = z.lost = False
    z.before = z.after = None
    lamp = test.lamp = t_backlight.Backlight()
    lamp.panel = dict(maximum=937, minimum=188, raw=573, previous=0, until=0, ticket=0, revision=8)
    lamp.writes = []
    lamp.fail = ""
    lamp.after = None
    lamp.available = True
    color = test.color = t_scene.Scenes()
    color.log = []
    color.reject = color.offline = False
    color.after = lambda: None
    color.colors = t_screen.status(True)
    color.colors["override"]["revision"] = 22
    switch = test.switch = t_quiet.Switch()
    for mock in (patch.object(awake, "zone", z.zone), patch.dict(os.environ, HYPRBRO_NOCTALIA="fixture"),
                 patch.object(backlight.afterglow, "msg", lamp.service),
                 patch.object(screen.afterglow, "request", color.call), patch.object(quiet, "_call", switch)):
        mock.start()
        test.addCleanup(mock.stop)


class Routines(SessionCase):
    def setUp(self):
        super().setUp()
        private = Path.home() / "run"
        private.mkdir(mode=0o700)
        self.supply = Path.home() / "sys"
        self.players = []
        for mock in (patch.dict(os.environ, XDG_RUNTIME_DIR=str(private), LINGO_SYSFS=str(self.supply)),
                     patch.object(playback, "available", return_value=False),
                     patch.object(players, "playing", return_value=self.players)):
            mock.start()
            self.addCleanup(mock.stop)
        owners(self)
        self.progress = []
        self.s.routines.push = self.progress.append

    def untouched(self):
        self.assertFalse(self.zone.writes or self.lamp.writes or self.color.log or self.switch.writes)
        self.assertIsNone(changeset.saved())

    def restored(self):
        self.assertFalse(self.zone.timer["user_s"] or self.switch.state.on)
        self.assertEqual(self.lamp.panel["raw"], 573)
        self.assertEqual(self.color.colors["override"]["mode"], "none")
        self.assertIsNone(changeset.saved())

    def test_movie_one_question_visible_steps_same_end_one_put_back(self):
        question = self.ask("We're watching a movie.")
        self.assertEqual(question["title"], w.SET_LENGTH["movie"], question)
        self.assertEqual(len(question["body"].splitlines()), 2)
        self.assertEqual(len(question["choices"]), 3)
        self.untouched()
        done = self.ask("the second one")
        self.assertEqual(done["kind"], "result", done)
        self.assertAlmostEqual(self.zone.timer["user_s"], 7200, delta=30)
        self.assertEqual(self.color.log[0][:2], ("off", done["deadline"]))
        self.assertEqual(self.lamp.panel["until"], done["deadline"])
        self.assertEqual(self.switch.state.until, done["deadline"])
        self.assertEqual(backlight.message("status").level, 55)
        self.assertEqual(changeset.path().stat().st_mode & 0o777, 0o600)
        self.assertEqual(set(changeset.saved().proofs), set(changeset.KEYS[:4]))
        self.assertEqual([r["state"] for r in done["checklist"]], ["done"] * 4 + ["deferred"])
        self.assertIn(w.SET_SOUND_UNAVAILABLE, done["written"])
        self.assertIn(w.SET_AUDIO_CHECK, done["written"])
        self.assertEqual(len(self.progress), 4)
        for i, frame in enumerate(self.progress):
            order = [row["state"] for row in frame["checklist"]["checklist"]]
            self.assertEqual(order[:i], ["done"] * i)
            self.assertEqual(order[i], "working")
        self.assertIn(awake.end(done["deadline"]), done["spoken"])
        self.assertEqual(self.pick(done, w.PUT_BACK)["title"], w.SET_RETURNED)
        self.restored()

    def test_presentation_and_bedtime_different_changes_same_record(self):
        menu = self.pick(self.send("choose", id="settings"), w.SET_MENU)
        self.assertEqual(len(menu["choices"]), 3)
        for sentence in ("I'm presenting", "I am giving a presentation", "I’m presenting to the team"):
            self.assertEqual(self.ask(sentence)["title"], w.SET_LENGTH["present"])
        self.untouched()
        result = self.ask("for 45 minutes")
        self.assertEqual(result["deadline"], self.switch.state.until)
        self.assertAlmostEqual(self.zone.timer["user_s"], 2700, delta=30)
        self.assertEqual(backlight.message("status").level, 70)
        self.assertEqual(self.color.log[-1][0], "off")
        self.ask("end presentation mode")
        self.restored()
        view = self.ask("Let me sleep.")
        done = self.pick(view, "8 hours")
        self.assertAlmostEqual(done["deadline"], time.time() + 28800, delta=30)
        self.assertEqual(self.color.log[-1][0], "on")
        self.assertEqual(backlight.message("status").level, 25)
        self.assertFalse(self.zone.timer["user_s"])
        self.assertEqual(len(done["checklist"]), 3)
        self.ask("put it back")
        self.restored()

    def test_fold_recover_and_respect_later_manual_choices(self):
        done = self.ask("I’m presenting for 2 hours.")
        self.zone.manual(357)
        self.lamp.manual(self.lamp.panel["raw"])
        self.send("fold")
        self.s = session.Session()
        self.addCleanup(self.s.jobs.clear)
        self.send("open")
        self.assertEqual(self.ask("show my checklist")["deadline"], done["deadline"])
        back = self.ask("Put it back")
        self.assertEqual([r["state"] for r in back["checklist"]].count("kept"), 2)
        self.assertEqual(self.zone.timer["user_s"], 357)
        self.assertEqual(backlight.message("status").level, 70)
        self.assertEqual(len(self.zone.writes), 1)
        self.assertEqual(len(self.lamp.writes), 1)
        self.assertFalse(self.switch.state.on)
        self.assertEqual(self.color.log[-1][0], "resume")
        self.assertIsNone(changeset.saved())

    def test_later_manual_color_and_notice_switch_win(self):
        result = self.ask("Movie night for 90 minutes")
        self.switch.manual(True)
        self.color.reset_colors()
        self.pick(result, w.PUT_BACK)
        self.assertTrue(self.switch.state.on)
        self.assertEqual(len(self.switch.writes), 1)
        self.assertEqual(len(self.color.log), 1)
        self.assertFalse(self.zone.timer["user_s"])
        self.assertEqual(self.lamp.panel["raw"], 573)

    def test_save_failure_is_local_and_failed_return_can_be_retried(self):
        self.lamp.fail = "check"
        view = self.ask("We're watching a film for 2 hours")
        self.assertEqual(view["checklist"][1]["state"], "failed", view)
        self.assertEqual(view["checklist"][1]["value"], w.SET_REFUSED)
        self.assertIn("brightness", view["spoken"])
        self.assertEqual(self.lamp.panel["raw"], 573)
        self.assertEqual(view["deadline"], self.switch.state.until)
        self.assertTrue(self.zone.timer["ticket"])
        self.assertEqual(self.color.log[-1][0], "off")
        self.color.offline = True
        partial = self.pick(view, w.PUT_BACK)
        self.assertEqual(partial["title"], w.SET_SOME_BACK)
        self.assertIn(w.SET_UNCONFIRMED, partial["written"])
        self.assertEqual(set(changeset.saved().proofs), {"screen.time"})
        self.assertFalse(self.zone.timer["ticket"] or self.switch.state.on)
        self.color.offline = False
        self.pick(partial, w.PUT_BACK)
        self.restored()

    def test_stale_choice_rechecks_each_owner_without_replanning(self):
        self.ask("I'm presenting.")
        self.lamp.manual(300)
        self.switch.manual(True)
        answer = self.ask("75 minutes")
        self.assertFalse(self.lamp.writes or self.switch.writes)
        self.assertEqual(self.lamp.panel["raw"], 300)
        self.assertAlmostEqual(self.zone.timer["user_s"], 4500, delta=30)
        self.assertIn("failed", [row["state"] for row in answer["checklist"]])
        self.pick(answer, w.PUT_BACK)
        self.assertTrue(self.switch.state.on)
        self.assertEqual(self.lamp.panel["raw"], 300)

    def test_existing_choices_older_owners_and_battery_shortfall(self):
        t_battery.supply(self.supply, "BAT0", status="Discharging", energy_now=10_000_000,
                         energy_full=40_000_000, capacity=25, power_now=10_000_000)
        self.lamp.available = False
        self.switch.manual(True)
        self.zone.manual(500)
        self.color.offline = True
        result = self.ask("Movie night for 2 hours.")
        self.assertIn("Plug in", result["written"])
        self.assertNotIn(w.PUT_BACK, result["written"])
        self.assertNotIn("deadline", result)
        self.assertNotEqual(self.ask("Let me sleep.")["title"], w.SET_LENGTH["bed"])
        self.untouched()

    def test_changed_noop_readings_are_never_reported_as_current(self):
        self.lamp.manual(310)
        self.ask("Movie night")
        self.lamp.manual(799)
        view = self.ask("90 minutes")
        self.assertEqual(view["checklist"][1]["state"], "kept")
        self.assertEqual(view["checklist"][1]["value"], w.SET_KEPT)
        self.assertFalse(self.lamp.writes)
        self.pick(view, w.PUT_BACK)
        self.assertEqual(self.lamp.panel["raw"], 799)

    def test_preview_questions_mentions_and_commands_cannot_write(self):
        for sentence in ("Don't start movie night", "What would movie night for 2 hours look like?",
                         "We're watching a movie and let me sleep", "We aren't watching a movie",
                         "If we're watching a movie for two hours", "I’m not presenting",
                         "Let me sleep for -3 hours", "movie night for 2 hours; touch file",
                         "The movie has no sound", "I want to make a movie", "recommend a movie"):
            self.ask(sentence)
            self.untouched()
        preview = self.review("let me sleep for 4 hours")
        self.assertIn("review", preview)
        self.assertEqual(self.ask("What’s the command for that?")["code"], "bro let me sleep for 4 hours")
        self.assertEqual(self.approve(preview)["title"], w.EXPIRED)
        with self.assertRaises(ValueError):
            self.s.plan("routine.start", mode="foo", minutes=0)
        with self.assertRaises(ValueError):
            self.s.plan("routine.start", mode="movie", minutes=True)
        self.untouched()

    def test_lingo_and_launcher_only_propose(self):
        for words, expected in (("we're watching a movie", ["movie"]), ("movie night for an hour", ["movie", "60m"]),
                                ("i am presenting", ["present"]), ("let me sleep for 4 hours", ["bed", "240m"]),
                                ("put the room back", ["restore"])):
            matches, state = grammar.resolve(words, cat=session.sentences(), fuzzy=False)
            self.assertEqual(state, "ok", words)
            self.assertEqual(list(matches[0].argv), ["bigbro", "routine", *expected])
        self.assertIsNone(routines.launch("movie:99;true"))
        with patch.dict(os.environ, HYPRBRO_BIGBRO_ROUTINE="movie:120m"):
            self.s = session.Session()
            self.addCleanup(self.s.jobs.clear)
            self.assertIn("review", self.send("open"))
        self.untouched()

    def test_pause_explicit_only_and_no_auto_play_after_seek(self):
        item = players.Player(":1.88", "Music", "1" * 64, True, 4523, 19)
        self.players.append(item)
        paused = replace(item, playing=False)
        with patch.object(players, "apply", return_value=paused) as apply:
            view = self.ask("let me sleep for 8 hours")
            apply.assert_not_called()
            result = self.pick(view, "Pause Music")
            apply.assert_called_once_with(item)
            self.assertIn("media.pause", changeset.saved().proofs)
            self.assertNotIn("Music", changeset.path().read_text())
            with patch.object(players, "inspect", return_value=replace(paused, position=1000000)):
                self.pick(result, w.PUT_BACK)
            apply.assert_called_once_with(item)
        self.restored()

    def test_two_background_players_have_independent_pause_and_return_checks(self):
        music = players.Player(":1.3", "Music", "a" * 64, True, 546, 8)
        radio = players.Player(":1.4", "Radio", "b" * 64, True, 751, 3)
        self.players.extend((music, radio))
        current = {p.owner: p for p in self.players}

        def switch(item):
            self.assertEqual(current[item.owner], item)
            current[item.owner] = replace(item, playing=not item.playing)
            return current[item.owner]

        with patch.object(players, "apply", side_effect=switch) as apply, patch.object(players, "inspect", current.get):
            initial = self.ask("Movie night for two hours")
            apply.assert_not_called()
            self.assertEqual([c["text"] for c in initial["choices"][:3]], ["Pause Music", "Pause Radio", w.PUT_BACK])
            first = self.pick(initial, "Pause Music")
            self.assertEqual(first["choices"][0]["text"], "Pause Radio")
            self.assertFalse(current[music.owner].playing)
            self.assertTrue(current[radio.owner].playing)
            both = self.pick(first, "Pause Radio")
            self.assertEqual(len(changeset.saved().pauses()), 2)
            self.assertEqual(self.s.plan("media.resume")["title"], w.SET_RESUME_WHICH)
            current[radio.owner] = replace(radio, playing=False, track="0" * 64)
            self.pick(both, w.PUT_BACK)
            self.assertTrue(current[music.owner].playing)
            self.assertFalse(current[radio.owner].playing)
            self.assertEqual(apply.call_count, 3)
        self.restored()

    def test_expiry_does_not_start_music_or_claim_a_new_manual_choice(self):
        music = players.Player(":1.3", "Music", "a" * 64, True, 546, 8)
        paused = replace(music, playing=False)
        self.players.append(music)
        with patch.object(players, "apply", side_effect=[paused, music]) as apply, \
                patch.object(players, "inspect", return_value=paused):
            done = self.ask("Let me sleep for 1 hour")
            self.pick(done, "Pause Music")
            replace(changeset.saved(), until=int(time.time()) - 1).save()
            self.assertEqual(self.ask("show my checklist")["title"], w.SET_STILL_PAUSED)
            apply.assert_called_once_with(music)
            self.ask("put the room back")
            self.assertEqual(apply.call_count, 2)
            self.assertEqual(len(self.lamp.writes), 1)
            self.assertIsNone(changeset.saved())

    def test_same_player_name_never_selects_a_session_by_guess(self):
        music = players.Player(":1.3", "Music", "a" * 64, True, 546, 8)
        self.players.extend([music, replace(music, owner=":1.5")])
        answer = self.ask("I'm presenting for 1 hour")
        self.assertNotIn("Pause Music", answer["written"])
        self.assertNotIn("review", self.s.plan("media.pause", player="Music"))
        self.assertFalse(changeset.saved().pauses())

    def test_scheduled_colors_retimed_without_new_authority(self):
        self.color.colors = t_screen.status(False)
        self.color.colors.update(state="waiting", every_evening=True, next_change=int(time.time()) + 5000)
        self.color.colors["override"]["revision"] = 41
        self.ask("I’m presenting")
        short = self.ask("45 minutes")
        self.assertFalse(self.color.log)
        self.pick(short, w.PUT_BACK)
        self.ask("I’m presenting")
        self.ask("3 hours")
        self.assertEqual(self.color.log[-1][0], "off")

    def test_a_different_setup_cannot_stop_this_one_and_a_stale_menu_cannot_start_one(self):
        choices = self.ask("Movie night")
        with patch.object(changeset, "clock", return_value=changeset.clock() + 46):
            self.pick(choices, "2 hours")
        self.untouched()
        done = self.ask("Let me sleep for 1 hour")
        original = changeset.saved()
        for phrase in ("end movie night", "stop presenting", "end presentation mode", "movie night for 2 hours"):
            self.assertEqual(self.ask(phrase)["deadline"], done["deadline"])
            self.assertEqual(changeset.saved(), original)
        self.ask("end bedtime mode")
        self.restored()

    def test_one_explicit_review_survives_a_question_and_a_named_reply(self):
        self.review("we're watching a movie")
        view = self.ask("2 hours")
        self.assertIn("review", view)
        self.untouched()
        self.approve(view)
        self.assertEqual(self.switch.state.until, self.lamp.panel["until"])

    def test_finder_can_suggest_the_movie_brief_but_never_approve_it(self):
        answer = self.ask("I want to watch something on the big screen")
        self.assertEqual(answer["brief"], "movie-night", answer)
        self.assertEqual(answer["title"], w.SET_LENGTH["movie"])
        card = self.ask("the first one")
        self.assertIn("review", card)
        self.untouched()
        result = self.approve(card)
        self.assertAlmostEqual(self.zone.timer["user_s"], 5400, delta=30)
        self.pick(result, w.PUT_BACK)
        self.restored()

    def test_caller_cannot_send_arbitrary_player_or_approve_from_a_brief(self):
        self.players.append(players.Player(":1.55", "Music", "0" * 64, True, 45, 5))
        self.ask("let me sleep for 8 hours")
        self.assertNotIn("review", self.s.plan("media.pause", player=":1.55"))
        self.assertNotIn("review", self.s.plan("media.pause", player="Music; touch file"))
        self.assertIn("review", self.s.plan("media.pause", player="Music"))
        self.assertNotIn("review", self.s.plan("media.resume"))
        self.assertNotIn("media.pause", changeset.saved().proofs)

    def test_put_back_cannot_trust_a_damaged_or_public_receipt(self):
        view = self.ask("let me sleep for 4 hours")
        real = changeset.saved()
        changeset.path().chmod(0o644)
        self.assertIsNone(changeset.saved())
        self.assertEqual(self.pick(view, w.PUT_BACK)["title"], w.SET_OLD)
        replace(real, proofs={"media.pause": "1/2/3", "sound.set": "1/2/100/4"}).save()
        self.assertIsNone(changeset.saved())
        self.assertTrue(self.switch.state.on)
        real.save()
        self.ask("put the room back")
        self.restored()

    def test_a_failed_step_stays_visible_after_reopening_but_is_never_returned(self):
        self.color.reject = True
        partial = self.ask("I am presenting for 1 hour")
        self.assertTrue(partial["partial"])
        self.assertEqual(changeset.saved().failed, {"screen.time": "refused"})
        self.assertEqual(partial["checklist"][2]["value"], w.SET_REFUSED)
        self.assertIn("couldn’t change color", partial["spoken"])
        self.assertNotIn("screen.time", changeset.saved().proofs)
        self.send("fold")
        self.s = session.Session()
        self.addCleanup(self.s.jobs.clear)
        self.send("open")
        self.color.reject = False
        after = self.ask("show my checklist")
        self.assertEqual(after["title"], partial["title"])
        self.assertEqual(after["checklist"][2]["state"], "failed")
        self.assertEqual(after["checklist"][2]["value"], w.SET_REFUSED)
        self.assertIn("color", after["spoken"])
        back = self.pick(after, w.PUT_BACK)
        self.assertEqual(len(back["checklist"]), 3)
        self.assertFalse(self.color.log)
        self.restored()

    def test_unreachable_owner_is_not_a_refusal(self):
        self.ask("I’m presenting")
        self.color.offline = True
        view = self.ask("an hour")
        self.assertEqual(view["checklist"][2]["value"], w.SET_UNCONFIRMED)
        self.assertIn("couldn’t confirm color", view["spoken"])
        self.assertEqual(changeset.saved().failed, {"screen.time": "unknown"})
        self.assertIn(w.SET_UNCONFIRMED, self.ask("show my checklist")["written"])
        self.color.offline = False
        self.ask("put it back")
        self.restored()

    def test_receipt_keeps_old_timers_but_only_known_failure_reasons(self):
        self.color.reject = True
        self.ask("I’m presenting for an hour")
        record = changeset.saved()
        replace(record, failed=["screen.time"]).save()
        self.assertEqual(changeset.saved().failed, {"screen.time": "unknown"})
        replace(record, failed={"screen.time": "external text"}).save()
        self.assertIsNone(changeset.saved())
        record.save()
        self.ask("put it back")
        self.restored()


if __name__ == "__main__":
    unittest.main()
