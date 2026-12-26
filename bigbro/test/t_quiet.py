"""tools/testguard run python3 -IB bigbro/test/t_quiet.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from lingo import grammar
from notices import quiet
import session
import mixer
import words as w


class Switch:
    """A shell reply with compare-and-set semantics and a manually advanceable clock."""
    def __init__(self):
        self.state = quiet.Status(False, 0, 100)
        self.writes = []
        self.fail = False
        self.after = lambda: None

    def manual(self, on=False):
        self.state = quiet.Status(on, 0, self.state.revision + 1)

    def __call__(self, *args):
        if self.fail:
            self.fail = False
            raise quiet.Error("no reply")
        if self.state.until and self.state.until <= time.time():
            self.manual()
        if args:
            until, expected, ticket = args
            self.writes.append(args)
            if (expected != self.state.revision or (until and self.state.on)
                    or (not until and not self.state.until)):
                raise quiet.Changed()
            self.state = quiet.Status(bool(until), until, ticket or self.state.revision + 1)
            hook = self.after
            self.after = lambda: None
            hook()
        return self.state


class QuietPlaces(SessionCase):
    def setUp(self):
        super().setUp()
        self.switch = Switch()
        self.dev = dict(kind="output", label="Speakers", name="speakers", serial=17, mute=False)
        st = {"devices": [self.dev], "default": {"output": {"effective": "speakers"}}}
        self.writes = []

        def write(command):
            self.writes.append(command)
            self.dev["mute"] = command[-1] == "1"
            return subprocess.CompletedProcess(command, 0)

        for owner in (patch.object(quiet, "_call", self.switch), patch.object(mixer, "read_state", return_value=st),
                      patch.object(mixer, "run", side_effect=write)):
            owner.start()
            self.addCleanup(owner.stop)

    def test_context_needs_approval_and_put_back_is_one_click(self):
        with patch.object(self.s.plans, "find", side_effect=AssertionError("finder")):
            for text in ("I'm at a wake", "I’m in church", "in the library", "I'm in a meeting",
                         "The baby's asleep", "Our baby just fell asleep", "I’m at a funeral"):
                card = self.ask(text)
                self.assertEqual(card["ability"], "hush.start")
                self.assertIn("review", card)
            self.assertFalse(self.switch.writes or self.writes)
            result = self.approve(card)
            self.assertIn("Sound muted", result["title"])
            self.assertTrue(self.switch.state.on)
            self.assertEqual(self.writes, [["pactl", "set-sink-mute", "speakers", "1"]])
            self.assertEqual(self.pick(result, w.PUT_BACK)["title"], w.HUSH_BACK)
            self.assertFalse(self.switch.state.on or self.dev["mute"])
        for text in ("wake me up", "where is the library", "my meeting is tomorrow", "I'm not in church"):
            self.assertIsNone(session.quiet_time.QuietPlace.intent(" ".join(grammar.normalize(text))))

    def test_manual_switch_and_preexisting_mute_survive_undo(self):
        self.dev["mute"] = True
        self.approve(self.ask("the baby is sleeping"))
        self.ask("undo")
        self.assertFalse(self.writes or self.switch.state.on)
        self.dev["mute"] = False
        self.switch.manual(True)
        state = self.switch.state
        self.approve(self.ask("I'm in the library"))
        self.assertTrue(self.dev["mute"])
        self.ask("put it back")
        self.assertEqual(self.switch.state, state)
        self.assertFalse(self.dev["mute"])

    def test_output_swap_after_hold_and_before_undo(self):
        card = self.ask("in a meeting")
        self.switch.after = lambda: self.dev.update(serial=18)
        self.approve(card)
        self.assertFalse(self.switch.state.on or self.writes)
        done = self.approve(self.ask("in a meeting"))
        self.switch.manual(True)
        self.dev.update(serial=19)
        self.pick(done, w.PUT_BACK)
        self.assertTrue(self.switch.state.on and self.dev["mute"])
        self.assertEqual(len(self.writes), 1)


class QuietTime(SessionCase):
    def setUp(self):
        super().setUp()
        self.switch = Switch()
        owner = patch.object(quiet, "_call", self.switch)
        owner.start()
        self.addCleanup(owner.stop)

    def test_whole_request_checked_result_and_return(self):
        for text in ("Quiet notifications for 25 minutes", "turn on Do Not Disturb for 25 minutes", "Do not disturb for 25 minutes",
                     "bro notices quiet 25", "Silence my notices for 25m"):
            start = int(time.time())
            result = self.ask(text)
            self.assertEqual(result["kind"], "result", result)
            self.assertEqual(result["command"], "bro notices quiet 25")
            self.assertEqual(result["ability"], "notices.quiet")
            self.assertEqual(result["deadline"], self.switch.state.until)
            self.assertLessEqual(start + 1500, result["deadline"])
            self.assertIn(w.PUT_BACK, result["written"])
            self.assertEqual(self.pick(result, w.PUT_BACK)["title"], w.DND_BACK)
            self.assertFalse(self.switch.state.on)

    def test_duration_choice_is_clickable_and_survives_closing(self):
        options = self.pick(self.send("choose", id="settings"), w.DND_MENU)
        self.assertEqual([c["text"] for c in options["choices"]], ["25 minutes", "1 hour", "2 hours"])
        self.assertFalse(self.switch.writes)
        self.assertIn("deadline", self.pick(options, "1 hour"))
        self.send("fold")
        self.assertTrue(self.switch.state.on)
        self.s = session.Session()
        self.addCleanup(self.s.jobs.clear)
        self.send("open")
        info = self.ask("Are notifications quiet?")
        self.assertEqual(info["deadline"], self.switch.state.until)
        self.assertEqual(self.pick(info, w.DND_END)["title"], w.DND_BACK)
        self.assertFalse(self.switch.state.on)

    def test_ordinary_expiry_and_manual_changes_win(self):
        start = self.ask("Quiet notifications for a while")
        self.assertEqual(start["title"], w.DND_ASK)
        result = self.ask("the first one")
        with patch.object(time, "time", return_value=result["deadline"] + 1):
            self.assertEqual(self.send("choose", id=result["deadlineAction"])["title"], w.DND_OFF)
            self.assertEqual(self.ask("When will my notifications come back?")["title"], w.DND_OFF)
            self.assertIsNone(self.s.quiet.active())
        card = self.review("quiet notifications for 30 minutes")
        self.assertEqual(card["source"], w.DND_NOW)
        self.assertTrue(card["target"].startswith("Quiet until "))
        self.switch.manual()
        self.assertEqual(self.approve(card)["title"], w.DND_STALE)
        self.assertEqual(len(self.switch.writes), 1)
        held = self.ask("pause notices for 1 hour")
        self.switch.manual(True)
        self.assertEqual(self.pick(held, w.PUT_BACK)["title"], w.DND_STALE)
        self.assertEqual(self.ask("Quiet notifications for 1 hour")["title"], w.DND_MANUAL)
        self.assertEqual(self.ask("Resume notifications")["title"], w.DND_MANUAL)
        self.assertEqual(len(self.switch.writes), 2)

    def test_lost_reply_failed_verification_and_racing_manual_choice(self):
        def lost():
            raise quiet.Error("lost")
        self.switch.after = lost
        self.assertIn("deadline", self.ask("Mute notices for one hour"))
        self.assertEqual(self.ask("Put it back")["title"], w.DND_BACK)
        self.switch.after = lambda: setattr(self.switch, "fail", True)
        failure = self.ask("Quiet notifications for 10 minutes")
        self.assertEqual(failure["title"], w.SETTING_FAILED)
        self.assertEqual(failure["body"], w.DND_BACK)
        self.assertFalse(self.switch.state.on)
        self.switch.after = lambda: self.switch.manual(True)
        self.assertEqual(self.ask("Quiet notifications for an hour")["title"], w.DND_STALE)
        self.assertTrue(self.switch.state.on)
        self.assertFalse(self.switch.state.until)
        self.assertEqual(len(self.switch.writes), 5)

    def test_two_things_to_put_back(self):
        self.ask("Quiet notifications for 25 minutes")
        self.ask("Set notices duration 150")
        choice = self.ask("Put it back")
        self.assertEqual(choice["title"], w.WHICH_RETURN)
        self.assertEqual(self.pick(choice, w.DND)["title"], w.DND_BACK)
        self.assertTrue(self.s.preferences.undo)

    def test_only_full_durations_and_owners_can_apply(self):
        for text in ("Quiet notices for -1 hour", "quiet notices for 90 seconds", "quiet notices for 9 days",
                     "quiet notices for 1e2 hours", "quiet notices for an an hour",
                     "quiet notifications for a minute if I am on a call", "quiet notices for 1.01 minutes",
                     "don't silence notifications for an hour", "don't turn on Do Not Disturb for 25 minutes",
                     "What would quiet notifications for 1 hour look like?", "The notices are not quiet",
                     "Quiet notifications for an hour and hide the battery",
                     "Quiet notifications for 30 minutes; resume notices", "Enable do not disturb for 2 hours tomorrow",
                     "Why am I not getting notifications?", "Is Do Not Disturb on?", "resume notifications"):
            with self.subTest(text=text):
                self.assertNotIn("review", self.ask(text))
                self.assertFalse(self.switch.writes)
        view = self.ask("What's the command to quiet notifications for 25 minutes?")
        self.assertEqual(view.get("code"), "bro notices quiet 25", view)
        self.assertIsNone(self.s.quiet.review)
        self.assertFalse(self.switch.writes)
        with self.assertRaises(ValueError):
            self.s.plan("notices.quiet", minutes=True)
        self.assertIn("review", self.s.plan("notices.quiet", minutes=30))
        self.assertFalse(self.switch.writes)

    def test_missing_owner_and_invalid_reading(self):
        self.switch.fail = True
        result = self.ask("Quiet notifications for 20 minutes")
        self.assertEqual(result["title"], w.DND_UNAVAILABLE)
        self.assertFalse(self.switch.writes)


class Command(SessionCase):
    def test_older_shell_offers_only_the_manual_switch(self):
        calls = []

        def old_shell(argv, **_):
            calls.append(argv[2:])
            answers = {"notification-quiet": (1, b"error: unknown command\n"),
                       "notification-dnd-status": (0, b"off\n"), "panel-open": (0, b"ok\n")}
            code, out = answers[argv[2]]
            return subprocess.CompletedProcess(argv, code, out)

        with patch.dict(os.environ, HYPRBRO_NOCTALIA="test-shelf"), \
                patch.object(quiet.subprocess, "run", side_effect=old_shell):
            view = self.ask("quiet notifications for an hour")
            self.assertEqual(view["title"], w.DND_OLDER)
            self.assertNotIn("review", view)
            self.assertEqual(view["choices"][0]["text"], w.DND_PANEL)
            self.assertEqual(self.ask("are notifications quiet")["title"], w.DND_OFF)
            self.assertTrue(all(c in (["notification-quiet"], ["notification-dnd-status"]) for c in calls))
            self.assertTrue(self.pick(view, w.DND_PANEL)["handoff"])
            self.assertEqual(calls[-1], ["panel-open", "hyprbro/topshelf:shelf"])

    def test_lingo_and_owner_use_the_same_timer(self):
        for text, argv in [("quiet notifications for an hour", ["notices", "quiet", "60m"]),
                           ("turn on do not disturb for 25 minutes", ["notices", "quiet", "25m"]),
                           ("resume notifications", ["notices", "resume"]),
                           ("are notifications quiet", ["notices", "status"])]:
            matches, state = grammar.resolve(text, cat=session.sentences(), fuzzy=False)
            self.assertEqual(state, "ok", text)
            self.assertEqual(list(matches[0].argv), argv)
        script = Path.home() / "shell"
        script.write_text("""#!/usr/bin/python3 -IB
