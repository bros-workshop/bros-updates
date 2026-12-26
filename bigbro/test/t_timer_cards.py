"""tools/testguard run python3 -IB bigbro/test/t_timer_cards.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import book
import voice_setting
import words as w


class Cards(SessionCase):
    def setUp(self):
        super().setUp()
        # systemd, the bar and the notices only see "true". The saved timers are this test's own.
        tools = ("SYSTEMD_RUN", "SYSTEMCTL", "NOCTALIA", "NOTIFY_SEND", "BRO")
        self.enterContext(patch.dict(os.environ, {"BROS_TIMER_" + tool: "/usr/bin/true" for tool in tools}))

    def say(self, text):
        return self.s.dictated(dict(type="ask", text=text))["view"]

    def labels(self):
        return [(t.what, t.length) for t in book.read()]

    def test_set_one_by_asking(self):
        done = self.ask("Set a timer for ten minutes")
        self.assertEqual((done["kind"], done["ability"]), ("result", "timer.ask"))
        self.assertIn("10 minutes", done["title"])
        self.assertAlmostEqual(done["deadline"], time.time() + 600, delta=3)
        self.assertEqual(done["command"], "bro Set a timer for ten minutes")
        self.assertEqual(self.labels(), [("", 600)])
        self.ask("Put it back")
        self.assertEqual(self.labels(), [])

    def test_names_and_other_ways_to_say_it(self):
        for text, want in (("Please set a timer for 25 minutes for pizza", ("pizza", 1500)),
                           ("Remind me to call mom's friend in 5 minutes", ("call mom's friend", 0)),
                           ("Could you start a 45 second timer", ("", 45)),
                           ("Set a timer for an hour and a half", ("", 5400))):
            self.assertEqual(self.ask(text).get("kind"), "result", text)
            self.assertIn(want, self.labels(), text)

    def test_a_spoken_timer_waits_for_a_key_with_do_it_off(self):
        self.enterContext(patch.object(voice_setting, "do_it", return_value=False))
        card = self.say("Set a timer for ten minutes")
        self.assertEqual(self.labels(), [])
        self.assertEqual(card["confirm"], w.TIMER_START)
        self.assertEqual(self.approve(card)["kind"], "result")
        self.assertEqual(self.labels(), [("", 600)])

    def test_no_length_asks_for_one(self):
        card = self.ask("Set a timer")
        self.assertEqual(len(card["choices"]), 3)
        self.assertEqual(self.labels(), [])
        self.assertEqual(self.ask("twenty minutes")["kind"], "result")
        self.assertEqual(self.labels(), [("", 1200)])
        self.ask("Set a timer")
        self.assertEqual(self.pick(self.ask("Set a timer"), "5 minutes")["kind"], "result")
        self.assertEqual(self.labels(), [("", 300), ("", 1200)])

    def test_list_and_cancel_in_words(self):
        self.assertEqual(self.ask("What timers are running?")["title"], "No timers running")
        self.assertIn("No timer", self.ask("Cancel the timer")["title"])
        self.ask("Set a 10 minute timer for tea")
        self.assertIn("10 minutes left", self.ask("How much time is left on my timer?")["title"])
        self.ask("Set a 20 minute timer for pizza")
        listed = self.ask("What timers are running?")
        self.assertIn("Tea: 10 minutes left", listed["body"])
        self.assertEqual(len(listed["choices"]), 2)
        which = self.ask("Cancel the timer")
        self.assertEqual((which["title"], len(which["choices"])), ("Which one?", 2))
        self.assertEqual(self.labels(), [("tea", 600), ("pizza", 1200)])
        self.ask("Cancel the tea timer")
        self.assertEqual(self.labels(), [("pizza", 1200)])
        self.ask("Undo that")
        self.assertEqual(self.labels(), [("tea", 600), ("pizza", 1200)])
        self.pick(self.ask("Show my timers"), "pizza")
        self.assertEqual(self.labels(), [("tea", 600)])
        self.ask("Set a 20 minute timer for pizza")
        self.ask("Cancel all timers")
        self.assertEqual(self.labels(), [])

    def test_a_reminder_says_the_day_and_time(self):
        done = self.ask("Bro, remind me the day after tomorrow at 6 PM to call Oz and Nevan")
        self.assertRegex(done["title"], r"^\w+day at 6 PM: call Oz and Nevan$")
        self.assertEqual((done["kind"], done["spoken"]), ("result", done["title"] + "."))
        self.assertEqual([i.what for i in book.read()], ["call Oz and Nevan"])
        self.ask("Put it back")
        self.assertEqual(book.read(), [])

    def test_two_times_are_a_question(self):
        card = self.ask("Remind me every day at 6 to walk the dog")
        self.assertEqual(card["spoken"], "Every day at 6 AM, or every day at 6 PM?")
        self.assertEqual(book.read(), [])
        self.assertEqual(self.pick(card, "6 PM")["kind"], "result")
        self.assertEqual([(i.every, i.at[-5:]) for i in book.read()], [("day", "18:00")])
        self.ask("Remind me every day at 7 to stretch")
        self.assertEqual(self.ask("in the morning")["kind"], "result")
        self.assertEqual([(i.every, i.at[-5:]) for i in book.read() if i.what == "stretch"], [("day", "07:00")])

    def test_the_time_can_come_in_the_next_sentence(self):
        self.ask("Remind me to water the plants")
        self.assertEqual(book.read(), [])
        self.ask("the day after tomorrow at 9 am")
        self.assertEqual([(i.what, i.at[-5:]) for i in book.read()], [("water the plants", "09:00")])

    def test_when_i_get_back_move_and_forget(self):
        self.assertEqual(self.ask("Remind me when I get back to eat")["title"], "When you get back: eat")
        self.ask("Remind me the day after tomorrow at 6 pm to call Oz")
        self.assertRegex(self.ask("Move the Oz reminder to 7")["spoken"], r"^Moved to .+ at 7 PM\.$")
        self.assertEqual([i.at[-5:] for i in book.read() if i.what == "call Oz"], ["19:00"])
        self.assertEqual(self.ask("Forget the reminder about Oz")["spoken"], "It’s off the list.")
        self.assertEqual([i.what for i in book.read()], ["eat"])
        self.assertEqual(self.ask("Put it back")["title"].partition(": ")[2], "call Oz")
        self.assertEqual(self.ask("What reminders do I have?")["spoken"].partition(".")[0], "2 reminders")

    def test_spoken_ones_are_set_at_once_and_clearing_them_all_waits(self):
        done = self.say("Remind me the day after tomorrow at 6 pm to call Oz")
        self.assertEqual((done["kind"], done["prompt"]), ("result", w.SAID_UNDO))
        self.assertRegex(done["spoken"], r"^\w+day at 6 PM: call Oz\.$")
        self.assertRegex(self.say("Wake me up the day after tomorrow at 7 am")["spoken"], r"^Alarm, \w+day at 7 AM\.$")
        self.assertEqual(self.say("Forget the reminder about Oz")["spoken"], "It’s off the list.")
        self.assertEqual([i.what for i in book.read()], [""])
        self.say("Put it back")
        self.assertEqual(sorted(i.what for i in book.read()), ["", "call Oz"])
        held = self.say("Forget all my reminders and alarms")
        self.assertEqual((held.get("waits"), held["spoken"]), (True, w.WAITS["several"]))
        self.assertEqual(len(book.read()), 2)
        self.assertEqual(self.approve(held)["spoken"], "All 2 are off the list.")
        self.assertEqual(book.read(), [])
        self.assertEqual(self.say("Put it back")["spoken"], "All 2 are back.")
        self.assertEqual(len(book.read()), 2)

    def test_the_next_words_can_say_what_it_is_about(self):
        done = self.ask("Remind me in 20 minutes")
        self.assertTrue(done["spoken"].endswith("Remind you of what?"))
        self.assertEqual([i.what for i in book.read()], [""])
        self.ask("the oven")
        self.assertEqual([i.what for i in book.read()], ["the oven"])
        self.ask("What time is it?")
        self.assertEqual([i.what for i in book.read()], ["the oven"])

    def test_only_a_plain_request_starts_one(self):
        for text in ("Don't set a timer for ten minutes", "What would set a timer for ten minutes do?",
                     "Should I set a timer for ten minutes?", "How do timers work?", "Set a timer for ten minutes tomorrow",
                     "Set a timer for 9 days", "Don't remind me at 6", "How do reminders work?", "Can you wake the screen at 7?", "Cancel the stay awake timer", "What is the command to set a timer for ten minutes?"):
            self.ask(text)
            self.assertEqual(self.labels(), [], text)

    def test_a_timer_that_cannot_start_says_so(self):
        with patch.dict(os.environ, BROS_TIMER_SYSTEMD_RUN="/usr/bin/false"):
            failed = self.ask("Set a timer for ten minutes")
        self.assertEqual(failed["phase"], "failed")
        self.assertEqual(self.labels(), [])
        self.assertEqual((failed["title"], failed["body"]), ("I couldn’t start that timer", "Sign out and back in, then ask me again."))
        self.assertEqual(failed["spoken"], "I couldn’t start that timer. Sign out and back in, then ask me again.")

    def test_what_he_says(self):
        self.assertEqual(self.ask("What timers are running?")["spoken"], "No timers running.")
        self.assertEqual(self.ask("Set a timer")["spoken"], "How long?")
        with patch.object(voice_setting, "do_it", return_value=False):
            waiting = self.say("Set a timer for ten minutes")
            self.assertEqual(waiting["spoken"], "10 minutes. Enter starts it.")  # no voice approves a card
        heard = {self.say("Set a timer for ten minutes")["spoken"] for _ in range(3)}  # said out loud, it starts
        self.assertEqual(heard, {"10 minutes. Starting now.", "10 minutes, counting down.", "10 minutes on the clock."})
        self.ask("Cancel all timers")
        self.assertIn(self.ask("Set a 10 minute timer for tea")["spoken"],
                      ("Tea, 10 minutes.", "Tea. 10 minutes, counting down.", "Tea. 10 minutes on the clock."))
        self.assertEqual(self.ask("How much time is left on my timer?")["spoken"], "Tea, 10 minutes left.")
        self.ask("Set a timer for twenty minutes")
        self.assertEqual(self.ask("Show my timers")["spoken"], "2 timers. Tea is next, with 10 minutes left.")
        asked = self.ask("Cancel the timer")
        self.assertEqual((asked["spoken"], asked["prompt"]), ("Which one? Tea or the 20-minute one?", "Which one?"))
        with patch.object(voice_setting, "do_it", return_value=False):
            sure = self.say("the twenty minute one")
            self.assertEqual(sure["spoken"], "Cancel the 20-minute timer? Press Enter.")
        self.ask("Cancel the timer")
        self.assertEqual(self.say("the twenty minute one")["spoken"], "Canceled the 20-minute timer.")  # a bare name answers
        self.assertEqual(self.ask("Put it back")["spoken"], "The 20-minute timer is back. 20 minutes left.")
        self.assertEqual(self.labels(), [("tea", 600), ("", 1200)])
        self.ask("Show my timers")
        for other in ("what's the weather", "set a timer for five minutes tomorrow", "cancel that"):
            self.assertNotIn("review", self.ask(other), other)  # only a name on the card answers
        self.assertEqual(self.ask("Cancel all timers")["spoken"], "Canceled all 2.")
        self.assertEqual(self.ask("Undo that")["spoken"], "All 2 are back.")


if __name__ == "__main__":
    unittest.main()
