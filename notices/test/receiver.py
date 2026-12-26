#!/usr/bin/env python3
"""Stop a notice mid-frame, without real displays or clock-dependent delays."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
from pathlib import Path
import socket
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib/notices"))
import main
import send
import settings


class Receiver(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = session = main.Session(None)
        self.frames = []
        self.started = asyncio.Event()
        self.resume = asyncio.Event()
        self.hidden = asyncio.Event()
        session.child = SimpleNamespace(stdin=self, returncode=None)
        session.frame = lambda now, serial: (b"frame", b"")
        self.event = main.Event("bro", "error", "display test")
        self.prefs = settings.DEFAULTS.copy()
        self.enterContext(patch.object(main, "load", side_effect=self.prefs.copy))
        self.enterContext(patch.object(main, "still", return_value=True))

    def fill(self, count):
        now = time.monotonic()
        for ident in range(1, count + 1):
            self.session.active.append(main.Notice(ident, main.friendly(self.event), now, now + 10, False, False))
        self.session.next_id = count + 1

    def write(self, data):
        self.frames.append(data)
        if data == b"frame":
            self.started.set()
        else:
            self.hidden.set()

    async def drain(self):
        await self.resume.wait()

    async def test_hide_during_frame(self):
        self.fill(1)
        painter = asyncio.create_task(self.session.paint())
        self.addAsyncCleanup(main.cancel, [painter])
        await asyncio.wait_for(self.started.wait(), 1)
        self.session.active.clear()
        self.session.changed.set()
        self.resume.set()
        await asyncio.wait_for(self.hidden.wait(), 1)
        self.assertEqual(self.frames, [b"frame", bytes(self.session.frame_header().size)])
        self.assertFalse(self.session.visible.is_set())

    async def test_arrival_during_hide(self):
        self.session.visible.set()
        painter = asyncio.create_task(self.session.paint())
        self.addAsyncCleanup(main.cancel, [painter])
        await asyncio.wait_for(self.hidden.wait(), 1)
        self.fill(1)
        self.session.changed.set()
        self.resume.set()
        await asyncio.wait_for(self.started.wait(), 1)
        self.assertEqual(self.frames, [bytes(self.session.frame_header().size), b"frame"])
        self.assertTrue(self.session.visible.is_set())

    async def test_disable_during_admission(self):
        self.fill(3)
        pending = asyncio.create_task(self.session.accept(self.event))
        self.addAsyncCleanup(main.cancel, [pending])
        await asyncio.wait_for(self.session.changed.wait(), 1)
        self.assertEqual([2, 3, 4], [n.id for n in self.session.active])
        self.prefs["enabled"] = False
        self.session.active.clear()
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual(self.session.active, [])
        self.assertEqual(self.session.admitting, {})

    async def test_rejected_frame_restores_previous_stack(self):
        self.fill(3)
        with patch.object(main, "FRAME_TIMEOUT", 0):
            self.assertEqual(await self.session.accept(self.event), b"retry")
        self.assertEqual([1, 2, 3], [n.id for n in self.session.active])

    async def test_dismissing_a_replacement_does_not_restore_discarded_card(self):
        self.fill(3)
        pending = asyncio.create_task(self.session.accept(self.event))
        self.addAsyncCleanup(main.cancel, [pending])
        await asyncio.wait_for(self.session.changed.wait(), 1)
        self.assertEqual(self.session.active.pop().id, 4)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual([2, 3], [n.id for n in self.session.active])

    async def test_disabled_while_checking_quiet_mode(self):
        async def quiet(now):
            self.prefs["enabled"] = False
            return False

        self.session.quiet = quiet
        with patch.object(main, "FRAME_TIMEOUT", 0):
            result = await self.session.accept(main.Event("bro", "info", "quiet check"))
        self.assertIsNone(result)
        self.assertFalse(self.session.changed.is_set())

    async def test_quiet_mode_holds_while_the_shell_is_too_busy_to_answer(self):
        for answer, quiet in (("on\n", True), (None, True), ("off\n", False), (None, False)):
            with patch.object(main, "command", AsyncMock(return_value=answer)):
                self.session.dnd_checked = float("-inf")
                self.assertEqual(await self.session.quiet(1), quiet)


    async def test_a_fixed_setting_takes_its_card_away(self):
        self.fill(1)
        wrong = main.Event(main.CONFIG_SOURCE, "error", "monitors.lua:4: '}' expected")
        with patch.object(main, "FRAME_TIMEOUT", 0), patch.object(self.session.log, "append"), \
                patch.object(asyncio, "wait_for", AsyncMock()):
            for raw in (wrong.raw, "monitors.lua:5: another"):
                self.assertEqual(await self.session.accept(main.Event(main.CONFIG_SOURCE, "error", raw)), b"ok")
        self.assertEqual([notice.settings for notice in self.session.active], [False, True])
        self.session.settings_settled()
        self.assertEqual([notice.settings for notice in self.session.active], [False])

    async def test_only_restored_settings_get_a_card_of_the_shell(self):
        for restored, cards, dismissed in ((False, 0, []), (True, 1, ["dismissnotify"])):
            asked = AsyncMock(return_value='["hyprland.lua:1: no colors here"]')
            with self.subTest(restored=restored), patch.object(main, "command", asked), \
                    patch.object(main, "FRAME_TIMEOUT", 0), patch.object(self.session.log, "append"), \
                    patch.object(asyncio, "wait_for", AsyncMock()), \
                    patch.object(self.session, "desktop", update=AsyncMock(return_value=restored)):
                await self.session.refresh_config()
                self.assertEqual(len(self.session.active), cards)
                self.assertEqual([call.args[1] for call in asked.await_args_list if call.args[1] == "dismissnotify"], dismissed)

    def test_a_sender_that_stopped_waiting_is_noticed(self):
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with ours:
            theirs.send(b"x")
            ours.recv(8)
            self.assertFalse(main.gave_up(ours))
            theirs.send(b"y")
            self.assertFalse(main.gave_up(ours))
            ours.recv(8)
            theirs.close()
            self.assertTrue(main.gave_up(ours))


class Sender(unittest.TestCase):
    def test_a_refused_notice_is_offered_once_more(self):
        event = main.Event("bro", "info", "busy")
        for answers, taken in (([b"ok"], True), ([b"retry", b"ok"], True), ([b"retry", b"retry"], False),
                               ([b""], False), ([TimeoutError()], False)):
            with self.subTest(answers=answers), patch.object(send, "offer", side_effect=answers) as offer:
                self.assertEqual(send.deliver(event), taken)
                self.assertEqual(offer.call_count, len(answers))


if __name__ == "__main__":
    unittest.main(verbosity=2)
