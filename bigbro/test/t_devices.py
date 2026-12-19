"""tools/testguard run python3 -IB bigbro/test/t_devices.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from hardware.test.test_gamepads import Tree, Input, event
from hardware.lib import gamepads
from controls import env
import devices
import session
import words as w

QUESTION = "Is my controller connected and are its buttons reaching BrOS?"


class Devices(SessionCase):
    def setUp(self):
        super().setUp()
        self.tree = Tree(Path.home())
        self.dev = self.s.devices
        self.dev.pads = self.tree.read
        self.input = Input(self)
        self.dev.connect = self.input.connect
        self.addCleanup(self.dev.clear)

    def arm(self):
        first = self.ask(QUESTION)
        self.assertEqual(first["ability"], "controller.status")
        card = self.pick(first, w.PAD_TEST)
        self.assertIn(w.PAD_STOP, card["written"])
        self.assertIn(str(gamepads.SECONDS), card["body"])
        self.assertIsNone(self.dev.press)
        self.send("controller-started", token=card["testing"])
        self.assertIsNotNone(self.dev.press)
        return card

    def test_inventory_without_typing_and_real_command_only(self):
        settings = self.send("choose", id="settings")
        menu = self.pick(settings, w.HARDWARE)
        empty = self.pick(menu, w.PADS)
        self.assertEqual(empty["title"], w.PAD_NONE)
        self.tree.pad()
        with patch.object(session, "sentences", side_effect=AssertionError("unexpected language lookup")):
            detected = self.pick(empty, w.RETRY)
        self.assertEqual(detected["title"], w.PAD_CONNECTED)
        self.assertIn("Cobalt", detected["spoken"])
        self.assertIn("USB", detected["eyebrow"])
        self.assertEqual(self.ask("What's the command for that?")["code"], "bro controller")
        self.assertFalse(self.input.opens)

    def test_one_press_stop_and_reopen(self):
        self.tree.pad()
        card = self.arm()
        self.send("controller-started", token=card["testing"])
        self.send("sample")
        self.assertEqual(self.input.opens, 1)
        self.input.write(event(129) + event(2) + event(value=0))
        self.assertFalse(self.send("controller-ready", ready=True))
        self.input.write(event())
        success = self.send("controller-ready", ready=True)
        self.assertEqual(success.get("title"), w.PAD_RESULT["pressed"][0])
        self.assertIn("game", success["body"])
        self.assertEqual(success["ability"], "controller.buttons")
        self.assertIsNone(self.dev.press)
        self.assertEqual(self.input.os.close.call_count, 1)
        again = self.pick(success, w.PAD_TEST)
        self.send("controller-started", token=again["testing"])
        self.assertEqual(self.pick(again, w.PAD_STOP)["title"], w.PAD_RESULT["stopped"][0])
        self.assertEqual(self.input.os.close.call_count, 2)
        self.assertIsNone(self.dev.press)
        self.assertFalse(self.send("controller-ready", ready=True))

    def test_only_an_explicit_visible_test_can_start(self):
        self.tree.pad()
        for line in ("Test my controller", "Why isn't my controller working?", "Don't test buttons",
                     "What would test buttons do?", "Can I test my controller?", "Preview first",
                     "Show my controllers", "Test buttons and hide the battery", "What’s the command for that?"):
            self.ask(QUESTION)
            self.assertNotIn("testing", self.ask(line), line)
            self.assertIsNone(self.dev.pending)
        self.ask(QUESTION)
        card = self.ask("Test buttons")
        self.send("controller-started", token="stale")
        self.assertIsNone(self.dev.press)
        self.send("home")
        self.send("controller-started", token=card["testing"])
        self.assertEqual(self.input.opens, 0)
        self.assertFalse(self.local.exists())

    def test_timeout_disconnect_fold_and_other_navigation(self):
        self.tree.pad()
        for index, (action, args) in enumerate((
            ("ask", {"text": "why is it slow"}), ("home", {}), ("command", {}), ("fold", {})
        ), 1):
            self.arm()
            self.send(action, **args)
            self.assertEqual(self.input.os.close.call_count, index)
            self.assertIsNone(self.dev.press)
        self.send("open")
        self.arm()
        self.input.now += gamepads.SECONDS
        self.assertEqual(self.send("controller-ready", ready=False)["title"], w.PAD_RESULT["timeout"][0])
        self.arm()
        self.input.os.access.return_value = False
        self.assertEqual(self.send("controller-ready", ready=False)["title"], w.PAD_RESULT["lost"][0])
        self.assertFalse(self.input.os.read.called)
        self.assertEqual(self.input.os.close.call_count, 6)

    def test_the_picked_attachment_wins_over_the_name_or_ordinal(self):
        second = self.tree.pad(4, bluetooth=True)
        first = self.tree.pad()
        self.tree.charge(first, 86)
        self.tree.charge(second, 3, 1)
        menu = self.ask("How much battery does my controller have left?")
        self.assertEqual(menu["ability"], "controller.charge")
        self.assertEqual([row.get("amount") for row in menu["choices"][:2]], ["86%", "3%"])
        self.assertNotIn("pad4", str(menu))
        self.assertEqual(self.pick(menu, "Bluetooth")["title"], w.PAD_CHARGE.format(value=3))
        ordered = self.ask("Which controller is player one?")
        self.assertEqual(ordered["title"], w.PAD_PLAYER)
        self.assertIn("USB", ordered["choices"][0]["text"])
        self.assertIn("Bluetooth", ordered["choices"][1]["text"])
        detail = self.pick(ordered, "Bluetooth")
        self.assertIn("3%", detail["written"])
        self.assertNotIn("86%", detail["written"])
        (self.tree.root / "class/input/js4/device").unlink()
        self.assertEqual(self.pick(detail, w.PAD_TEST)["title"], w.PAD_RESULT["lost"][0])
        self.assertFalse(self.input.opens)

    def test_no_joydev_still_shows_charge_and_the_next_step(self):
        pad = self.tree.pad(bluetooth=True, js=False)
        battery = self.tree.charge(pad, 0)
        self.assertIn("0%", self.ask("What is my gamepad's battery level?")["title"])
        (battery / "capacity").write_text("154")
        self.assertEqual(self.ask("How much charge is on my gamepad?")["title"], w.PAD_NO_CHARGE)
        info = self.ask("My joystick is not working")
        self.assertIn(w.PAD_UNSUPPORTED, info["body"])
        self.assertNotIn(w.PAD_TEST, info["written"])
        self.assertEqual(self.input.opens, 0)

    def test_controller_replaced_between_selection_and_visible_stop(self):
        self.tree.pad()
        card = self.pick(self.ask(QUESTION), w.PAD_TEST)
        (self.tree.udev / "c13:64").write_text("E:ID_INPUT_KEYBOARD=1")
        card = self.send("controller-started", token=card["testing"])
        self.assertEqual(card["title"], w.PAD_RESULT["unavailable"][0])
        self.assertFalse(self.input.opens)

    def test_camera_metadata_and_model_ignore_other_fields(self):
        self.assertEqual(self.ask("What model of computer is this?")["title"], w.MODEL_UNKNOWN)
        env.rig_file().write_text(json.dumps({"machine": dict(vendor="Maker", product="Maker No. 2",
                                                              serial="secret")}))
        model = self.ask("What kind of laptop do I have?")
        self.assertEqual(model["title"], "Maker No. 2")
        self.assertNotIn("secret", repr(model))
        read = devices.cameras
        with patch.object(devices, "cameras", lambda: read(**self.tree.paths)):
            self.assertEqual(self.ask("My camera won't turn on")["title"], w.CAMERA_NONE)
            for i, tag in enumerate(("metadata", "capture")):
                camera = self.tree.make(f"class/video4linux/video{i}", name=f"Lens {i}", dev=f"81:{i}")
                (camera / "device").symlink_to(self.tree.make("devices/usb1"))
                (self.tree.udev / f"c81:{i}").write_text(f"E:ID_V4L_CAPABILITIES=:{tag}:")
            info = self.ask("Can this computer see my camera?")
            self.assertEqual(info["detail"], "Lens 1")
            self.assertEqual(info["ability"], "hardware.camera")
        self.input.os.open.assert_not_called()

    def test_serial_loop_observes_input_and_releases_on_pipe_close(self):
        self.tree.pad()
        source, writer = os.pipe()
        self.addCleanup(os.close, source)
        received = []

        def post(**message):
            os.write(writer, json.dumps(message).encode() + b"\n")

        def emit(message):
            card = message["view"]
            received.append(card["title"])
            if card.get("testing"):
                post(type="controller-started", token=card["testing"])
                self.input.write(event())
            elif card.get("kind") == "result":
                os.close(writer)
            else:
                post(type="choose", id=card["choices"][0]["id"])

        post(type="ask", text=QUESTION)
        session.serve(self.s, source, emit)
        self.assertEqual(received, [w.PAD_CONNECTED, w.PAD_PRESS, w.PAD_RESULT["pressed"][0]])
        self.assertIsNone(self.dev.press)

    def test_stop_or_eof_takes_priority_over_an_already_waiting_press(self):
        self.tree.pad()
        for stop in (True, False):
            card = self.arm()
            source, writer = os.pipe()
            self.addCleanup(os.close, source)
            self.input.write(event())
            if stop:
                os.write(writer, (json.dumps(dict(type="choose", id=card["choices"][0]["id"])) + "\n").encode())
            os.close(writer)
            out = []
            session.serve(self.s, source, out.append)
            self.assertIsNone(self.dev.press)
            self.assertEqual([a["view"]["title"] for a in out], [w.PAD_RESULT["stopped"][0]] if stop else [])
        self.input.os.read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
