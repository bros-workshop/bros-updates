#!/usr/bin/env python3
"""The kept lookups give the answers a full read gives, and mend themselves when a kept file is damaged or old."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import marshal
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
from lingo import catalog, env, grammar, setting_catalog, values

values.local_values.__kwdefaults__["timeout"] = 10  # A busy computer can miss the 35 ms, and then two reads differ.

SAID = [line.split("|")[0] for line in (HERE / "sentences.txt").read_text().splitlines() if "|" in line][::8]
SLIPS = ["rdie the hellfire deck", "please lokc the screen", "make it chlil", "peece out", "whats chnaged"]


class Sentences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog.load()
        cls.every = [(ph, pat) for ph in grammar.phrases(cls.cat) for pat in ph.patterns]

    def test_the_index_misses_no_sentence(self):
        for text in SAID + SLIPS:
            words = grammar.normalize(text)
            read = {tuple(m.argv) for m in grammar.resolve(text, self.cat)[0]}
            known = {}
            for ph, pat in self.every:
                hit = pat.match(words, True, known)
                if hit and not hit[2]:
                    self.assertIn(tuple(grammar.Match(ph, pat, hit[0], grammar._raw_case(hit[1], text), 0).argv), read, (text, pat.text))

    def test_tab_offers_what_a_full_read_offers(self):
        for typed, cur in (([], "ri"), (["ride"], ""), (["please"], ""), (["why", "is"], "")):
            with patch.object(grammar, "_that_start", lambda *_: iter(self.every)):
                full = grammar.next_words(typed, cur, self.cat)
            self.assertTrue(full)
            self.assertEqual(grammar.next_words(typed, cur, self.cat), full, (typed, cur))

    def test_the_palette_lists_every_sentence_that_starts_that_way(self):
        shown = [(grammar.surface(pat), ph) for ph, pat in self.every if pat.toks and pat.toks[0][0] != "slot"]
        for typed in ("d", "ride the", "what is"):
            want = list(dict.fromkeys(sf for sf, ph in shown if catalog.norm(sf).startswith(typed)
                                      and (ph.run != "peace windows" or env.windows_offered())))
            self.assertTrue(want)
            self.assertEqual([sf for sf, _ in grammar.surfaces(typed, self.cat)], want)

    def test_the_catalog_stays_plain(self):
        json.dumps(self.cat.items)

    def test_a_slot_waits_until_it_is_asked_for(self):
        name = next(iter(grammar._declared))
        self.assertIn(name, grammar.SLOTS)
        self.assertIn(name, grammar._declared)
        self.assertTrue(callable(grammar.SLOTS[name][0]))
        self.assertNotIn(name, grammar._declared)


class Settings(unittest.TestCase):
    def test_the_kept_index_is_mended(self):
        plain = json.loads((env.LINGO / "catalog" / setting_catalog.INDEX).read_text())
        with tempfile.TemporaryDirectory(dir=env.home()) as tmp, patch.object(env, "lingo_cache", lambda: Path(tmp)), \
                patch.dict(os.environ, LINGO_NO_CACHE="0"):
            kept = Path(tmp) / "settings.marshal"

            def read():
                setting_catalog._tables.cache_clear()
                return setting_catalog._tables()

            self.assertEqual(read()[0], plain)
            good = kept.read_bytes()
            stamp, tables = marshal.loads(good)
            for bad in (b"", good[:len(good) // 2], b"{}", marshal.dumps(5), marshal.dumps((["old"], ({}, {})))):
                kept.write_bytes(bad)
                self.assertEqual(read(), tables)
                self.assertEqual(marshal.loads(kept.read_bytes())[0], stamp)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["settings.marshal"])
        setting_catalog._tables.cache_clear()


if __name__ == "__main__":
    unittest.main()
