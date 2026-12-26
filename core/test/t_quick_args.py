#!/usr/bin/env python3
"""quick_args reads, helps and complains like argparse, and leaves the terminal's colors alone until then."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import unittest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
from quick_args import Parser


def build(kind):
    p = kind(prog="bro thing", description="A thing.")
    sub = p.add_subparsers(dest="move")
    s = sub.add_parser("set", help="change %(prog)s")
    s.add_argument("name", nargs="+", metavar="NAME", help="which one")
    s.add_argument("--level", choices=("low", "high"), default="low", help="one of %(choices)s (%(default)s)")
    sub.add_parser("list", help=argparse.SUPPRESS)
    return p


def said(kind, words):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            return vars(build(kind).parse_args(words)), out.getvalue()
        except SystemExit as stop:
            return stop.code, out.getvalue()


class QuickArgs(unittest.TestCase):
    def test_same_as_argparse(self):
        for words in ([], ["list"], ["set", "a", "b", "--level", "high"], ["--help"], ["set", "--help"], ["set"],
                      ["set", "a", "--level", "odd"], ["nope"]):
            self.assertEqual(said(Parser, words), said(argparse.ArgumentParser, words), words)

    def test_a_bad_argument_still_stops_the_program(self):
        for bad in ({"help": "100%"}, {"nargs": "many"}):
            with self.assertRaises(ValueError):
                Parser(prog="x").add_argument("--n", **bad)

    def test_colors_wait_for_help(self):
        code = ("import sys; sys.path.insert(0, sys.argv.pop(1)); from quick_args import Parser; p = Parser(prog='x')\n"
                "s = p.add_subparsers(dest='m').add_parser('a', help='b'); s.add_argument('c', help='d'); p.parse_args()\n"
                "print(sorted({'_colorize', 'inspect'} & sys.modules.keys()))")
        run = subprocess.run([sys.executable, "-IS", "-c", code, LIB, "a", "z"], capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout, "[]\n")


if __name__ == "__main__":
    unittest.main()
