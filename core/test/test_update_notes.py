#!/usr/bin/env python3
"""The update notes: as written, newest first, and still on the screen while a terminal installs."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import pty
import re
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest.mock import patch

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import update_notes

NOTES = """BrOS 2027.1.1

A headline
  First line, exactly as written.
    A step further in.
  - An item

Plain words at the edge
that run on without an indent.
"""
LONG = "BrOS 2027.1.1\n\n" + "\n".join(f"Line {number}" for number in range(1, 61))
UPDATE = """
import subprocess, sys, time
from pathlib import Path
import update_notes
screen = update_notes.Screen([{"tag": "v1", "text": Path(sys.argv[1]).read_text()}], Path(sys.argv[2]))
screen.step("Preparing…")
with screen.asking():
    print("Password: ", end="", flush=True)
    word = sys.stdin.readline().strip()
screen.step("Installing…")
subprocess.run(["sh", "-c", "seq 500; echo trouble >&2"], check=True)
screen.mention("BrOS set one app aside.")
time.sleep(float(sys.argv[3]))
screen.close(failed=sys.argv[4] == "failed")
print("Heard", word)
print("Restart to finish.")
"""


def version(tag):
    found = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(map(int, found.groups())) if found else ()


def screen(data):
    """What a terminal shows for these bytes, one string per line."""
    lines, x = [""], 0
    for piece in re.split(r"(\r|\n|\033\[K|\033\[\d*m)", data.decode(errors="replace")):
        if piece == "\n":
            lines.append("")
            x = 0
        elif piece == "\r":
            x = 0
        elif piece == "\033[K":
            lines[-1] = lines[-1][:x]
        elif not piece.startswith("\033"):
            lines[-1] = lines[-1][:x] + piece + lines[-1][x + len(piece):]
            x += len(piece)
    return lines


def terminal(command, home, keys, limit=20):
    """Run it in an 80 by 24 terminal. `keys` are (words to wait for, what to type)."""
    pid, fd = pty.fork()
    if not pid:
        os.environ.update(TERM="linux", HOME=str(home), HYPRBRO_STATE=str(home / "state"), HYPRBRO_NO_LIVE="1", PYTHONPATH=str(LIB))
        os.execv(sys.executable, [sys.executable, "-B", *map(str, command)])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    data, begin, keys = b"", time.monotonic(), list(keys)
    while time.monotonic() - begin < limit:
        if keys and keys[0][0].encode() in data:
            os.write(fd, keys.pop(0)[1])
        if select.select([fd], [], [], 0.05)[0]:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            data += chunk
    kept = termios.tcgetattr(fd)[3] if not os.waitpid(pid, os.WNOHANG)[0] else None
    if kept is not None:
        os.waitpid(pid, 0)
    os.close(fd)
    return screen(data)


class Words(unittest.TestCase):
    def test_every_line_stays_as_written(self):
        rows = update_notes.rows(update_notes.safe_text(NOTES))
        self.assertEqual([" " * indent + words for _, indent, words in rows], NOTES.rstrip().split("\n"))
        self.assertEqual([kind for kind, _, _ in rows],
                         ["title", "gap", "heading", "text", "text", "text", "gap", "text", "text"])
        self.assertEqual([line for line, _ in update_notes.wrapped(NOTES.rstrip(), 79)], NOTES.rstrip().split("\n"))

    def test_a_wide_line_continues_under_its_own_start(self):
        self.assertEqual([line for line, _ in update_notes.wrapped("  - one two three four", 14)],
                         ["  - one two", "    three four"])
        self.assertEqual(max(len(line) for line, _ in update_notes.wrapped("  " + "x" * 300, 79)), 79)

    def test_a_short_line_belongs_to_the_heading_above_it(self):
        text = "BrOS 2027.1.1\n\nThe bar\n  TL;DR: Two lines now.\n  More words.\n  TL;DR: Not here.\n\nThe rest\n  Words."
        rows = update_notes.rows(text)
        self.assertEqual([kind for kind, _, _ in rows], ["title", "gap", "heading", "short", "text", "text", "gap", "heading", "text"])
        self.assertEqual(update_notes.sections(rows), [{"row": 2, "heading": "The bar", "short": "Two lines now."},
                                                       {"row": 7, "heading": "The rest", "short": ""}])
        self.assertEqual([line for line, _ in update_notes.wrapped(text, 79)], text.split("\n"))  # A terminal shows it as written.
        self.assertEqual(update_notes.problems(text), ["Line 6: a TL;DR line belongs right under a heading. Here it stays in the text."])
        self.assertRegex(" ".join(update_notes.problems("A\n  tldr: " + "x" * 61)), "Line 2: the TL;DR line has 61 characters. Up to 60")

    def test_newest_first_from_the_installed_release_up(self):
        notes = {f"v2026.12.{number}": str(number) for number in (4, 10, 5, 11, 3)}
        self.assertEqual([block["text"] for block in update_notes.between(notes, "v2026.12.4", "v2026.12.10", version)],
                         ["10", "5"])
        self.assertEqual([block["text"] for block in update_notes.between(notes, "", "v2026.12.10", version)], ["10"])

    def test_a_draft_hears_what_would_not_reach_people(self):
        self.assertEqual(update_notes.problems(NOTES), [])
        found = " ".join(update_notes.problems("\tTab\n" + "wide " * 20 + "\n" + "x\n" * 100 + "y" * 9000))
        for words in ("103 lines", "first 100", "first 8,192", "Tabs", "lines 2, 103"):
            with self.subTest(words=words):
                self.assertIn(words, found)

    def test_tabs_keep_their_indent(self):
        self.assertEqual(update_notes.safe_text("A\n\tB\x07"), "A\n    B")


class TiledTerminal(unittest.TestCase):
    def test_status_follows_resizes_while_stdout_goes_to_log(self):
        master, tty = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, tty)
        view = update_notes.Screen.__new__(update_notes.Screen)
        view.tty = tty
        view.label = "Installing the desktop…"
        view.began = time.monotonic() - 65
        view.rest = [("More notes", False)]
        with patch.dict(os.environ, {"COLUMNS": "80", "LINES": "24"}):
            for columns in (43, 32, 80):
                fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 18, columns, 0, 0))
                view.status()
                self.assertTrue(select.select([master], [], [], 1)[0])
                status = os.read(master, 4096).decode()
                full = "Installing the desktop…  ·  1 minute  ·  Space for more of the notes"
                self.assertEqual(status, "\r\033[K" + full[:columns - 1])
                self.assertEqual(view.size().lines, 18)


class Away(unittest.TestCase):
    """Not at a terminal."""

    def test_a_log_gets_the_notes_once_and_studio_none(self):
        for studio, expected in ((False, 1), (True, 0)):
            with (self.subTest(studio=studio), contextlib.redirect_stdout(io.StringIO()) as out,
                  patch.dict(os.environ, {"BROS_STUDIO_DIALOG": "x"} if studio else {})):
                if not studio:
                    os.environ.pop("BROS_STUDIO_DIALOG", None)
                view = update_notes.Screen([{"tag": "v1", "text": "Notes"}])
                view.step("Installing…")
                view.mention("Kept")
                view.close()
                self.assertEqual(out.getvalue().count("Notes"), expected)
                self.assertEqual(out.getvalue().count("Kept"), 1)
                self.assertNotIn("Installing", out.getvalue())


class Terminal(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="update-notes-")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.notes = self.home / "notes.txt"
        self.log = self.home / "update.log"

    def update(self, text, keys, seconds="1", end="done"):
        self.notes.write_text(text)
        return terminal(["-c", UPDATE, self.notes, self.log, seconds, end], self.home, keys)

    def test_the_notes_stay_and_the_noise_goes_to_the_log(self):
        lines = self.update(NOTES.strip(), [("Password: ", b"secret\n")])
        shown = "\n".join(lines)
        self.assertIn(NOTES.strip(), shown)
        self.assertNotIn("500", shown)
        self.assertNotIn("trouble", shown)
        self.assertIn("trouble", self.log.read_text())
        self.assertNotIn("The rest of the notes", shown)
        self.assertEqual(lines[-4:], ["BrOS set one app aside.", "Heard secret", "Restart to finish.", ""])

    def test_space_turns_the_page_and_the_page_stays(self):
        lines = self.update(LONG, [("Password: ", b"secret\n"), ("Installing…", b" ")], "2")
        self.assertIn("Line 17", lines)
        self.assertIn("Line 25", lines)
        self.assertNotIn("Line 60", lines)
        self.assertEqual(lines[-5:-1], ["BrOS set one app aside.", "The rest of the notes: bro whats new",
                                        "Heard secret", "Restart to finish."])
        self.assertLess(max(map(len, lines)), 80)

    def test_a_failure_names_the_log(self):
        lines = self.update(NOTES.strip(), [("Password: ", b"secret\n")], end="failed")
        self.assertIn("Everything the update did is in ~/update.log", lines)

    def test_a_preview_plays_and_leaves_nothing(self):
        self.notes.write_text(NOTES)
        updates = self.home / "state/updates"
        updates.mkdir(parents=True)
        lines = terminal(["-c", "import sys, update_notes as n\n"
                          "n.STAGES, n.LENGTH = ((0, 'Preparing…'), (0.2, 'Installing…')), 0.4\n"
                          "n.preview(sys.argv[1], 'v2026.12.5', lambda t: tuple(map(int, t[1:].split('.'))), 'false')",
                          self.notes], self.home, [("Press Enter", b"\n")])
        self.assertIn("9 of 100 lines, 150 of 8,192 characters.", lines)
        self.assertIn(NOTES.strip(), "\n".join(lines))
        self.assertEqual(list(updates.iterdir()), [])


class Preview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="update-notes-")
        self.addCleanup(folder.cleanup)
        change = patch.dict(os.environ, {"HYPRBRO_STATE": folder.name})
        change.start()
        self.addCleanup(change.stop)
        self.place = Path(folder.name) / "updates/preview.json"
        self.status = {"available": False, "tag": None, "update": {"version": "v2026.12.5", "source": ""}, "finish": None}

    def draft(self, pid):
        update_notes.write(self.place, {"pid": pid, "birth": update_notes.alive(pid), "tag": "v2026.12.6",
                                        "notes": [{"tag": "v2026.12.6", "text": "Draft"}], "pressed": None})

    def test_a_draft_ends_with_its_command(self):
        with subprocess.Popen(["sleep", "30"]) as process:
            self.draft(process.pid)
            self.assertTrue(update_notes.previewed(self.status)["available"])
            process.kill()
        self.assertEqual(update_notes.previewed(self.status), self.status)

    def test_install_plays_to_the_finish_and_back(self):
        self.draft(os.getpid())
        self.assertFalse(update_notes.previewed(self.status)["finish"]["button"])
        update_notes.press()
        shown = update_notes.previewed(self.status)
        self.assertEqual((shown["preview"]["label"], shown["update"]["version"]), ("Preparing the release…", "v2026.12.5"))
        data = json.loads(self.place.read_text())
        update_notes.write(self.place, data | {"pressed": time.monotonic() - update_notes.LENGTH})
        self.assertEqual(update_notes.previewed(self.status)["finish"]["button"], "Soft Reset")
        update_notes.press()
        self.assertIsNone(json.loads(self.place.read_text())["pressed"])


if __name__ == "__main__":
    unittest.main()
