"""A verified attachment and two existing settings owners. No model or device access."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.lib.places import Placement
from lib.docks import DockSetups, Outcome, ReviewRequired, Rule, Screen, Snapshot


DESK = Screen("panel", (1, 3))
DESKTOP = Snapshot("dock", "first", ("panel", "builtin"), ("speakers", "headset"),
                   (1, 2, 3), DESK, "speakers")


class Owners:
    def __init__(self):
        self.current = DESKTOP
        self.other = ()
        self.calls = []
        self.refused = set()
        self.readonly = set()
        self.after = None

    def attached(self):
        return ((self.current,) if self.current else ()) + self.other

    def change(self, **kwargs):
        self.current = replace(self.current, **kwargs)

    def reconnect(self, **kwargs):
        self.current = replace(DESKTOP, connection="second", speaker="headset", screen=Screen("builtin", (1, 2, 3)))
        self.change(**kwargs)

    def write(self, expected, **options):
        if self.current != expected:
            raise ReviewRequired()
        self.calls.append(options)
        if self.refused.intersection(options):
            raise PermissionError()
        if not self.readonly.intersection(options):
            self.change(**options)
        if self.after:
            self.after()

    def move_workspaces(self, expected, screen):
        self.write(expected, screen=screen)

    def select_output(self, expected, speaker):
        self.write(expected, speaker=speaker)


class DockTest(unittest.TestCase):
    def setUp(self):
        self.owners = Owners()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name)/"settings"
        self.t = 0
        self.app = self.service()

    def service(self):
        service = DockSetups(self.path, self.owners, clock=lambda: self.t)
        self.addCleanup(service.close)
        return service

    def save(self, screen=True, speakers=True, app=None):
        app = app or self.app
        draft = app.preview("dock", screen=screen, speakers=speakers)
        return app.confirm(draft.token)

    def edit(self, action, app=None):
        app = app or self.app
        return app.confirm(app.preview("dock", change=action).token)

    def offer(self, display=True, speakers=True, connection="first"):
        return self.app.offer("dock", connection, workspace_changed=display, output_changed=speakers)

    def test_one_invitation_can_be_ignored(self):
        for a, b in ((False, False), (True, False), (False, True), (1, 1)):
            self.assertFalse(self.offer(a, b))
        self.assertFalse(self.offer(connection=None))
        self.assertTrue(self.offer())
        self.assertFalse(self.offer())
        self.app = self.service()
        self.owners.reconnect()
        self.assertFalse(self.offer(connection="second"))
        self.assertIsNone(self.app.saved("dock"))
        self.assertEqual((), self.app.connected("dock", "second"))
        self.assertEqual([], self.owners.calls)
        self.assertEqual("headset", self.save().speaker)

    def screens(self):
        panel, left, right = ("v1:unit:" + c * 32 for c in "123")
        places = (Placement(1, panel), Placement(2, left), Placement(3, right))
        self.owners.change(monitors=(panel, left, right), screen=None, places=places)
        return places

    def test_each_selected_workspace_is_checked_and_missing_one_cannot_block_another(self):
        home, desk, side = self.screens()
        draft = self.app.preview("dock", places=(desk, side), speakers=True)
        self.assertEqual(self.app.confirm(draft.token).places, (desk, side))
        self.assertFalse(self.owners.calls)
        self.owners.change(connection="second", workspaces=(1, 3), places=(home, replace(side, display=home.display)),
                           speaker="headset")
        self.owners.after = lambda: self.owners.change(places=(home, side))
        self.assertEqual(self.app.connected("dock", "second"), (
            Outcome("workspace", "unavailable", 2), Outcome("workspace", "restored", 3),
            Outcome("speakers", "restored")))
        self.assertEqual(self.owners.calls, [{"screen": Screen(side.display, (3,))}, {"speaker": "speakers"}])
        self.assertFalse(self.app.connected("dock", "second"))

    def test_only_current_unique_placements_can_be_saved(self):
        home, desk, side = self.screens()
        wrong = replace(desk, display=side.display)
        for places in ((wrong,), (desk, desk), (desk, wrong), [home], (None,), ({"workspace": 1},)):
            with self.assertRaises(ReviewRequired):
                self.app.preview("dock", places=places)
        draft = self.app.preview("dock", places=(desk,))
        self.owners.change(places=(home, wrong, side))
        with self.assertRaises(ReviewRequired):
            self.app.confirm(draft.token)
        self.assertIsNone(self.app.saved("dock"))

    def test_put_back_returns_disabled_rule_or_absence_once_and_a_later_edit_wins(self):
        _, desk, side = self.screens()
        original = self.app.preview("dock", places=(desk, side))
        self.app.confirm(original.token)
        self.assertIsNone(self.app.put_back(original.token))
        with self.assertRaises(ReviewRequired):
            self.app.put_back(original.token)
        self.app.confirm(self.app.preview("dock", places=(desk,)).token)
        old = self.edit("disable")
        self.assertEqual(old.places, (desk,))
        changed = self.app.preview("dock", speakers=True)
        self.app.confirm(changed.token)
        self.assertEqual(self.app.put_back(changed.token), old)
        enabled = self.app.preview("dock", change="enable")
        self.app.confirm(enabled.token)
        other = self.service()
        self.edit("disable", other)
        self.edit("enable", other)
        with self.assertRaises(ReviewRequired):
            self.app.put_back(enabled.token)
        self.assertTrue(self.app.saved("dock").enabled)
        self.assertFalse(self.owners.calls)

    def test_preview_is_explicit_and_expires(self):
        for opts in ({}, {"screen": 1}, {"speakers": "y"}, {"change":"enable"}):
            with self.assertRaises(ReviewRequired):
                self.app.preview("dock", **opts)
        for reason in ("expired", "discard", "other", "wrong"):
            receipt = self.app.preview("dock", screen=True)
            self.assertIsNone(receipt.previous)
            self.assertEqual(receipt.proposed, Rule("dock", DESK, None))
            if reason == "expired":
                self.t += 60
            elif reason == "discard":
                self.app.discard()
            elif reason == "other":
                self.app.preview("dock", speakers=True)
            with self.assertRaises(ReviewRequired):
                self.app.confirm("unsafe" if reason == "wrong" else receipt.token)
            with self.assertRaises(ReviewRequired):
                self.app.confirm(receipt.token)
            self.assertIsNone(self.app.saved("dock"))
        self.assertFalse(self.owners.calls)

    def test_replaced_missing_changed_or_ambiguous_requires_review(self):
        for current in (None, replace(DESKTOP, connection="second"), replace(DESKTOP, speaker="headset"),
                        replace(DESKTOP, screen=Screen("panel",(1,))), replace(DESKTOP, monitors=()),
                        replace(DESKTOP, outputs=("speakers","speakers")), replace(DESKTOP, workspaces=(1,2))):
            self.owners.current = DESKTOP
            receipt = self.app.preview("dock", screen=True, speakers=True)
            self.owners.current = current
            with self.assertRaises(ReviewRequired):
                self.app.confirm(receipt.token)
            self.assertIsNone(self.app.saved("dock"))
        self.owners.current = DESKTOP
        self.owners.other = (replace(DESKTOP, connection="same name"),)
        self.assertFalse(self.offer())
        with self.assertRaises(ReviewRequired):
            self.save()
        self.assertFalse(self.owners.calls)

    def test_no_replay_after_one_off_headset_even_after_restart(self):
        rule = self.save()
        self.owners.change(speaker="headset")
        app = self.service()
        self.assertEqual(rule, app.saved("dock"))
        self.assertEqual((), app.connected("dock", "first"))
        self.assertFalse(self.owners.calls)
        self.owners.reconnect()
        self.assertEqual((Outcome("workspaces", "restored"), Outcome("speakers", "restored")),
                         app.connected("dock", "second"))
        self.assertEqual([{"screen": DESK}, {"speaker": "speakers"}], self.owners.calls)
        self.owners.change(speaker="headset")
        self.assertEqual((), self.app.connected("dock","second"))
        self.assertEqual("headset", self.owners.current.speaker)
        self.assertEqual(rule, app.saved("dock"))

    def test_only_approved_changes_and_no_other_history(self):
        for display in (True, False):
            self.owners.current = DESKTOP
            self.owners.calls.clear()
            self.save(display, not display)
            self.owners.reconnect()
            self.app.connected("dock", "second")
            self.assertEqual([{"screen": DESK} if display else {"speaker":"speakers"}], self.owners.calls)
            with closing(sqlite3.connect(self.path / "docks.sqlite")) as db:
                payload, = db.execute("SELECT rule FROM setups").fetchone()
                self.assertNotIn("headset", payload)
                self.assertNotIn("speakers" if display else "panel", payload)
        self.assertEqual(0o600, (self.path/"docks.sqlite").stat().st_mode & 0o777)

    def test_disabled_and_deleted_stay_that_way(self):
        self.save()
        self.owners.current = None
        self.assertFalse(self.edit("disable").enabled)
        self.owners.reconnect()
        self.assertFalse(self.app.connected("dock","second"))
        self.assertTrue(self.edit("enable").enabled)
        self.assertFalse(self.app.connected("dock","second"))
        self.assertIsNone(self.edit("delete"))
        self.owners.change(connection="third")
        self.assertFalse(self.offer(connection="third"))
        self.assertFalse(self.service().connected("dock","third"))
        self.assertFalse(self.owners.calls)

    def test_two_windows_and_delete_recreate_race(self):
        other = self.service()
        draft = self.app.preview("dock", speakers=True)
        self.save(app=other)
        self.edit("delete", app=other)
        with self.assertRaises(ReviewRequired):
            self.app.confirm(draft.token)
        self.assertIsNone(self.app.saved("dock"))

    def test_skip_unavailable_or_ambiguous_output(self):
        self.save()
        for arrival, outputs in (("a", ()), ("b", ("speakers", "speakers"))):
            self.owners.reconnect(outputs=outputs, connection=arrival)
            self.assertEqual((Outcome("workspaces","restored"), Outcome("speakers","unavailable")),
                             self.app.connected("dock", arrival))
        self.assertEqual([{"screen": DESK}]*2, self.owners.calls)

    def test_skip_unavailable_display_or_workspace(self):
        self.save()
        for i, opts in enumerate(({"monitors": ()}, {"monitors": ("panel","panel")},
                                  {"workspaces": (1,2)}, {"workspaces": (True, 3)})):
            self.owners.reconnect(connection=str(i), **opts)
            self.assertEqual((Outcome("workspaces","unavailable"), Outcome("speakers","restored")),
                             self.app.connected("dock", str(i)))
        self.assertEqual([{"speaker": "speakers"}]*4, self.owners.calls)

    def test_no_action_on_unknown_arrival_or_unneeded_changes(self):
        self.save()
        for conn in (None, "stale", "", " "):
            with self.assertRaises(ReviewRequired):
                self.app.connected("dock", conn)
        self.owners.change(connection="second")
        self.assertEqual((Outcome("workspaces","unchanged"), Outcome("speakers","unchanged")),
                         self.app.connected("dock","second"))
        self.assertFalse(self.owners.calls)

    def test_disconnect_between_actions(self):
        self.save()
        self.owners.reconnect()
        self.owners.after = lambda: self.owners.change(connection="replacement")
        self.assertEqual((Outcome("workspaces","skipped"), Outcome("speakers","skipped")),
                         self.app.connected("dock", "second"))
        self.assertEqual([{"screen":DESK}], self.owners.calls)

    def test_deleting_in_another_window_stops_further_actions(self):
        self.save()
        self.owners.reconnect()
        self.owners.after = lambda: self.edit("delete", self.service())
        self.assertEqual((Outcome("workspaces","restored"), Outcome("speakers","skipped")),
                         self.app.connected("dock", "second"))
        self.assertEqual([{"screen":DESK}], self.owners.calls)

    def test_denied_and_missing_readback(self):
        self.save()
        self.owners.reconnect()
        self.owners.refused.add("screen")
        self.owners.readonly.add("speaker")
        self.assertEqual((Outcome("workspaces", "skipped"), Outcome("speakers", "unverified")),
                         self.app.connected("dock", "second"))
        self.assertFalse(self.app.connected("dock", "second"))
        self.assertEqual(2, len(self.owners.calls))

    def test_bad_rules_cannot_act(self):
        self.save()
        self.owners.reconnect()
        with closing(sqlite3.connect(self.path / "docks.sqlite")) as db:
            for bad in ("", '[]', 'null', '[1, null, null, "speakers"]', '[true, "panel", [1, 1], null]',
                        '[true, null, [3], "speaker"]', '[true, "panel", [true], null]', '[true, "panel", "12", null]'):
                db.execute("UPDATE setups SET rule=?", (bad,))
                db.commit()
                with self.assertRaises(ReviewRequired):
                    self.app.connected("dock", "second")
        self.assertFalse(self.owners.calls)

    def test_private_storage_only(self):
        self.path.chmod(0o755)
        with self.assertRaises(PermissionError):
            self.service()
        self.path.chmod(0o700)
        alternate = self.path.parent/"elsewhere"
        alternate.mkdir(mode=0o700)
        (alternate/"docks.sqlite").symlink_to(self.path/"docks.sqlite")
        with self.assertRaises(OSError):
            DockSetups(alternate, self.owners)


if __name__ == "__main__":
    unittest.main()
