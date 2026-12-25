#!/usr/bin/env python3
"""The house libraries' reader (fit/pointer-libs/hyprcursor-file.c) gives the bytes cursors/x11.py writes for the same
pointer, and stands up to damaged files: every program with a pointer loads it. No desktop, no installed library."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io
import random
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

FIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FIT / "cursors"))
import x11  # noqa: E402

MAIN = """#include "hyprcursor-file.c"
int main (int c, char **v)
{
    FILE *f = hyprcursor_open (v[1], v[2], atoi (v[3]));
    if (c == 5 || !f)
        return f ? 0 : 3;
    for (int b; (b = getc (f)) != EOF;)
        putchar (b);
    return fclose (f);
}
"""


class ReaderTest(unittest.TestCase):
    def test_same_bytes_and_damaged_files(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            (temp / "main.c").write_text(MAIN)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-g", "-O1", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", FIT / "pointer-libs", temp / "main.c", "-o", temp / "reader",
                            "-lz"], check=True)
            theme, rng = temp / "theme", random.Random(7)
            (theme / "hyprcursors").mkdir(parents=True)
            (theme / "manifest.hl").write_text("name = theme\ncursors_directory = hyprcursors\n")
            meta, pictures, frames = ["hotspot_x = 0.250000", "hotspot_y = 0.5", "define_override = arrow; left_ptr"], {}, {}
            for size, count in ((24, 3), (48, 2), (96, 1)):
                meta.append("# xcursor %d 5 %d" % (size, size - 1))
                for i in range(count):
                    noise, png = rng.randbytes(size * size * 4), io.BytesIO()
                    # smooth on one half, so the PNG uses all kinds of rows
                    px = bytes(noise[k] if k // 4 % size < size // 2 else (k * 3 + k // size) % 251 for k in range(len(noise)))
                    Image.frombytes("RGBA", (size, size), px).save(png, "PNG", optimize=i == 1)
                    name, delay = "s%d_%d.png" % (size, i), 40 + i if count > 1 else 0
                    pictures[name] = png.getvalue()
                    meta.append("define_size = %d, %s%s" % (size, name, ", %d" % delay if delay else ""))
                    frames.setdefault(size, []).append((size, 5, size - 1, delay, png.getvalue()))
            whole = io.BytesIO()
            with zipfile.ZipFile(whole, "w") as z:
                for i, (name, data) in enumerate({"meta.hl": "\n".join(meta), **pictures}.items()):
                    z.writestr(name, data, zipfile.ZIP_DEFLATED if i % 2 else zipfile.ZIP_STORED)
            file = theme / "hyprcursors/default.hlc"
            file.write_bytes(whole.getvalue())

            def read(name, size, *quiet):
                got = subprocess.run([temp / "reader", theme, name, str(size), *quiet], capture_output=True)
                self.assertIn(got.returncode, (0, 3), got.stderr.decode()[-2000:])
                return got.stdout if got.returncode == 0 else None
            for ask, size in ((24, 24), (48, 48), (36, 24), (60, 48), (200, 96)):
                for name in ("default", "arrow", "left_ptr"):
                    self.assertEqual(read(name, ask), x11.xcursor(frames[size]))
            self.assertIsNone(read("nothing", 24))
            self.assertIsNone(read("../hyprcursors/default", 24))
            for _ in range(250):
                hurt = bytearray(whole.getvalue())
                for _ in range(rng.choice((1, 4, 40))):
                    # mostly in the zip's own tables and the text, where a wrong number could lead astray
                    at = rng.choice((rng.randrange(700), len(hurt) - 1 - rng.randrange(500), rng.randrange(len(hurt))))
                    hurt[at] = rng.choice((0, 255, rng.randrange(256)))
                file.write_bytes(hurt[:rng.randrange(len(hurt))] if rng.random() < .2 else hurt)
                read(rng.choice(("default", "arrow")), rng.choice((24, 48, 96)), "quiet")
            file.write_bytes(whole.getvalue())
            (theme / "cursors").mkdir()   # a theme with files of both kinds is an ordinary one
            self.assertIsNone(read("default", 24))


if __name__ == "__main__":
    unittest.main()
