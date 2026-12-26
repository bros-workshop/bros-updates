"""tools/testguard run python3 -IB bigbro/test/t_couch.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import ast
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import abilities
import book
import bro_privacy
import copy_checks
import decision
import doing
import pad_answer
import plugged
import put_back
import session
import sound
import voice_setting
import words as w

SOURCE = Path(abilities.__file__).parent


class Registry(unittest.TestCase):
    def test_everything_that_acts_says_what_a_spoken_request_does(self):
        proposals = set()
        for path in SOURCE.glob("*.py"):
            for kind in [n for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.ClassDef)]:
                for part in kind.body:
                    named = (isinstance(part, ast.FunctionDef) and part.name == "ability"
                             or isinstance(part, ast.Assign) and getattr(part.targets[0], "id", "") == "ability")
                    if named:
                        proposals |= {n.value for n in ast.walk(part) if isinstance(n, ast.Constant) and "." in str(n.value)}
        proposals -= {"screenshots.", "do."}  # joined to their action
        self.assertLessEqual(proposals, abilities.REGISTRY.keys())
        for name, ability in abilities.REGISTRY.items():
            if ability.changes or name in proposals:
                self.assertIsNot(ability.said, abilities.Ability.said, name + " does not say")
                self.assertIn(ability.said, {abilities.STARTS, abilities.TIGHTENS, *w.WAITS}, name)
            if ability.said in (abilities.STARTS, abilities.TIGHTENS) and ability.changes:
                # These start without one: the password, any key, Phone's button and plugging it in again are the way back.
                self.assertTrue(ability.undo or name in ("awake.lock", "do.lock", "do.sleep", "do.phone-off", "plugged.eject"), name + " cannot be put back")

    def test_one_that_says_nothing_waits(self):
        self.assertTrue(abilities.hold(object()))
        with patch.dict(abilities.REGISTRY, {"new.thing": abilities.Ability({}, "", True, "")}):
            self.assertEqual(abilities.hold(SimpleNamespace(ability="new.thing")), w.WAITS["unstated"])

    def test_a_guard_has_a_direction(self):
        def level(kind, value, muted):
            return sound.Level(kind, "key", "Label", value, muted, ((1, 2),), True)

        def held(kind, before, after, undo=False):
            return abilities.hold(sound.Change(level(kind, *before), level(kind, *after), undo))

        self.assertFalse(held("input", (60, False), (60, True)))           # microphone off
        self.assertEqual(held("input", (60, True), (60, False), True), w.WAITS["microphone"])  # and undoing that
        self.assertEqual(held("input", (60, True), (60, False)), w.WAITS["microphone"])
        self.assertEqual(held("input", (0, False), (40, False)), w.WAITS["microphone"])
        self.assertFalse(held("output", (40, True), (40, False)))
        self.assertFalse(held("output", (40, False), (90, False)))
        self.assertEqual(held("output", (95, False), (105, False)), w.WAITS["loud"])
        self.assertFalse(held("output", (120, False), (105, False)))


class Couch(SessionCase):
    def say(self, text, **more):
        return self.send("dictate", text=text, **more)

    def shown(self):
        return "false" not in self.local.read_text() if self.local.exists() else True

    def test_a_clear_request_starts_and_goes_back_by_voice(self):
        done = self.say("Hide the battery")
        self.assertEqual((done["kind"], done["prompt"]), ("result", w.SAID_UNDO))
        self.assertFalse(self.shown())
        self.assertLessEqual(len(done["spoken"].split()), 8)
        self.assertEqual(self.say("Hey Bro, put it back.")["kind"], "result")
        self.assertTrue(self.shown())

    def test_a_timer_starts_and_goes_back(self):
        with patch.dict(_tg_o.environ, {"BROS_TIMER_" + t: "/usr/bin/true" for t in
                                        ("SYSTEMD_RUN", "SYSTEMCTL", "NOCTALIA", "NOTIFY_SEND", "BRO")}):
            self.assertEqual(self.say("Set a timer for ten minutes.")["ability"], "timer.ask")
            self.assertEqual([t.length for t in book.read()], [600])
            self.say("Undo that")
            self.assertEqual(book.read(), [])

    def test_unsure_asks_and_an_answer_settles_it(self):
        asked = self.say("Turn off check every fille")
        self.assertIn("Did you mean", asked["spoken"])
        self.say("Never mind")
        # The recording started in the middle of a word, so even clear words may be half of them.
        for answer, shown in (("No.", True), ("Yes, please.", False)):
            asked = self.say("hide the battery", clipped=True)
            self.assertTrue(asked["asks"], asked)
            self.assertIn("Yes or no?", asked["spoken"])
            self.assertTrue(self.shown())
            self.say(answer)
            self.assertEqual(self.shown(), shown)

    def test_one_breath_is_one_change(self):
        menu = self.say("Hide the battery and turn on dark mode and make the pointer bigger")
        self.assertNotIn("review", menu)
        self.assertTrue(self.shown())
        self.assertEqual(self.say("First.")["kind"], "result")
        self.assertFalse(self.shown())

    def test_a_long_run_of_changes_checks_that_somebody_is_there(self):
        for family in ("sound", "timer", "screen"):
            self.s.streak.add(family)
        asked = self.say("Hide the battery", follow=True)
        self.assertIn(w.SAID_ENOUGH, asked["spoken"])
        self.assertTrue(self.shown())
        self.assertEqual(self.say("Yes", follow=True)["kind"], "result")
        self.assertEqual(self.say("Put it back", follow=True)["kind"], "result")
        self.s.streak.update(("sound", "timer", "screen"))
        self.assertEqual(self.say("Hide the battery")["kind"], "result")  # woken again

    def test_tightening_starts_and_loosening_waits(self):
        voice_setting.save(True, key="t3_aloud")
        with patch.object(voice_setting, "set_service", side_effect=lambda key, value, *_:
                          voice_setting.save(value, key=key)):
            self.assertEqual(self.say("Stop reading my T3 messages aloud")["kind"], "result")
            self.assertIs(voice_setting.read()["t3_aloud"], False)
            for line in ("Put it back", "Read my new T3 messages aloud"):
                card = self.say(line)
                self.assertEqual((card["spoken"], card["prompt"]), (w.WAITS["aloud"],) * 2, line)
                self.assertEqual(self.say("Yes")["review"], card["review"])
                self.assertIs(voice_setting.read()["t3_aloud"], False)
            self.assertEqual(self.approve(card)["kind"], "result")
        self.assertIs(voice_setting.read()["t3_aloud"], True)
        self.assertIn("review", self.say("Turn off check every file"))
        self.assertIsNone(copy_checks.explicit("check_every_file"))
        self.assertEqual(self.say("Forget my clipboard when I restart")["kind"], "result")
        self.assertIn("review", self.say("Keep my clipboard history"))
        self.assertIs(bro_privacy.explicit(), True)

    def test_the_switch_itself(self):
        self.assertTrue(voice_setting.do_it())
        self.assertEqual(self.say("Wait for Enter when I talk")["kind"], "result")
        self.assertFalse(voice_setting.do_it())
        card = self.say("Hide the battery")
        self.assertIn("review", card)
        self.assertTrue(self.shown())
        self.assertEqual(self.say("yes")["review"], card["review"])
        card = self.say("Do it when I say it")
        self.assertFalse(voice_setting.do_it())
        self.approve(card)
        self.assertTrue(voice_setting.do_it())
        voice_setting.path().write_text("not json")
        self.assertFalse(voice_setting.do_it())

    def test_put_it_back_outlives_the_glass(self):
        self.say("Hide the battery")
        for later, back in ((put_back.KEEP + 5, False), (60, True)):
            self.s = session.Session()
            self.addCleanup(self.s.jobs.clear)
            self.send("open")
            with patch.object(put_back.time, "time", return_value=time.time() + later):
                view = self.say("Put it back")
            self.assertEqual(view.get("kind") == "result", back, view)
            self.assertEqual(self.shown(), back)

    def test_a_kept_change_never_overrules_a_later_choice(self):
        self.say("Set notices duration 150")
        from notices import settings as notices
        self.s = session.Session()
        self.addCleanup(self.s.jobs.clear)
        self.send("open")
        notices.save("duration", 190)
        self.assertNotEqual(self.say("Put it back").get("kind"), "result")
        self.assertEqual(notices.explicit("duration"), 190)

    def test_what_a_key_would_do(self):
        desk, sent = ["2"], []
        def dispatch(line, sig):
            sent.append(line)
            if "focus" in line:
                desk[0] = {'"m+1"': "3", '"m-1"': "1"}.get(line.split("= ")[1].removesuffix(" })"), line.split('"')[1])
            return True
        layout = lambda: SimpleNamespace(here=SimpleNamespace(desk=desk[0]), windows=(), screens=())
        song = doing.players.Player(":1.9", "Music", "t", True, 5, 1)
        app = SimpleNamespace(name="Firefox", group="desktop:firefox")
        with (patch.object(doing, "dispatch", dispatch), patch.object(doing.wm, "snapshot", layout),
              patch.object(doing.wm.state, "hypr_sig", return_value="x"), patch.object(doing, "holding", return_value=()) as held,
              patch.object(doing.players, "playing", return_value=[song]), patch.object(doing.players, "paused", return_value=[]),
              patch.object(doing.players, "apply", side_effect=lambda p: replace(p, playing=not p.playing)),
              patch.object(doing.app_names, "launchers_by_name", return_value={"firefox": app}),
              patch.object(doing.awake, "bouncer", return_value="bouncer"), patch.object(doing.awake, "call", return_value="locked")):
            self.assertEqual(self.say("Pause.")["title"], "Music is paused.")
            self.assertEqual(self.say("Put it back")["title"], "Music is playing.")
            self.assertEqual(self.say("Go to desktop five")["title"], "Desktop 5.")
            self.assertEqual(self.say("Put it back")["title"], "Desktop 2.")
            self.assertEqual(self.say("Turn the cube left")["title"], "Desktop 1.")
            self.assertEqual(self.say("Pause that thing maybe").get("kind"), None)
            self.assertTrue(self.say("Open Firefox")["handoff"])
            self.assertIn("gtk-launch firefox", sent[-1])
            self.assertNotIn("handoff", self.say("Open Firefly"))  # a near name opens nothing
            default = SimpleNamespace(stdout="firefox.desktop\n")
            with patch.object(doing.subprocess, "run", return_value=default):
                self.assertTrue(self.say("Open my browser")["handoff"])
            self.assertEqual(sum("gtk-launch firefox" in line for line in sent), 2)
            self.assertTrue(self.say("Take a screenshot")["handoff"])
            self.assertTrue(self.say("Lock the screen")["handoff"])
            before = len(sent)
            for line, reason in (("Shut down", "ends-session"), ("Restart my computer", "ends-session"), ("Sign out", "ends-session")):
                card = self.say(line)
                self.assertEqual(card["prompt"], w.WAITS[reason])
                self.assertEqual(self.say("Yes")["review"], card["review"])
                self.assertIn("review", self.ask(line))  # typed, too
            held.return_value = ("T3 Code",)
            card = self.say("Go to sleep")
            self.assertIn("T3 Code", card["title"])
            self.assertEqual(card["prompt"], w.WAITS["held"])
            self.assertEqual(len(sent), before)
            self.assertTrue(self.approve(card)["handoff"])
            self.assertIn("peace sleep --force", sent[-1])  # the power menu would ask the same thing again
            held.return_value = ()
            self.assertTrue(self.say("Go to sleep")["handoff"])
            self.assertRegex(sent[-1], r"peace sleep\b(?! --force)")

    def test_phone_goes_off_at_once_and_on_by_hand(self):
        sent, mark = [], Path(os.environ["HYPRBRO_STATE"], "phone", "on")
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
        self.addCleanup(mark.unlink, missing_ok=True)

        def dispatch(line, sig):
            sent.append(line)
            if "phone off" in line:
                mark.unlink()
            return True
        app = SimpleNamespace(name="Phone", group="desktop:handset")
        with (patch.object(doing, "dispatch", dispatch), patch.object(doing.wm.state, "hypr_sig", return_value="x"),
              patch.object(doing.app_names, "launchers_by_name", return_value={"phone": app}) as found):
            self.assertTrue(self.say("Turn off Phone")["handoff"])
            self.assertRegex(sent[-1], r"/bin/bro\W+phone off")
            for line in ("Turn on Phone", "Turn Phone on"):         # Its window has the button, and the password card after it.
                self.assertTrue(self.say(line)["handoff"])
                self.assertIn("gtk-launch handset", sent[-1])
            self.assertFalse(mark.exists())
            before = len(sent)
            for line in ("Turn off my headphones", "Turn off my phone's notifications", "Don't turn on Phone"):
                self.say(line)
            found.return_value = {}                                 # A PC without Phone
            self.say("Turn off Phone")
            self.assertEqual(len(sent), before)

    def test_wifi_and_airplane_mode(self):
        radio, sent = dict(wifi=True), []

        def bro_wifi(*argv):
            sent.append(" ".join(argv))
            radio["wifi"] = argv[-1] == "on" if argv[0] != "airplane" else argv[1] == "off"
            return True, "said for a terminal: bro wifi on"

        with patch.object(plugged, "bro_wifi", bro_wifi), patch.object(plugged, "wifi_on", lambda: radio["wifi"]):
            off = self.say("Turn off the Wi-Fi")
            self.assertEqual((off["kind"], radio["wifi"]), ("result", False))
            self.assertIn("turn on Wi-Fi", off["spoken"])  # he says how to get it back
            self.say("Turn on Wi-Fi")
            self.assertTrue(radio["wifi"])
            self.say("Turn off Wi-Fi")
            self.say("Put it back")
            self.assertTrue(radio["wifi"])
            # Leaving airplane mode with “put it back” leaves Wi-Fi off if that is how it was.
            for before in (True, False):
                radio["wifi"] = before
                self.say("Turn on airplane mode")
                self.assertFalse(radio["wifi"])
                self.assertEqual(self.say("Put it back")["kind"], "result")
                self.assertEqual(radio["wifi"], before)
            count = len(sent)
            for line in ("Should I turn off the Wi-Fi?", "Don't turn off the Wi-Fi", "Is the Wi-Fi on?"):
                self.say(line)
            self.assertEqual(len(sent), count)
        with patch.object(plugged, "bro_wifi", return_value=(False, "A switch or key on this computer keeps Wi-Fi off. Use it first, then say: bro wifi on")), \
                patch.object(plugged, "wifi_on", return_value=False):
            self.assertEqual(self.say("Turn on Wi-Fi")["spoken"], "A switch or key on this computer keeps Wi-Fi off.")

    def test_a_drive_comes_out(self):
        rows, told, asked_for = [["/a", "SANDISK"]], [[True, "SANDISK is safe to unplug."]], []

        def worker(op, *argv):
            asked_for.append((op, argv[0]))
            if op == "eject" and told[0] == "slow":
                return SimpleNamespace(communicate=Mock(side_effect=plugged.subprocess.TimeoutExpired("eject", 6)))
            return SimpleNamespace(communicate=lambda timeout: (json.dumps(told[0] if op == "eject" else [len(rows) == 1, rows]), None))

        with patch.object(plugged, "drive_worker", worker):
            self.assertEqual(self.say("Eject my USB drive")["title"], "SANDISK is safe to unplug.")
            self.assertEqual(asked_for[-1], ("eject", "/a"))
            told[0] = [False, "SANDISK is still in use by Files. Close it first."]
            self.assertIn("still in use by Files", self.say("Eject my USB drive")["spoken"])
            rows.append(["/b", "Holiday"])
            asked = self.say("Eject my USB drive")
            self.assertEqual([c["text"] for c in asked["choices"]], ["SANDISK", "Holiday"])
            self.assertEqual(asked_for[-1][0], "find")
            told[0] = [True, "Holiday is safe to unplug."]
            self.assertEqual(self.say("The second one")["title"], "Holiday is safe to unplug.")
            told[0] = "slow"
            rows.pop()
            self.assertIn("Keep it plugged in", self.say("Eject SANDISK")["title"])
            rows.clear()
            self.assertEqual(self.say("Eject my USB drive")["title"], w.EJECT_NONE)

    def test_the_worker_as_it_ships(self):
        """It runs without site packages, so a card that waits must not need GLib, even for the controller."""
        (Path(_tg_o.environ["HYPRBRO_STATE"]) / "send-desktop.json").write_text('{"game": false}')
        lines = [dict(type="open"), dict(type="dictate", text="Turn off check every file"), dict(type="dictate", text="Eject my USB drive")]
        ran = subprocess.run([sys.executable, "-ISB", SOURCE.parent / "core/lib/run.py", SOURCE / "session.py"], text=True,
                             input="".join(json.dumps(line) + "\n" for line in lines), capture_output=True, timeout=60)
        views = [json.loads(line)["view"] for line in ran.stdout.splitlines() if '"view"' in line]
        self.assertEqual(ran.stderr, "")
        self.assertTrue(views[1]["waits"])
        self.assertEqual(views[2]["title"], w.EJECT_NO_SERVICE)  # no drives in here

    def test_a_bit_more_and_goodbye(self):
        asked = []
        with patch.object(session.sound.Levels, "nudge", lambda s, up: asked.append(up) or dict(title="x")):
            for line in ("A bit louder", "turn it down a little bit", "louder"):
                self.s.latest = self.s.levels
                self.say(line)
            self.assertEqual(asked, [True, False, True])
        for line in ("Thanks", "That's all"):
            self.assertTrue(self.say(line)["closes"])

    def test_questions_and_refusals_change_nothing(self):
        for line in ("What would hide the battery do?", "Don't hide the battery", "Should I hide the battery?",
                     "He said to hide the battery", "Hide the battery later"):
            self.say(line)
            self.assertTrue(self.shown(), line)


XBOX, SONY, NINTENDO = ("045e", "Xbox Wireless Controller"), ("054c", "DualSense"), ("057e", "Pro Controller")
SOUTH, EAST, WEST, HAT = 0, 1, 2, 3  # button and axis numbers of the made-up pads
PRESS, MOVE, BEFORE = pad_answer.BUTTON, pad_answer.AXIS, pad_answer.INITIAL


class Controller(SessionCase):
    """Made-up pads on pipes. Nothing here opens /dev/input."""

    def setUp(self):
        super().setUp()
        self.now, self.wires, self.pads = 100, [], []
        self.power = Path(_tg_o.environ["HYPRBRO_STATE"]) / "send-desktop.json"
        self.game(False)
        pad_answer.remember("")
        self.s.devices.pads = lambda: self.pads
        self.s.connect_pad = self.connect
        self.addCleanup(self.s.let_go)

    def game(self, on):
        self.power.write_text('{"game": %s}' % ("true" if on else "false"))

    def pad(self, vendor, name, product="0000"):
        node = self.local.parent / ("pad-" + vendor)
        (node / "id").mkdir(parents=True)
        (node / "id/vendor").write_text(vendor + "\n")
        (node / "id/product").write_text(product + "\n")
        self.pads.append(SimpleNamespace(node=node, name=name, port=SimpleNamespace(index=len(self.pads), rdev=0)))

    def connect(self, pad, codes=(pad_answer.SOUTH, pad_answer.EAST, 0x133)):
        out, into = _tg_o.pipe2(_tg_o.O_NONBLOCK)
        self.addCleanup(_tg_o.close, into)
        self.wires.append(into)
        return out, (codes, (0, 1, 0x10, pad_answer.HAT_Y))

    def press(self, *events, wire=-1):
        for kind, number, value in events:
            _tg_o.write(self.wires[wire], pad_answer.EVENT.pack(0, value, kind, number))
        return self.look()

    def look(self):
        hands = self.s.hands
        return self.s.receive(dict(type="hands-read", ready=[*hands.open])).get("pad", []) if hands else None

    def up(self, text="Turn off check every file"):
        card = self.send("dictate", text=text)
        self.s.receive(dict(type="hands", card=card.get("review") or "picks"))
        if self.s.hands:
            self.s.hands.clock = lambda: self.now
        return card

    def test_a_hold_and_never_a_tap(self):
        self.pad(*XBOX)
        card = self.up()
        self.assertEqual((card["hands"]["yes"]["mark"], card["hands"]["no"]["mark"]), ("A", "B"))
        self.assertEqual(self.press((PRESS, SOUTH, 1))[0]["hold"], "yes")
        self.now += pad_answer.HOLD - .1
        self.assertEqual(self.press((PRESS, SOUTH, 0)), [{"hold": ""}])
        self.now += 5
        self.assertEqual(self.look(), [])
        self.assertEqual(self.press((PRESS, WEST, 1), (PRESS, WEST, 0)), [])
        self.press((PRESS, SOUTH, 1))
        self.assertAlmostEqual(self.s.hands.wait(), pad_answer.HOLD)
        self.now += pad_answer.HOLD
        self.assertEqual(self.look(), [dict(done="yes", card=card["review"], style="xbox")])
        self.assertFalse(self.s.hands.open)  # let go at once
        self.assertEqual(self.send("approve", review=card["review"], pad="xbox")["kind"], "result")
        self.assertIsNone(self.s.hands)

    def test_a_button_that_was_already_down_doesnt_count(self):
        self.pad(*XBOX)
        self.up()
        self.assertEqual(self.press((PRESS | BEFORE, SOUTH, 1)), [])
        self.now += 5
        self.assertEqual(self.look(), [])
        self.assertEqual(self.press((PRESS, SOUTH, 0)), [])
        self.assertEqual(self.press((PRESS, SOUTH, 1))[0]["hold"], "yes")

    def test_yes_is_where_its_owner_expects_it(self):
        for maker, yes, mark in ((XBOX, SOUTH, "A"), (SONY, SOUTH, "cross"), (NINTENDO, EAST, "A"), (("dead", "Gamepad"), SOUTH, "")):
            self.pads.clear()
            self.pad(*maker)
            card = self.up()
            self.assertEqual(card["hands"]["yes"]["mark"], mark, maker)
            self.assertEqual(self.press((PRESS, yes, 1))[0]["hold"], "yes", maker)
            self.press((PRESS, yes, 0))
            self.assertEqual(self.press((PRESS, EAST if yes == SOUTH else SOUTH, 1))[0]["hold"], "no", maker)

    def test_the_d_pad_moves(self):
        self.pad(*SONY)
        self.assertGreater(len(self.up("Set a timer")["choices"]), 1)
        self.assertEqual(self.press((MOVE, HAT, 32767), (MOVE, HAT, 0), (MOVE, HAT, -32767)), [{"move": 1}, {"move": -1}])

    def test_steams_second_pad_and_one_nobody_can_name_are_left_alone(self):
        self.pad(*NINTENDO)
        self.pad("28de", "Steam Virtual Gamepad", "11ff")
        self.assertEqual(self.up()["hands"]["style"], "nintendo")
        self.assertEqual(len(self.wires), 1)
        self.s.connect_pad = lambda pad: self.connect(pad, (0x120, 0x121, 0x122))
        self.up()
        self.assertEqual(self.look(), [{"gone": True}])
        self.assertIsNone(self.s.hands)

    def test_a_game_keeps_its_buttons(self):
        self.pad(*XBOX)
        self.game(True)
        self.assertNotIn("hands", self.up())
        self.assertEqual(self.wires, [])
        self.game(False)
        self.up()
        self.game(True)
        self.assertEqual(self.press((PRESS, SOUTH, 1)), [{"gone": True}])
        self.assertIsNone(self.s.hands)
        self.power.unlink()
        self.assertNotIn("hands", self.up())

    def test_read_only_while_a_card_waits(self):
        self.pad(*XBOX)
        self.assertNotIn("hands", self.send("dictate", text="Hide the battery"))
        self.s.receive(dict(type="hands", card="x"))
        self.assertIsNone(self.s.hands)
        self.up()
        self.assertTrue(self.s.hands.open)
        self.send("home")
        self.assertIsNone(self.s.hands)

    def test_he_names_the_button_that_was_used_last(self):
        self.pad(*XBOX)
        hold, line = w.SAID_HOLD.format(button=w.PAD_NAMES["xbox"]).strip(), "Change your wake phrase to hey computer"
        said = self.up(line)
        self.assertTrue(said.get("waits"), said)  # misheard, it would lock its owner out of his voice
        self.assertIn("Enter", said["spoken"])
        self.assertNotIn(hold, said["spoken"])
        self.press((PRESS, SOUTH, 1))
        self.now += 1
        self.assertEqual(self.look()[-1]["done"], "yes")
        self.send("approve", review=said["review"], pad="xbox")
        said = self.up("Change your wake phrase to hey bro")
        self.assertIn(hold, said["spoken"])
        self.assertNotIn("Enter", said["spoken"])
        self.send("approve", review=said["review"])
        self.assertIn("Enter", self.up(line)["spoken"])


if __name__ == "__main__":
    unittest.main()
