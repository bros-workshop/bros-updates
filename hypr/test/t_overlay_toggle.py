#!/usr/bin/python3 -IB
"""Run the real close commands and GLib shutdown paths without a display."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from overlay_toggle import open_or_close


def press(name):
    # No site-packages, so importing GTK here would fail.
    return subprocess.run([sys.executable, "-BS", SCRIPTS / f"{name}.py"],
                          capture_output=True, text=True, timeout=5)


class ToggleTests(unittest.TestCase):
    def setUp(self):
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=runtime))

    def test_startup(self):
        for name in ("search", "shortcuts"):
            with self.subTest(name=name):
                failed = press(name)
                self.assertIn("No module named 'gi'", failed.stderr)
                overlay = importlib.import_module(name)
                with open_or_close("hypr-" + name) as pipe:
                    self.assertIsNone(pipe.read(1))
                    result = press(name)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    with patch.object(overlay, "App") as app:
                        overlay.main(pipe)
                        app.assert_not_called()
                with open_or_close("hypr-" + name) as reopened:
                    self.assertIsNone(reopened.read(1))

    def test_overlapping_restart(self):
        # Another launch has opened the FIFO just before the old owner exits.
        # Its descriptor keeps a previous close request alive across the exit.
        with open_or_close("hypr-search") as owner:
            self.enterContext(open(f"/proc/self/fd/{owner.fileno()}", "rb", buffering=0))
            self.assertEqual(press("search").returncode, 0)
        with open_or_close("hypr-search") as reopened:
            self.assertIsNone(reopened.read(1))

    def test_close(self):
        for name in ("search", "shortcuts"):
            with self.subTest(name=name):
                overlay = importlib.import_module(name)
                app = overlay.Gio.Application(flags=overlay.Gio.ApplicationFlags.NON_UNIQUE)
                cleanup = Mock()
                results = []

                def activate(app):
                    app.hold()
                    results.append(press(name))

                app.connect("activate", activate)
                with (patch.object(overlay.GLib, "set_application_name"),
                      patch.object(overlay, "App", return_value=app),
                      patch.object(overlay, "call", cleanup, create=True),
                      patch.object(overlay, "stop_process", cleanup, create=True),
                      patch.object(overlay, "_running", {"worker"}, create=True),
                      open_or_close("hypr-" + name) as pipe):
                    timeout = overlay.GLib.timeout_add_seconds(8, lambda: app.quit())
                    overlay.main(pipe)
                    self.assertTrue(overlay.GLib.source_remove(timeout), "close timed out")
                self.assertEqual(results[0].returncode, 0, results[0].stderr)
                cleanup.assert_called_with("worker" if name == "search" else "capture_end")


if __name__ == "__main__":
    unittest.main()
