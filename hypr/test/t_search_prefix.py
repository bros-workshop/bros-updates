#!/usr/bin/python3 -IB
"""A prefix typed in the search bar after a lookup starts the next lookup."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hypr/scripts"))
import search


class Entry:
    def __init__(self, bar):
        self.bar, self.text = bar, ""

    def get_text(self):
        return self.text

    def set_text(self, text):
        self.text = text
        search.SearchBar.on_changed(self.bar)

    def set_position(self, _at):
        pass


def new_bar():
    engines, default, _mode, _problem = search.load_config_defaults(None)
    bar = SimpleNamespace(engines=engines, default=default, engine=default, chip_engine=None, asked=None,
                          shown_for=None, update_key_hint=lambda: None, show_bell=lambda _on: None,
                          reminders=SimpleNamespace(typed=lambda _text: None), show_help=lambda _q: None)

    def update_engine():
        bar.engine, bar.asked = bar.chip_engine or bar.default, None

    bar.update_engine = update_engine
    bar.collapse = lambda: setattr(bar, "shown_for", None)
    bar.prefix_engine = lambda word: search.SearchBar.prefix_engine(bar, word)
    bar.entry = Entry(bar)
    return bar


def look_up(bar, text):
    """Select all, type, Enter. Returns where it went and what was asked there."""
    for end in range(1, len(text) + 1):
        typed = text[:end] if end == 1 else bar.entry.text + text[end - 1]
        bar.entry.set_text(typed)
    bar.asked = bar.entry.text.strip()
    bar.shown_for = (bar.engine.key, bar.asked)
    return bar.engine.key, bar.asked


class Prefix(unittest.TestCase):
    def test_new_prefix_after_a_lookup(self):
        bar = new_bar()
        self.assertEqual(look_up(bar, "def house"), ("define", "house"))
        self.assertEqual(look_up(bar, "etym skateboard"), ("etym", "skateboard"))
        self.assertEqual(look_up(bar, "etym board"), ("etym", "board"))
        self.assertEqual(look_up(bar, "wheel"), ("etym", "wheel"))

    def test_words_that_are_prefixes_stay_words(self):
        bar = new_bar()
        self.assertEqual(look_up(bar, "wiki arch bridge"), ("wiki", "arch bridge"))
        bar.entry.set_text("arch bridges")
        self.assertEqual((bar.engine.key, bar.entry.text), ("wiki", "arch bridges"))


if __name__ == "__main__":
    unittest.main()
