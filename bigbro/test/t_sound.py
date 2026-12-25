"""tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_sound.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "mixer/test")]
import graph
import session
import mixer
import words as w


def levels():
    st = mixer.read_state()
    values = {d["label"]: (d["volume"], d["mute"]) for d in st["devices"]}
    for stream in st["streams"]:
        key = (stream["app"], stream["kind"], stream["serial"])
        values[key] = (stream["level"], stream["mute"])
    return values


class Levels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = graph.Graph()
        cls.addClassCleanup(cls.graph.close)
        cls.graph.start()
        for app, rec in (("Discord", False), ("Discord", False), ("Firefox", False), ("Discord", True)):
            player = graph.Player(app, record=rec)
            cls.addClassCleanup(player.stop)
        cls.graph.wait(lambda: len([s for s in mixer.read_state()["streams"] if s["effective"]]) == 4,
                       "four linked virtual streams")

    def setUp(self):
        self.worker = session.Session()
        self.addCleanup(self.worker.jobs.clear)
        self.event("open")

    def event(self, kind, **more):
        return self.worker.receive(dict(type=kind, **more))["view"]

    def ask(self, text):
        return self.event("ask", text=text)

    def click(self, view, text):
        key = next(c["id"] for c in view["choices"] if text in c["text"])
        return self.event("choose", id=key)

    def restore(self, view, before):
        restored = self.click(view, w.PUT_BACK)
        self.assertNotIn("review", restored)
        self.assertEqual(levels(), before, restored)

    def test_the_default_output_changes_now_and_put_back_uses_the_same_one(self):
        before = levels()
        reply = self.ask("Set my sound to half")
        self.assertEqual(reply.get("ability"), "sound.set")
        self.assertNotIn("review", reply)
        self.assertIn("Laptop Speakers", reply["title"])
        self.assertIn("50%", reply["title"])
        self.assertEqual(levels(), {**before, "Laptop Speakers": (50, False)})
        self.restore(reply, before)
        reply = self.ask("Mute the sound")
        self.assertEqual(levels(), {**before, "Laptop Speakers": (before["Laptop Speakers"][0], True)})
        check = self.ask("Why can’t I hear anything?")
        self.assertIn("muted", check["title"])
        self.assertIn("Unmute", check["written"])
        self.assertNotIn("review", check)
        self.ask("Put it back")
        self.assertEqual(levels(), before)

    def test_lower_exactly_two_playback_streams_and_leave_the_microphone_and_browser_alone(self):
        before = levels()
        reply = self.ask("Make Discord quieter")
        after = levels()
        changed = [key for key in before if before[key] != after[key]]
        self.assertEqual(len(changed), 2, reply)
        for key in changed:
            self.assertEqual(key[:2], ("Discord", mixer.PLAYBACK))
            self.assertEqual(after[key], (before[key][0] - mixer.STEP, False))
        self.restore(reply, before)
        reply = self.ask("Mute Firefox")
        muted = [key for key, (_, muted) in levels().items() if muted]
        self.assertEqual(len(muted), 1)
        self.assertEqual(muted[0][:2], ("Firefox", mixer.PLAYBACK))
        self.restore(reply, before)

    def test_select_the_game_instead_of_guessing_which_sound_is_the_game(self):
        before = levels()
        card = self.ask("Make the game quieter without touching Discord")
        self.assertEqual(levels(), before)
        self.assertNotIn("Discord", [c["text"] for c in card["choices"]])
        reply = self.click(card, "Firefox")
        self.assertIn("Firefox", reply["title"])
        self.assertNotEqual(levels(), before)
        self.restore(reply, before)

    def test_reader_shows_recording_links_and_the_selected_input_without_opening_one(self):
        before = levels()
        for text in ("Which microphone would the call use?", "Is an app using a microphone right now?",
                     "Who is using my mic?", "Is my mic muted?"):
            card = self.ask(text)
            self.assertIn("USB Mic", card["written"])
            self.assertIn("Discord", card["written"])
            self.assertNotIn("Firefox", card["written"])
            self.assertEqual(levels(), before)

    def test_mic_mute_is_immediate_but_listeners_are_named_before_unmute(self):
        before = levels()
        for text in ("Mute my mic", "Turn off my mic", "turn the microphone off"):
            card = self.ask(text)
            self.assertEqual(levels(), {**before, "USB Mic": (before["USB Mic"][0], True)}, card)
            mixer.op_mute("USB Mic", "off") if text != "turn the microphone off" else None
        review = self.click(card, w.PUT_BACK)
        self.assertIn("Discord", review["written"])
        self.assertTrue(levels()["USB Mic"][1])
        self.event("approve", review=review["review"])
        self.assertEqual(levels(), before)

    def test_only_a_direct_meter_request_or_its_visible_button_can_start_a_test(self):
        before = levels()
        for text in ("Can you hear me?", "Is my mic working?", "Don't test my mic",
                     "What would test my microphone do?", "Is my mic muted?", "Nobody can hear me",
                     "Test my mic and mute my speakers", "Can you record my microphone?"):
            reply = self.ask(text)
            self.assertNotIn("meter", reply, text)
            self.assertIsNone(self.worker.meter.ticket)
        card = self.click(self.ask("Device checks"), w.MIC_LEVEL)
        self.assertNotIn("meter", card)
        self.assertIsNone(self.worker.meter.ticket)
        running = self.click(card, w.MIC_START)
        job = running["meter"]
        self.assertEqual((job["name"], job["seconds"]), ("mixer-usbmic", 10))
        self.assertIn("USB Mic", running["eyebrow"])
        self.assertNotIn("meter", self.click(running, w.MIC_STOP))
        self.assertIsNone(self.worker.meter.ticket)
        self.assertEqual(levels(), before)

    def test_outcomes_are_for_one_visible_meter_no_samples_or_audio(self):
        self.assertNotIn("meter", self.worker.plan("microphone.test"))
        for status in ("quiet", "hot", "signal", "changed", "unavailable", "stopped"):
            probe = self.ask("Test my mic")["meter"]
            event = dict(type="microphone-finished", token=probe["token"], outcome=status)
            self.assertEqual(self.worker.receive(dict(event, token="old")), {})
            view = self.worker.receive(event)["view"]
            self.assertNotIn("meter", view)
            self.assertEqual(view["title"], w.MIC_RESULTS[status][0])
            self.assertFalse(self.worker.receive(event))
            self.assertIsNone(self.worker.meter.ticket)
        probe = self.ask("Test microphone")["meter"]
        broken = self.event("microphone-finished", token=probe["token"], outcome=[])
        self.assertEqual(broken["title"], w.MIC_RESULTS["unavailable"][0])
        self.assertIsNone(self.worker.meter.ticket)
        meter = self.ask("Test microphone")["meter"]
        self.ask("What is using my CPU?")
        self.assertEqual(self.worker.receive(dict(type="microphone-finished", token=meter["token"], outcome="hot")), {})
        self.ask("Test my microphone")
        self.worker.receive(dict(type="fold"))
        self.assertIsNone(self.worker.meter.ticket)

    def test_meter_never_turns_on_a_muted_input_or_redirects_to_a_replacement(self):
        review = self.ask("Review test my mic")
        read = mixer.read_state

        def replacement():
            st = read()
            for device in st["devices"]:
                device["serial"] += 1
            return st

        with patch.object(mixer, "read_state", side_effect=replacement):
            view = self.event("approve", review=review["review"])
            self.assertEqual(view["title"], w.MIC_CHANGED)
            self.assertNotIn("meter", view)
        mixer.op_mute("USB Mic", "on")
        try:
            self.assertNotIn("meter", self.ask("test my microphone"))
            self.assertTrue(levels()["USB Mic"][1])
        finally:
            mixer.op_mute("USB Mic", "off")

    def test_question_teaching_multi_part_negation_and_close_matches_never_write(self):
        before = levels()
        with patch.object(mixer, "op_mute", side_effect=AssertionError), \
             patch.object(mixer, "op_volume", side_effect=AssertionError), \
             patch.object(mixer, "op_app_mute", side_effect=AssertionError), \
             patch.object(mixer, "op_app_level", side_effect=AssertionError):
            for text in ("Don’t mute Discord", "Is the sound loud?", "My sound isn’t working",
                         "What would mute the sound do?", "Set my volume to 42% and hide the battery",
                         "Turn the sound down if it’s loud", "Maybe mute Firefox", "Mute dis", "mute the music tomorrow",
                         "Make the sound quieter without touching Discord", "Mute my sound without touching Discord",
                         "Mute my microphone without muting my speakers", "Mute except for Firefox",
                         "lower the volume; ls", "turn on my microphone", "set my volume to 777"):
                self.ask(text)
            card = self.ask("Review set the volume to 32")
            taught = self.ask("What’s the command for that?")
            self.assertEqual(taught["code"], "bro mixer volume default 32")
            self.assertEqual(self.event("approve", review=card["review"])["title"], w.EXPIRED)
        self.assertEqual(levels(), before)

    def test_above_normal_volume_and_replaced_device_need_a_fresh_decision(self):
        before = levels()
        card = self.ask("Set my sound to 120%")
        self.assertEqual(levels(), before)
        self.assertIn("distort", card["written"])
        read = mixer.read_state

        def replacement():
            state = read()
            for device in state["devices"]:
                device["serial"] += 100
            return state

        with patch.object(mixer, "read_state", side_effect=replacement), \
             patch.object(mixer, "run", wraps=mixer.run) as run:
            answer = self.event("approve", review=card["review"])
            self.assertEqual(answer["title"], w.CHANGED)
            self.assertFalse(any("set-sink-volume" in call.args[0] for call in run.call_args_list))
        self.assertEqual(levels(), before)

    def test_mixed_streams_or_an_existing_balance_do_not_get_flattened(self):
        state = mixer.read_state()
        app = mixer.find_app(state["apps"], "Discord", mixer.PLAYBACK)
        app["streams"][0]["level"] = 3
        dev = mixer.resolve_device_any(state, "default")
        mixer.props_param(state["_graph"].nodes[dev["id"]])["channelVolumes"] = [0.3, 0.5]
        with patch.object(mixer, "read_state", return_value=state), \
             patch.object(mixer, "op_app_level", side_effect=AssertionError), \
             patch.object(mixer, "op_volume", side_effect=AssertionError):
            for text in ("Set the volume to 23", "Turn Discord down"):
                self.assertEqual(self.ask(text)["title"], w.LEVEL_MIXED)

    def test_manual_change_or_new_stream_wins_over_a_card_and_undo(self):
        original = levels()["Laptop Speakers"][0]
        try:
            card = self.ask("Review set the volume to 43")
            mixer.op_volume("default", 64)
            result = self.event("approve", review=card["review"])
            self.assertEqual(levels()["Laptop Speakers"][0], 64, result)
            card = self.ask("Set the volume to 42")
            mixer.op_volume("default", 65)
            result = self.click(card, w.PUT_BACK)
            self.assertEqual(levels()["Laptop Speakers"][0], 65, result)
        finally:
            mixer.op_volume("default", original)
        card = self.ask("Review mute Discord")
        player = graph.Player("Discord")
        try:
            self.graph.wait(lambda: len(mixer.read_state()["streams"]) == 5, "new playback stream")
            before = levels()
            self.event("approve", review=card["review"])
            self.assertEqual(levels(), before)
        finally:
            player.stop()
            self.graph.wait(lambda: len(mixer.read_state()["streams"]) == 4, "remove temporary player")

    def test_a_late_owner_error_puts_back_the_confirmed_write(self):
        before = levels()
        owner = mixer.op_volume

        def error(*args, **kwargs):
            result = owner(*args, **kwargs)
            if args[1] == 31:
                raise mixer.MixerError("late verification failure")
            return result

        with patch.object(mixer, "op_volume", side_effect=error):
            answer = self.ask("Set the volume to 31%")
        self.assertIn("couldn’t confirm", answer["written"])
        self.assertEqual(levels(), before)

    def test_second_stream_failure_recovers_only_the_matching_partial_write(self):
        before = levels()
        original = mixer.set_props
        calls = []

        def partial(*args, **kwargs):
            calls.append(args[0])
            if len(calls) == 2:
                raise mixer.MixerError("stream changed")
            return original(*args, **kwargs)

        with patch.object(mixer, "set_props", side_effect=partial):
            answer = self.ask("Set Discord to 28 percent")
        self.assertIn("couldn’t confirm", answer["written"])
        self.assertGreaterEqual(len(calls), 3)
        self.assertEqual(levels(), before)


if __name__ == "__main__":
    unittest.main()
