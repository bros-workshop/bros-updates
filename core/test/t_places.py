"""Display identity stays local and never depends on screen order."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.lib.places import Placement, displays, placements


ONE = dict(id=0, name="DVI-I-1", make="Samsung", model="S24C570", serial="FAKE-SERIAL-019")
TWO = dict(ONE, id=1, name="DVI-I-2", serial="FAKE-SERIAL-020")
LAPTOP = dict(id=2, name="eDP-1", make="LGD", model="", serial="0x00000000")


class Places(unittest.TestCase):
    def test_serial_follows_a_panel_even_if_order_port_mode_and_position_change(self):
        first, second = displays([ONE, TWO])
        right, left = displays([dict(TWO, name="HDMI-A-1", id=0),
                                dict(ONE, name="DP-9", id=1, x=400, height=800, model=" S24C570  ")])
        self.assertNotEqual(first.key, second.key)
        self.assertEqual((first.key, second.key), (left.key, right.key))
        self.assertFalse(left.by_port)
        self.assertEqual(left.label, "Samsung S24C570")
        self.assertNotIn(ONE["serial"], repr(first))
        self.assertNotIn(first.port, first.key)

    def test_same_model_without_reliable_serial_uses_each_port(self):
        for serial in ("", "0", "0x0000", "unknown", "123456789", "SAME"):
            a, b = displays([dict(ONE, serial=serial), dict(TWO, serial=serial)])
            self.assertNotEqual(a.key, b.key)
            self.assertTrue(a.by_port and b.by_port)
            self.assertEqual((b, a), displays([dict(TWO, serial=serial), dict(ONE, serial=serial)]))
        panel, = displays([dict(ONE, serial="")])
        self.assertNotEqual(panel.key, displays([dict(ONE, model="Other", serial="")])[0].key)

    def test_mirrored_disabled_unknown_or_repeated_port_is_never_a_target(self):
        panel, = displays([LAPTOP, dict(ONE, mirrorOf="eDP-1"), dict(TWO, disabled=True),
                           dict(name="DP-1", description="Unknown screen 0x123")])
        self.assertTrue(panel.internal)
        with self.assertRaises(ValueError):
            displays([ONE, ONE])
        for bad in ("DP-1;exit", "DVI\n1", 3, "DP-1/2"):
            with self.assertRaises(ValueError):
                displays([dict(ONE, name=bad)])

    def test_only_numbered_workspaces_on_these_displays_round_trip(self):
        left, right = displays([ONE, TWO])
        found = placements((left, right), [dict(id=7, monitor=right.port, lastwindowtitle="Private"),
                                           dict(id=-9, monitor=left.port), dict(id=2, monitor=left.port),
                                           dict(id=4, monitor="eDP-1")])
        self.assertEqual(found, (Placement(2, left.key), Placement(7, right.key)))
        raw = json.dumps([p.record() for p in found])
        self.assertNotIn("Private", raw)
        self.assertNotIn("SERIAL", raw)
        self.assertEqual(found, tuple(map(Placement.parse, json.loads(raw))))
        with self.assertRaises(ValueError):
            placements((left, right), [dict(id=7, monitor=port) for port in (left.port, right.port)])

    def test_bad_keys_future_versions_and_foreign_fields_require_a_new_choice(self):
        place = Placement(2, displays([ONE])[0].key).record()
        for bad in [dict(place, workspace=n) for n in (True, 0, -2, 2**31, "1", 1.1)] + [
                dict(place, display="DP-1"), dict(place, display=place["display"].replace("v1", "v2")),
                dict(place, path="/tmp"), None]:
            with self.assertRaises(ValueError):
                Placement.parse(bad)


if __name__ == "__main__":
    unittest.main()
