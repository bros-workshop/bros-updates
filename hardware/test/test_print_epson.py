import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib.print_pack import identity
from hardware.print import epson
from hardware.print.pack import free

SIZES = {"A4": ("595.2 841.8", "8.4 8.4 586.8 833.4"), "TA4": ("595.2 841.8", "0.0 0.0 595.2 841.8"),
         "Letter": epson.LETTER[2:], "L": ("252.2 360.0", "8.4 8.4 243.8 351.6")}


def older(name, pages=("A4", "TA4", "Letter"), media=("PLAIN_NORMAL",), inks=("COLOR", "MONO"), dpi=360, duplex=(), first="A4"):
    """A free description, laid out the way Epson does it."""
    lines = [f'*1284DeviceID:\t"MFG:EPSON;MDL:{name};DES:Epson {name};"', f"*DefaultPageSize: {first}", f"*DefaultMediaType: {media[0]}"]
    for page in pages:
        area, edges = SIZES[page]
        lines += [f'*PageSize {page}/{page} paper: \t"<</PageSize[{area}]/ImagingBBox null>>setpagedevice"',
                  f'*ja.PageSize {page}/x: ""', f'*ImageableArea {page}/{page} paper: "{edges}"']
    lines += [f'*MediaType {kind}/{kind}: \t"<</HWResolution[{dpi} {dpi}]>>setpagedevice"' for kind in media]
    lines += [f'*Ink {ink}/{ink}: "<</cupsColorSpace 1>>setpagedevice"' for ink in inks] + [f"*Duplex {way}/{way}:" for way in duplex]
    return "\r\n".join(lines).encode()


FREE = [older("XP-200 Series", duplex=("None", "DuplexTumble")), older("XP-300 Series", media=("PLAIN_NORMAL", "PMPHOTO_NORMAL")),
        older("XP-202 203 206 Series", pages=("A4",)), older("WF-2510 Series"), older("WF-7510 Series", pages=("A4", "TA4"),
        duplex=("None", "DuplexTumble")), older("WP-4010 Series", dpi=300), older("M200 Series", inks=("MONO",)), older("EP-801A"),
        older("EP-4004"), older("PX-404A"), older("E-150", pages=("L",), media=("PMPHOTO_NORMAL",), first="L"),
        older("PictureMate PM 200", pages=("L",), media=("PMPHOTO_NORMAL",), first="L")]


class Written(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.new = {name: body.decode() for name, body in epson.written(FREE)}

    def options(self, name, option):
        return re.findall(rf"(?m)^\*{option} ([^/]+)/", self.new[name])

    def test_every_printer_once_with_its_own_name_and_license(self):
        names = [name for _, _, name in epson.models()]
        self.assertEqual((len(names), len(set(names))), (278, 278))
        for name, text in self.new.items():
            device = re.search(r'(?m)^\*1284DeviceID: "(.*)"$', text)[1]
            self.assertEqual(identity(device), f"epson\0{name.casefold()}")
            self.assertTrue(free(text.encode()))

    def test_only_what_every_older_printer_has(self):
        self.assertEqual(self.options("XP-4100 Series", "PageSize"), ["A4", "TA4", "Letter"])
        self.assertEqual(self.options("XP-4100 Series", "MediaType"), ["PLAIN_NORMAL"])
        self.assertEqual(self.options("XP-4100 Series", "Duplex"), [])
        self.assertEqual(self.options("WF-7610 Series", "Duplex"), ["None", "DuplexTumble"])

    def test_what_a_line_does_differently(self):
        self.assertEqual(self.options("ET-2720 Series", "PageSize"), ["A4", "Letter"])
        self.assertEqual(self.options("WF-7610 Series", "PageSize"), ["A4", "TA4", "Letter"])
        self.assertEqual(self.options("WP-M4525 Series", "Ink"), ["MONO"])
        self.assertIn("HWResolution[300 300]", self.new["WP-M4525 Series"])
        self.assertIn("*DefaultColorSpace: Gray", self.new["PX-S350"])
        self.assertIn("*DefaultPageSize: L\n", self.new["E-850 Series"])

    def test_one_name_with_two_meanings_stops_the_build(self):
        changed = older("XP-400 Series").replace(b"[595.2 841.8]", b"[595.2 900.0]")
        with self.assertRaisesRegex(ValueError, "A4"):
            list(epson.written([*FREE, changed]))
        with self.assertRaisesRegex(ValueError, "like"):
            list(epson.written(FREE[:1]))

    @unittest.skipUnless(shutil.which("cupstestppd"), "CUPS is not installed")
    def test_cups_accepts_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("XP-4100 Series", "WF-7610 Series", "WP-M4525 Series", "PX-S350", "E-850 Series"):
                path = Path(tmp) / "x.ppd"
                path.write_text(self.new[name])
                said = subprocess.run(["cupstestppd", "-I", "filters", path], capture_output=True, text=True).stdout
                self.assertIn(": PASS", said, said)


if __name__ == "__main__":
    unittest.main()
