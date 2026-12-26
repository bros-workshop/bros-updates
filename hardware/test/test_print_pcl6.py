"""The filter for PCL 6 lasers: a drawn page goes in, and what a printer would put on paper is read back."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.print import laser, rastertopclxl
from hardware.print.pack import free

SIZE = {0xc0: "<B", 0xc1: "<H", 0xd1: "<HH", 0xd5: "<ff"}


def drawn(rows, color=False, paper=(612, 792), dpi=72, two_sided=0, tray=0):
    """One page of CUPS raster with a margin of 12 points all round."""
    head = bytearray(1796)
    for at, value in {272: two_sided, 276: dpi, 280: dpi, 324: tray, 372: len(rows[0]) // 3 if color else len(rows[0]) * 8, 376: len(rows),
                      384: 8 if color else 1, 388: 24 if color else 1, 392: len(rows[0]), 400: 1 if color else 3}.items():
        struct.pack_into("<I", head, at, value)
    struct.pack_into("<6f", head, 428, *paper, 12, 12, paper[0] - 12, paper[1] - 12)
    return bytes(head) + b"".join(rows)


def unpacked(data):
    out, at = bytearray(), 0
    while at < len(data):
        count, at = data[at], at + 1
        if count < 128:
            out += data[at:at + count + 1]
            at += count + 1
        else:
            out += data[at:at + 1] * (257 - count)
            at += 1
    return bytes(out)


def printed(data):
    """The printer's side: every command with its settings by number, and the pictures unpacked."""
    at, settings, stack, said = data.index(b"\n", data.index(b") HP-PCL XL")) + 1, {}, [], []
    while data[at] != 0x1b:
        tag, at = data[at], at + 1
        if tag in SIZE:
            value = struct.unpack_from(SIZE[tag], data, at)
            stack.append(value[0] if len(value) == 1 else value)
            at += struct.calcsize(SIZE[tag])
        elif tag == 0xc8:
            count, = struct.unpack_from("<H", data, at + 1)
            stack.append(data[at + 3:at + 3 + count])
            at += 3 + count
        elif tag == 0xf8:
            settings[data[at]], at = stack.pop(), at + 1
        elif tag == 0xfa:
            size, = struct.unpack_from("<I", data, at)
            said[-1][1]["data"], at = unpacked(data[at + 4:at + 4 + size]), at + 4 + size
        else:
            said.append((tag, settings))
            settings = {}
    return said, data[at:]


def through(raster, **more):
    sent = []
    rastertopclxl.convert(io.BytesIO(raster), sent.append, **more)
    return printed(b"".join(sent))


class Lasers(unittest.TestCase):
    def test_black_dots_arrive_in_place_and_blank_strips_do_not_travel(self):
        rows = [bytes(73)] * 300
        rows[200] = b"\x0f" + b"\xaa" * 5 + bytes(67)
        said, tail = through(b"3SaR" + drawn(rows, two_sided=1) * 2)
        self.assertEqual([tag for tag, _ in said if tag in (0x43, 0x44)], [0x43, 0x44] * 2)
        self.assertEqual([(s[37], s[38], s[53], s[54]) for tag, s in said if tag == 0x43], [(0, 1, 1, 0), (0, 1, 1, 1)])
        self.assertEqual(said[0], (0x41, {137: (72, 72), 134: 0, 143: 3}))
        shades, place, picture, strip = [s for tag, s in said if tag in (0x6a, 0x6b, 0xb0, 0xb1)][:4]
        self.assertEqual(shades, {3: 1, 2: 2, 6: b"\xff\0"})  # A set dot is black.
        self.assertEqual((place[76], picture[108], picture[107]), ((12, 12 + 128), 584, 128))
        self.assertEqual([tag for tag, _ in said].count(0xb1), 2)  # One strip for each page.
        self.assertEqual(strip["data"][(200 - 128) * 76:][:76], rows[200] + bytes(3))
        self.assertEqual(tail, b"\x1b%-12345X")

    def test_a_strip_without_color_uses_black_toner_only(self):
        line = 588 * 3
        rows = [b"\0" * 30 + b"\xff" * (line - 30)] * 128 + [b"\xc8\0\0" * 588] * 10
        said, _ = through(b"3SaR" + drawn(rows, color=True, paper=(595, 842), tray=4))
        self.assertEqual([s[3] for tag, s in said if tag == 0x6a], [1, 2])
        gray, red = [s["data"] for tag, s in said if tag == 0xb1]
        self.assertEqual((gray[:588], red[:line]), (b"\0" * 10 + b"\xff" * 578, rows[-1]))
        self.assertEqual([(s[37], s[38], s[52]) for tag, s in said if tag == 0x43], [(2, 4, 0)])

    def test_odd_paper_goes_by_its_size(self):
        said, _ = through(b"3SaR" + drawn([b"\xff" * 10], paper=(300, 400)))
        self.assertEqual(said[2][1][47], (struct.unpack("<f", struct.pack("<f", 300 / 72))[0], struct.unpack("<f", struct.pack("<f", 400 / 72))[0]))

    def test_a_canceled_or_broken_job_still_lets_go_of_the_printer(self):
        page = b"3SaR" + drawn([b"\xff" * 73] * 400)
        asked = iter([False, False, True, True])
        for raster, stop in ((page, lambda: next(asked)), (page[:-9000], lambda: False)):
            said, tail = through(raster, stopped=stop)
            self.assertEqual([tag for tag, _ in said][-3:], [0x44, 0x49, 0x42])
            self.assertEqual(tail, b"\x1b%-12345X")
        for bad in (b"RaS2", b"3SaR" + drawn([b"\xff" * 73])[:396] + b"\1" + bytes(1500)):
            with self.assertRaises(SystemExit):
                through(bad)

    @unittest.skipUnless(shutil.which("cupstestppd"), "CUPS is not installed")
    def test_cups_accepts_both_descriptions(self):
        for color in (False, True):
            with tempfile.NamedTemporaryFile(suffix=".ppd") as ppd:
                ppd.write(body := laser.describe(color))
                ppd.flush()
                said = subprocess.run(["cupstestppd", "-I", "filters", ppd.name], capture_output=True, text=True).stdout
            self.assertIn(": PASS", said, said)
            self.assertTrue(free(body))


if __name__ == "__main__":
    unittest.main()
