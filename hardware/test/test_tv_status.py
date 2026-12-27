"""Read-only TV status through the spoken hardware route."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("", "studio", "lingo/lib", "send/lib")]
import system_controls
from hardware.lib.tv_profiles import TVProfiles
from hardware.test.test_tv_profiles import BOX, PORT, panel, sample
from lingo import grammar
from send import detect, env


class Status(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.home())))
        self.profiles = TVProfiles(self.state / "controls")

    def save(self, **kwargs):
        live = sample(active=BOX, **kwargs)
        self.assertTrue(self.profiles.keep(sample(**kwargs), live,
                                           dict(live.descriptor, rect=BOX), confirmed=True))

    def report(self, *rows, phrase="show my TV fit"):
        matches, status = grammar.resolve(phrase, fuzzy=False)
        self.assertEqual(status, "ok")
        args = list(matches[0].argv)
        self.assertEqual(args, ["hardware", "tv-status"])
        def files():
            return {p: p.read_bytes() if p.is_file() else None for p in self.state.rglob("*")}
        before = files()
        with (patch.dict(os.environ, HYPRLAND_INSTANCE_SIGNATURE="fixture"),
              patch.object(env, "live_allowed", return_value=True),
              patch.object(env, "state_dir", return_value=self.state),
              patch.object(detect, "request", return_value=json.dumps(rows)) as request,
              patch.object(os, "execvp") as launch, contextlib.redirect_stdout(io.StringIO()) as output):
            system_controls.main(args)
        request.assert_called_once_with("fixture", "j/monitors all")
        launch.assert_not_called()
        self.assertEqual(files(), before)
        text = output.getvalue()
        for secret in (PORT, "PRIVATE", "Example", "plug_1", "v1:", "DP-1"):
            self.assertNotIn(secret, text)
        return text

    def test_active_and_saved_are_independent(self):
        self.save()
        text = self.report(panel("eDP-1", id=0, serial="internal"), panel("DP-1", active=BOX))
        for part in ("Screen 2", "is active", "1720×900", "1600×900", "80 from the left", "40 from the top", "matches"):
            self.assertIn(part, text)
        self.assertIn("saved but inactive", self.report(panel(), phrase="is my TV fit active"))
        self.assertIn("different", self.report(panel(active=dict(BOX, x=81))))
        self.assertIn("No matching saved fit", self.report(panel(serial="other", active=BOX)))
        self.assertIn("another resolution or refresh rate", self.report(panel(refreshRate=50)))
        self.assertIn("another resolution or refresh rate", self.report(panel(width=1280, height=720)))

    def test_saved_modes_follow_one_tv_and_group_rates(self):
        self.save()
        self.save(refreshRate=59.94)
        self.save(width=3840, height=2160, scale=2)
        self.save(refreshRate=75, transform=2)
        self.save(refreshRate=90, serial="another")
        expected = "Saved at this rotation — 1920×1080 at 59.94, 60 Hz · 3840×2160 at 60 Hz."
        for row in (panel("DP-1", refreshRate=50), panel(active=BOX), panel(scale=2)):
            text = self.report(row)
            self.assertIn(expected, text)
            self.assertNotIn("75 Hz", text)
            self.assertNotIn("90 Hz", text)
        self.assertIn("Saved at this rotation — 1920×1080 at 75 Hz.", self.report(panel(transform=2)))

    def test_disagreeing_fits_list_both_without_suggesting_edges(self):
        self.save(refreshRate=50)
        other = dict(BOX, x=81)
        live = sample(active=other)
        self.assertTrue(self.profiles.keep(sample(), live,
                                           dict(live.descriptor, rect=other), confirmed=True))
        with patch.object(TVProfiles, "_record", wraps=TVProfiles._record) as record:
            text = self.report(panel(refreshRate=75))
        self.assertEqual(record.call_count, 3)  # One exact lookup and two saved records.
        self.assertIn("1920×1080 at 50, 60 Hz", text)
        self.assertNotIn("suggested edges", text)

    def test_same_model_with_two_distinct_serials(self):
        self.save(refreshRate=50)
        self.save(refreshRate=75, serial="other")
        for left, right in ((PORT, "DP-1"), ("DP-1", PORT)):
            text = self.report(panel(left, refreshRate=59),
                               panel(right, id=2, serial="other", x=0, refreshRate=61))
            # Identify numbers screens by connector. Match each by its live signal.
            screens = text.split("Screen 2 (")
            self.assertEqual(len(screens), 2)
            for rate, own, other in ((59, 50, 75), (61, 75, 50)):
                screen, = [s for s in screens if f"at {rate} Hz)" in s]
                self.assertIn(f"at {own} Hz", screen)
                self.assertNotIn(f"at {other} Hz", screen)

    def test_no_mode_history_for_uncertain_or_absent_tv(self):
        self.save(refreshRate=50)
        self.save(serial="", refreshRate=50)
        for rows in ((panel(serial=""),), (panel(), panel("DP-1", id=2)),
                     (panel(serial="other"),), (panel(dpmsStatus=False),),
                     (panel("eDP-1"),), (panel("Virtual-1"),)):
            text = self.report(*rows)
            self.assertNotIn("Saved at this rotation", text)
            self.assertNotIn("50 Hz", text)

    def test_damaged_history_never_claims_a_fit(self):
        self.save()
        self.save(refreshRate=50)
        path = self.profiles._path(sample(refreshRate=50).descriptor)
        saved = json.loads(path.read_bytes())
        for data in (b"{", json.dumps(saved | {"key": "PRIVATE"}).encode(),
                     json.dumps(saved | {"rect": dict(BOX, x=-1)}).encode()):
            path.write_bytes(data)
            text = self.report(panel(refreshRate=75))
            self.assertIn("Saved at this rotation — 1920×1080 at 60 Hz.", text)
            self.assertNotIn("50 Hz", text)
            self.assertNotIn("suggested edges", text)
        path.write_text(json.dumps(saved))
        path.chmod(0o644)
        self.assertNotIn("50 Hz", self.report(panel(refreshRate=75)))
        for n in range(128):
            (path.parent / str(n)).touch()
        self.assertNotIn("Saved at this rotation", self.report(panel()))

    def test_scaled_screen_reports_physical_pixels(self):
        self.save()
        scaled = {k: v // 2 for k, v in BOX.items()}
        text = self.report(panel(scale=2, active=scaled))
        self.assertIn("1720×900 pixels, 80 from the left and 40 from the top", text)
        self.assertIn("1600×900 pixels", text)
        self.assertIn("matches the saved fit", text)
        exact = dict(x=48, y=27, width=864, height=486)
        text = self.report(panel(scale=2, active=exact))
        self.assertIn("1728×972 pixels", text)
        self.assertNotIn("desktop uses", text)

    def test_weak_and_duplicate(self):
        self.save(serial="")
        self.assertIn("same port", self.report(panel(serial=""), phrase="check my television fit"))
        self.assertIn("same port", self.report(panel("DP-1", serial="")))
        self.assertIn("apart", self.report(panel(), panel("DP-1", id=2)))

    def test_no_tv_or_unverified(self):
        self.assertIn("No external screen", self.report(panel("eDP-1")))
        self.assertIn("If this is your TV", self.report(panel(model="Office")))
        self.assertIn("rotation", self.report(panel(transform=2)))
        self.assertIn("Mirrored", self.report(panel("eDP-1", id=0), panel(mirrorOf="0")))
        self.assertIn("Wake", self.report(panel(dpmsStatus=False)))
        row = panel(active=BOX)
        row["tvFit"]["destination"]["width"] += 1
        self.assertIn("can’t verify", self.report(row))
        with self.assertRaisesRegex(ValueError, "couldn’t check"):
            self.report(None)

    def test_virtual_only_reports_absence_without_changing_layout_eligibility(self):
        from hardware.lib.display_layout import Layout, Refused
        for port in ("Virtual-1", "Virtual-2", "HEADLESS-1", "WAYLAND-1", "X11-1"):
            virtual = panel(port, height=1200)
            self.assertIn("only virtual screens", self.report(virtual))
            with self.assertRaises(Refused):
                Layout([virtual])
            self.assertIn("TV fit is inactive", self.report(virtual, panel(id=2)))
        for rows in ([], [panel("Unknown-1")], [panel("Virtual-1"), None]):
            with self.assertRaisesRegex(ValueError, "couldn’t check"):
                self.report(*rows)

    def test_unreachable_desktop_is_an_error(self):
        with patch.dict(os.environ, HYPRLAND_INSTANCE_SIGNATURE=""):
            with self.assertRaisesRegex(ValueError, "couldn’t reach"):
                system_controls.main(["hardware", "tv-status"])


if __name__ == "__main__":
    unittest.main()
