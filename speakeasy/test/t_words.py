"""The words, the cutting of a long talk, and the microphone's rules. No microphone, no model, no sound."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from array import array
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("XDG_RUNTIME_DIR", tempfile.gettempdir())
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ears  # noqa: E402
import listener  # noqa: E402
from take import FRAME, RATE, Take  # noqa: E402
import spoken  # noqa: E402


class Words(unittest.TestCase):
    def check(self, rows, kind="box"):
        for said, typed in rows:
            with self.subTest(said):
                self.assertEqual(spoken.shape(said, kind), typed)

    def test_the_three_commands(self):
        self.check([("Dear Sam, new line, thanks for the ride.", "Dear Sam,\nThanks for the ride."),
                    ("Dear Sam new paragraph thanks for the ride.", "Dear Sam\n\nThanks for the ride."),
                    ("Milk. New line. Eggs. Newline. Bread.", "Milk.\nEggs.\nBread."),
                    ("Meet me at five. Scratch that. Meet me at six.", "Meet me at six."),
                    ("I’m in. Meet me at five, scratch that, at six.", "I’m in. At six."),
                    ("One. Two. Scratch that.", "One."), ("Scratch that.", ""), ("New line.", "\n")])

    def test_words_that_only_sound_like_commands(self):
        for said in ("We are launching a new line of shoes.", "This is a new line.", "I need to scratch that itch.", "Press enter to send it.",
                     "Start a new paragraph.", "Delete everything."):
            self.check([(said, said)])

    def test_no_line_break_outside_a_box(self):
        for kind in ("terminal", "line", "keys"):
            typed = spoken.shape("Fix the bug, new line, then test it. New paragraph. Done now.", kind)
            self.assertNotRegex(typed, r"[\n\r]")
            self.assertTrue(typed.startswith("Fix the bug, then test it."), typed)
        self.assertEqual(spoken.shape("Git status.", "terminal"), "git status")
        self.assertEqual(spoken.shape("New line.", "terminal"), "")
        self.assertEqual(spoken.shape("It\x1b[31m\x07’s “fine”…\r\n", "keys"), 'It[31m\'s "fine"...')

    def test_it_joins_what_is_already_there(self):
        for before, said, typed in (("I think", "That’s right.", " that’s right."), ("I think ", "Mike knows.", "Mike knows."), ("Done.", "So what?", " So what?"),
                                    ("Hi,\v", "How are you?", "How are you?"), ("(", "Maybe.", "maybe."), ("", "so what", "So what")):
            self.assertEqual(spoken.shape(said, "box", before), typed)

    def test_a_cut_without_a_pause_leaves_no_trace(self):
        self.assertEqual(spoken.join([("We went to the.", False), ("And then home.", True), ("Mike slept.", True)]), "We went to the and then home. Mike slept.")


def sound(*parts):
    """(seconds, loud?) ... as 16 kHz sound"""
    return b"".join(array("h", [3000, -3000] * int(8000 * seconds) if loud else [4, -4] * int(8000 * seconds)).tobytes() for seconds, loud in parts)


class Cutting(unittest.TestCase):
    def take(self):
        self.asked = []
        return Take(lambda data: self.asked.append(len(data) / RATE) or f"{len(self.asked)}.", spoken.join)

    def test_a_minute_costs_only_its_last_piece_at_the_end(self):
        take = self.take()
        for _ in range(8):
            take.add(sound((6.7, True), (.8, False)))
            take.look()
        take.add(sound((3, True)))
        self.asked.clear()
        take.finish()
        self.assertLess(sum(self.asked), 13)

    def test_every_second_is_decoded_once_and_in_order(self):
        take = self.take()
        whole = sound((7, True), (.8, False), (9, True), (.7, False), (30, True), (.2, False), (5, True))
        for at in range(0, len(whole), RATE):
            take.add(whole[at:at + RATE])
            take.look()
        take.finish()
        self.assertGreaterEqual(len(take.pieces), 3)
        edges = take.start
        self.assertEqual(len(take.audio), len(whole))
        self.assertLessEqual(max(self.asked), 26)
        self.assertGreater(edges, 24 * RATE)

    def test_nothing_new_means_nothing_to_do(self):
        take = self.take()
        take.add(sound((2, True)))
        take.look()
        take.add(sound((.5, False)))
        self.asked.clear()
        take.finish()
        self.assertEqual(self.asked, [])

    def test_a_busy_pc_drops_the_preview_and_keeps_the_pieces(self):
        take = self.take()
        take.add(sound((7, True)))
        take.pace = .4                  # measured on a laptop with forty programs in line for the processor
        self.assertFalse(take.due())
        take.add(sound((.8, False), (3, True)))
        self.assertTrue(take.due())
        take.look()
        self.assertEqual((len(take.pieces), len(self.asked)), (1, 1))
        take.pace = .4
        self.assertTrue(not take.due())

    def test_a_piece_already_heard_is_not_decoded_again(self):
        take = self.take()
        take.add(sound((9, True), (.5, False)))
        take.look()
        take.add(sound((.5, False), (1, True)))
        self.assertTrue(take.due())
        take.look()
        self.assertEqual((len(take.pieces), len(self.asked)), (1, 1))

    def test_words_spoken_while_the_model_loads_are_kept(self):
        loaded, heard = threading.Event(), []
        data = sound((3, True))
        source = io.BytesIO(b"S" + b"A" + len(data).to_bytes(4, "little") + data + b"E")
        source.read = (lambda read: lambda n: read(n) or (heard_final.wait(5), b"")[1])(source.read)
        heard_final = threading.Event()

        def emit(event):
            heard.append(event)
            if event.get("final"):
                heard_final.set()

        def load():
            loaded.set()
            return lambda sound_: f"{len(sound_)}"
        listener.serve(source, emit, load)
        self.assertEqual((heard[0], heard[-1]), (dict(ready=True), dict(final=True, text=str(len(data)))))


class Microphone(unittest.TestCase):
    """Big Bro's rules, with the recorder and the model as stand-ins."""
    def setUp(self):
        self.run = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = self.run / "key"
        self.enterContext(patch.object(ears, "KEY", self.key))
        self.enterContext(patch.object(ears.talk, "WINDOW", self.run / "window"))
        self.enterContext(patch.object(ears.talk, "BUSY", self.run / "busy"))
        self.enterContext(patch.object(ears.handsfree, "microphone_off", return_value=False))
        self.enterContext(patch.object(ears, "kill"))
        self.gate = self.enterContext(patch.object(ears.handsfree, "Gate")).return_value
        self.gate.allowed.return_value = True
        self.gate.objects = {}
        self.glib = self.enterContext(patch.object(ears, "GLib"))
        self.recorder = self.enterContext(patch.object(ears.talk, "recorder"))
        self.recorder.return_value.stdout.read.return_value = b""
        self.said = []
        self.ears = ears.Ears(Mock())
        self.ears.listener = Mock()
        self.ears.say = self.said.append
        self.key.write_text("down")

    def test_it_opens_only_through_the_gate_and_only_while_the_key_is_down(self):
        self.ears.told("hold")
        self.recorder.assert_not_called()
        self.key.write_text("up")
        self.ears.open_up("mic")
        self.recorder.assert_not_called()
        self.key.write_text("down")
        self.gate.allowed.return_value = False
        self.ears.open_up("mic")
        self.recorder.assert_not_called()
        self.gate.allowed.return_value = True
        self.ears.open_up("mic")
        self.recorder.assert_called_once()

    def test_letting_go_closes_it_before_anything_else(self):
        self.ears.told("hold")
        self.ears.open_up("mic")
        self.assertTrue((self.run / "busy").exists())
        self.ears.told("release box I think")
        self.assertIsNone(self.ears.record)
        self.assertFalse((self.run / "busy").exists())
        self.ears.decoded(self.ears.listener, dict(final=True, text="That’s right. New line. Yes."))
        self.assertEqual(self.said, ["final  that’s right.\\nYes."])

    def test_a_lost_sign_a_call_or_escape_closes_it(self):
        for end in (self.ears.hang_up, lambda: self.ears.open_up(None), lambda: self.ears.told("drop")):
            self.ears.told("hold")
            self.ears.open_up("mic")
            self.assertIsNotNone(self.ears.record)
            end()
            self.assertIsNone(self.ears.record)
            self.ears.decoded(self.ears.listener, dict(final=True, text="Late words."))
            self.assertFalse([line for line in self.said if line.startswith("final")])

    def test_big_bro_and_a_closed_microphone_come_first(self):
        import fcntl
        with (self.run / "window").open("a") as his:
            fcntl.flock(his, fcntl.LOCK_EX)
            self.ears.told("hold")
        ears.handsfree.microphone_off.return_value = True
        self.ears.told("hold")
        self.assertEqual(self.said, ["sorry " + ears.BIG_BRO, "sorry " + ears.OFF])
        self.gate.start.assert_not_called()             # a microphone somebody turned off stays off
        self.recorder.assert_not_called()

    def test_his_names_do_not_hide_ours(self):
        for name in vars(ears.Ears):
            self.assertTrue(name.startswith("__") or callable(getattr(self.ears, name)), name)

    def test_the_sign_says_stopped_as_written(self):
        self.assertIn(f'"{ears.words.TALK_TYPE_STOPPED}"', (Path(ears.HERE) / "src/main.c").read_text())

    def test_no_kit_says_its_size_and_waits_for_a_yes(self):
        self.ears.listener = None
        states = [dict(state="none", done=0, total=679_000_000, say=""), dict(state="getting", done=68_000_000, total=679_000_000, say=""), dict(state="ready", done=0, total=0, say="Here.")]
        with patch.object(ears.kit, "missing", return_value=[1]), patch.object(ears.kit, "status", side_effect=states), \
                patch.object(ears.kit, "get") as get, patch.object(ears.GLib, "timeout_add") as later:
            self.ears.told("warm")
            get.assert_not_called()
            self.assertIn("679 MB", self.said[0])
            self.assertTrue(self.said[0].startswith("kit "))
            self.ears.client = Mock()
            self.ears.told("kit")
            get.assert_called_once()
            self.assertIn("10% of 679 MB", self.said[1])
            self.assertFalse(later.call_args.args[1]())      # the last word, then it stops looking
            self.assertEqual(self.said[2], "getting Here.")


