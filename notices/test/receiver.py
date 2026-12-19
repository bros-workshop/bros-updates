#!/usr/bin/env python3
"""Stop a notice mid-frame, without real displays or clock-dependent delays."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib/notices"))
import main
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
