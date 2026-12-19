"""Closed-window docking, using the compositor's real event and request grammar."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import closing
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hardware.lib.desk import Desktop, outputs
from hardware.lib.desk_events import Follower, connection
from hardware.lib.docks import DockSetups, ReviewRequired


BUILTIN = dict(name="eDP-1", make="Laptop", model="Panel", serial="12345678")
SCREEN = dict(name="DP-1", make="Desk", model="Wide", serial="A7")
OTHER = dict(name="DP-2", make="Desk", model="Tall", serial="B1")


class Bench:
    def __init__(self, root, mixer=None):
        self.root = Path(root)
        self.folder = self.root / "controls"
        self.mixer = mixer
        self.monitors = [BUILTIN, SCREEN]
        self.spaces = {1: "eDP-1", 2: "DP-1", 3: "DP-1"}
        self.writes, self.blocked = [], set()
        self.allowed = True
        self.events = self.follow()
        self.editor = Desktop(self.request, lambda: connection(self.root), mixer)

    def follow(self):
        return Follower(self.root, self.folder, self.request, lambda: self.allowed, lambda: self.mixer)

    def request(self, name):
        if name == "j/monitors":
            return json.dumps(self.monitors)
        if name == "j/workspaces":
            return json.dumps([dict(id=number, monitor=port, lastwindowtitle="Private message")
                               for number, port in self.spaces.items()])
        match = re.fullmatch(r'/dispatch hl\.dsp\.workspace\.move\(\{ workspace = ([0-9]+), monitor = "([\w-]+)" \}\)', name)
        if not match:
            raise AssertionError(name)
        number, port = int(match[1]), match[2]
        self.writes.append((number, port))
        if number in self.blocked:
            return "refused"
        self.hand(number, port)
        return "ok"

    def hand(self, number, port):
        self.spaces[number] = port
        self.events.event(f"moveworkspacev2>>{number},workspace,{port}".encode())

    def remember(self, *numbers, speaker=False):
        with closing(DockSetups(self.folder, self.editor)) as owner:
            view = self.editor.read()
            choices = tuple(p for p in view.places if p.workspace in numbers)
            ticket = owner.preview(view.key, places=choices, speakers=speaker)
            owner.confirm(ticket.token)

    def unplug(self, screen=SCREEN):
        self.monitors.remove(screen)
        self.events.event(f"monitorremovedv2>>1,{screen['name']},serial".encode())

    def plug(self, screen=SCREEN):
        self.monitors.append(screen)
        self.events.event(f"monitoraddedv2>>2,{screen['name']},serial".encode())

    def settle(self):
        worker = self.events.settle()
        if worker:
            worker.join(timeout=10)
            if worker.is_alive():
                raise AssertionError("Dock worker did not finish")


class TestDeskEvents(unittest.TestCase):
    def setUp(self):
        self.b = Bench(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(lambda: self.b.events.close())

    def test_offline_and_reconnect_never_replay(self):
        b = self.b
        b.remember(2)
        b.hand(2, "eDP-1")
        first = connection(b.root)
        self.assertIsNotNone(first)
        self.assertEqual((b.root / ".bros-desk").stat().st_mode & 0o777, 0o600)
        self.assertRaises(BlockingIOError, b.follow)
        b.events.close()
        self.assertIsNone(connection(b.root))
        self.assertRaises(ReviewRequired, b.editor.read)
        b.events = b.follow()
        self.assertNotEqual(first, connection(b.root))
        for line in (b"monitoraddedv2>>1,DP-1,again", b"monitoraddedv2>>2,DP-2;bad,example",
                     b"configreloaded>>", b"workspacev2>>2,2", b"monitorremovedv2>>7,DP-42,unknown"):
            self.assertFalse(b.events.event(line))
        b.settle()
        self.assertEqual(b.writes, [])

    def test_only_a_genuine_arrival_moves_the_selected_number_once_even_on_a_new_port(self):
        b = self.b
        b.remember(2)
        b.unplug()
        b.spaces = {1: "eDP-1", 2: "eDP-1", 3: "eDP-1"}
        b.settle()
        b.plug(dict(SCREEN, name="DP-8"))
        b.settle()
        b.hand(2, "eDP-1")
        self.assertFalse(b.events.event(b"monitoraddedv2>>3,DP-8,again"))
        b.settle()
        self.assertEqual(b.writes, [(2, "DP-8")])
        self.assertNotIn(b"Private message", (b.folder / "docks.sqlite").read_bytes())
        self.assertNotIn(b"Wide", (b.folder / "docks.sqlite").read_bytes())

    def test_unplug_restores_only_moves_still_ours_even_after_a_manual_roundtrip(self):
        b = self.b
        b.spaces[3] = "eDP-1"
        b.remember(1, 3)
        b.unplug()
        b.settle()
        b.plug()
        b.spaces[1] = b.spaces[3] = "DP-1"
        b.settle()
        self.assertEqual(b.writes, [(1, "eDP-1"), (3, "eDP-1")])
        b.hand(1, "DP-1")
        b.hand(1, "eDP-1")
        b.unplug()
        b.settle()
        self.assertEqual(len(b.writes), 2)  # The previous display is no longer available.
        self.assertEqual(b.spaces[1], "eDP-1")

    def test_unplug_returns_a_workspace_to_a_remaining_screen_but_respects_a_later_move(self):
        b = self.b
        b.plug(OTHER)
        b.settle()
        b.remember(2, 3)
        b.unplug(OTHER)
        b.settle()
        b.spaces[2] = b.spaces[3] = "eDP-1"
        b.plug(OTHER)
        b.settle()
        b.hand(3, "eDP-1")
        b.hand(3, "DP-1")
        b.unplug(OTHER)
        b.settle()
        self.assertEqual(b.writes, [(2, "DP-1"), (3, "DP-1"), (2, "eDP-1")])
        self.assertEqual(b.spaces, {1: "eDP-1", 2: "eDP-1", 3: "DP-1"})

    def test_missing_refused_or_manually_moved_steps_do_not_block_the_rest(self):
        b = self.b
        b.spaces.update({4: "DP-1", 5: "DP-1"})
        b.remember(2, 3, 4, 5)
        b.unplug()
        b.settle()
        b.spaces = {1: "eDP-1", 3: "eDP-1", 4: "eDP-1", 5: "eDP-1"}
        b.blocked.add(4)
        b.plug()
        b.hand(3, "eDP-1")
        b.settle()
        self.assertEqual(b.writes, [(4, "DP-1"), (5, "DP-1")])
        self.assertEqual(b.events.visit.moved.keys(), {5})

    def test_lost_arrival_disabled_store_and_wrong_screen(self):
        b = self.b
        b.remember(2)
        b.unplug()
        b.spaces[2] = "eDP-1"
        b.plug()
        b.unplug()
        b.settle()
        b.plug(dict(SCREEN, serial="different"))
        b.settle()
        b.unplug(dict(SCREEN, serial="different"))
        b.settle()
        b.plug()
        b.allowed = False
        b.settle()
        self.assertEqual(b.writes, [])

    def test_no_database_no_worker_no_idle_activity(self):
        b = self.b
        b.unplug()
        self.assertIsNone(b.events.settle())
        b.plug()
        self.assertIsNone(b.events.settle())
        self.assertFalse(b.folder.exists())

    def test_unrelated_arrivals_or_removals_do_not_end_the_visit(self):
        b = self.b
        b.remember(2)
        b.unplug()
        b.settle()
        b.spaces[2] = "eDP-1"
        b.plug()
        b.settle()
        visit = b.events.visit
        b.plug(OTHER)
        b.settle()
        b.unplug(OTHER)
        b.settle()
        self.assertIs(b.events.visit, visit)
        self.assertEqual(b.writes, [(2, "DP-1")])

    def test_outputs_require_an_unambiguous_output_name_and_label(self):
        good = dict(name="alsa_output.pci-001", label="Laptop", kind="output", type="speakers")
        others = [dict(good, name="usb", label="Desk"), dict(good, name="duplicate", label="Desk"),
                  dict(good, name="mic", label="Microphone", kind="input"),
                  dict(good, name="--bad", label="Unexpected"), dict(good, name="other", label="?", type="unknown")]
        self.assertEqual([o.name for o in outputs({"devices": [good, *others]})], [good["name"]])

    def test_a_workspace_only_rule_does_not_start_mixer(self):
        b = self.b
        b.remember(2)
        b.events.mixer = Mock(side_effect=AssertionError("speaker was never selected"))
        b.unplug()
        b.settle()
        b.plug()
        b.settle()
        b.events.mixer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
