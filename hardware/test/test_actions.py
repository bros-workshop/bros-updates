"""Guarded owner contracts. All peers and timing are explicit synthetic fixtures."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import testguard_check
testguard_check.guard()  # test guard: docs/TEST-GUARD.md
sys.path[0] = str(ROOT / "hardware")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contextlib import contextmanager
from dataclasses import replace
import json
import tempfile
import unittest
from unittest.mock import patch

from lib import buttons, docks, printer_setup, printing
from lib.action_types import (
    Approve, BindingChange, ButtonState, DockChange, Operation as Op, PrintChange, Proof,
    Recovery, Setup, Status,
)
from lib.buttons import Action as A, Control as C
from lib.hardware_assistant import HardwareAssistant
from lib.hardware_gui import payload
from action_fixtures import (
    Bench, DESK, DOCK, HEADSET, PANEL, PLAIN, QUEUE, SERVICE, SPEAKERS, mouse,
)


def only(reply, operation, **fields):
    item, = [choice for choice in reply.choices if choice.op is operation
             and all(getattr(choice, key) == value for key, value in fields.items())]
    return item


def card(reply, kind):
    result, = [card for card in reply.cards if card.device.kind == kind]
    return result


def comparable(reply):
    """Only the local presentation nonces and ephemeral handles may differ."""
    def normalize(data):
        if type(data) is dict:
            return {key: normalize(value) for key, value in data.items()
                    if key not in ("key", "handle") and not (key == "device" and type(value) is str)}
        if type(data) is list:
            return [normalize(row) for row in data]
        return data
    return normalize(payload(reply))


class Contracts(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Capability probe only. The synthetic scheduler never opens a document.
        marker = self.root / "available"
        marker.touch()
        self.enterContext(patch.object(printing, "TEST_PAGE", marker))
        self.enterContext(patch.object(printing.PrintDesk, "local", side_effect=AssertionError))
        self.enterContext(patch.object(printer_setup, "_run", side_effect=AssertionError))
        self.b = self.bench("first")
        self.g = self.b.gui

    def bench(self, folder, **options):
        bench = Bench(self.root / folder, **options)
        self.addCleanup(bench.close)
        return bench

    def read(self):
        return self.g.send({"op": "read"})

    def pick(self, choice):
        return self.g.send({"op": "select", "choice": choice.key})

    def review(self, action, **fields):
        draft = self.pick(only(self.read(), action, **fields))
        self.assertIs(draft.status, Status.REVIEW)
        return draft

    def accept(self, answer):
        return self.g.send({"op": "accept", "review": answer.review.key})

    def down(self):
        return self.review(Op.ASSIGN, control=C.BACK, assignment=A.QUIETER)

    def test_gui_alone_identifies_a_button_changes_one_route_then_undoes_it(self):
        self.b.seat = replace(self.b.seat, devices=(mouse(), mouse(2)))
        b = self.b.bindings
        self.assertEqual(b.routes(), ())
        identify = self.review(Op.LISTEN, subject="Work mouse")
        self.assertEqual(b.routes(), ())
        listening = self.accept(identify)
        self.assertEqual((listening.status, listening.expires), (Status.LISTENING, self.b.now + 8))
        routes = b.routes()
        self.assertEqual({r.connection for r in routes}, {mouse().connection})
        self.assertEqual({r.control for r in routes}, {C.BACK, C.FORWARD})
        route = next(r for r in routes if r.control is C.BACK)
        result = b.trigger(route)
        self.assertTrue(result.consumed)
        self.assertIsNone(result.action)
        selected = self.b.worker.captured(self.b.front, result.selection)
        self.assertIs(selected.status, Status.SELECTED)
        self.assertEqual(b.routes(), ())
        review = self.pick(only(selected, Op.ASSIGN, control=C.BACK, assignment=A.QUIETER))
        self.assertEqual(review.review.effect,
                         BindingChange(ButtonState(C.BACK, "Go back", "Go back"), "Volume down", "BrOS"))
        self.assertEqual(b.routes(), ())
        answer = self.accept(review)
        self.assertIs(answer.proof, Proof.STORED)
        current, = b.routes()
        self.assertEqual((current.connection, current.control), (mouse().connection, C.BACK))
        self.assertEqual(b.trigger(route), buttons.Result())
        self.assertEqual(b.trigger(current), buttons.Result(True, A.QUIETER))
        self.assertEqual(b.press(mouse(2).connection, C.BACK), buttons.Result())
        self.assertEqual(b.press(mouse().connection, C.FORWARD), buttons.Result())
        self.assertIs(self.accept(review).status, Status.STALE)
        undo = self.review(Op.UNDO)
        self.assertEqual((undo.review.effect.before.current, undo.review.effect.after),
                         ("Volume down", "Go back"))
        self.assertEqual(b.trigger(current), buttons.Result(True, A.QUIETER))
        self.assertIs(self.accept(undo).proof, Proof.STORED)
        self.assertEqual(b.routes(), ())
        self.assertEqual(b.trigger(current), buttons.Result())
        self.assertEqual(self.b.desk.writes, [])
        self.assertEqual(self.b.spool.calls, [])

    def test_both_entries_show_the_same_before_after_and_verified_assignment(self):
        other = self.bench("second")
        voice = other.voice()
        gui_read = self.read()
        self.assertEqual(comparable(gui_read), comparable(voice.ask("show my hardware")))
        gui = self.down()
        spoken = voice.ask("Make the back button lower the volume.")
        self.assertEqual(comparable(gui), comparable(spoken))
        self.assertEqual(other.bindings.routes(), ())
        self.assertEqual(comparable(self.accept(gui)), comparable(voice.ask("Go ahead", after=spoken)))
        self.assertEqual(other.bindings.trigger(other.bindings.routes()[0]).action, A.QUIETER)
        gui, spoken = self.review(Op.UNDO), voice.ask("undo that button assignment")
        self.assertEqual(comparable(gui), comparable(spoken))
        self.assertEqual(comparable(self.accept(gui)), comparable(voice.ask("approve", after=spoken)))
        self.assertEqual(other.bindings.routes(), ())

    def test_canceled_expired_and_interrupted_capture_withdraw_all_routes(self):
        for end in ("discard", "expire", "change"):
            with self.subTest(end=end):
                self.accept(self.review(Op.LISTEN))
                first = self.b.bindings.routes()[0]
                if end == "discard":
                    self.g.send({"op": "discard"})
                elif end == "change":
                    self.b.worker.changed()
                else:
                    self.b.now += 8
                    self.assertIs(self.b.worker.deadline().status, Status.EXPIRED)
                self.assertEqual(self.b.bindings.routes(), ())
                self.assertEqual(self.b.bindings.trigger(first), buttons.Result())

    def test_hotplug_and_protected_seat_between_observation_review_and_write(self):
        seat = self.b.seat
        changed = (replace(seat, devices=(replace(mouse(), connection="a" * 32),)),
                   replace(seat, devices=()), replace(seat, generation="1" * 32),
                   replace(seat, active=False), replace(seat, devices=(mouse(), mouse())),
                   replace(seat, actions=()))
        for new in changed:
            with self.subTest(active=new.active, devices=len(new.devices)):
                self.b.seat = seat
                choice = only(self.read(), Op.ASSIGN, control=C.BACK, assignment=A.QUIETER)
                self.b.seat = new
                self.assertIs(self.pick(choice).status, Status.STALE)
                self.b.seat = seat
                proposal = self.down()
                self.b.seat = new
                self.assertIs(self.accept(proposal).status, Status.STALE)
                self.b.seat = seat
                self.assertEqual(self.b.bindings.routes(), ())

    def test_ambiguous_devices_need_a_choice_and_a_second_approval(self):
        self.b.seat = replace(self.b.seat, devices=(mouse(), mouse(2)))
        voice = self.b.voice()
        choices = voice.ask("use the back button for volume down")
        self.assertIs(choices.status, Status.CHOOSE)
        self.assertEqual({c.subject for c in choices.choices}, {"Work mouse", "Travel mouse"})
        self.assertIs(voice.ask("yes", after=choices).status, Status.UNSUPPORTED)
        self.assertEqual(self.b.bindings.routes(), ())
        choices = voice.ask("use the back button for volume down")
        chosen = choices.choices[1]
        self.b.seat = replace(self.b.seat, devices=(mouse(2), mouse()))
        review = voice.ask("do the second one", after=choices)
        self.assertIs(review.status, Status.REVIEW)
        self.assertEqual(review.review.choice.subject, chosen.subject)
        self.assertEqual(self.b.bindings.routes(), ())
        self.assertIs(voice.ask("yes", after=review).proof, Proof.STORED)
        route, = self.b.bindings.routes()
        target = mouse(2) if chosen.subject == "Travel mouse" else mouse()
        self.assertEqual(route.connection, target.connection)

    def test_undo_rejects_same_value_after_intervening_manual_choice(self):
        self.accept(self.down())
        stale = self.review(Op.UNDO)
        with _bindings(self.b) as second:
            for action in (A.MUTE, A.QUIETER):
                selection = second.select(mouse().connection, C.BACK)
                second.apply(second.preview(selection.token, action).token)
        self.assertIs(self.accept(stale).status, Status.STALE)
        route, = self.b.bindings.routes()
        self.assertIs(self.b.bindings.trigger(route).action, A.QUIETER)

    def test_close_and_reopen_owner_reloads_profile_but_new_user_gets_no_routes(self):
        self.accept(self.down())
        self.g.send({"op": "leave"})
        self.assertIs(self.read().status, Status.CLOSED)
        with _bindings(self.b) as reopened:
            route, = reopened.routes()
            self.assertIs(reopened.trigger(route).action, A.QUIETER)
        another = self.bench("other", who="b", spool=self.b.spool)
        self.assertEqual(another.bindings.routes(), ())

    def test_output_mute_noop_and_reset_use_the_existing_named_action(self):
        review = self.review(Op.ASSIGN, control=C.FORWARD, assignment=A.MUTE)
        self.assertFalse(review.review.effect.changes_microphone)
        self.assertIs(self.accept(review).proof, Proof.STORED)
        assigned, = self.b.bindings.routes()
        self.assertIs(self.b.bindings.trigger(assigned).action, A.MUTE)
        same = self.pick(only(self.read(), Op.ASSIGN, control=C.FORWARD, assignment=A.MUTE))
        self.assertEqual((same.status, same.review), (Status.UNCHANGED, None))
        self.accept(self.review(Op.ASSIGN, control=C.FORWARD, assignment=A.DEFAULT))
        self.assertEqual(self.b.bindings.routes(), ())


    def dock_review(self, screen, speakers, *, frame=None):
        if frame is None:
            frame = self.read()
        handle = card(frame, "dock").device.handle
        return self.g.send({"op": "dock", "card": handle, "screen": screen, "speakers": speakers})

    def test_receipt_lists_only_the_selected_parts_and_both_paths_save_the_same_rule(self):
        for flag, words in (((False, True), "just the speakers"),
                            ((True, False), "just the workspaces"), ((True, True), "both")):
            with self.subTest(selection=flag):
                peer = self.bench("voice" + str(flag))
                voice = peer.voice()
                choices = voice.ask("Remember this setup")
                self.assertIs(choices.status, Status.CHOOSE)
                self.assertIsNone(choices.review)
                self.assertIsNone(peer.rules.saved(DOCK))
                spoken = voice.ask(words, after=choices)
                gui = self.dock_review(*flag)
                screen, speakers = flag
                effect = DockChange(None, Setup("Wide display" if screen else None,
                                                (1, 3) if screen else (),
                                                "Desk speakers" if speakers else None, True))
                self.assertEqual(gui.review.effect, effect)
                self.assertEqual(comparable(gui), comparable(spoken))
                accepted = self.accept(gui)
                self.assertIs(accepted.proof, Proof.RULE)
                self.assertEqual(comparable(accepted), comparable(voice.ask("approve", after=spoken)))
                expected = docks.Rule(DOCK, PANEL if screen else None, SPEAKERS if speakers else None)
                self.assertEqual(self.b.rules.saved(DOCK), expected)
                self.assertEqual(peer.rules.saved(DOCK), expected)
                self.assertFalse(self.b.desk.writes or peer.desk.writes)
                self.accept(self.review(Op.DELETE))

    def test_receipt_edit_replaces_the_approval_and_empty_selection_has_no_receipt(self):
        start = self.read()
        both = self.dock_review(True, True, frame=start)
        reduced = self.dock_review(False, True, frame=start)
        self.assertNotEqual(both.review.key, reduced.review.key)
        self.assertIsNone(reduced.review.effect.after.display)
        self.assertIs(self.accept(both).status, Status.STALE)
        self.assertIs(self.accept(reduced).status, Status.STALE)
        self.assertIsNone(self.b.rules.saved(DOCK))
        for values in ((False, False), ("true", True), (1, True), (True, 1)):
            frame = self.read()
            earlier = self.dock_review(True, True, frame=frame)
            rejected = self.dock_review(*values, frame=frame)
            self.assertIsNone(rejected.review)
            self.assertIs(self.accept(earlier).status, Status.STALE)
            self.assertIsNone(self.b.rules.saved(DOCK))

    def test_dock_without_assistant_only_restores_on_arrival_and_skips_missing_output(self):
        bench = self.b.desk
        self.assertFalse(self.b.rules.offer(DOCK, DESK.connection, workspace_changed=True, output_changed=False))
        self.assertTrue(self.b.rules.offer(DOCK, DESK.connection, workspace_changed=True, output_changed=True))
        self.assertFalse(self.b.rules.offer(DOCK, DESK.connection, workspace_changed=True, output_changed=True))
        self.assertIsNone(self.b.rules.saved(DOCK))
        self.accept(self.dock_review(True, True))
        bench.current = replace(DESK, speaker=HEADSET)
        detail = card(self.read(), "dock").details
        self.assertEqual((detail.current.speakers, detail.saved.speakers), ("Headset", "Desk speakers"))
        self.assertFalse(bench.writes)
        self.g.send({"op": "leave"})
        resumed = docks.DockSetups(self.b.folder, bench, clock=self.b.clock)
        self.addCleanup(resumed.close)
        self.assertEqual(resumed.connected(DOCK, DESK.connection), ())
        bench.reconnect(missing=True)
        self.assertEqual(resumed.connected(DOCK, "plug-two"),
                         (docks.Outcome("workspaces", "restored"), docks.Outcome("speakers", "unavailable")))
        self.assertEqual(bench.writes, [{"screen": PANEL}])
        self.assertEqual(resumed.connected(DOCK, "plug-two"), ())
        bench.reconnect("plug-three")
        resumed.connected(DOCK, "plug-three")
        self.assertEqual(bench.writes, [{"screen": PANEL}, {"screen": PANEL}, {"speaker": SPEAKERS}])
        self.assertEqual(resumed.saved(DOCK), docks.Rule(DOCK, PANEL, SPEAKERS))

    def test_dock_can_be_disabled_reenabled_or_deleted_without_changing_current_outputs(self):
        self.accept(self.dock_review(False, True))
        self.assertFalse(self.accept(self.review(Op.DISABLE)).review)
        self.b.desk.reconnect()
        self.assertFalse(self.b.rules.connected(DOCK, "plug-two"))
        draft = self.review(Op.ENABLE)
        self.assertFalse(draft.review.effect.before.enabled)
        self.assertTrue(draft.review.effect.after.enabled)
        self.accept(draft)
        self.assertFalse(self.b.rules.connected(DOCK, "plug-two"))
        self.assertEqual(self.b.desk.writes, [])
        draft = self.review(Op.DELETE)
        self.assertIsNone(draft.review.effect.after)
        self.accept(draft)
        self.assertIsNone(self.b.rules.saved(DOCK))
        self.assertFalse(self.b.desk.writes)

    def test_duplicate_or_stale_dock_cannot_restore_or_receive_a_saved_setup(self):
        for replacement in (None, replace(DESK, connection="new attachment"),
                            replace(DESK, speaker=HEADSET), replace(DESK, outputs=(SPEAKERS, SPEAKERS))):
            self.b.desk.current = DESK
            stale = self.dock_review(True, True)
            self.b.desk.current = replacement
            self.assertIs(self.accept(stale).status, Status.STALE)
            self.assertIsNone(self.b.rules.saved(DOCK))
        self.b.desk.current = DESK
        self.b.desk.others = (replace(DESK, connection="another"),)
        frame = self.read()
        self.assertTrue(all(not c.device.destination and c.device.attention
                            for c in frame.cards if c.device.kind == "dock"))
        self.assertFalse(any(c.op is Op.REMEMBER for c in frame.choices))

    def test_new_dock_and_readback_failure_prevent_false_restoration_claim(self):
        self.b.desk.others = (replace(DESK, dock="private-dock-two", connection="another"),)
        self.b.labels[("dock", "private-dock-two")] = "Home dock"
        voice = self.b.voice()
        all_options = voice.ask("remember this setup")
        options = voice.ask("just the speakers", after=all_options)
        self.assertIs(options.status, Status.CHOOSE)
        self.assertEqual(len(options.choices), 2)
        chosen = voice.ask("do the first one", after=options)
        self.assertEqual(chosen.review.choice.subject, "Desk dock")
        self.assertIs(voice.ask("approve", after=chosen).proof, Proof.RULE)
        self.assertIsNone(self.b.rules.saved("private-dock-two"))
        self.b.desk.reconnect()
        self.b.desk.silent = True
        self.assertEqual(self.b.rules.connected(DOCK, "plug-two"), (docks.Outcome("speakers", "unverified"),))
        self.assertEqual(self.b.desk.writes, [{"speaker": SPEAKERS}])


    def test_same_job_review_denial_and_recovery_have_parity(self):
        peer = self.bench("voice")
        voice = peer.voice()
        for bench in (self.b, peer):
            bench.spool.denied[("release", 17)] = 403
        review = self.review(Op.RELEASE)
        spoken = voice.ask("Release my held print job")
        self.assertEqual(comparable(review), comparable(spoken))
        self.assertEqual(review.review.effect, PrintChange(printing.State.HELD, "Ready", True,
                                                           False, True, True))
        self.assertEqual(review.review.choice.job, 17)
        denied = self.accept(review)
        self.assertEqual(comparable(denied), comparable(voice.ask("go ahead", after=spoken)))
        self.assertEqual((denied.status, denied.proof, denied.recovery),
                         (Status.DENIED, None, Recovery.ACCESS))
        self.assertEqual(card(denied, "printer").details.job(17).state, printing.State.HELD)
        self.assertIs(self.accept(review).status, Status.STALE)
        self.assertEqual(self.b.spool.calls, [("a", "release", 17)])
        self.assertFalse(self.b.spool.writes)
        self.b.spool.denied.clear()
        result = self.accept(self.review(Op.RELEASE))
        self.assertIs(result.proof, Proof.SCHEDULER)
        self.assertEqual((result.job, card(result, "printer").details.job(17).state),
                         (17, printing.State.WAITING))
        self.assertEqual(self.b.spool.jobs[41][1]["job-state"], 4)

    def test_canceling_review_is_distinct_from_canceling_one_document(self):
        voice = self.b.voice()
        draft = voice.ask("cancel my print job")
        self.assertTrue(draft.review.effect.irreversible)
        self.assertFalse(draft.review.effect.all_jobs)
        self.assertIs(voice.ask("cancel", after=draft).status, Status.CANCELED)
        self.assertIs(voice.ask("yes", after=draft).status, Status.UNSUPPORTED)
        self.assertFalse(self.b.spool.calls)
        self.b.spool.denied["cancel", 17] = 0x1000
        refused = self.accept(self.review(Op.CANCEL_JOB))
        self.assertIs(refused.status, Status.SIGN_IN_CANCELED)
        self.assertEqual(self.b.spool.writes, [])
        self.b.spool.denied.clear()
        draft = voice.ask("cancel my print job")
        answer = voice.ask("yes", after=draft)
        self.assertIs(answer.proof, Proof.SCHEDULER)
        self.assertIsNone(card(answer, "printer").details.job(17))
        self.assertEqual(self.b.spool.writes, [("a", "cancel", 17)])
        self.assertEqual(self.b.spool.jobs[41][1]["job-state"], 4)

    def test_shared_or_unknown_queue_scope_is_never_reduced_to_one_job(self):
        for shared in (True, None, False):
            self.b.spool.queues[QUEUE]["printer-is-shared"] = shared
            pause = self.review(Op.PAUSE)
            self.assertEqual(pause.review.effect, PrintChange(None, "Ready", shared, True, False, False))
            self.assertIsNone(pause.review.choice.job)
            self.accept(pause)
            release = self.review(Op.RELEASE)
            self.assertFalse(release.review.effect.may_start_printing)
            self.assertFalse(release.review.effect.all_jobs)
            released = card(self.accept(release), "printer").details
            self.assertEqual((released.state, released.job(17).state), ("Stopped", printing.State.WAITING))
            self.assertIs(self.accept(self.review(Op.HOLD)).proof, Proof.SCHEDULER)
            resume = self.review(Op.RESUME)
            self.assertTrue(resume.review.effect.all_jobs and resume.review.effect.may_start_printing)
            self.accept(resume)

    def test_changed_queue_and_reused_job_are_stopped_at_both_selection_and_approval(self):
        changes = (("job-uuid", "another-job"), ("printer-uuid", "another-queue"),
                   ("printer-config-change-time", 24), ("device-uri", "ipp://elsewhere.local/ipp/print"),
                   ("printer-is-shared", False), ("operations-supported", []))
        for key, changed in changes:
            row = self.b.spool.jobs[17][1] if key == "job-uuid" else self.b.spool.queues[QUEUE]
            original = row[key]
            for when in ("before", "after"):
                with self.subTest(key=key, when=when):
                    choice = only(self.read(), Op.RELEASE)
                    if when == "after":
                        draft = self.pick(choice)
                    row[key] = changed
                    blocked = self.pick(choice) if when == "before" else self.accept(draft)
                    self.assertIs(blocked.status, Status.STALE)
                    self.assertFalse(self.b.spool.calls)
                    row[key] = original
        self.b.spool.jobs[17][1].pop("job-uuid")
        current = self.read()
        self.assertEqual(card(current, "printer").details.job(17).actions, ())
        self.assertFalse(any(c.job == 17 for c in current.choices))

    def test_hidden_destination_and_missing_job_permissions_allow_no_sending(self):
        self.b.spool.queues[QUEUE].pop("device-uri")
        exposed = {choice.op for choice in self.read().choices}
        self.assertTrue({Op.PAUSE, Op.CANCEL_JOB} <= exposed)
        self.assertFalse({Op.RELEASE, Op.RESUME, Op.TEST} & exposed)
        self.b.spool.queues[QUEUE]["printer-state"] = 5
        self.assertFalse(any(c.op is Op.RESUME for c in self.read().choices))
        self.assertIs(self.b.voice().ask("release my held print job").status, Status.UNAVAILABLE)
        self.assertEqual(self.b.spool.calls, [])

    def test_scheduler_write_without_proof_never_repeats_or_claims_success(self):
        self.b.spool.silent = True
        first = self.review(Op.RELEASE)
        failed = self.accept(first)
        self.assertEqual((failed.status, failed.proof, failed.recovery),
                         (Status.UNVERIFIED, None, Recovery.QUEUE))
        self.assertIs(self.accept(first).status, Status.STALE)
        self.assertEqual(self.b.spool.calls, [("a", "release", 17)])
        self.b.spool.silent = False
        self.b.spool.purge = True
        lost = self.accept(self.review(Op.CANCEL_JOB))
        self.assertEqual((lost.status, lost.proof), (Status.UNVERIFIED, None))
        self.assertEqual(self.b.spool.calls, [("a", "release", 17), ("a", "cancel", 17)])
        self.assertEqual(self.b.spool.writes, [("a", "cancel", 17)])

    def test_lost_scheduler_after_submission_is_explicitly_unknown_then_readable(self):
        self.b.spool.after_write = lambda: setattr(self.b.spool, "offline", True)
        uncertain = self.accept(self.review(Op.RELEASE))
        self.assertEqual((uncertain.status, uncertain.recovery), (Status.UNVERIFIED, Recovery.QUEUE))
        self.assertIn("printer", uncertain.incomplete)
        self.assertFalse(any(c.job for c in uncertain.choices))
        self.b.spool.offline = False
        self.assertIs(card(self.read(), "printer").details.job(17).state, printing.State.WAITING)
        self.assertEqual(len(self.b.spool.calls), 1)

    def test_two_accounts_see_only_their_jobs_and_never_redeem_each_others_approval(self):
        other = self.bench("other", who="b", spool=self.b.spool)
        first = self.read()
        second = other.gui.send({"op": "read"})
        self.assertEqual({c.job for c in first.choices if c.job}, {17})
        self.assertEqual({c.job for c in second.choices if c.job}, {41})
        a = self.pick(only(first, Op.RELEASE))
        b = other.gui.send({"op": "select", "choice": only(second, Op.RELEASE).key})
        self.assertIs(other.gui.send({"op": "accept", "review": a.review.key}).status, Status.STALE)
        self.assertIs(self.accept(b).status, Status.STALE)
        self.assertFalse(self.b.spool.calls)
        self.b.spool.denied["release", 17] = 403
        self.assertIs(self.accept(self.review(Op.RELEASE)).status, Status.DENIED)
        second = other.gui.send({"op": "read"})
        b = other.gui.send({"op": "select", "choice": only(second, Op.RELEASE).key})
        self.assertIs(other.gui.send({"op": "accept", "review": b.review.key}).proof, Proof.SCHEDULER)
        self.assertEqual(self.b.spool.writes, [("b", "release", 41)])
        self.assertEqual(self.b.spool.jobs[17][1]["job-state"], 4)


    def discover(self):
        return self.accept(self.review(Op.FIND))

    def probe(self, *, action=Op.CHECK):
        discovered = self.discover()
        return self.accept(self.pick(only(discovered, action)))

    def test_discovery_probe_add_and_test_page_are_four_separate_decisions(self):
        b = self.b
        self.read()
        self.assertFalse(b.printer.calls)
        find = self.review(Op.FIND)
        self.assertFalse(b.printer.calls)
        services = self.accept(find)
        self.assertEqual(b.printer.calls, ["browse"])
        self.assertIs(services.proof, Proof.DISCOVERED)
        self.assertEqual(len(services.choices), 1)
        check = self.pick(only(services, Op.CHECK))
        self.assertTrue(check.review.effect.encrypted)
        self.g.send({"op": "discard"})
        self.assertIs(self.accept(check).status, Status.STALE)
        self.assertEqual(b.printer.calls, ["browse"])
        checked = self.probe()
        self.assertIs(checked.proof, Proof.PROBED)
        self.assertEqual(b.printer.calls[-1], ("probe", SERVICE))
        self.assertTrue(checked.checked.can_add)
        add = self.pick(only(checked, Op.ADD))
        self.assertEqual(set(b.spool.queues), {QUEUE})
        effect = add.review.effect
        self.assertTrue(effect.encrypted)
        self.assertFalse(effect.fixed_address or effect.shared or effect.sends_document or effect.changes_default)
        self.assertRegex(effect.new_queue, "^Office-printer-bros-[0-9a-f]{24}$")
        added = self.accept(add)
        self.assertIs(added.proof, Proof.ADDED)
        self.assertEqual(b.spool.default, QUEUE)
        self.assertEqual(set(b.spool.queues), {QUEUE, effect.new_queue})
        self.assertEqual(b.printer.calls[-2:], [("probe", SERVICE), ("add", effect.new_queue, SERVICE)])
        self.assertFalse(b.spool.calls)
        self.assertIs(self.accept(add).status, Status.STALE)
        duplicate = self.probe()
        self.assertFalse(duplicate.checked.can_add or duplicate.choices)
        self.assertEqual(len(duplicate.checked.existing_queues), 1)
        test = self.review(Op.TEST, subject="Printer")
        self.assertFalse(b.spool.calls)
        self.assertTrue(test.review.effect.may_start_printing)
        queued = self.accept(test)
        self.assertEqual((queued.proof, queued.job), (Proof.SCHEDULER, 42))
        self.assertEqual(b.spool.writes, [("a", "test", effect.new_queue)])
        self.assertIs(self.accept(test).status, Status.STALE)
        self.assertEqual(len(b.spool.calls), 1)

    def test_assistant_has_no_hidden_add_and_uses_the_same_printer_owner(self):
        voice = self.b.voice()
        self.assertIs(voice.ask("add this printer").status, Status.UNSUPPORTED)
        find = voice.ask("find printers")
        self.assertFalse(self.b.printer.calls)
        choices = voice.ask("approve", after=find)
        check = voice.ask("check this printer", after=choices)
        self.assertEqual(self.b.printer.calls, ["browse"])
        checked = voice.ask("yes", after=check)
        add = voice.ask("add this printer", after=checked)
        self.assertEqual(self.b.printer.calls, ["browse", ("probe", SERVICE)])
        self.assertIs(voice.ask("yes", after=add).proof, Proof.ADDED)
        self.assertEqual(self.b.printer.calls[-1], ("add", add.review.effect.new_queue, SERVICE))
        self.assertEqual(self.b.spool.calls, [])

    def test_changed_setup_target_partial_add_and_advertisement_expiry_do_not_retry(self):
        found = self.discover()
        self.b.now = found.expires
        self.assertIs(self.pick(only(found, Op.CHECK)).status, Status.EXPIRED)
        self.assertEqual(self.b.printer.calls, ["browse"])
        add = self.pick(only(self.probe(), Op.ADD))
        self.b.printer.info["printer-uuid"] = "urn:uuid:4a2567b0-1568-4362-a556-271549adc526"
        self.assertIs(self.accept(add).status, Status.STALE)
        self.assertFalse(any(call[0] == "add" for call in self.b.printer.calls))
        self.b.printer.shared = True
        add = self.pick(only(self.probe(), Op.ADD))
        uncertain = self.accept(add)
        self.assertEqual((uncertain.status, uncertain.proof, uncertain.recovery),
                         (Status.UNVERIFIED, None, Recovery.QUEUE))
        self.assertIn(add.review.effect.new_queue, self.b.spool.queues)
        self.assertIs(self.accept(add).status, Status.STALE)
        self.assertEqual(sum(call[0] == "add" for call in self.b.printer.calls), 1)

    def test_explicit_local_address_route_is_rechecked_and_never_used_for_ipps(self):
        secure = self.discover()
        self.assertFalse(any(choice.op is Op.CHECK_ADDRESS for choice in secure.choices))
        self.b.printer.advertisements = [PLAIN]
        offered = self.discover()
        fixed = self.pick(only(offered, Op.CHECK_ADDRESS))
        self.assertTrue(fixed.review.effect.fixed_address)
        self.assertFalse(fixed.review.effect.encrypted)
        with patch.object(printer_setup, "_run", side_effect=[
                (0, b"private-alternate.local 192.168.25.12"),
                (0, b"private-alternate.local 192.168.25.15")]) as resolver:
            self.assertFalse(resolver.called)
            checked = self.accept(fixed)
            self.assertTrue(checked.checked.fixed_address)
            add = self.pick(only(checked, Op.ADD))
            self.assertTrue(add.review.effect.fixed_address)
            self.assertIs(self.accept(add).status, Status.STALE)
            self.assertEqual(resolver.call_count, 2)
        self.assertEqual(set(self.b.spool.queues), {QUEUE})
        self.assertFalse(any(call[0] == "add" for call in self.b.printer.calls))

    def test_unknown_or_unsafe_printer_is_detected_only_and_offline_results_are_explicit(self):
        self.b.printer.info["printer-name"] = "cat /private/passwords > /private/output"
        checked = self.probe()
        self.assertFalse(checked.checked.can_add or checked.choices)
        self.assertNotIn("private", json.dumps(payload(checked)))
        self.b.printer.info.pop("printer-uuid")
        checked = self.probe()
        self.assertFalse(checked.choices)
        with patch.object(self.b.setup, "_probe", side_effect=printing.PrintError("private text")):
            gone = self.probe()
        self.assertEqual((gone.status, gone.proof, gone.recovery),
                         (Status.UNAVAILABLE, None, Recovery.CHECK))
        self.assertNotIn("private", json.dumps(payload(gone)))
        self.assertFalse(any(call[0] == "add" for call in self.b.printer.calls))


    def test_exact_expiry_one_shot_and_cancel_for_each_change_family(self):
        for action, options in ((Op.ASSIGN, dict(control=C.BACK, assignment=A.QUIETER)),
                                (Op.REMEMBER, dict(screen=True, speakers=False)),
                                (Op.RELEASE, {}), (Op.FIND, {})):
            for ending in ("expire", "timer", "discard", "changed"):
                with self.subTest(operation=action.name, ending=ending):
                    draft = self.review(action, **options)
                    self.assertLessEqual(draft.review.expires - self.b.now, 30)
                    expected = Status.STALE
                    if ending in ("expire", "timer"):
                        self.b.now = draft.review.expires
                        if ending == "timer":
                            self.assertIs(self.b.worker.deadline().status, Status.EXPIRED)
                        else:
                            expected = Status.EXPIRED
                    elif ending == "changed":
                        self.b.worker.changed()
                    else:
                        self.assertIs(self.g.send({"op": "discard"}).status, Status.CANCELED)
                    self.assertIs(self.accept(draft).status, expected)
                    self.assertIs(self.accept(draft).status, Status.STALE)
                    self.assertFalse(self.b.bindings.routes())
                    self.assertIsNone(self.b.rules.saved(DOCK))
                    self.assertFalse(self.b.printer.calls or self.b.spool.calls)

    def test_revoked_account_and_new_session_never_inherit_approval(self):
        original_session = self.b.access
        draft = self.review(Op.RELEASE)
        self.b.access = object()
        self.assertIs(self.accept(draft).status, Status.CLOSED)
        self.b.access = original_session
        self.assertIs(self.read().status, Status.CLOSED)
        self.assertIs(self.b.voice().ask("show my hardware").status, Status.CLOSED)
        self.assertFalse(self.b.spool.calls)

    def test_other_window_cannot_confirm_or_cancel_a_newer_review(self):
        earlier = self.down()
        voice = self.b.voice()
        current = voice.ask("release my held print job")
        self.assertIs(self.accept(earlier).status, Status.STALE)
        self.assertIs(self.accept(current).status, Status.STALE)
        self.g.send({"op": "discard"})
        self.assertIs(voice.ask("approve", after=current).proof, Proof.SCHEDULER)
        self.assertEqual(self.b.spool.calls, [("a", "release", 17)])
        self.assertFalse(self.b.bindings.routes())

    def test_questions_and_ambiguous_responses_discard_the_pending_review(self):
        voice = self.b.voice()
        for text in ("yes?", "approve?!", "go ahead?", "yes ?", "yeſ", "yes...", "YES\n", "yes\x00"):
            with self.subTest(text=text):
                review = voice.ask("release my held print job")
                self.assertIs(review.status, Status.REVIEW)
                result = voice.ask(text, after=review)
                self.assertIs(result.status, Status.UNSUPPORTED)
                self.assertIs(voice.ask("yes", after=result).status, Status.UNSUPPORTED)
                self.assertFalse(self.b.spool.calls)
        self.assertIs(voice.ask("What can you do here?").status, Status.OPTIONS)
        review = voice.ask("release my held print job")
        self.assertIs(voice.ask(" Go  ahead. ", after=review).status, Status.VERIFIED)
        self.assertEqual(len(self.b.spool.calls), 1)

    def test_speech_requires_the_exact_shown_turn_and_is_invalidated_by_interruptions(self):
        for interruption in ("what can you do here", "hang on", "show me how", "yes and also delete it",
                             "no", "cancel", "end session", "suspend", "go ahead\nstop"):
            voice = self.b.voice()
            original = voice.ask("release my held print job")
            voice.ask(interruption, after=original)
            self.assertIsNot(voice.ask("go ahead", after=original).status, Status.VERIFIED)
        voice = self.b.voice()
        first = voice.ask("release my held print job")
        second = voice.ask("pause the print queue")
        self.assertIs(voice.ask("go ahead", after=first).status, Status.UNSUPPORTED)
        self.assertIs(voice.ask("yes", after=second).status, Status.UNSUPPORTED)
        voice.ask("release my held print job")
        self.assertIs(voice.ask("approve").status, Status.UNSUPPORTED)
        self.assertFalse(self.b.spool.calls)

    def test_raw_commands_files_job_ids_and_mixed_permissions_are_refused(self):
        voice = self.b.voice()
        for words in ("cancel job 41", "print /private/document", "open a shell", "make it mute my mic",
                      "add ipp://private.local/ipp/print", "pause queue and release my job",
                      "a" * 400, "cancel my print job; echo", None, ["yes"]):
            self.assertIs(voice.ask(words).status, Status.UNSUPPORTED)
        for message in ({"op": "event", "name": "plug"}, {"op": "print", "job": 41},
                        {"op": "select", "choice": "audio.mute"}, {"op": "select", "choice": QUEUE},
                        {"op": "accept", "review": True}, {"op": "accept", "review": ["bad"]},
                        {"op": "select", "choice": mouse().connection}, {"op": "select", "choice": None},
                        {"op": "read", "path": "/private/file"}, {"op": "add", "address": SERVICE},
                        None, ["test"]):
            self.assertIn(self.g.send(message).status, (Status.STALE, Status.UNSUPPORTED))
        draft = self.review(Op.RELEASE)
        self.g.send({"op": "accept", "review": draft.review.key, "action": "pause"})
        self.assertIs(self.accept(draft).status, Status.STALE)
        self.assertFalse(self.b.spool.calls or self.b.printer.calls or self.b.bindings.routes())

    def test_no_ids_paths_documents_routes_or_owner_tokens_cross_the_display_boundary(self):
        self.b.labels["mouse", mouse().profile] = "/private/name<script>"
        self.b.labels["dock", DOCK] = "a" * 32
        self.b.spool.denied["release", 17] = 403
        frame = self.read()
        self.assertEqual(card(frame, "camera").device.state, "Detected")
        self.assertIsNone(card(frame, "camera").device.destination)
        self.assertEqual(card(frame, "mouse").device.name, "Mouse")
        draft = self.review(Op.RELEASE)
        owner_token = self.b.queue._pending[0].token
        rejected = self.accept(draft)
        self.assertIs(rejected.status, Status.DENIED)
        discovery = self.discover()
        probe = self.pick(only(discovery, Op.CHECK))
        checked = self.accept(probe)
        for result in (frame, draft, rejected, discovery, probe, checked):
            encoded = json.dumps(payload(result))
            for forbidden in ("private", "password", "script", "credentials", "job-uuid", "device-uri",
                              "ipp://", "ipps://", "job-name", "serial", "a" * 32,
                              mouse().profile, mouse().connection, owner_token):
                self.assertNotIn(forbidden, encoded)
        with self.assertRaises(TypeError):
            payload(self.b.queue.observe(QUEUE))

    def test_reused_choice_card_is_not_authority_and_advertisements_are_never_probed_on_read(self):
        old = self.read()
        selection = only(old, Op.RELEASE)
        current = self.read()
        self.assertEqual(card(old, "printer").device.handle, card(current, "printer").device.handle)
        self.assertNotEqual(selection.key, only(current, Op.RELEASE).key)
        self.assertIs(self.pick(selection).status, Status.STALE)
        current = self.read()
        self.assertIs(self.b.front.send(Approve(only(current, Op.RELEASE).key)).status, Status.STALE)
        self.assertEqual(self.b.printer.calls, [])
        self.assertEqual(self.b.spool.calls, [])


    def test_choose_between_two_docks_before_choosing_parts_instead_of_retargeting(self):
        self.b.desk.others = (replace(DESK, dock="private-dock-two", connection="another"),)
        self.b.labels["dock", "private-dock-two"] = "Home dock"
        voice = self.b.voice()
        devices = voice.ask("remember this setup")
        self.assertEqual((devices.status, devices.suggestions),
                         (Status.DEVICES, ("Desk dock", "Home dock")))
        self.assertFalse(devices.choices or devices.review)
        options = voice.ask("do the second one", after=devices)
        self.assertIs(options.status, Status.CHOOSE)
        self.assertEqual({choice.subject for choice in options.choices}, {"Home dock"})
        self.assertIsNone(self.b.rules.saved("private-dock-two"))
        review = voice.ask("just the speakers", after=options)
        self.assertIs(review.status, Status.REVIEW)
        self.assertEqual(review.review.choice.subject, "Home dock")
        self.assertEqual(review.review.effect.after, Setup(None, (), "Desk speakers", True))
        self.assertIs(voice.ask("approve", after=review).proof, Proof.RULE)
        self.assertIsNone(self.b.rules.saved(DOCK))
        self.assertEqual(self.b.rules.saved("private-dock-two").speaker, SPEAKERS)

    def test_help_suggests_available_work_only_and_ordinal_never_confirms_it(self):
        voice = self.b.voice()
        available = voice.ask("what can you do here")
        self.assertIs(available.status, Status.OPTIONS)
        self.assertEqual(available.suggestions, ("remember this setup", "identify a mouse button", "find printers"))
        self.assertFalse(self.b.printer.calls or self.b.bindings.routes())
        options = voice.ask("do the first one", after=available)
        self.assertIs(options.status, Status.CHOOSE)
        self.assertIsNone(self.b.rules.saved(DOCK))
        self.b.desk.reconnect()
        self.assertIs(voice.ask("both", after=options).status, Status.STALE)
        self.assertIsNone(self.b.rules.saved(DOCK))
        self.b.desk.current = None
        self.b.seat = replace(self.b.seat, devices=())
        limited = voice.ask("what can you do")
        self.assertEqual(limited.suggestions, ("find printers",))
        permission = voice.ask("do the first one", after=limited)
        self.assertIs(permission.status, Status.REVIEW)
        self.assertFalse(self.b.printer.calls)
        self.assertIs(voice.ask("cancel").status, Status.CANCELED)

    def test_can_deselect_both_dock_parts_then_review_one_fresh_choice(self):
        frame = self.read()
        self.dock_review(True, True, frame=frame)
        empty = self.dock_review(False, False, frame=frame)
        self.assertIsNone(empty.review)
        new = self.dock_review(True, False, frame=frame)
        self.assertEqual(new.review.effect.after, Setup("Wide display", (1, 3), None, True))
        self.assertIs(self.accept(new).proof, Proof.RULE)

    def test_wire_rejects_even_a_nested_owner_reading(self):
        with self.assertRaises(TypeError):
            payload(replace(self.read(), checked=self.b.queue.observe(QUEUE)))


    def test_menu_group_expires_and_revocation_hides_the_old_options(self):
        voice = self.b.voice()
        menu = voice.ask("what can you do")
        self.assertIs(voice.ask("yes", after=menu).status, Status.OPTIONS)
        self.assertFalse(self.b.printer.calls or self.b.spool.calls or self.b.bindings.routes())
        self.b.now = menu.expires
        self.assertIs(voice.ask("do the first one", after=menu).status, Status.EXPIRED)
        menu = voice.ask("what can you do")
        self.b.access = None
        refused = voice.ask("do the first one", after=menu)
        self.assertEqual((refused.status, refused.cards, refused.choices), (Status.CLOSED, (), ()))

    def test_supervisor_and_malformed_provider_errors_cannot_leak_or_reauthorize(self):
        with patch.object(self.b.sources, "detected", side_effect=ValueError("private sensor path")):
            unavailable = self.read()
        self.assertIs(unavailable.status, Status.UNAVAILABLE)
        self.assertNotIn("private", json.dumps(payload(unavailable)))
        draft = self.review(Op.RELEASE)
        with patch.object(self.b.queue, "confirm", side_effect=ValueError("private server text")):
            unknown = self.accept(draft)
        self.assertEqual((unknown.status, unknown.recovery), (Status.UNVERIFIED, Recovery.QUEUE))
        self.assertNotIn("private", json.dumps(payload(unknown)))
        self.assertIs(self.accept(draft).status, Status.STALE)
        draft = self.review(Op.RELEASE)
        with patch.object(self.b.worker, "_access", side_effect=OSError("private desktop")):
            closed = self.accept(draft)
        self.assertIs(closed.status, Status.CLOSED)
        self.assertFalse(self.b.spool.calls)

    def test_unknown_button_and_missing_owners_are_never_pitched_as_actions(self):
        voice = self.b.voice()
        self.assertIs(voice.ask("make the top button mute or unmute sound").status, Status.UNAVAILABLE)
        self.b.seat = replace(self.b.seat, devices=(replace(mouse(), buttons=()),))
        self.b.desk.current = None
        self.b.spool.offline = True
        read = self.read()
        self.assertEqual(card(read, "mouse").device.state, "Detected")
        self.assertFalse(read.choices)
        reply = voice.ask("what can you do")
        self.assertIs(reply.status, Status.UNAVAILABLE)
        self.assertFalse(reply.suggestions)
        self.assertFalse(self.b.printer.calls or self.b.spool.calls or self.b.bindings.routes())

    def test_assistant_can_use_only_menu_assignments_after_a_trusted_identification(self):
        port = self.b.worker.open()
        voice = HardwareAssistant(port)
        offer = voice.ask("let me press the button")
        self.assertIs(offer.status, Status.REVIEW)
        self.assertIs(voice.ask("yes", after=offer).status, Status.LISTENING)
        route = next(r for r in self.b.bindings.routes() if r.control is C.FORWARD)
        result = self.b.bindings.trigger(route)
        selected = voice.present(self.b.worker.captured(port, result.selection))
        self.assertIs(selected.status, Status.SELECTED)
        draft = voice.ask("mute or unmute sound", after=selected)
        self.assertEqual((draft.review.choice.control, draft.review.choice.assignment), (C.FORWARD, A.MUTE))
        self.assertFalse(self.b.bindings.routes())
        self.assertIs(voice.ask("approve", after=draft).proof, Proof.STORED)
        voice.ask("end session")
        route, = self.b.bindings.routes()
        self.assertEqual(self.b.bindings.trigger(route), buttons.Result(True, A.MUTE))
        self.assertIs(self.accept(self.review(Op.UNDO)).proof, Proof.STORED)
        self.assertFalse(self.b.bindings.routes())


    def test_indistinguishable_cards_offer_identification_without_a_guessed_write(self):
        self.b.labels[("mouse", mouse(2).profile)] = "WORK MOUSE"
        self.b.seat = replace(self.b.seat, devices=(mouse(), mouse(2)))
        self.b.spool.queues["Another"] = {**self.b.spool.queues[QUEUE], "printer-uuid": "other"}
        self.b.labels[("printer", "Another")] = "art room"
        current = self.read()
        self.assertTrue(all(c.needs_identification for c in current.cards
                            if c.device.kind in ("printer", "mouse")))
        self.assertFalse(any(c.op in (Op.ASSIGN, Op.PAUSE, Op.RELEASE, Op.CANCEL_JOB) for c in current.choices))
        listen = [c for c in current.choices if c.op is Op.LISTEN]
        self.assertEqual(len(listen), 2)
        self.accept(self.pick(listen[0]))
        route = self.b.bindings.routes()[0]
        selection = self.b.bindings.trigger(route).selection
        choices = self.b.worker.captured(self.b.front, selection)
        draft = self.pick(only(choices, Op.ASSIGN, assignment=A.MUTE))
        self.accept(draft)
        assigned, = self.b.bindings.routes()
        self.assertEqual((assigned.connection, assigned.control), (route.connection, route.control))
        self.accept(self.review(Op.UNDO))
        self.assertFalse(self.b.bindings.routes())

    def test_duplicate_output_alias_does_not_hide_an_unambiguous_screen_choice(self):
        self.b.labels["output", HEADSET] = "Desk speakers"
        choices = [choice for choice in self.read().choices if choice.op is Op.REMEMBER]
        self.assertEqual([(c.screen, c.speakers) for c in choices], [(True, False)])
        self.assertIs(self.b.voice().ask("remember just my speakers").status, Status.UNAVAILABLE)
        self.assertIsNone(self.b.rules.saved(DOCK))


    def test_approved_profile_reattaches_only_through_the_trusted_seat(self):
        before = self.accept(self.down())
        handle = card(before, "mouse").device.handle
        stale, = self.b.bindings.routes()
        self.b.seat = replace(self.b.seat, devices=())
        self.b.worker.changed()
        self.assertFalse(self.b.bindings.routes())
        self.assertFalse(any(c.device.kind == "mouse" for c in self.read().cards))
        self.b.seat = replace(self.b.seat, devices=(mouse(2),))
        self.b.worker.changed()
        self.assertFalse(self.b.bindings.routes())
        attached = replace(mouse(), connection="3" * 32)
        self.b.seat = replace(self.b.seat, devices=(attached,))
        self.b.worker.changed()
        current = self.read()
        self.assertNotEqual(handle, card(current, "mouse").device.handle)
        self.assertTrue(card(current, "mouse").device.recent)
        self.assertFalse(any(choice.op is Op.UNDO for choice in current.choices))
        self.assertEqual(self.b.bindings.trigger(stale), buttons.Result())
        new, = self.b.bindings.routes()
        self.assertEqual((new.connection, new.control), (attached.connection, C.BACK))
        self.assertIs(self.b.bindings.trigger(new).action, A.QUIETER)

    def test_bad_capture_does_not_turn_an_ordinary_application_press_into_an_assignment(self):
        self.accept(self.review(Op.LISTEN))
        rejected = self.b.worker.captured(self.b.front, None)
        self.assertIs(rejected.status, Status.STALE)
        self.assertFalse(self.b.bindings.routes() or rejected.choices)
        self.assertEqual(self.b.bindings.press(mouse().connection, C.BACK), buttons.Result())

    def test_setup_discovery_probe_and_duplicate_outcomes_match_on_both_entries(self):
        peer = self.bench("second")
        voice = peer.voice()
        for bench in (self.b, peer):
            bench.spool.queues[QUEUE]["device-uri"] = SERVICE
        gui = self.review(Op.FIND)
        spoken = voice.ask("find printers")
        self.assertEqual(comparable(gui), comparable(spoken))
        gui = self.accept(gui)
        spoken = voice.ask("yes", after=spoken)
        self.assertEqual(comparable(gui), comparable(spoken))
        gui = self.pick(only(gui, Op.CHECK))
        spoken = voice.ask("check this printer", after=spoken)
        self.assertEqual(comparable(gui), comparable(spoken))
        gui = self.accept(gui)
        spoken = voice.ask("go ahead", after=spoken)
        self.assertEqual(comparable(gui), comparable(spoken))
        self.assertEqual(spoken.checked.existing_queues, ("Art room",))
        self.assertFalse(gui.choices or spoken.choices)
        self.assertEqual(peer.printer.calls, ["browse", ("probe", SERVICE)])


@contextmanager
def _bindings(bench):
    owner = buttons.Bindings(bench.folder, lambda: bench.seat, clock=bench.clock)
    try:
        yield owner
    finally:
        owner.close()


if __name__ == "__main__":
    unittest.main()
