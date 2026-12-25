"""tools/testguard run python3 -IB bigbro/test/t_decision.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from controls import Control, lookup, notices
from lingo import env
import decision
import session
import voice_setting
import words as w


class Decisions(SessionCase):
    def test_spoken_switches_use_the_reviewed_owner_and_report_the_result(self):
        voice_setting.save(False, key="hey_bro")
        service = self.enterContext(patch.object(voice_setting, "set_service", wraps=voice_setting.set_service))
        for name in ("T3", "t three", "tee three", "T-3"):
            for ending in ("aloud", "out loud", "allowed"):
                line = f"read my new {name} messages {ending}"
                matches, status = session.grammar.resolve(line, cat=session.sentences(), fuzzy=False)
                self.assertEqual(status, "ok", line)
                self.assertEqual(matches[0].argv, ["bigbro", "set", "t3_aloud", "on"])
                card = self.send("dictate", text=line)
                self.assertTrue(card["voiceReview"])
                self.assertIn("T3 messages", card["spoken"])
                self.assertEqual(voice_setting.read(), {"hey_bro": False})
        service.assert_not_called()
        saved = self.approve(card)
        self.assertEqual(voice_setting.read(), {"hey_bro": False, "t3_aloud": True})
        service.assert_called_once_with("t3_aloud", True, "bros-t3-aloud.service", "Reading T3 aloud", None)
        for text in (saved["written"], session.speech.answer(saved)):
            self.assertIn("Read new T3 messages aloud", text)
            self.assertIn("On", text)
        for line in ("stop reading my new tee three replies out loud", "turn off T-3 reading",
                     "disable reading T three messages", "stop reading T3 allowed"):
            card = self.send("dictate", text=line)
            self.assertEqual(card["target"], "Off")
        self.approve(card)
        self.assertEqual(voice_setting.read(), {"hey_bro": False, "t3_aloud": False})
        self.assertFalse(service.call_args.args[1])
        self.approve(self.send("dictate", text="Reset reading T3 messages aloud"))
        self.assertEqual(voice_setting.read(), {"hey_bro": False})
        with patch.object(voice_setting, "wake_available", return_value=True):
            self.approve(self.send("dictate", text="Turn on Hey Bro"))
        self.assertEqual(voice_setting.read(), {"hey_bro": True})
        self.assertEqual(service.call_args.args[2], "bros-hey-bro.service")
        saved = self.approve(self.send("dictate", text="Speak while I wait"))
        self.assertIn("Speak while I wait", saved["spoken"])
        self.assertEqual(voice_setting.read(), {"hey_bro": True, "voice": True})
        self.assertIn("review", self.send("dictate", text="Start reading my T3 messages"))

    def test_unresolved_setting_asks_before_review(self):
        for line in ("Turn on voice", "Turn on reading aloud", "Read my T3 notices out loud", "Turn off check every fille",
                     "Hide the batter"):
            menu = self.send("dictate", text=line)
            self.assertIn("Did you mean", menu["spoken"], (line, menu))
            self.assertEqual(len(menu["choices"]), 2)
            self.assertNotIn("review", menu)
            self.assertIsNone(self.s.reviewer())
            self.assertIn("review", self.send("dictate", text="First."))
        self.assertEqual(voice_setting.read(), {})
        self.assertFalse(self.local.exists())
        self.assertNotIn("review", self.send("dictate", text="Don't read my T3 messages aloud"))

    def test_failed_wake_setup_cannot_exit_session_or_change_another_switch(self):
        voice_setting.save(True)
        card = self.send("dictate", text="Turn on Hey Bro")
        with patch.object(voice_setting, "wake_available", return_value=False):
            self.assertEqual(self.approve(card)["phase"], "failed")
        self.assertEqual(voice_setting.read(), {"voice": True})

    def test_voice_does_not_execute_even_a_clear_change(self):
        for line in ("Hide the battery.", "Hey Bro, hide the batteri.", "Hide the battery, please."):
            card = self.send("dictate", text=line)
            self.assertIn("review", card, card)
            self.assertFalse(self.local.exists())
        self.send("dictate", text="Make the notices stay longer.")
        self.assertIn("review", self.send("dictate", text="First."))
        self.assertIsNone(notices.explicit("duration"))
        self.assertNotIn("review", self.ask("hide the battery"))
        self.assertTrue(self.local.exists())

    def test_picking_a_spoken_clause_still_requires_review(self):
        menu = self.send("dictate", text="Hide the battery and turn on dark mode.")
        self.assertIn("review", self.send("choose", id=menu["choices"][0]["id"]))
        self.assertFalse(self.local.exists())

    def test_disk_then_memory_and_back(self):
        self.addCleanup(self.send, "fold")
        (Path.home() / "Downloads").mkdir()
        (Path.home() / "Downloads/movie").write_bytes(bytes(2**18))
        with patch.object(self.s.plans, "find", return_value=None):
            self.assertEqual(self.ask("whats filling my disc")["title"], w.UNKNOWN)
            self.assertIn("storage", self.send("dictate", text="Hey Bro, what's filling my disc?"))
            self.send("dictate", text="What about memory?")
            self.assertIn("storage", self.send("dictate", text="Go back."))

    def test_voice_choice_and_miss(self):
        choices = self.send("dictate", text="Why is it lo?")
        self.assertEqual(len(choices["choices"]), 2)
        for item in choices["choices"]:
            self.assertIn(item["text"], choices["spoken"])
        second = choices["choices"][1]["text"]
        answer = self.send("dictate", text="Second.")
        self.assertEqual(answer["ability"], "performance." + second.split()[-1])
        with patch.object(self.s.plans, "find", return_value=None):
            missed = self.send("dictate", text="Who painted the Mona Lisa?")
            self.assertIn(missed["choices"][0]["text"], missed["spoken"])

    def test_replace_one_choice_without_an_intermediate_write(self):
        self.ask("Make notices stay longer")
        self.ask("first")
        self.assertIn("7.5 seconds", self.ask("Why?")["written"])
        card = self.ask("Undo that and try the second one")
        self.assertIn("150%", card["target"])
        self.assertEqual(notices.explicit("duration"), 125)
        self.approve(card)
        self.assertEqual(notices.explicit("duration"), 150)
        self.ask("undo that")
        self.assertIsNone(notices.explicit("duration"))

    def test_follow_up_needs_one_current_choice_in_this_window(self):
        self.ask("Make notices stay longer")
        self.ask("first")
        other = self.ask("No, the other one")
        self.assertEqual([c["duration"] for c in other["choices"]], [150, 200])
        self.assertIn("review", self.ask("first"))
        self.assertEqual(notices.explicit("duration"), 125)
        notices.save("duration", 175)
        self.assertNotIn("review", self.ask("a bit more"))
        self.assertEqual(notices.explicit("duration"), 175)
        self.ask("set notices duration 125")
        self.ask("Make notices stay longer")
        self.ask("first")
        card = self.ask("No, the other one")
        self.assertIn("200%", card["target"])
        self.send("fold")
        self.send("open")
        self.assertNotIn("review", self.ask("a bit more"))
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.assertEqual(notices.explicit("duration"), 150)

    def test_asking_about_a_choice_or_difference_never_selects_it(self):
        with patch.object(self.s.plans, "find", side_effect=AssertionError("unrelated lookup")):
            self.assertIn("?", self.ask("Which was the second one again?")["title"])
            self.ask("Make notices stay longer")
            self.assertIn("150%", self.ask("What was the second option?")["title"])
            self.assertIsNone(notices.explicit("duration"))
            self.review("first")
            preview = self.ask("What would that change?")
            self.assertIn("100%", preview["body"])
            self.assertIn("125%", preview["body"])
            self.assertIsNone(notices.explicit("duration"))
            self.ask("set notices duration 150")
            self.assertIn("150%", self.ask("So what changed?")["body"])

    def test_clear_setting_and_return_need_no_second_gesture(self):
        saved = self.ask("Hide the battery")
        self.assertEqual(saved.get("kind"), "result", saved)
        self.assertIs(json.loads(self.local.read_text())["show_battery"], False)
        self.assertNotIn("review", saved)
        self.assertIn(w.PUT_BACK, saved["written"])
        self.assertIsNone(self.s.preferences.review)
        self.assertNotIn("ts_cell", self.toml.read_text())
        self.assertEqual(self.ask("what’s the command for that")["code"], "bro set bar show battery false")
        self.assertEqual(self.ask("put it back").get("kind"), "result")
        self.assertNotIn("show_battery", json.loads(self.local.read_text()))
        self.assertIn("ts_cell", self.toml.read_text())

    def test_vague_request_then_exact_selection(self):
        menu = self.ask("Make notices stay longer")
        self.assertIsNone(notices.explicit("duration"))
        self.assertEqual(len(menu["choices"]), 3)
        self.assertNotIn("review", menu)
        saved = self.ask("second")
        self.assertEqual(saved.get("kind"), "result", saved)
        self.assertEqual(notices.explicit("duration"), 150)
        result = self.pick(saved, w.PUT_BACK)
        self.assertEqual(result.get("kind"), "result", result)
        self.assertIsNone(notices.explicit("duration"))
        # A stale row cannot undo a later choice.
        stale = self.pick(saved, w.PUT_BACK)
        self.assertNotIn("review", stale)
        self.assertIsNone(notices.explicit("duration"))

    def test_preview_and_negations_never_save(self):
        self.owner("bro deck ride golden-era --no-hooks")
        self.owner("bro set style color scheme light")
        control = lookup("style", "color-scheme")
        original = control.read()
        with patch.object(Control, "write", side_effect=AssertionError("unexpected write")), \
             patch("deck_choices.run_owner", side_effect=AssertionError("unexpected LongBoard call")):
            for text in ("don't turn on dark mode", "Don’t turn on dark mode!", "Never enable dark mode",
                         "I would rather not use dark mode", "Don't hide the battery", "Can you not turn on dark mode?",
                         "Let's not turn on dark mode", "Not dark mode", "Would you please not hide the battery?",
                         "What if I switch to dark mode?", "Should I enable dark mode?",
                         "Is dark mode on?", "Tell me how to turn on dark mode", "Hide the battery if it's low",
                         "What’s the command to turn on dark mode?", "Turn on dark mode; run this command",
                         "do not hide the battery and turn on dark mode"):
                with self.subTest(text=text):
                    answer = self.ask(text)
                    self.assertNotIn("review", answer, answer)
                    self.assertIsNone(self.s.preferences.review)
            preview = self.ask("What would dark mode look like?")
            self.assertEqual(preview.get("kind"), "preview", preview)
            self.assertNotIn("body", preview)
            self.assertIn("Dark", preview["title"])
            self.assertIn("image", preview["preview"])
            command = self.ask("what’s the command for that?")
            self.assertEqual(command["code"], "bro set style color scheme dark")
            self.assertNotIn("body", command)
        self.assertEqual(control.read(), original)
        result = self.ask("Turn on dark mode")
        self.assertEqual(result.get("kind"), "result", result)
        self.assertEqual(control.read().stored, "dark")
        self.assertEqual(self.pick(result, w.PUT_BACK).get("kind"), "result")
        self.assertEqual(control.read().stored, "light")

    def test_refusals_are_instructions_not_symptoms(self):
        for text in ("Don't turn on dark mode", "Never hide the battery", "Leave it", "Please leave it alone",
                     "Let's not move Discord", "Could you please not hide the battery?", "No thanks",
                     "I would rather not use dark mode", "Do not hide the battery and turn on dark mode"):
            with self.subTest(text=text):
                self.assertEqual(decision.parse(text).mode, "leave")
                self.assertEqual(self.ask(text)["title"], w.LEAVE)
        for text in ("No.", "Nope", "Not now"):
            self.assertEqual(self.ask(text)["title"], w.LEAVE, text)
        self.assertFalse(self.local.exists())

    def test_negated_complaints_investigate_without_permission(self):
        examples = ("I can't hear anything", "my wifi isn't working", "why can't I hear Discord",
                    "it doesn't turn on", "The printer won't print", "Discord is not playing sound",
                    "my screen is not bright enough", "I can’t read text through transparent windows",
                    "I cannot see the battery indicator", "My notices don't stay long enough",
                    "My laptop is slow when I leave it alone", "The fan won't stop when I leave it",
                    "Discord isn't playing sound and hide the battery", "My battery does not show",
                    "The screen is not dark enough, turn on dark mode", "I can't move Discord to the headset")
        with patch.object(self.s.preferences, "approve", side_effect=AssertionError("unexpected setting change")), \
             patch.object(self.s.playback, "approve", side_effect=AssertionError("unexpected audio change")), \
             patch.object(Control, "write", side_effect=AssertionError("unexpected write")):
            for text in examples:
                with self.subTest(text=text):
                    self.assertEqual(decision.parse(text).mode, "question")
                    answer = self.ask(text)
                    self.assertNotEqual(answer["title"], w.LEAVE, answer)
                    self.assertNotIn("review", answer, answer)
                    self.assertIsNone(self.s.preferences.review)
                    self.assertIsNone(self.s.playback.review)
            self.assertEqual(self.ask(examples[0]).get("ability"), "playback.level")
            for i in (2, 5):
                self.assertEqual(self.ask(examples[i]).get("ability"), "playback.route")
            self.assertTrue(self.ask(examples[9])["choices"])
            self.assertEqual(self.ask(examples[10]).get("ability"), "performance.slow")
            self.assertEqual(self.ask(examples[11]).get("ability"), "performance.loud")
        self.assertFalse(self.local.exists())
        self.assertIsNone(notices.explicit("duration"))

    def test_two_requests_are_never_run_together(self):
        for join in (" and ", ", then ", "; ", " or ", ". ", " & ", " plus ", " then "):
            text = "Hide the battery" + join + "set notices duration 150"
            answer = self.ask(text)
            self.assertEqual(len(answer.get("choices", [])), 2, answer)
            self.assertIn("battery", answer["written"])
            self.assertIn("notices", answer["written"])
            self.assertFalse(self.local.exists())
            self.assertIsNone(notices.explicit("duration"))
        selected = self.ask("second")
        self.assertEqual(selected.get("kind"), "result", selected)
        self.assertFalse(self.local.exists())
        self.assertEqual(notices.explicit("duration"), 150)
        self.ask("undo")
        question = self.ask("Hide the battery and set notices duration 150")
        saved = self.pick(question, "battery")
        self.assertEqual(saved.get("kind"), "result")
        self.assertIsNone(notices.explicit("duration"))

    def test_only_independent_jobs_get_a_choice(self):
        with patch.object(self.s.plans, "find", return_value=None) as find:
            for text in ("My fan is loud, especially in the evening", "What’s the difference between dark mode and light mode?",
                         "Hide the battery, if that would help", "hide the battery; words I made up"):
                view = self.ask(text)
                self.assertFalse(self.s.clauses, text)
                self.assertEqual(find.call_args.args, (decision.normalized(text),))
                self.assertNotIn("review", view)
                self.assertFalse(self.local.exists())
            answer = self.ask("Hide the battery, if possible, and turn on dark mode")
            self.assertEqual([c["text"] for c in answer["choices"]], ["Hide the battery", "Turn on dark mode"])
            self.assertFalse(self.local.exists())

    def test_a_keyword_alone_does_not_diagnose_or_move_sound(self):
        with patch.object(self.s.plans, "find", return_value=None) as find:
            self.assertEqual(self.ask("What does a fan in a truck do?")["title"], w.UNKNOWN)
            find.assert_called_once()
            answer = self.ask("Set my sound to half")
            self.assertEqual(answer.get("ability"), "sound.set")
            self.assertIn(answer["title"], (w.NO_AUDIO, w.LEVEL_MISSING["output"]))
            self.assertNotIn("review", answer)

    def test_unavailable_requests_offer_a_relevant_way_forward_without_acting(self):
        with patch.object(self.s.plans, "find", side_effect=AssertionError("wrong topic")):
            for text, hint in (("Power off, please", "Shut down"), ("Open my browser", "Alt+I"),
                               ("Find a gift online", "Alt+I"), ("Put on some jazz", "music player"),
                               ("Change the desktop background, something green", "Open Wallpapers")):
                answer = self.ask(text)
                self.assertIn(hint, answer["written"])
                self.assertNotIn("review", answer)
                self.assertNotIn("handoff", answer)
            with patch("preferences.subprocess.Popen") as launch:
                self.pick(answer, "Open Wallpapers")
                self.assertEqual(launch.call_args.args[0][-2:], ["studio", "wallpapers"])

    def test_a_spoken_yes_keeps_the_card_and_approves_nothing(self):
        card = self.send("dictate", text="Speak while I wait")
        for text in ("Yes.", "Yes please", "Okay.", "Hey Bro, do it", "Yes, save it."):
            again = self.send("dictate", text=text)
            self.assertEqual(again["review"], card["review"], text)
            self.assertEqual(again["title"], card["title"])
            self.assertEqual(again["spoken"], "I can’t take a yes by voice. Press Enter.")
            self.assertEqual(again["prompt"], f"Press Enter or click “{card['confirm']}” to approve this.")
            self.assertEqual(voice_setting.read(), {})
        self.assertNotIn("review", self.send("dictate", text="Yes, but not that one"))
        card = self.send("dictate", text="Speak while I wait")
        self.send("dictate", text="Yes")
        self.approve(card)
        self.assertEqual(voice_setting.read(), {"voice": True})
        self.assertNotIn("review", self.send("dictate", text="Yes"))  # No card is waiting now.

    def test_common_requests_point_at_what_does_them(self):
        for text in ("Set a timer for 10 minutes", "Restart my computer", "Check for updates"):
            card = self.ask(text)
            self.assertEqual((card["title"], card["body"], card["code"]),
                             (w.NOT_HERE, w.IN_TERMINAL, "bro " + text.lower()))
            self.assertNotIn("review", card)
        code = self.ask("Remind me to call mom's friend in 5 minutes")["code"]
        self.assertEqual(session.shlex.split(code)[:4], ["bro", "bar", "timer", "5m"])
        for text, line in (("Lock the screen", "Press Super+L to lock the screen."), ("Take a screenshot", "Super+Print"),
                           ("Open Firefox", "Super+Space"), ("Thanks!", "Anytime."), ("Thank you", "Anytime.")):
            card = self.ask(text)
            self.assertIn(line, card["title"], text)
            self.assertNotIn("code", card)
        card = self.ask("Who are you?")
        self.assertEqual(card["title"], f"I’m {w.UI['name']}.")
        self.assertEqual([c["id"] for c in card["choices"]], [c["id"] for c in self.ask("Help")["choices"]])
        self.assertNotEqual(self.ask("Turn the brightness up")["title"], w.NOT_HERE)

    def test_listening_answers_say_what_opens_the_microphone_now(self):
        hearing = ("Are you listening?", "Are you listening to me?", "Can you hear me?", "Who can hear me?", "Do you record me?",
                   "Do you send my voice anywhere?", "Do you save what I say?")
        sharing = ("Is this private?", "Is it private?", "Does anything leave my computer?",
                   "Does this send my data anywhere?", "Is this computer spying on me?")
        muted = env.state_dir() / "mixer/microphone-off"
        muted.parent.mkdir(parents=True, exist_ok=True)
        t3 = self.enterContext(patch.object(session.advice.shutil, "which", return_value=None))
        waiting = "I’m listening for “Hey Bro”."
        off = "Microphone is off. Click the microphone on Top Shelf to turn it on."
        for kit, mic, wake, title in ((False, False, True, "I can’t hear you."), (True, False, True, off), (True, False, False, off),
                                      (True, True, True, waiting), (True, True, False, "I listen when you ask, not before.")):
            voice_setting.save(wake, key="hey_bro")
            muted.unlink(missing_ok=True) if mic else muted.touch()
            with patch.object(voice_setting, "kit", return_value=kit):
                for text in hearing + sharing:
                    t3.return_value = None
                    card = self.ask(text)
                    self.assertEqual(card["title"], title, text)
                    self.assertIn(w.LEAVES_NOTHING, card["body"])
                    self.assertNotIn("review", card)
                    names = [c["text"] for c in card["choices"]]
                    self.assertEqual("Stop listening for “Hey Bro”" in names, kit and wake, text)
                    self.assertEqual("Open Privacy" in names, text in sharing, text)
                    t3.return_value = "/usr/bin/t3"
                    body = self.ask(text)["body"]
                    self.assertIn(w.LEAVES_T3, body)
                    self.assertNotIn(w.LEAVES_NOTHING, body)
                for text in ("Can you hear me?", "Is this private?"):
                    self.assertEqual(self.send("dictate", text=text)["spoken"], title)
                if kit and wake:
                    self.assertIn("review", self.pick(self.ask("Can you hear me?"), "Stop listening for “Hey Bro”"))
                for text in ("Stop listening", "Stop listening to me", "Don't listen", "Please do not listen to me"):
                    card = self.ask(text)
                    if wake:
                        plain = self.ask("Turn off Hey Bro")
                        self.assertEqual((card["title"], card["target"]), (plain["title"], "Off"), text)
                        self.assertIn("review", card)
                    else:
                        self.assertEqual(card["title"], title, text)

    def test_question_word_alone_cannot_choose_a_topic(self):
        self.assertEqual(self.ask("Who painted the Mona Lisa?")["title"], w.UNKNOWN)

    def test_broader_action_and_manual_review_remain_proposals(self):
        card = self.ask("set bar power button false")
        self.assertIn("review", card, card)
        self.assertFalse(self.local.exists())
        card = self.review("hide the battery")
        self.assertIn("review", card, card)
        self.assertFalse(self.local.exists())
        self.ask("do not hide the battery")
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.assertFalse(self.local.exists())
        with patch.object(Control, "write", side_effect=AssertionError("the planner acted")):
            proposal = self.s.plan("settings.change", setting="notices.duration", value=150)
            self.assertIn("review", proposal)
        self.assertIsNone(notices.explicit("duration"))

    def test_failed_verification_returns_to_inherited_and_saved(self):
        for original in (None, 125):
            if original is not None:
                notices.save("duration", original)
            with patch.object(Control, "confirmed", side_effect=[False, True]):
                view = self.ask("set notices duration 150")
            self.assertEqual(view["title"], w.SETTING_FAILED, view)
            self.assertIn("back", view["body"])
            self.assertEqual(notices.explicit("duration"), original)
            self.assertIsNone(self.s.preferences.undo)

    def test_rollback_stops_at_a_manual_change(self):
        def reject_after_edit(observed):
            notices.save("duration", 190)
            return False
        with patch.object(Control, "confirmed", side_effect=reject_after_edit):
            view = self.ask("set notices duration 150")
        self.assertEqual(view["title"], w.SETTING_FAILED)
        self.assertEqual(view["body"], w.SETTING_LEFT)
        self.assertEqual(notices.explicit("duration"), 190)

    def test_late_writer_picking_the_same_value_owns_that_choice(self):
        save = notices.save
        def also_save(*args, **kwargs):
            save("duration", 150)
            return save(*args, **kwargs)
        with patch.object(notices, "save", side_effect=also_save):
            answer = self.ask("set notices duration 150")
        self.assertEqual(answer["title"], w.SETTING_STALE)
        self.assertEqual(notices.explicit("duration"), 150)
        self.assertIsNone(self.s.preferences.undo)

    def test_no_truncated_or_injected_action(self):
        self.ask("first and second")
        self.assertNotIn("review", self.ask("first"))
        for text in ("hide the battery" + " " * 250 + "and set notices duration 150",
                     "set notices duration 150 && echo hidden", "set notices duration 150 | echo bad",
                     "hide the battery $(do something)", "turn on dark mode\nrm -rf /"):
            self.ask(text)
            self.assertFalse(self.local.exists())
            self.assertIsNone(notices.explicit("duration"))


if __name__ == "__main__":
    unittest.main()
