"""Regressions for stream boundaries in raw palette input. Run in the suite's test HOME."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import pty
import sys
import tty
import unittest

from vt import drive

LINGO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LINGO / "lib"))
from lingo.palette import KeyReader


class PaletteInput(unittest.TestCase):
    def test_packed_sentence(self):
        for before, after, keys in [(b"rid\t", b"he\t\r", []), (b"", b"", ["rid\the\t\r"])]:
            with self.subTest(before=before):
                screen, _, status = drive([str(LINGO / "bin/bro-palette"), "--print"], keys,
                                          reply_prefix=before, reply_suffix=after, settle=1)
                self.assertEqual(os.waitstatus_to_exitcode(status), 0, screen.text())
                self.assertRegex(screen.text(), r"(?m)^bro (?:say )?ride the hellfire\b")

    def test_fragmented_keys_and_paste(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        tty.setraw(slave)
        reader = KeyReader(slave)
        for prefix, suffix, expected in [
            (b"\x1b", b"[5~", "pgup"), (b"\x1b[", b"Z", "btab"), (b"\x1bO", b"B", "down"),
            (b"\xc3", b"\xa9 on ice", "text:é on ice"), (b"\x1b[1;", b"5D", "ignore"),
        ]:
            # Force two reads even when the host schedules the writer and reader together.
            os.write(master, prefix)
            reader.fill()
            os.write(master, suffix + b"\t")
            self.assertEqual(reader.read_key(), expected)
            self.assertEqual(reader.read_key(), "tab")
        os.write(master, b"\x1b")
        self.assertEqual(reader.read_key(), "esc")


if __name__ == "__main__":
    unittest.main()