import json, os, sys
from pathlib import Path
assert os.getenv('HYPRBRO_TEST_SANDBOX') and sys.argv[1:3] == ['msg', 'notification-quiet']
f = Path.home() / 'owner'
s = json.loads(f.read_text()) if f.exists() else {'on':False,'revision':10,'until':0}
if len(sys.argv) > 3:
    until, old, new = map(int,sys.argv[3:])
    assert old == s['revision'] and bool(until) != s['on']
    s = {'on':bool(until),'until':until,'revision':new or old+1}
    f.write_text(json.dumps(s))
print(json.dumps(s))
""")
        script.chmod(0o700)
        with patch.dict(os.environ, {"HYPRBRO_NOCTALIA": str(script)}):
            os.environ.pop("XDG_RUNTIME_DIR", None)
            self.assertIn("until", self.owner("bro quiet notifications for 25 minutes"))
            self.assertIn("deadline", self.ask("Are notifications quiet?"))
            self.assertIn("until", self.owner("bro notices status"))
            self.assertIn("off", self.owner("bro resume notifications"))
            self.assertFalse(quiet.read().on)
            self.assertIn("off", self.owner("bro notices status"))

    def test_what_its_page_says(self):
        until = int(time.time()) + 1500
        timed = quiet.page(quiet.Status(True, until, 1))
        self.assertEqual((timed["hide"], timed["until"], timed["lamps"]), (["quiet"], until, [1, 1]))
        self.assertRegex(timed["title"], r"^Quiet until \d{1,2}:\d\d [AP]M$")
        self.assertEqual(quiet.page(quiet.Status(True, 0, 1))["title"], "Do Not Disturb is on")
        self.assertEqual(quiet.page(quiet.Status(False, 0, 1))["hide"], ["resume"])

    def test_invalid_shell_response_is_not_a_timer(self):
        with patch.dict(os.environ, {"HYPRBRO_NOCTALIA": ""}), patch.object(subprocess, "run") as spawn:
            with self.assertRaises(quiet.Error):
                quiet.read()
            spawn.assert_not_called()
        with patch.dict(os.environ, {"HYPRBRO_NOCTALIA": "fixture"}), patch.object(subprocess, "run") as spawn:
            spawn.return_value.returncode = 0
            for raw in (b"{}", b"not JSON", b'{"on":1,"revision":1,"until":0}',
                        b'{"on":false,"revision":1,"until":9999}', b'{"on":true,"revision":true,"until":0}'):
                spawn.return_value.stdout = raw
                with self.assertRaises(quiet.Error):
                    quiet.read()


if __name__ == "__main__":
    unittest.main()
