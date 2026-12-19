"""Synthetic, already classified device controls. No input device, listener or desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.buttons import Action, Bindings, Button, Control, Endpoint, Result, Seat, Unavailable


def device(profile, connection, *, keyboard=False):
    if keyboard:
        controls = (Button(Control.MEDIA, "Play or pause"), Button(Control.CAPS, "Caps Lock"))
    else:
        controls = (Button(Control.TOP, "Change pointer speed"), Button(Control.BACK, "Go back"),
                    Button(Control.FORWARD, "Go forward"))
    return Endpoint(f"{profile:032x}", f"{connection:032x}", "keyboard" if keyboard else "mouse",
                    "Keyboard" if keyboard else "Vertical mouse", controls)


class ButtonTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.now = 10
        self.mouse, self.other = device(1, 11), device(2, 22)
        self.key, self.extra = device(3, 33, keyboard=True), device(4, 44, keyboard=True)
        self.seat = Seat("a" * 32, True, (self.mouse, self.other, self.key, self.extra),
                         (Action.MUTE, Action.LOUDER, Action.QUIETER, Action.STUDIO), True)
        self.service = self.open()

    def open(self):
        service = Bindings(self.folder, lambda: self.seat, clock=lambda: self.now)
        self.addCleanup(service.close)
        return service

    def review(self, d, name, action):
        selection = self.service.select(d.connection, name)
        return self.service.preview(selection.token, action)

    def keep(self, d, name, action):
        return self.service.apply(self.review(d, name, action).token)

    def tap(self, d, control):
        routed = self.service.press(d.connection, control)
        self.assertEqual(self.service.release(d.connection, control), routed.consumed)
        return routed

    def test_one_selected_device_and_one_control_only(self):
        waiting = self.service.listen(self.mouse.connection)
        self.assertEqual(waiting.deadline, 18)
        self.assertEqual(set(waiting.controls), {Control.TOP, Control.BACK, Control.FORWARD})
        self.assertEqual(self.tap(self.other, Control.TOP), Result())
        self.assertEqual(self.tap(self.key, Control.MEDIA), Result())
        self.assertFalse(self.service.press(self.mouse.connection, Control.TOP, repeat=True).consumed)
        event = self.tap(self.mouse, Control.TOP)
        self.assertTrue(event.consumed)
        self.assertIsNone(event.action)
        self.assertEqual(event.selection.current, "Change pointer speed")
        self.assertEqual(self.tap(self.mouse, Control.TOP), Result())
        draft = self.service.preview(event.selection.token, Action.MUTE)
        self.assertEqual((draft.proposed, draft.location), ("Mute or unmute sound", "BrOS"))
        self.assertNotIn(self.mouse.profile, str(draft))
        self.assertEqual(self.tap(self.mouse, Control.TOP), Result())
        undo = self.service.apply(draft.token)
        self.assertEqual(self.tap(self.mouse, Control.TOP), Result(True, Action.MUTE))
        self.assertEqual(self.tap(self.other, Control.TOP), Result())
        self.service.undo(undo)
        self.assertEqual(self.tap(self.mouse, Control.TOP), Result())
        with self.assertRaises(Unavailable):
            self.service.undo(undo)

    def test_mute_is_the_output_and_repeat_does_not_toggle_twice(self):
        self.keep(self.mouse, Control.TOP, Action.MUTE)
        first = self.service.press(self.mouse.connection, Control.TOP)
        self.assertEqual(first.action.value, "audio.mute")
        for repeat in (True, False):
            self.assertEqual(self.service.press(self.mouse.connection, Control.TOP, repeat=repeat), Result(True))
        self.assertTrue(self.service.release(self.mouse.connection, Control.TOP))
        self.assertFalse(self.service.release(self.mouse.connection, Control.TOP))
        self.assertEqual(self.tap(self.mouse, Control.TOP), first)

    def test_actions_survive_editor_close_reconnect_and_service_restart(self):
        assignments = ((self.mouse, Control.TOP, Action.MUTE), (self.mouse, Control.FORWARD, Action.LOUDER),
                       (self.mouse, Control.BACK, Action.QUIETER), (self.key, Control.MEDIA, Action.STUDIO))
        for d, button, action in assignments:
            self.keep(d, button, action)
        self.service.close()
        self.service = self.open()
        for d, button, action in assignments:
            self.assertEqual(self.tap(d, button).action, action)
        reconnected = device(1, 27)
        self.seat = replace(self.seat, devices=(self.other, reconnected))
        self.service.changed()
        self.assertEqual(self.tap(self.mouse, Control.TOP), Result())
        self.assertEqual(self.tap(reconnected, Control.TOP).action, Action.MUTE)
        self.keep(reconnected, Control.TOP, Action.DEFAULT)
        self.assertEqual(self.tap(reconnected, Control.TOP), Result())
        self.assertEqual(self.tap(reconnected, Control.BACK).action, Action.QUIETER)
        self.assertEqual((self.folder / "buttons.sqlite").stat().st_mode & 0o777, 0o600)

    def test_listening_expires_and_escape_never_binds_anything(self):
        for end in ("timeout", "escape", "lock", "disconnect"):
            with self.subTest(end=end):
                self.service.listen(self.mouse.connection)
                if end == "timeout":
                    self.now += 8
                if end == "escape":
                    self.service.cancel()
                if end == "lock":
                    self.seat = replace(self.seat, generation="b" * 32, active=False)
                if end == "disconnect":
                    self.seat = replace(self.seat, devices=(self.other,))
                self.assertEqual(self.tap(self.mouse, Control.TOP), Result())
                self.seat = replace(self.seat, active=True, devices=(self.mouse, self.other))
                self.assertEqual(self.tap(self.mouse, Control.TOP), Result())

    def test_new_preview_invalidates_prior_approval(self):
        first = self.review(self.mouse, Control.BACK, Action.LOUDER)
        second = self.service.preview(first.selection.token, Action.QUIETER)
        with self.assertRaises(Unavailable):
            self.service.apply(first.token)
        with self.assertRaises(Unavailable):
            self.service.apply(second.token)
        self.assertEqual(self.tap(self.mouse, Control.BACK), Result())
        no_op = self.review(self.mouse, Control.FORWARD, Action.DEFAULT)
        self.assertFalse(no_op.changed)
        with self.assertRaises(Unavailable):
            self.service.apply(no_op.token)

    def test_approval_rechecks_reconnect_lock_and_authority(self):
        start = self.seat
        for changed in (replace(start, devices=(device(1, 12),)), replace(start, active=False),
                        replace(start, generation="b" * 32), replace(start, actions=(Action.STUDIO,)),
                        replace(start, devices=(replace(self.mouse, buttons=()),))):
            self.seat = start
            draft = self.review(self.mouse, Control.TOP, Action.MUTE)
            self.seat = changed
            with self.assertRaises(Unavailable):
                self.service.apply(draft.token)
        self.seat = start
        draft = self.review(self.mouse, Control.TOP, Action.MUTE)
        self.now += 61
        with self.assertRaises(Unavailable):
            self.service.apply(draft.token)
        self.assertEqual(self.tap(self.mouse, Control.TOP), Result())

    def test_other_controls_can_change_but_an_intervening_assignment_invalidates_undo(self):
        second = self.open()

        def change(button, action):
            choice = second.select(self.mouse.connection, button)
            return second.apply(second.preview(choice.token, action).token)

        draft = self.review(self.mouse, Control.TOP, Action.MUTE)
        change(Control.BACK, Action.QUIETER)
        undo = self.service.apply(draft.token)
        change(Control.TOP, Action.LOUDER)
        change(Control.TOP, Action.MUTE)
        with self.assertRaises(Unavailable):
            self.service.undo(undo)
        self.assertEqual(self.tap(self.mouse, Control.BACK).action, Action.QUIETER)
        self.assertEqual(self.tap(self.mouse, Control.TOP).action, Action.MUTE)

    def test_unreported_ambiguous_and_unsupported_devices(self):
        for group in ((self.mouse, device(1, 92)), (self.mouse, device(2, 11)),
                      (replace(self.mouse, buttons=()),), (replace(self.mouse, kind="camera"),),
                      (replace(self.mouse, profile="device name"),)):
            self.seat = replace(self.seat, devices=group)
            with self.assertRaises(Unavailable):
                self.service.listen(self.mouse.connection)
            self.assertEqual(self.tap(self.mouse, Control.TOP), Result())

    def test_no_unclassified_keys_protected_actions_or_shell_strings(self):
        self.service.listen(self.key.connection)
        for control in ("key-a", "Enter", "Caps_Lock", "primary", "power", "mic", 1, [], None, Control.TOP):
            self.assertEqual(self.tap(self.key, control), Result())
        picked = self.tap(self.key, Control.MEDIA)
        for action in ("audio.mic_mute", "audio.mute", "app.open", "shell", Action.OFF, Action.NEXT):
            with self.assertRaises(Unavailable):
                self.service.preview(picked.selection.token, action)

    def test_global_caps_only_on_explicit_choice_and_all_keyboards(self):
        for keyboard in (self.key, self.extra):
            self.assertEqual(self.tap(keyboard, Control.CAPS), Result())
        review = self.review(self.key, Control.CAPS, Action.OFF)
        self.assertEqual(review.selection.device, "All keyboards (2)")
        self.assertEqual(review.proposed, "Turn it off")
        self.service.apply(review.token)
        for keyboard in (self.key, self.extra):
            self.assertEqual(self.tap(keyboard, Control.CAPS), Result(True))
        self.keep(self.extra, Control.CAPS, Action.STUDIO)
        for keyboard in (self.key, self.extra):
            self.assertEqual(self.tap(keyboard, Control.CAPS), Result(True, Action.STUDIO))
        self.keep(self.key, Control.CAPS, Action.DEFAULT)
        for keyboard in (self.key, self.extra):
            self.assertEqual(self.tap(keyboard, Control.CAPS), Result())

    def test_escape_is_a_native_keymap_choice_never_a_dispatch(self):
        with self.assertRaises(Unavailable):
            self.review(self.key, Control.CAPS, Action.ESCAPE)
        self.seat = replace(self.seat, actions=self.seat.actions + (Action.ESCAPE,))
        for item, key in ((self.mouse, Control.TOP), (self.key, Control.MEDIA)):
            with self.assertRaises(Unavailable):
                self.review(item, key, Action.ESCAPE)
        initial = self.service.caps_policy()
        self.assertEqual((initial.action, initial.revision), (Action.DEFAULT, 0))
        preview = self.review(self.key, Control.CAPS, Action.ESCAPE)
        self.assertTrue(self.service.caps_current(initial))
        self.assertEqual(preview.proposed, "Use as Escape")
        undo = self.service.apply(preview.token)
        keyboard = self.service.caps_policy()
        self.assertFalse(self.service.caps_current(initial))
        self.assertEqual((keyboard.action, keyboard.revision), (Action.ESCAPE, 1))
        self.assertEqual(self.open().caps_policy().action, Action.ESCAPE)
        self.assertEqual(self.service.routes(), ())
        for device_ in (self.key, self.extra):
            self.assertEqual(self.tap(device_, Control.CAPS), Result())
        # Listening is a separate, explicit request to identify this one control.
        self.service.listen(self.extra.connection)
        self.assertTrue(self.service.caps_current(keyboard))
        self.assertEqual(self.tap(self.key, Control.CAPS), Result())
        selected = self.tap(self.extra, Control.CAPS).selection
        self.assertEqual(selected.current, "Use as Escape")
        self.assertEqual(selected.device, "All keyboards (2)")
        self.assertEqual(self.service.routes(), ())
        self.service.undo(undo)
        self.assertFalse(self.service.caps_current(keyboard))
        self.assertFalse(self.service.caps_current(initial))
        self.assertEqual(self.service.caps_policy().action, Action.DEFAULT)

    def test_caps_recheck_rejects_stale_or_unavailable_keymaps(self):
        self.seat = replace(self.seat, actions=(Action.ESCAPE,))
        self.keep(self.key, Control.CAPS, Action.ESCAPE)
        policy = self.service.caps_policy()
        self.assertFalse(self.open().caps_current(policy))
        self.assertFalse(self.service.caps_current(None))
        start = self.seat
        self.seat = replace(start, devices=tuple(reversed(start.devices)))
        self.assertTrue(self.service.caps_current(policy))
        for edited in (replace(start, caps_supported=False), replace(start, active=False),
                       replace(start, devices=()), replace(start, actions=()),
                       replace(start, devices=(self.extra, replace(self.key, buttons=())))):
            self.seat = edited
            self.assertFalse(self.service.caps_current(policy))
            with self.assertRaises(Unavailable):
                self.service.caps_policy()
        self.seat = replace(start, devices=(self.key,))
        self.assertFalse(self.service.caps_current(policy))
        self.assertEqual(self.service.caps_policy().action, Action.ESCAPE)
        self.seat = start
        self.service.changed()
        self.assertFalse(self.service.caps_current(policy))
        second = self.service.caps_policy()
        self.open().changed()
        self.assertTrue(self.service.caps_current(second))
        competing = self.open()
        other = competing.select(self.extra.connection, Control.CAPS)
        competing.apply(competing.preview(other.token, Action.OFF).token)
        self.assertFalse(self.service.caps_current(second))
        self.assertEqual(self.service.caps_policy().action, Action.OFF)

    def test_same_revision_with_changed_value_invalidates_review(self):
        self.keep(self.key, Control.CAPS, Action.OFF)
        draft = self.review(self.extra, Control.CAPS, Action.DEFAULT)
        before = self.service.caps_policy()
        self.service._db.execute("UPDATE bindings SET action=? WHERE control='CAPS'", (Action.STUDIO.value,))
        self.assertFalse(self.service.caps_current(before))
        with self.assertRaises(Unavailable):
            self.service.apply(draft.token)
        self.assertEqual(self.service.caps_policy().action, Action.STUDIO)

    def test_caps_cannot_claim_partial_support(self):
        preview = self.review(self.key, Control.CAPS, Action.OFF)
        self.seat = replace(self.seat, devices=(self.key, replace(self.extra, buttons=())))
        with self.assertRaises(Unavailable):
            self.service.apply(preview.token)
        self.assertNotIn(Control.CAPS, self.service.listen(self.key.connection).controls)
        self.assertEqual(self.tap(self.key, Control.CAPS), Result())
        self.seat = replace(self.seat, devices=(self.key,), caps_supported=False)
        with self.assertRaises(Unavailable):
            self.review(self.key, Control.CAPS, Action.QUIETER)

    def test_changed_or_unreadable_mapping_falls_through(self):
        self.keep(self.mouse, Control.TOP, Action.MUTE)
        active = self.seat
        for unsafe in (replace(active, active=False), replace(active, actions=()),
                       replace(active, devices=(self.mouse, device(1, 44)))):
            self.seat = unsafe
            self.assertEqual(self.tap(self.mouse, Control.TOP), Result())
        self.seat = active
        with closing(sqlite3.connect(self.folder / "buttons.sqlite")) as db:
            db.execute("UPDATE bindings SET action='unapproved'")
            db.commit()
        self.assertEqual(self.tap(self.mouse, Control.TOP), Result())
        with self.assertRaises(Unavailable):
            self.service.select(self.mouse.connection, Control.TOP)

    def test_route_plan_is_empty_at_rest_and_limits_learning_to_the_selection(self):
        self.assertEqual(self.service.routes(), ())
        request = self.service.listen(self.mouse.connection)
        plan = self.service.routes()
        self.assertEqual({r.connection for r in plan}, {self.mouse.connection})
        self.assertEqual({r.control for r in plan}, {Control.BACK, Control.FORWARD, Control.TOP})
        self.assertEqual({r.deadline for r in plan}, {request.deadline})
        self.assertNotIn(self.mouse.profile, repr(plan))
        pressed = next(r for r in plan if r.control is Control.BACK)
        result = self.service.trigger(pressed)
        self.assertTrue(result.consumed)
        self.assertIsNone(result.action)
        self.assertEqual(result.selection.control, "Back button")
        self.assertEqual(self.service.routes(), ())
        for stale in plan:
            self.assertEqual(self.service.trigger(stale), Result())
        edit = self.service.preview(result.selection.token, Action.QUIETER)
        self.assertEqual(self.service.routes(), ())
        undo = self.service.apply(edit.token)
        assigned, = self.service.routes()
        self.assertEqual(assigned.connection, self.mouse.connection)
        self.assertIsNone(assigned.deadline)
        self.assertEqual(self.service.trigger(assigned), Result(True, Action.QUIETER))
        self.service.undo(undo)
        self.assertEqual(self.service.routes(), ())
        self.assertEqual(self.service.trigger(assigned), Result())

    def test_late_route_cannot_run_a_new_action_or_reenter_capture(self):
        self.keep(self.mouse, Control.BACK, Action.MUTE)
        first, = self.service.routes()
        self.service.listen(self.mouse.connection)
        old = next(r for r in self.service.routes() if r.control is Control.BACK)
        self.assertEqual(self.service.trigger(first), Result())
        self.service.cancel()
        self.service.listen(self.mouse.connection)
        self.assertEqual(self.service.trigger(old), Result())
        again = next(r for r in self.service.routes() if r.control is Control.BACK)
        self.now = again.deadline
        self.assertEqual(self.service.trigger(again), Result())
        self.assertEqual(self.service.routes(), (first,))
        self.keep(self.mouse, Control.BACK, Action.LOUDER)
        self.assertEqual(self.service.trigger(first), Result())
        self.keep(self.mouse, Control.BACK, Action.MUTE)
        self.assertEqual(self.service.trigger(first), Result())
        final, = self.service.routes()
        self.assertEqual(self.service.trigger(final), Result(True, Action.MUTE))

    def test_routes_drop_after_loss_of_ownership_and_on_server_restart(self):
        self.keep(self.mouse, Control.BACK, Action.QUIETER)
        saved = self.seat
        before, = self.service.routes()
        for changed in (replace(saved, active=False), replace(saved, actions=()),
                        replace(saved, devices=(self.other,)),
                        replace(saved, devices=(self.mouse, replace(self.other, profile=self.mouse.profile)))):
            self.seat = changed
            self.assertEqual(self.service.routes(), ())
            self.assertEqual(self.service.trigger(before), Result())
        self.seat = replace(saved, generation="b" * 32)
        self.assertEqual(self.service.trigger(before), Result())
        new, = self.service.routes()
        self.service.changed()
        self.assertEqual(self.service.trigger(new), Result())
        after, = self.service.routes()
        self.assertEqual(self.open().trigger(after), Result())
        self.assertEqual(self.service.trigger(after), Result(True, Action.QUIETER))
        self.assertEqual(self.service.trigger({"connection": self.mouse.connection}), Result())

    def test_route_capture_leaves_other_assignments_running(self):
        self.keep(self.mouse, Control.BACK, Action.QUIETER)
        self.keep(self.other, Control.FORWARD, Action.LOUDER)
        self.service.listen(self.mouse.connection)
        routes = self.service.routes()
        unrelated, = (r for r in routes if r.connection != self.mouse.connection)
        self.assertIsNone(unrelated.deadline)
        self.assertEqual(self.service.trigger(unrelated), Result(True, Action.LOUDER))
        selected = next(r for r in routes if r.control is Control.BACK)
        self.assertEqual(self.service.trigger(selected).selection.current, "Volume down")
        self.assertEqual(len(self.service.routes()), 2)

    def test_all_keyboard_rule_is_withdrawn_together_on_missing_support(self):
        self.keep(self.key, Control.CAPS, Action.OFF)
        plan = self.service.routes()
        self.assertEqual({r.connection for r in plan}, {self.key.connection, self.extra.connection})
        for route in plan:
            self.assertEqual(self.service.trigger(route), Result(True))
        self.seat = replace(self.seat, devices=(self.key, replace(self.extra, buttons=())))
        self.assertEqual(self.service.routes(), ())
        self.assertTrue(all(self.service.trigger(r) == Result() for r in plan))

    def test_slow_read_cannot_extend_explicit_capture(self):
        self.keep(self.mouse, Control.BACK, Action.MUTE)
        self.service.listen(self.mouse.connection)
        back = next(r for r in self.service.routes() if r.control is Control.BACK)
        original = self.service._stored

        def slow(key):
            self.now = back.deadline
            return original(key)

        self.service._stored = slow
        self.assertEqual(self.service.trigger(back), Result())
        assigned, = self.service.routes()
        self.assertEqual(self.service.trigger(assigned), Result(True, Action.MUTE))

    def test_expiry_during_recheck_or_readback_rolls_back_apply_and_undo(self):
        def expire_during(operation, token, after_write):
            original = self.service._stored
            before = original((self.mouse.profile, "BACK"))
            expired = False

            def delayed(key):
                nonlocal expired
                row = original(key)
                if not expired and (row != before) == after_write:
                    self.now += 60
                    expired = True
                return row

            self.service._stored = delayed
            try:
                with self.assertRaises(Unavailable):
                    operation(token)
                self.assertTrue(expired)
            finally:
                self.service._stored = original

        for after_write in (False, True):
            with self.subTest(after_write=after_write):
                change = self.review(self.mouse, Control.BACK, Action.MUTE)
                expire_during(self.service.apply, change.token, after_write)
                self.assertEqual(self.tap(self.mouse, Control.BACK), Result())
                undo = self.keep(self.mouse, Control.BACK, Action.QUIETER)
                expire_during(self.service.undo, undo, after_write)
                self.assertEqual(self.tap(self.mouse, Control.BACK).action, Action.QUIETER)
                self.keep(self.mouse, Control.BACK, Action.DEFAULT)

    def test_global_rule_has_one_value_in_a_compositor_refresh(self):
        self.keep(self.key, Control.CAPS, Action.OFF)
        before = self.service._stored
        other = self.open()
        seen = []

        def concurrent(key):
            row = before(key)
            if key == ("all-keyboards", "CAPS"):
                seen.append(row)
                if len(seen) == 1:
                    view = other.select(self.key.connection, Control.CAPS)
                    other.apply(other.preview(view.token, Action.DEFAULT).token)
            return row

        self.service._stored = concurrent
        plan = self.service.routes()
        self.assertEqual(len(seen), 1)
        self.assertEqual(len(plan), 2)
        self.assertTrue(all(self.service.trigger(route) == Result() for route in plan))
        self.assertEqual(self.service.routes(), ())

    def test_refuses_linked_or_public_setting_files(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (temp / "buttons.sqlite").symlink_to(self.folder / "buttons.sqlite")
        with self.assertRaises(OSError):
            Bindings(temp, lambda: self.seat)
        os.chmod(temp, 0o755)
        with self.assertRaises(PermissionError):
            Bindings(temp, lambda: self.seat)


if __name__ == "__main__":
    unittest.main()

