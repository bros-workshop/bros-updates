"""Contract 2 compilation, compatibility and planted parity failures."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lingo/lib"))
from lingo import catalog, setting_catalog, setting_pages, setting_parity, verify


def fixture():
    return {"id": "arcade", "contract": 2, "store": {
        "local": "~/.config/hyprbro/fixture.json",
        "set": ["bro", "arcade", "set", "{key}", "{json}"],
        "unset": ["bro", "arcade", "unset", "{key}"],
        "deck_key": None}, "sections": [{"options": [
            {"key": "arcade.mode", "type": "choice", "choices": [{"value": "hello"}, {"value": "bye"}],
             "say": {"area": "arcade", "name": "voice"}, "aliases": ["tone"], "default": "hello"},
            {"key": "arcade.enabled", "type": "toggle", "default": True},
            {"key": "arcade.count", "type": "slider", "default": 2, "min": 0, "max": 5, "step": 1},
            {"key": "arcade.amount", "type": "number", "default": 0.5, "min": 0, "max": 1, "step": 0.5},
            {"key": "arcade.title", "type": "text", "default": "", "surface": "ignored",
             "control": "none: test fixture"}]}]}


class PageSettings(unittest.TestCase):
    def setUp(self):
        self.page = fixture()
        self.pages = [(ROOT / "arcade/customize/fixture.json", self.page)]
        with patch.object(setting_pages, "pages", return_value=self.pages):
            self.cat = catalog.Catalog(catalog.compile_sources(catalog.sources()))
            self.index = setting_catalog.compile_index(self.cat)
        self.rows = self.index["areas"]["arcade"]["keys"]

    def test_contract(self):
        self.assertEqual(self.rows["voice"]["values"], ["hello", "bye"])
        self.assertIn("tone", self.rows["voice"]["aliases"])
        self.assertEqual(self.rows["count"]["maximum"], 5)
        self.assertEqual(self.rows["count"]["type"], "integer")
        self.assertEqual(self.rows["amount"]["type"], "number")
        self.assertEqual(self.rows["enabled"]["value_aliases"]["off"], "false")
        self.assertEqual(self.rows["title"]["type"], "string")
        self.assertNotIn("surface", self.rows["title"])
        self.assertEqual(self.rows["title"]["current"]["sources"], [
            ["json", "$HYPRBRO_CONFIG/fixture.json", "arcade.title"],
            ["deck", "$HYPRBRO_DECK", "arcade.title"]])
        for key, raw, expected in (("title", "2", '"2"'), ("enabled", "false", "false"),
                                   ("amount", "0.5", "0.5"), ("amount", "1", "1"), ("voice", "bye", '"bye"')):
            self.assertEqual(setting_catalog.argv_for(self.rows[key], "set", raw)[-1], expected)

    def test_parity(self):
        def audit(known=None):
            problems = verify.Problems()
            setting_parity.audit(problems, self.cat, self.index, self.pages, known or {})
            return "\n".join(problems)
        self.assertEqual(audit(), "")
        self.assertIn("remove resolved", audit({"old.key/reset": []}))
        self.rows["count"]["maximum"] = 100
        self.rows["voice"]["actions"]["reset"] = ["wrong"]
        self.assertIn("arcade.count/maximum", audit())
        self.assertIn("arcade.mode/reset", audit())
        self.cat.commands["arcade"]["action"] = "arcade.count"
        self.assertIn("also a setting key", audit())

    def test_duplicate(self):
        past = copy.deepcopy(self.cat)
        past.items.append(catalog._item("setting", {"key": "arcade.count"}, "arcade", "planted"))
        self.assertTrue(any("duplicate id setting:arcade.count" in e for e in verify.check(past)))


if __name__ == "__main__":
    unittest.main()
