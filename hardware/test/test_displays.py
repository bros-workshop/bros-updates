"""Display owner tests. No Wayland session or system devices required."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hardware.lib import displays
from hardware.lib.display_layout import Layout, Refused, rect


def monitor(port, number, x, y=0, scale=1):
    return dict(name=port, id=number, make="Example", model=f"Desk {number}", serial=f"private-{number}",
                x=x, y=y, width=1920, height=1080, refreshRate=59.943, scale=scale, dpmsStatus=True,
                disabled=False, mirrorOf="none", transform=0,
                availableModes=["1920x1080@59.94Hz", "1920x1080@120.00Hz", "1280x720@60.00Hz"])


def desk():
    return [monitor("eDP-1", 0, 1280, 1080, 1.5), monitor("DP-1", 1, 0), monitor("HDMI-A-1", 2, 1920)]


class LayoutTests(unittest.TestCase):
    def test_drag_uses_logical_sizes_and_exact_supported_combinations(self):
        layout = Layout(desk())
        proposal = layout.plan("extend")
        self.assertEqual([s["x"] for s in proposal], [0, 1280, 3200])
        proposal[0].update(x=1890, y=1090)
        proposal[1].update(x=0, y=0)
        proposal[2].update(x=1920, y=0)
        result = layout.plan("try", proposal)
        self.assertEqual(rect(result[0]), (1890, 1080, 1280, 720))
        proposal[2].update(width=1280, height=720, rate=120)
        self.assertRaises(Refused, layout.plan, "try", proposal)
        proposal[2].update(rate=60, scale=1.37)
        self.assertRaises(Refused, layout.plan, "try", proposal)
        proposal[2].update(scale=1.25)
        self.assertEqual(layout.plan("try", proposal)[2]["width"], 1280)
        proposal[2]["port"] = 'DP-3"'
        self.assertRaises(Refused, layout.plan, "try", proposal)

    def test_rotated_displays_and_rejected_modes(self):
        rows = desk()
        rows[0]["transform"] = 1
        layout = Layout(rows)
        result = layout.plan("extend")
        self.assertEqual(result[1]["x"], 720)
        self.assertTrue(layout.matches(layout.screens))
        result[1]["rate"] = 119.99
        self.assertRaises(Refused, layout.validate, result)

    def test_no_blank_screen_with_mirrors_standby_or_virtual_outputs(self):
        rows = desk()
        for port in ("HEADLESS-1", "FALLBACK", "WAYLAND-1"):
            self.assertRaises(Refused, Layout([rows[0], monitor(port, 1, 0)]).plan, "laptop-off")
        virtual = [dict(rows[0], hardwareDetails={"backend": "drm"}),
                   dict(rows[1], hardwareDetails={"backend": "headless"})]
        self.assertRaises(Refused, Layout(virtual).plan, "laptop-off")
        rows[1]["dpmsStatus"] = False
        rows[2]["mirrorOf"] = "0"
        layout = Layout(rows)
        self.assertEqual(layout.screens[2]["mirror"], "eDP-1")
        self.assertRaises(Refused, layout.plan, "laptop-off")
        proposal = deepcopy(layout.screens)
        proposal[0].update(off=True)
        proposal[2].update(mirror="")
        self.assertRaises(Refused, layout.validate, proposal)
        proposal = layout.plan("mirror")
        proposal[0]["mirror"] = "DP-1"
        self.assertRaises(Refused, layout.validate, proposal)

    def test_saves_only_exact_sets_and_rebinds_by_hardware(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profiles = displays.Profiles(folder)
        rows = desk()
        rows[2]["mirrorOf"] = "1"
        before = Layout(rows)
        profiles.store(before, False)
        saved, = (folder / "displays").iterdir()
        for private in ("private-", "Desk", "eDP-1", "DP-1"):
            self.assertNotIn(private, saved.read_text())
        rows[1]["name"] = "DP-8"
        self.assertEqual(profiles.load(Layout(rows[::-1]))[2]["mirror"], "DP-8")
        self.assertIsNone(profiles.load(Layout(rows[:2])))
        rows[1]["serial"] = "replacement"
        self.assertIsNone(profiles.load(Layout(rows)))
        saved.write_text("broken")
        self.assertIsNone(profiles.load(before))
        profiles.store(before, True)
        self.assertFalse(saved.exists())

    def test_later_personal_monitor_edits_take_precedence(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profiles = displays.Profiles(folder)
        user = folder / "local/monitors.lua"
        user.parent.mkdir()
        view = Layout(desk())
        with patch.dict("os.environ", HYPRBRO_HYPR=str(folder)):
            user.write_text("-- my settings")
            profiles.store(view, False)
            self.assertEqual(user.read_text(), "-- my settings")
            self.assertTrue(profiles.load(view))
            user.write_text("-- different settings now")
            self.assertIsNone(profiles.load(view))
            profiles.store(view, True)
            self.assertEqual(user.read_text(), "-- different settings now")

    def test_missing_duplicate_identity_and_stale_mode(self):
        rows = desk()
        for r in rows[1:]:
            r.update(model="Common", serial="000000")
        self.assertFalse(Layout(rows).key)
        rows = desk()
        rows[1].update(model="", serial="")
        self.assertFalse(Layout(rows).key)
        view = Layout(desk())
        record = view.record(view.screens)
        record[view.keys["DP-1"]]["rate"] = 144
        self.assertRaises(Refused, view.restore, record)


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.rows = desk()
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.commands = []
        self.editor = displays.Editor(self.request, self.folder)
        self.before = self.editor.read()
        self.editor.begin(self.before, "laptop-off")

    def request(self, cmd):
        if cmd == "j/monitors all":
            return json.dumps(self.rows)
        self.commands.append(cmd)
        if '("try",' in cmd:
            self.rows[0]["disabled"] = True
        if '("undo",' in cmd:
            self.rows[0]["disabled"] = False
        return "ok"

    def test_changed_display_blocks_keep_and_tells_compositor_to_undo(self):
        self.assertNotIn("private", self.commands[0])
        self.rows[1]["serial"] = "different"
        self.assertRaises(Refused, self.editor.keep)
        self.assertIn('("undo",', self.commands[-1])
        self.assertFalse(self.rows[0]["disabled"])
        self.assertFalse(self.editor.profiles.load(self.before))

    def test_spent_token_cannot_keep_another_preview(self):
        first = self.editor.ticket
        self.editor.undo()
        self.editor.begin(self.before, "laptop-off")
        self.assertRaises(Refused, self.editor.handle, dict(op="keep", token=first))
        self.assertTrue(self.editor.ticket)
        with patch("time.monotonic", return_value=self.editor.deadline + 1):
            self.assertRaises(Refused, self.editor.keep)
        self.assertFalse(self.rows[0]["disabled"])
        self.assertFalse(self.editor.profiles.load(self.before))

    def test_keep_and_reconnect_only_with_the_same_dock_and_a_live_owner(self):
        self.editor.keep()
        self.assertTrue(self.editor.profiles.load(self.before)[0]["off"])
        self.rows = desk()
        self.commands.clear()
        displays.reconnect(self.request, self.folder, lambda: False)
        self.assertFalse(self.commands)
        displays.reconnect(self.request, self.folder, lambda: True)
        self.assertTrue(self.rows[0]["disabled"])
        self.assertIn('("keep",', self.commands[-1])
        self.rows = desk()[:2]
        self.commands.clear()
        displays.reconnect(self.request, self.folder, lambda: True)
        self.assertFalse(self.commands)


if __name__ == "__main__":
    unittest.main()