class Games(unittest.TestCase):
    def test_a_held_key_works_in_a_game_and_never_in_a_call(self):
        import handsfree
        source = dict(id=1, type="x:Node", info=dict(props={"media.class": "Audio/Source", "node.name": "mic", "object.serial": 7}, params=dict(Props=[dict(mute=False)])))
        default = dict(id=2, type="x:Metadata", props={"metadata.name": "default"}, metadata=[dict(subject=0, key="default.audio.source", value=dict(name="mic"))])
        game = dict(id=3, type="x:Node", info=dict(props={"media.class": "Stream/Output/Audio", "media.role": "Game"}))
        call = dict(id=4, type="x:Node", info=dict(props={"media.class": "Stream/Input/Audio", "client.id": 9}))
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (state / "send-desktop.json").write_text(json.dumps(dict(game=True, level="locked-in")))
        with patch.object(handsfree, "STATE", state):
            for in_games, more, want in ((True, [game], 7), (False, [game], None), (True, [game, call], None)):
                gate = handsfree.Gate(Mock(record=None, asr=None), Mock(), require_wake=False, in_games=in_games)
                gate.objects = {item["id"]: item for item in [source, default, *more]}
                self.assertEqual(gate.permitted(), want)


if __name__ == "__main__":
    unittest.main()
