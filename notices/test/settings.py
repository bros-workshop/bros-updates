#!/usr/bin/env python3
"""Exercise conditional notice writes in disposable configuration roots."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
