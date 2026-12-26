"""The floppy pointer (lib/floppy.py, floppy/floppy.hpp): what each setting tells the desktop, and that every pointer Fit
draws still clicks where it points and comes to rest."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy

FIT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(FIT / "toolkit"), str(FIT / "cursors"), str(FIT / "lib")]
import fitapply  # noqa: E402
import fitdeck  # noqa: E402
import floppy  # noqa: E402
import looks  # noqa: E402
import render_looks  # noqa: E402

KEY = 'hl.bind("SUPER + ALT + P"'


class Settings(unittest.TestCase):
    def test_the_middle_is_the_house_mix(self):
        self.assertEqual([floppy.mix(n) for n in (0, 5, 10)], ["D0 J2 B2 S7", "D2 J4 B2 S7", "D7 J7 B4 S6"])
        self.assertEqual(floppy.mix(7.5), "D4.5 J5.5 B3 S6.5")
        self.assertEqual([floppy.mix(n) for n in (-3, 40, "lots", None)], [floppy.mix(n) for n in (0, 10, 5, 5)])

    def test_off_until_it_is_asked_for(self):
        for cursor in (None, {}, {"floppy": False}, {"floppy": "yes"}, {"floppiness": 9}, {"pointer": "hand"}):
            self.assertEqual(floppy.code({"cursor": cursor}), "", cursor)
        self.assertEqual(floppy.code({"cursor": {"floppy": True}}), "D2 J4 B2 S7")
        self.assertEqual(floppy.code({"cursor": {"floppy": True, "floppiness": 10}}), "D7 J7 B4 S6")
        self.assertEqual(floppy.code({"cursor": {"floppy": True}}, calm=True), "")

    def test_the_way_back_is_there_as_long_as_it_is_floppy(self):
        stiff, bent = (fitapply.lua_fragment("Any", 48, droop=mix, way_back=bool(mix)) for mix in ("", "D2 J4 B2 S7"))
        self.assertIn('floppy = ""', stiff)
        self.assertNotIn(KEY, stiff)
        self.assertIn('floppy = "D2 J4 B2 S7"', bent)
        self.assertIn(KEY, bent)


class Pointers(unittest.TestCase):
    """Every look, both shapes and both stances, in the picture the compositor gets."""
    @classmethod
    def setUpClass(cls):
        cls.room = tempfile.TemporaryDirectory()
        cls.check = Path(cls.room.name) / "check"
        subprocess.run(["g++", "-O2", "-std=c++23", "-o", cls.check, FIT / "tests/floppy_check.cpp"], check=True)
        cls.deck = fitdeck.load(None)

    @classmethod
    def tearDownClass(cls):
        cls.room.cleanup()

    def ask(self, look, size, goofy, name):
        name, middle = name.removesuffix("-in-the-middle"), name.endswith("-in-the-middle")
        R = render_looks
        made = R.S.make_set("sharp", 32, goofy)
        shapes = R.S.by_name(made)
        x, y = R.B.hotspot_px(shapes[name], size)
        if name == "grab" and not middle:      # the open hand as the main pointer clicks with a fingertip
            with tempfile.TemporaryDirectory() as folder:
                drawn = {"grab": [(size, x, y, "", 0)]}
                R.B.use_open_hand(drawn, folder, made)
                x, y = drawn["default"][0][1:3]
        picture = numpy.asarray(R.frame(shapes[name], size, R.paint_for(look, self.deck), .3, True).convert("RGBA")).astype(float)
        picture[..., :3] *= picture[..., 3:] / 255
        pixels = numpy.rint(picture).astype(numpy.uint8)[..., [2, 1, 0, 3]].tobytes()
        said = subprocess.run([self.check, str(size), str(x), str(y), *floppy.MIXES.values()], input=pixels, stdout=subprocess.PIPE, check=True)
        return said.stdout.decode().splitlines()

    def test_every_pointer_clicks_where_it_points_and_comes_to_rest(self):
        for look in looks.LOOKS:
            for goofy in (False, True):
                for name, kind in (("default", "arrow"), ("grab", "goofy hand" if goofy else "hand")):
                    with self.subTest(look=look, goofy=goofy, shape=kind):
                        what, *runs = self.ask(look, 72, goofy, name)
                        self.assertEqual(what, kind)
                        for run in runs:
                            _, off, _, up, _, rest = run.split()
                            self.assertLessEqual(int(off), 4, "over something clickable it is the look's own picture")
                            self.assertLess(float(up), 2)
                            self.assertLess(float(rest), 5)

    def test_other_shapes_are_left_alone(self):
        for name in ("text", "grab-in-the-middle", "wait", "ew-resize", "not-allowed"):
            self.assertEqual(self.ask("rainbow", 72, False, name), ["stiff"], name)


if __name__ == "__main__":
    unittest.main()
