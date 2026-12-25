"""tools/testguard run python3 -IB bigbro/test/t_awake.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from lingo import grammar
import awake
import session
import words as w


class Awake(SessionCase):
    def setUp(self):
        super().setUp()
        self.data = dict(inhibit=dict(revision=7, ticket=0, user_s=0), locked=False, saver_pid=0, screens_off=False)
        self.timer = self.data["inhibit"]
        self.writes = []
        self.missing = self.lost = False
        self.before = self.after = None
        for mock in (patch.object(awake, "zone", self.zone), patch.object(awake, "bouncer", return_value=None)):
            mock.start()
            self.addCleanup(mock.stop)

    def manual(self, left):
        self.timer.update(user_s=left, ticket=0, revision=self.timer["revision"] + 1)

    def zone(self, *args):
        if args == ("status", "--json"):
            if self.missing:
                self.missing = False
                return None
            return json.dumps(self.data)
        self.assertEqual(args[0], "inhibit")
        self.assertEqual(len(args), 2)
        self.assertRegex(args[1], r"^hold:[0-9]+:[1-9][0-9]*:[0-9]+$")
        rev, ticket, seconds = map(int, args[1].split(":")[1:])
        self.writes.append((rev, ticket, seconds))
        if self.before:
            callback, self.before = self.before, None
            callback()
        if (rev != self.timer["revision"] or not 0 <= seconds <= 86400 or
                (seconds and self.timer["user_s"]) or (not seconds and ticket != self.timer["ticket"])):
            return None
        self.timer.update(user_s=seconds, ticket=ticket if seconds else 0, revision=rev + 1)
        if self.after:
            callback, self.after = self.after, None
            callback()
        return None if self.lost else "inhibit on" if seconds else "inhibit off"

    def test_presentation_and_pointing_need_no_typing_or_guess_about_duration(self):
        for text in ("Keep my screen on for this presentation", "Stay awake", "Keep it awake",
                     "Keep the display on while I present"):
            self.assertEqual(self.ask(text)["title"], w.AWAKE_ASK, text)
        view = self.pick(self.send("choose", id="settings"), w.AWAKE_MENU)
        self.assertEqual([c["text"] for c in view["choices"]], ["30 minutes", "1 hour", "2 hours"])
        self.assertIn("Automatic locking", view["written"])
        self.assertFalse(self.writes)
        done = self.pick(view, "1 hour")
        self.assertEqual(self.timer["user_s"], 3600)
        self.assertTrue(self.timer["ticket"])
        self.assertEqual(done["kind"], "result")
        self.assertEqual(done["deadlineAction"], "awake-status")
        self.assertIn(awake.end(done["deadline"]), done["spoken"])
        self.assertAlmostEqual(done["deadline"], time.time() + 3600, delta=2)
        self.assertEqual(self.pick(done, w.PUT_BACK)["title"], w.AWAKE_RESTORED)
        self.assertEqual(self.timer, dict(user_s=0, ticket=0, revision=9))
        self.assertEqual(self.writes[0][1], self.writes[1][1])

    def test_clear_durations_run_and_teach_a_real_lingo_sentence(self):
        for text, seconds in (("Keep my laptop awake for the next half hour", 1800),
                              ("Keep the screen on for 20 minutes", 1200),
                              ("Bro stay awake for an hour", 3600),
                              ("Please keep the computer awake for 1.5 hours", 5400),
                              ("Stay awake for one minute", 60), ("Stay awake for 24h", 86400),
                              ("Don’t sleep for an hour", 3600),
                              ("Do not let the screen turn off for 20 minutes", 1200)):
            done = self.ask(text)
            self.assertEqual(done.get("ability"), "awake.hold", done)
            self.assertEqual(self.timer["user_s"], seconds, text)
            self.assertNotIn("review", done)
            taught = self.ask("What's the command for that?")["code"]
            self.assertEqual(taught, done["command"])
            self.assertIn("bro stay awake for ", taught)
            resolved, status = grammar.resolve(taught, cat=session.sentences(), fuzzy=False)
            self.assertEqual(status, "ok", taught)
            self.assertEqual(resolved[0].argv, ["zone", "inhibit", str(seconds)])
            self.assertEqual(self.ask("let it sleep")["command"], "bro let it sleep")
            self.assertEqual(self.timer["ticket"], 0)

    def test_shortcuts_only_apply_to_this_live_choice(self):
        view = self.ask("Keep the screen on")
        self.manual(1800)
        self.assertEqual(self.pick(view, "30 minutes")["title"], w.AWAKE_STALE)
        self.assertFalse(self.writes)
        self.manual(0)
        self.ask("Keep the screen on")
        self.assertEqual(self.ask("the second one")["kind"], "result")
        self.assertEqual(self.timer["user_s"], 3600)
        self.ask("put it back")
        self.ask("Keep it awake")
        self.ask("30 minutes")
        self.assertEqual(self.timer["user_s"], 1800)

    def test_custom_length_reply_belongs_only_to_the_visible_picker(self):
        self.ask("Keep my screen on for this presentation")
        done = self.ask("For 45 minutes, please")
        self.assertEqual(done["kind"], "result")
        self.assertEqual(self.timer["user_s"], 2700)
        self.ask("let it sleep")
        self.ask("Keep my display on")
        self.manual(0)
        self.assertEqual(self.ask("10 minutes")["title"], w.AWAKE_STALE)
        self.ask("Keep the screen on")
        self.ask("Overview")
        self.ask("45 minutes")
        self.assertFalse(self.timer["user_s"])
        self.assertEqual(len(self.writes), 2)

    def test_early_return_and_automatic_expiry_survive_fold(self):
        self.ask("Stay awake for 10 minutes")
        self.send("fold")
        self.send("open")
        self.assertEqual(self.ask("put it back")["title"], w.AWAKE_RESTORED)
        self.ask("Stay awake for 1 minute")
        self.send("fold")
        self.send("open")
        view = self.ask("How long will my screen stay on?")
        self.assertIn(w.PUT_BACK, view["written"])
        self.manual(0)  # Zone reached the deadline.
        view = self.send("choose", id=view["deadlineAction"])
        self.assertEqual(view["title"], w.AWAKE_OFF)
        self.assertEqual(view["body"], w.AWAKE_AGAIN)
        self.assertNotIn("deadline", view)
        self.assertIsNone(self.s.awake.active())
        self.assertEqual(len(self.writes), 3)

    def test_existing_manual_switch_is_not_ours_even_for_the_same_time(self):
        for seconds in (1800, -1):
            self.manual(seconds)
            for text in ("Keep it awake for 30 minutes", "let it sleep", "stay awake status"):
                view = self.ask(text)
                self.assertNotIn("review", view)
                self.assertNotIn(w.PUT_BACK, view["written"])
                self.assertIn("bro let it sleep", view["written"])
                self.assertEqual(self.timer["user_s"], seconds)
        self.assertFalse(self.writes)
        self.manual(0)
        done = self.ask("Keep it awake for 30 minutes")
        self.manual(1800)
        self.assertEqual(self.pick(done, w.PUT_BACK)["title"], w.AWAKE_STALE)
        self.assertEqual(self.timer["user_s"], 1800)
        self.assertEqual(len(self.writes), 1)

    def test_new_request_does_not_extend_an_existing_timer(self):
        done = self.ask("Stay awake for 45 minutes")
        original = self.timer.copy()
        view = self.ask("Stay awake for 2 hours")
        self.assertEqual(self.timer, original)
        self.assertEqual(view["title"], done["title"])
        self.assertEqual(len(self.writes), 1)

    def test_ambiguous_empty_conditional_and_negative_requests_never_write(self):
        for text in ("Don't keep the screen on for 30 minutes", "I can't keep the screen on",
                     "stay awake for 1 hour or 2 hours", "stay awake for 5 minutes and hide the battery",
                     "preview keep the screen on for an hour", "stay awake for 1 hour if I leave",
                     "Stay awake for -5 minutes", "stay awake for 90", "stay awake for fifteen seconds",
                     "Stay awake for 1 minute; reboot", "stay awake for 1 hour tomorrow",
                     "Stay awake forever", "Stay awake for 0 minutes", "stay awake for 25 hours",
                     "stay awake for 1.1 hours", "Keep the screen on for 1:30", "should I stay awake for 2 hours"):
            view = self.ask(text)
            self.assertFalse(self.writes, (text, view))
            self.assertNotIn("review", view, text)
        teach = self.ask("What's the command to stay awake for 5 minutes?")
        self.assertEqual(teach["code"], "bro stay awake for 5 minutes")
        self.assertFalse(self.writes)
        self.assertIsNone(self.s.reviewer())

    def test_plans_do_not_authorize_and_review_is_single_use(self):
        for value in (True, "5", [], None, 10.5):
            with self.assertRaises(ValueError):
                self.s.plan("awake.hold", minutes=value)
        for value in (0, -1, 1441):
            self.assertNotIn("review", self.s.plan("awake.hold", minutes=value))
        card = self.s.plan("awake.hold", minutes=5)
        self.assertIn("review", card)
        self.assertFalse(self.writes)
        card = self.review("stay awake for 30 minutes")
        self.assertIn("until", card["target"])
        self.assertIn("Put back", card["body"])
        self.manual(0)  # A newer owner with the same visible state.
        self.assertEqual(self.approve(card)["title"], w.AWAKE_STALE)
        self.assertFalse(self.writes)
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        card = self.review("keep the screen awake for 30 minutes")
        self.assertIn(w.PUT_BACK, self.approve(card)["written"])
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.assertEqual(len(self.writes), 1)

    def test_readback_beats_lost_reply_and_undo_never_clobbers_a_race(self):
        self.lost = True
        done = self.ask("stay awake for 10 minutes")
        self.assertEqual(done["eyebrow"], w.VERIFIED)
        self.before = lambda: self.manual(600)
        self.assertEqual(self.pick(done, w.PUT_BACK)["title"], w.SETTING_FAILED)
        self.assertEqual(self.timer["user_s"], 600)
        self.assertFalse(self.timer["ticket"])
        self.assertEqual(len(self.writes), 2)

    def test_wrong_deadline_and_missing_readback_only_roll_back_our_ticket(self):
        for fault in (lambda: self.timer.update(user_s=601), lambda: self.timer.update(user_s=450),
                      lambda: setattr(self, "missing", True)):
            self.after = fault
            result = self.ask("Stay awake for 10 minutes")
            self.assertEqual(result["title"], w.SETTING_FAILED)
            self.assertEqual(result["body"], w.AWAKE_RESTORED)
            self.assertEqual(self.timer["user_s"], 0)
        self.after = lambda: self.manual(600)
        result = self.ask("Stay awake for 10 minutes")
        self.assertEqual(result["title"], w.SETTING_FAILED)
        self.assertEqual(self.timer["user_s"], 600)
        self.assertEqual(len(self.writes), 7)

    def test_bad_data_no_watcher_and_older_watcher(self):
        for data in ("", "null", "{", "[]", '{"inhibit":{"user_s":0,"ticket":true}}',
                     '{"inhibit":{"revision":7,"ticket":0,"user_s":9000000000000000000000}}',
                     '{"inhibit":{"revision":7,"ticket":1,"user_s":0}}'):
            with patch.object(awake, "zone", return_value=data) as reader:
                self.assertEqual(self.ask("Stay awake for 10 minutes")["title"], w.AWAKE_MISSING)
                reader.assert_called_once_with("status", "--json")
        for field, value in (("locked", True), ("screens_off", True), ("saver_pid", 17)):
            with patch.dict(self.data, {field: value}):
                self.assertEqual(self.ask("Stay awake for 10 minutes")["title"], w.AWAKE_NOT_READY)
        self.data["inhibit"] = dict(user_s=0)
        older = self.ask("Stay awake for 10 minutes")
        self.assertEqual(older["command"], "bro stay awake for 10 minutes")
        self.assertNotIn("review", older)
        self.assertNotIn("update", older["written"])
        self.assertFalse(self.writes)

    def test_lock_is_a_separate_review_for_a_live_hold_only(self):
        with patch.object(awake, "bouncer", return_value=Path("/fixture/bouncer")), \
             patch.object(awake, "call", side_effect=["", "locked"]) as run:
            done = self.ask("Stay awake for 30 minutes")
            card = self.pick(done, w.AWAKE_LOCK)
            self.assertIn("review", card)
            self.assertIn("lid open", card["body"])
            self.assertFalse(run.called)
            self.assertTrue(self.approve(card)["handoff"])
            self.assertEqual([c.args[1:] for c in run.call_args_list], [("lock", "-d"), ("lock", "--status")])
            self.assertEqual(self.timer["user_s"], 1800)
            self.assertEqual(len(self.writes), 1)
            again = self.ask("Stay awake status")
            card = self.pick(again, w.AWAKE_LOCK)
            self.manual(0)
            self.assertEqual(self.approve(card)["title"], w.AWAKE_STALE)
            self.assertEqual(run.call_count, 2)

    def test_lock_failure_does_not_release_the_hold_or_claim_a_lock(self):
        with patch.object(awake, "bouncer", return_value=Path("/fixture/bouncer")), \
             patch.object(awake, "call", return_value=None):
            done = self.ask("Stay awake for 30 minutes")
            card = self.pick(done, w.AWAKE_LOCK)
            failed = self.approve(card)
            self.assertIn("Super+L", failed["written"])
            self.assertEqual(failed["title"], w.SETTING_FAILED)
            self.assertEqual(self.timer["user_s"], 1800)
            self.assertEqual(self.ask("put it back")["title"], w.AWAKE_RESTORED)

    def test_game_and_departure_offer_a_timer_without_starting_it(self):
        for text in ("I have to step out and this takes hours", "My screen locks in the middle of a boss fight"):
            view = self.ask(text)
            self.assertIn(w.AWAKE_MENU, view["written"])
            picker = self.pick(view, w.AWAKE_MENU)
            self.assertEqual(picker["title"], w.AWAKE_ASK)
            self.assertFalse(self.writes)


if __name__ == "__main__":
    unittest.main()
