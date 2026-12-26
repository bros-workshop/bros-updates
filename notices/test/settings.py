#!/usr/bin/env python3
"""Exercise conditional notice writes in disposable configuration roots."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib"))
from notices import settings


class NoticeChanges(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = mock.patch.dict(os.environ, HYPRBRO_CONFIG=home.name)
        env.start()
        self.addCleanup(env.stop)
        self.path = settings.config_file()
        self.assertEqual(self.path.parent, Path(home.name))

    def test_default_and_explicit_are_distinct(self):
        self.assertIsNone(settings.explicit("swipe"))
        self.assertIs(settings.load()["swipe"], True)
        settings.save("swipe", True, expected=None)
        self.assertIs(settings.explicit("swipe"), True)
        with self.assertRaises(settings.Conflict):
            settings.save("swipe", False, expected=None)
        settings.save("swipe", False, expected=True)
        self.assertIs(settings.explicit("swipe"), False)
        settings.reset("swipe", expected=False)
        self.assertIsNone(settings.explicit("swipe"))
        with self.assertRaises(settings.Conflict):
            settings.save("swipe", True, expected=False)
        self.assertEqual(json.loads(self.path.read_text()), {})

    def test_conflicts_leave_other_fields_and_form_intact(self):
        self.path.write_text('{"swipe":false, "extension":{"legacy":1}}')
        self.assertIsNone(settings.save("duration", 125))
        settings.save("swipe", True, expected=False)
        raw = self.path.read_bytes()
        with self.assertRaises(settings.Conflict):
            settings.reset("swipe", expected=False)
        with self.assertRaises(settings.Conflict):
            settings.save("swipe", False, expected=False)
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(json.loads(raw), {"duration": 125, "swipe": True, "extension": {"legacy": 1}})
        self.assertIsNone(settings.reset())
        self.assertEqual(json.loads(self.path.read_text()), {"extension": {"legacy": 1}})

    def test_invalid_candidates_and_witnesses(self):
        for bad in (0, 1, "off", 0.0, []):
            with self.assertRaises(ValueError):
                settings.save("swipe", bad, expected=None)
            with self.assertRaises(ValueError):
                settings.reset("swipe", expected=bad)
        with self.assertRaises(ValueError):
            settings.explicit("unknown")
        with self.assertRaises(ValueError):
            settings.reset(expected=None)
        self.assertFalse(self.path.exists())

    def test_invalid_store_does_not_become_absence(self):
        for raw in ("{", "[]", '{"swipe":null}', '{"swipe":1}'):
            self.path.write_text(raw)
            with self.assertRaises(ValueError):
                settings.explicit("swipe")
            with self.assertRaises(ValueError):
                settings.save("swipe", False, expected=None)
            self.assertEqual(self.path.read_text(), raw)
            self.assertTrue(settings.load()["swipe"])

    def test_interrupted_publish(self):
        settings.save("swipe", False)
        with mock.patch.object(Path, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                settings.reset("swipe", expected=False)
        self.assertIs(settings.explicit("swipe"), False)
        self.assertFalse(list(self.path.parent.glob(".notices-*")))

    def test_concurrent_saves(self):
        # Both conditional writers observed an absent preference. Only one may
        # create it, even if it explicitly chooses the effective default.
        start = threading.Barrier(3, timeout=5)

        def conditional(value):
            start.wait()
            try:
                settings.save("swipe", value, expected=None)
            except settings.Conflict:
                return None
            return value

        def ordinary():
            start.wait()
            settings.save("duration", 125)

        with ThreadPoolExecutor(max_workers=3) as pool:
            for _ in range(20):
                settings.reset()
                a, b = (pool.submit(conditional, value) for value in (False, True))
                pool.submit(ordinary).result(timeout=8)
                winners = [v for v in (a.result(), b.result()) if v is not None]
                self.assertEqual(len(winners), 1)
                self.assertIs(settings.explicit("swipe"), winners[0])
                self.assertEqual(settings.explicit("duration"), 125)


class Pictures(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
        self.addCleanup(sys.path.pop, 0)

    def test_studio_gets_the_desktops_own_cards(self):
        import cards
        info, problem = cards.cards({})
        self.assertEqual((info["seconds"], problem["seconds"]), (6, 10))
        self.assertTrue(problem["lit"] and not info["lit"])
        self.assertTrue(info["image"].startswith("data:image/png;base64,"))

    def test_the_log_reads_newest_first_and_keeps_what_it_cannot_read(self):
        import log_dialog
        lines = [json.dumps({"time": "2026-12-22T09:12:41-08:00", "source": "hyprland", "severity": "error",
                             "raw": "Invalid monitor / monitor doesn't exist"}),
                 "half a li",
                 json.dumps({"time": "2026-12-23T18:23:02-08:00", "source": "kickflip", "severity": "good",
                             "raw": "window-moved"})]
        moved, broken, monitor = log_dialog.entries("\n".join(lines))
        self.assertEqual(moved, ("Wednesday, December 23", "Your window moved one desktop over",
                                 "Press Super + Shift + Left to carry it back.", "18:23  ·  Kickflip  ·  Info", ""))
        self.assertEqual(broken, ("", "half a li", "", "", ""))
        self.assertEqual(monitor[-1], "Invalid monitor / monitor doesn't exist")

    def test_a_click_opens_what_the_card_is_about(self):
        here = str(Path(__file__).resolve().parents[2] / "core/lib/notices")
        sys.path.insert(0, here)
        self.addCleanup(sys.path.remove, here)
        import main as receiver
        from model import Event, clickable, friendly

        async def click(card):
            session = receiver.Session("surface")
            session.child = type("Child", (), {"stdout": asyncio.StreamReader()})()
            session.child.stdout.feed_data(b"open 1\n")
            session.child.stdout.feed_eof()
            session.active = [receiver.Notice(1, card, 0, time.monotonic() + 60, False, True)]
            with mock.patch.object(receiver.subprocess, "Popen") as started, \
                    mock.patch.object(receiver, "load", return_value={"click": "open"}):
                await session.clicks()
            self.assertEqual(session.active, [])
            return [str(part) for part in started.call_args[0][0]]

        doctor = friendly(Event("doctor", "error", "x"))
        self.assertEqual(asyncio.run(click(clickable(doctor)))[1:], ["doctor", "--dialog"])
        self.assertTrue(asyncio.run(click(doctor))[-1].endswith("log_dialog.py"))
        log = clickable(friendly(Event("hyprland", "error", "x.so: 0x12345")))
        self.assertEqual(log.step, "Click for details.")
        self.assertTrue(asyncio.run(click(log))[-1].endswith("log_dialog.py"))

    def test_the_doctor_starts_with_what_needs_attention(self):
        import doctor_dialog
        report = {"status": "broken", "checks": [
            {"name": "pacer", "status": "ok", "text": "loaded"},
            {"name": "bail", "status": "degraded", "text": "bailed"},
            {"name": "loader", "status": "broken", "text": "one file failed"}]}
        said = list(doctor_dialog.answer(report))
        self.assertEqual([text.strip() for text, _ in said],
                         ["Something’s broken.", "Settings", "One file failed", "Bail", "Bailed", "What’s fine", "Pacer  ·  Loaded"])
        self.assertEqual([doctor_dialog.called(name) for name in ("topshelf", "graphical-session.target", "hyprbro-bigbro.service")],
                         ["Top Shelf", "Background services", "Big Bro"])
        self.assertEqual(doctor_dialog.sentence("bro pin verify failed"), "bro pin verify failed")
        self.assertEqual(doctor_dialog.sentence("hyprland.lua loads HyprBro"), "hyprland.lua loads HyprBro")
        self.assertEqual(doctor_dialog.sentence("crash guard: last session ended cleanly", "Crash guard"), "Last session ended cleanly")
        self.assertLessEqual({style for _, style in said}, set(doctor_dialog.styles(doctor_dialog.Gtk.TextBuffer())))
        self.assertEqual(list(doctor_dialog.answer({"status": "ok", "checks": report["checks"][:1]}))[0][0],
                         "You’re good, bro. Everything checks out.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
