#!/usr/bin/env python3
"""Real signed releases across the turn of the year, and the numbers of docs/decisions/release-numbering-from-2027.md.

test_release_numbers.py [CORE-LIB]   another release's core/lib, to ask a published updater the same questions
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

LIB = Path(sys.argv.pop()).resolve() if len(sys.argv) > 1 and Path(sys.argv[-1]).is_dir() else Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import update
import whats_new

NAMES = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", **{
    f"GIT_{who}_{what}": word for who in ("AUTHOR", "COMMITTER") for what, word in (("NAME", "t"), ("EMAIL", "t@localhost"))}}


class Numbers(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, NAMES | {"HYPRBRO_NO_LIVE": "1"}))
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.work / "key"], check=True)
        self.source = self.work / "source"
        subprocess.run(["git", "init", "-q", "-b", "main", self.source], check=True)
        trust = self.work / "allowed_signers"
        trust.write_text("bros namespaces=\"git\" " + (self.work / "key.pub").read_text())
        self.pc = self.work / "pc"
        subprocess.run(["git", "init", "-q", self.pc], check=True)
        for name, value in (("REPO", self.pc), ("RELEASE", self.work / "release"), ("STATE", self.work / "state"), ("TRUST", trust)):
            self.enterContext(patch.object(update, name, value))

    def git(self, *args):
        return subprocess.run(["git", "-C", self.source, "-c", "gpg.format=ssh", "-c", f"user.signingkey={self.work / 'key'}",
                               *args], check=True, capture_output=True, text=True).stdout.strip()

    def release(self, number):
        """Written, assembled and signed the way a release is."""
        notes = self.source / "core/whats-new/releases"
        notes.mkdir(parents=True, exist_ok=True)
        text = whats_new.assemble(number, [{"type": "small", "text": f"News of {number}."}], root=self.source)
        (notes / f"{number}.txt").write_text(text)
        (self.source / "VERSION").write_text(number + " Full Send\n")
        self.git("add", "-A")
        self.git("commit", "-qm", number)
        self.git("tag", "-s", "-m", text, "v" + number)

    def offered(self, installed):
        commit = self.git("rev-parse", f"v{installed}^{{commit}}")
        tree = update.RELEASE / commit
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "VERSION").write_text(installed + " Full Send\n")
        (update.RELEASE / "current").unlink(missing_ok=True)
        (update.RELEASE / "current").symlink_to(commit)
        return update.available({"source": str(self.source)})

    def test_every_number_still_to_come_is_the_next_update(self):
        steps = ("2026.12.5", "2026.12.6", "2027.1.69", "2027.1.70", "2027.1.420", "2027.1.80085", "2027.2.0", "2027.10.1", "2028.1.0")
        self.release(steps[0])
        for before, number in zip(steps, steps[1:]):
            self.release(number)
            with self.subTest(number=number):
                offer = self.offered(before)
                self.assertEqual(offer["tag"], "v" + number)
                self.assertIn(f"News of {number}.", offer["notes"])
        # Skipping releases across the turn of the year brings the notes of each.
        self.assertEqual({tag for tag, text in offer["release_notes"].items() if f"News of {tag[1:]}." in text}, {"v" + n for n in steps})

    def test_the_notes_of_a_month_with_one_digit(self):
        self.release("2027.1.69")
        self.assertEqual([path.name for path in (self.source / "core/whats-new/releases").iterdir()], ["2027.1.69.txt"])
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(whats_new.installed([], self.source), 0)
        self.assertTrue(said.getvalue().startswith("BrOS 2027.1.69\n"))
        self.assertIn("News of 2027.1.69.", said.getvalue())


if __name__ == "__main__":
    unittest.main()
