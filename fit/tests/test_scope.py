"""Theme changes keep system fonts and explicit deck choices. No build or desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "longboard/lib"), str(ROOT / "studio")]
from longboard import deck
import model


class ScopeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, dict(HOME=str(self.home), PATH="/usr/bin:/bin",
                                         HYPRBRO_NO_LIVE="1", HYPRBRO_ROOT=str(ROOT)), clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.old = {"font_ui": "Older 23", "font_mono": "Older 24", "font_ui_size": 23,
                    "font_mono_size": 24, "gtk": "Adwaita", "icons": "Breeze", "icon_style": "candy"}
        self.layer = {"fit": self.old, "cursor": {"look": "pink", "animation": "still", "size": 64}}
        deck.write_overrides({"version": 1, "all": {}, "decks": {"golden-era": self.layer}})
        self.lb("ride", "golden-era", "--no-hooks")

    def lb(self, *args):
        run = subprocess.run([ROOT / "longboard/bin/bro-longboard", *args], text=True,
                             timeout=15, capture_output=True)
        self.assertEqual(run.returncode, 0, (args, run.stdout, run.stderr))
        return run

    def check_fonts(self, expected):
        for name in ("golden-era", "vaporwave"):
            effective = deck.resolve(name)
            for field, wanted in expected.items():
                self.assertEqual(effective["fit"][field], wanted, (name, field))
        self.assertEqual(deck.read_overrides()["decks"]["golden-era"], self.layer)

    def test_system_fonts_and_reset(self):
        defaults = {"font_ui": "Inter 11", "font_mono": "JetBrainsMono Nerd Font 11",
                    "font_ui_size": 11, "font_mono_size": 11}
        self.check_fonts(defaults)
        chosen = {"font_ui": "Inter 13", "font_mono": "Mono 14", "font_ui_size": 13, "font_mono_size": 14}
        for key, value in chosen.items():
            saved = self.lb("set", f"fit.{key}", json.dumps(value), "--all", "--no-apply")
            self.assertIn("inactive", saved.stdout)
        self.check_fonts(chosen)
        self.assertIn("every deck", self.lb("get", "fit.font_ui").stderr)
        for key in chosen:
            self.lb("unset", f"fit.{key}", "--all", "--no-apply")
        self.assertIn("system default", self.lb("get", "fit.font_ui").stderr)
        self.check_fonts(defaults)

    def test_combined_font_spec_and_reset(self):
        self.lb("set", "fit.font_ui", "Inter 13", "--all", "--no-apply")
        self.check_fonts({"font_ui": "Inter 13", "font_ui_size": 13})
        self.lb("set", "fit.font_ui_size", "15", "--all", "--no-apply")
        self.check_fonts({"font_ui_size": 15})
        self.lb("unset", "fit.font_ui_size", "--all", "--no-apply")
        self.check_fonts({"font_ui_size": 13})
        self.lb("unset", "fit.font_ui", "--all", "--no-apply")
        self.check_fonts({"font_ui": "Inter 11", "font_ui_size": 11})

    def test_appearance_and_cursor(self):
        for field, choice in (("gtk", "HyprBro"), ("icons", "HyprBro"), ("icon_style", "glass")):
            key = f"fit.{field}"
            self.lb("set", key, choice, "--all", "--no-apply")
            self.assertEqual(self.lb("get", key).stdout.strip(), choice)
            self.lb("unset", key, "--all", "--no-apply")
            self.assertEqual(self.lb("get", key).stdout.strip(), self.old[field])
        self.assertEqual(deck.resolve("vaporwave")["fit"]["icon_style"], "candy")
        for key, value in (("look", "ice"), ("animation", "full"), ("size", "72")):
            saved = self.lb("set", f"cursor.{key}", value, "--all", "--no-apply")
            self.assertIn("wins", saved.stdout)
            self.assertIn("hidden", self.lb("get", f"cursor.{key}").stderr)
            self.assertEqual(deck.resolve("golden-era")["cursor"][key], self.layer["cursor"][key])
        self.assertEqual(deck.read_overrides()["decks"]["golden-era"], self.layer)

    def test_follow_sentence_drops_only_the_current_deck_override(self):
        self.lb("set", "cursor.look", "chrome", "--all", "--no-apply")
        result = subprocess.run([ROOT / "bin/bro", "let", "golden", "era", "follow", "my", "cursor", "look"],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = deck.read_overrides()
        self.assertNotIn("look", saved["decks"]["golden-era"]["cursor"])
        self.assertEqual(saved["decks"]["golden-era"]["cursor"]["size"], 64)
        self.assertEqual(saved["all"]["cursor"]["look"], "chrome")

    def test_studio_undo_uses_the_shared_layer(self):
        page = json.loads((ROOT / "fit/customize/fit.json").read_text())
        opt = next(o for o in model.options(page) if o["key"] == "look")
        for expected in (None, "ice"):
            if expected:
                self.lb("set", "cursor.look", expected, "--all", "--no-apply")
            panel = model.Catalog()
            panel.deck = deck.resolve("golden-era")
            panel.overrides = deck.read_overrides()
            result = panel.presented_value(page, opt, {})
            self.assertEqual(result["current"], "pink")
            self.assertEqual(result.get("undo_value"), expected)
            self.assertEqual(result["source"], "local" if expected else "default")
            self.assertEqual(result["inherited_default"], not expected)
            self.assertIn("Golden Era", result["notice"])
            self.assertEqual(opt["scope"], "all-decks")

    def test_personal_page_argv(self):
        rows = json.loads((ROOT / "lingo/catalog/setting-index.json").read_text())["areas"]
        from lingo import setting_catalog, setting_pages
        count = 0
        for name in ("fit", "appearance"):
            page = json.loads((ROOT / f"fit/customize/{name}.json").read_text())
            for opt in setting_pages.controls(page):
                count += 1
                key = setting_pages.full_key(page, opt)
                area = "cursor" if key.startswith("cursor.") else "style"
                row = next(r for r in rows[area]["keys"].values() if r["full_key"] == key)
                value = opt["default"]
                raw = json.dumps(value) if not isinstance(value, str) else value
                setter = opt.get("set", page["store"]["set"])
                argv = model.substitute(setter, opt["key"], value)[1:]
                self.assertEqual(setting_catalog.argv_for(row, "set", raw), argv, key)
                reset = model.substitute(model.unset_template(page, opt), opt["key"], None)[1:]
                self.assertEqual(setting_catalog.argv_for(row, "reset"), reset, key)
        self.assertEqual(count, 21)


if __name__ == "__main__":
    unittest.main()
