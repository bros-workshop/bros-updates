"""The Big Bro desk editor against Hardware's real receipts and one isolated desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import closing
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("bigbro/test", "hardware/test")]
from t_preferences import SessionCase
from test_desk_events import Bench, SCREEN, OTHER
from hardware.lib.docks import DockSetups
import desk
import session
import words as w


REQUEST = "Remember this desk setup for the next time I dock."


class Sound:
    class MixerError(Exception):
        pass

    def __init__(self):
        self.active = "desk-output"

    def read_state(self):
        return {"devices": [dict(kind="output", type="speakers", label="Desk speakers", name="desk-output"),
                            dict(kind="output", type="speakers", label="Laptop", name="panel-output"),
                            dict(kind="input", type="microphone", label="Private mic", name="my-input")],
                "default": {"output": {"chosen": self.active, "effective": self.active, "chosen_set": True}}}


class RetryDesk(SessionCase):
    def setUp(self):
        super().setUp()
        self.b = Bench(desk.env.state_dir(), Sound())
        self.addCleanup(self.b.events.close)
        self.addCleanup(self.s.actions["desk"].clear)
        self.enterContext(patch.object(desk, "live", return_value=self.b.editor))
        self.path = self.b.folder / "docks.sqlite"
        self.key = self.b.editor.read().key

    def saved(self):
        if not self.path.exists():
            return None
        with closing(DockSetups(self.b.folder, self.b.editor)) as db:
            return db.saved(self.key)

    def test_pick_independently_then_save_and_return(self):
        menu = self.ask(REQUEST)
        self.assertEqual([row["text"] for row in menu["choices"]], ["Workspace 1", "Workspace 2", "Workspace 3", "Sound"])
        self.assertFalse(any(row["state"] != "waiting" for row in menu["choices"]))
        self.assertNotIn("review", menu)
        self.assertIn("Desk Wide", menu["written"])
        self.assertNotIn("Private", json.dumps(menu))
        self.assertNotIn(SCREEN["serial"], menu["written"])
        card = self.pick(menu, "Workspace 2")
        self.assertIn("review", card)
        silent = self.pick(card, "Workspace 2")
        self.assertNotIn("review", silent)
        card = self.pick(self.pick(silent, "Sound"), "Workspace 2")
        self.assertEqual(card["confirm"], w.DESK_SAVE)
        self.assertFalse(self.path.exists())
        result = self.approve(card)
        self.assertEqual(result["title"], w.DESK_SAVED)
        self.assertEqual([(r["title"], r["value"]) for r in result["checklist"]],
                         [("Workspace 2", "Desk Wide"), ("Sound", "Desk speakers")])
        rule = self.saved()
        self.assertEqual([p.workspace for p in rule.places], [2])
        self.assertEqual(rule.speaker, self.b.editor.read().speaker.key)
        self.assertNotIn(b"desk-output", self.path.read_bytes())
        self.assertFalse(self.b.writes)
        self.assertEqual(self.pick(result, w.PUT_BACK)["title"], w.DESK_REMOVED)
        self.assertIsNone(self.saved())

    def test_typing_another_pick_cancels_only_the_old_approval(self):
        self.ask(REQUEST)
        card = self.ask("Workspace 2")
        deferred = self.send("defer")
        self.assertNotIn("review", deferred)
        self.assertTrue(deferred["picking"])
        both = self.ask("Sound")
        self.assertNotEqual(both["review"], card["review"])
        self.assertEqual([r["title"] for r in both["choices"] if r["state"] == "done"], ["Workspace 2", "Sound"])
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.assertFalse(self.path.exists())

    def test_same_screen_reconnected_or_moved_is_not_the_same_consent(self):
        for action in ("reconnect", "speaker", "workspace", "changed elsewhere"):
            with self.subTest(action=action):
                card = self.pick(self.pick(self.ask(REQUEST), "Workspace 2"), "Sound")
                if action == "reconnect":
                    self.b.unplug()
                    self.b.plug()
                if action == "speaker":
                    self.b.mixer.active = "panel-output"
                if action == "workspace":
                    self.b.hand(2, "eDP-1")
                if action == "changed elsewhere":
                    self.b.remember(1)
                before = self.saved()
                self.assertEqual(self.approve(card)["title"], w.DESK_CHANGED)
                self.assertEqual(self.saved(), before)

    def test_concurrent_edit_and_return_to_the_same_value_wins(self):
        result = self.approve(self.pick(self.ask(REQUEST), "Workspace 2"))
        self.b.remember(1)
        self.b.remember(2)
        self.assertEqual(self.pick(result, w.PUT_BACK)["title"], w.DESK_CHANGED)
        self.assertEqual([p.workspace for p in self.saved().places], [2])

    def test_review_modes_are_inert_and_a_dismissed_token_cannot_be_replayed(self):
        for text in ("Don’t remember this desk", "What would my desk setup look like?",
                     "Remember this desk and turn off the screen", "Remember my desk; reboot", "Remember my desk"):
            self.assertNotIn("review", self.ask(text))
        card = self.pick(self.ask(REQUEST), "Sound")
        self.assertEqual(self.ask("What’s the command for that?")["code"], w.DESK_COMMAND)
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.assertFalse(self.path.exists())
        card = self.pick(self.ask(REQUEST), "Sound")
        self.send("fold")
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.assertFalse(self.path.exists())

    def test_forgetting_removes_the_setup_and_can_be_put_back(self):
        self.assertEqual(self.ask("Forget this desk setup")["title"], w.DESK_NONE)
        self.approve(self.pick(self.ask(REQUEST), "Workspace 2"))
        kept = self.saved()
        result = self.ask("Forget this desk setup")
        self.assertEqual(result["title"], w.DESK_REMOVED)
        self.assertIsNone(self.saved())
        self.pick(result, w.PUT_BACK)
        self.assertEqual(self.saved(), kept)
        # A button beside two others asks first.
        card = self.pick(self.ask("Check my desk setup"), w.DESK_FORGET)
        self.assertEqual(self.saved(), kept)
        self.approve(card)
        self.assertIsNone(self.saved())

    def test_sound_alone_and_return_to_an_earlier_disabled_setup(self):
        card = self.pick(self.ask(REQUEST), "Sound")
        self.assertIn("review", card)
        self.approve(card)
        first = self.saved()
        self.assertTrue(first.speaker)
        self.assertFalse(first.places)
        self.ask("Turn off this desk setup")
        self.assertFalse(self.saved().enabled)
        previous = self.saved()
        card = self.pick(self.ask("Change my desk setup"), "Workspace 3")
        self.assertIn(w.DESK_REPLACE, card["body"])
        self.approve(card)
        self.assertTrue(self.saved().enabled)
        self.assertFalse(self.saved().speaker)
        self.ask("Put it back")
        self.assertEqual(self.saved(), previous)
        card = self.pick(self.ask("What happens when I dock?"), w.DESK_ENABLE)
        self.assertIn("review", card)
        self.approve(card)
        self.assertEqual(self.saved(), first)

    def test_desk_menu_older_listener_and_a_single_built_in_panel(self):
        menu = self.pick(self.ask("hardware"), w.DESK_TITLE)
        self.assertTrue(menu["picking"])
        self.b.unplug()
        self.assertEqual(self.ask(REQUEST)["title"], w.DESK_CONNECT)
        self.b.events.close()
        card = self.ask(REQUEST)
        self.assertEqual(card["title"], w.DESK_OFFLINE)
        self.assertNotIn("review", card)
        self.assertFalse(self.path.exists())

    def test_duplicate_serials_explain_the_ports_and_hide_serials(self):
        monitor = dict(SCREEN, serial="REAL-PRIVATE-ID")
        self.b.monitors[1] = monitor
        self.b.plug(dict(monitor, name=OTHER["name"]))
        self.b.spaces[3] = "DP-2"
        card = self.ask(REQUEST)
        self.assertIn(w.DESK_PORTS, card["body"])
        self.assertIn("DP-1", card["choices"][1]["value"])
        self.assertIn("DP-2", card["choices"][2]["value"])
        self.assertNotIn(monitor["serial"], json.dumps(card))

    def test_abilities_can_propose_but_not_grant_permission(self):
        for bad in ({"workspaces": [1], "speaker": True}, {"workspaces": (2,), "speaker": 1},
                    {"workspaces": (2,), "speaker": True, "approve": True}):
            with self.assertRaises(ValueError):
                self.s.plan("desk.remember", **bad)
        for bad in ((True,), (-1,), (11,), (2, 2)):
            self.assertNotIn("review", self.s.plan("desk.remember", workspaces=bad, speaker=True))
        card = self.s.plan("desk.remember", workspaces=(2, 1), speaker=False)
        self.assertIn("review", card)
        self.assertFalse(self.path.exists())

    def test_launcher_only_opens_the_picker(self):
        with patch.dict(os.environ, HYPRBRO_BIGBRO_PAGE="desk"):
            worker = session.Session()
            self.addCleanup(worker.jobs.clear)
            self.addCleanup(worker.actions["desk"].clear)
            view = worker.receive({"type": "open"})["view"]
        self.assertTrue(view["picking"])
        self.assertNotIn("review", view)
        self.assertFalse(self.path.exists())

    def test_short_request_and_contextual_help_only_offer_real_choices(self):
        self.assertTrue(self.ask("Remember this setup")["picking"])
        help = self.ask("What can you do?")
        self.assertLessEqual(len(help["choices"]), 3)
        self.assertTrue(self.pick(help, "desk setup")["picking"])
        self.b.unplug()
        self.assertNotIn("desk setup", self.ask("What can you do?")["written"])
        self.assertFalse(self.path.exists())

    def test_the_saved_card_names_missing_targets_and_keeps_the_selection(self):
        self.assertEqual(self.ask("Turn off my desk setup")["title"], w.DESK_NONE)
        self.b.remember(2, speaker=True)
        initial = self.saved()
        del self.b.spaces[2]
        previous = self.b.mixer.read_state()
        previous["devices"].pop(0)
        with patch.object(self.b.mixer, "read_state", return_value=previous):
            view = self.ask("Check my desk setup")
        self.assertEqual([r["state"] for r in view["checklist"]], ["deferred", "deferred"])
        self.assertIn("Closed", view["written"])
        self.assertIn(w.DESK_MISSING, view["written"])
        self.assertEqual(self.saved(), initial)


if __name__ == "__main__":
    unittest.main()
