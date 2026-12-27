"""Theme changes keep system fonts and explicit deck choices. No build or desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "longboard/lib"), str(ROOT / "studio"), str(ROOT / "fit/lib")]
from longboard import deck
import model
import theme_cache


class ThemeCacheTest(unittest.TestCase):
    def test_icon_lookup_reuses_only_unchanged_sources(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, HYPRBRO_FIT_THEME_CACHE=temp), \
                patch.object(sys, "path", [str(ROOT / "fit/icons"), *sys.path]):
            import sources
            apps = Path(temp) / "icons/hicolor/48x48/apps"
            apps.mkdir(parents=True)
            with patch.object(sources, "icon_roots", return_value=[str(Path(temp) / "icons")]):
                icon = apps / "fixture.png"
                icon.touch()
                sources.lookup({"fixture"})
                with patch.object(sources, "IconIndex", side_effect=AssertionError("rescanned")):
                    self.assertEqual(sources.lookup({"fixture"})[0]["fixture"], str(icon))
                icon.unlink()
                self.assertIsNone(sources.lookup({"fixture"})[0]["fixture"])
                self.assertIn("new", sources.lookup({"new"})[0])
                icon.touch()
                self.assertEqual(sources.lookup({"fixture"})[0]["fixture"], str(icon))

    def test_steams_icon_comes_from_its_own_folder_when_no_theme_has_one(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, HOME=temp), \
                patch.object(sys, "path", [str(ROOT / "fit/icons"), *sys.path]):
            import sources
            apps = Path(temp) / "icons/hicolor/48x48/apps"
            apps.mkdir(parents=True)
            own = Path(temp) / ".local/share/Steam/public/steam_tray.ico"
            with patch.object(sources, "icon_roots", return_value=[str(Path(temp) / "icons")]):
                def found():
                    index = sources.IconIndex(themes=["hicolor"])
                    index.idx = {name: [row for row in rows if temp in row[1]] for name, rows in index.idx.items()}
                    return index.best("steam"), index.watch
                self.assertIsNone(found()[0])
                self.assertIn(str(own), found()[1])
                own.parent.mkdir(parents=True)
                Image.new("RGBA", (256, 256), "navy").save(own)
                self.assertEqual(found()[0], str(own))
                self.assertEqual(sources.load_source(str(own))[1], "image/png")
                (apps / "steam.png").touch()
                self.assertEqual(found()[0], str(apps / "steam.png"))

    def test_reuse_requires_a_complete_theme(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, HYPRBRO_FIT_THEME_CACHE=temp):
            active = Path(temp) / "active"
            stage = Path(temp) / "stage"
            first, second = "a" * 16, "b" * 16
            for key in (first, second):
                (stage / "cursors").mkdir(parents=True)
                (stage / "cursors/default").write_text(key)
                (stage / "index.theme").write_text("test")
                (stage / ".hyprbro-fit-stamp").write_text(key)
                theme_cache.publish(str(active), stage, "cursors")
            self.assertTrue(theme_cache.restore(str(active), first, "cursors"))
            self.assertEqual((active / "cursors/default").read_text(), first)
            (Path(temp) / "cursors" / second / "cursors/default").unlink()
            self.assertFalse(theme_cache.restore(str(active), second, "cursors"))
            self.assertEqual((active / "cursors/default").read_text(), first)

    def test_a_new_app_costs_one_tile(self):
        # A new set takes what another one of the same look has, but never from a set that lost a picture.
        with tempfile.TemporaryDirectory() as temp, patch.object(sys, "path", [str(ROOT / "fit/icons"), *sys.path]):
            import build
            old, art = Path(temp) / "old", Path(temp) / "art.png"
            (old / "48x48/apps").mkdir(parents=True)
            art.write_text("art")
            for name in ("same", "changed", "terminal"):
                (old / "48x48/apps" / (name + ".png")).write_text(name)
            todo = [("same", str(art), None), ("changed", str(art), None), ("new", str(art), None)]
            made = {"same": [build._made_from(str(art), None), {"tile": 1}], "changed": ["other", {}]}
            (old / build.PICTURES).write_text(json.dumps({"look": "a", "apps": made}))
            (old / ".hyprbro-fit-files").write_text(json.dumps(theme_cache._inventory(old)))
            self.assertEqual(build._reuse(temp + "/b", [str(old)], "b", todo), ({}, False))
            self.assertEqual(build._reuse(temp + "/a", [str(old)], "a", todo), ({"same": {"tile": 1}}, True))
            self.assertEqual({p.name for p in Path(temp, "a").rglob("*.png")}, {"same.png", "terminal.png"})
            (old / "48x48/apps/terminal.png").unlink()
            self.assertEqual(build._reuse(temp + "/c", [str(old)], "a", todo), ({}, False))

    def test_builder_changes_retire_cached_themes(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, HYPRBRO_FIT_THEME_CACHE=temp):
            active, stage = Path(temp) / "active", Path(temp) / "stage"
            first, second = "c" * 16, "d" * 16
            for key in (first, second):
                (stage / "cursors").mkdir(parents=True)
                (stage / "cursors/default").write_text(key)
                (stage / "index.theme").write_text("test")
                (stage / ".hyprbro-fit-stamp").write_text(key)
                theme_cache.publish(str(active), stage, "cursors")
            # As if an update changed Fit's drawing code after this theme was parked.
            (Path(temp) / "cursors" / first / ".hyprbro-fit-source").write_text("0" * 16)
            self.assertFalse(theme_cache.restore(str(active), first, "cursors"))
            self.assertEqual((active / "cursors/default").read_text(), second)

    def test_pointers_stay_small_and_only_fits_own_are_touched(self):
        with patch.object(sys, "path", [str(ROOT / "fit/cursors"), *sys.path]):
            import looks
            import make
            import naming
            import tidy
        self.assertEqual(naming.sizes_for(48, [1.5]), (48, [48, 72], [96]))
        self.assertEqual(naming.sizes_for(48, [1]), (48, [48], [72, 96]))
        with tempfile.TemporaryDirectory() as temp:
            home, icons, cache = (Path(temp) / n for n in ("", "icons", "cache"))
            env = dict(HOME=temp, HYPRBRO_STATE=temp + "/state", HYPRBRO_FIT_THEME_CACHE=str(cache),
                       XDG_CONFIG_HOME=temp + "/config")
            deck = {"palette": dict(rainbow=[], bg="", fg="", accent="", accent2=""), "cursor": {"look": "ice"}}

            def draw(look, scale=None, stamp=None, variant="full"):
                d = dict(deck, cursor={"look": look})
                t = looks.target(d, variant)
                record = make.record_of(d, t, variant)
                if scale:
                    record.update(naming.sizes_for(48, [scale])._asdict())
                stage = home / "stage"
                (stage / "hyprcursors").mkdir(parents=True)
                with zipfile.ZipFile(stage / "hyprcursors/default.hlc", "w") as z:
                    sizes, png = record["moving"] + record["first"], io.BytesIO()
                    z.writestr("meta.hl", "".join("# xcursor %d 3 4\ndefine_size = %d, %d.png\n" % (s, s, s) for s in sizes)
                               + "define_override = left_ptr\n")
                    Image.frombytes("RGBA", (48, 48), os.urandom(48 * 48 * 4)).save(png, "PNG")
                    for s in sizes:
                        z.writestr("%d.png" % s, png.getvalue())
                (stage / "manifest.hl").write_text("")
                (stage / "index.theme").write_text("")
                (stage / ".hyprbro-fit-theme").write_text(json.dumps(record))
                (stage / ".hyprbro-fit-stamp").write_text(stamp or naming.stamp(record))
                theme_cache.publish(str(icons / t["theme"]), stage, "cursors")
                return icons / t["theme"]
            with patch.dict(os.environ, env), patch.object(tidy, "wanted", lambda: {
                    t["theme"]: {naming.stamp(r): r} for look in ("ice", "pink") for d in [dict(deck, cursor={"look": look})]
                    for t in [looks.target(d, "full")] for r in [make.record_of(d, t, "full")]}):
                icons.mkdir()
                (home / "state/fit").mkdir(parents=True)
                (home / "state/deck.json").write_text(json.dumps(deck))
                (home / ".icons/default").mkdir(parents=True)
                (home / ".icons/default/index.theme").write_text("[Icon Theme]\nInherits=HyprBro-Ice\n")
                ice, pink, neon, old = draw("ice"), draw("pink"), draw("neon"), draw("chrome", stamp="0" * 16)
                (old / ".hyprbro-fit-source").write_text("an earlier release")
                (cache / "cursors" / ("e" * 16)).mkdir(parents=True)   # parked by an earlier release
                mine = icons / "HyprBro-Phosphor"   # a name of ours, but someone made it
                (mine / "hyprcursors").mkdir(parents=True)
                self.assertEqual(tidy.main([str(icons)]), 0)
                self.assertTrue(naming.usable(ice) and naming.usable(pink))
                self.assertFalse(naming.usable(neon) or naming.usable(old))
                # Apps that read XCursor files find the pointer in use, and only that one.
                kept = icons / naming.X11_THEME / "cursors"
                self.assertEqual(kept.joinpath("left_ptr").read_bytes()[:16], b"Xcur" + struct.pack("<3I", 16, 0x10000, 3))
                self.assertEqual([p.parent.name for p in icons.glob("*/cursors")], [naming.X11_THEME])
                with patch.object(tidy.x11, "write", side_effect=AssertionError("copied twice")):
                    self.assertFalse(tidy.x11.sync(icons))
                original = kept.joinpath("default").read_bytes()
                kept.joinpath("default").unlink()
                self.assertTrue(tidy.x11.sync(icons), "a stamp alone cannot stand in for a missing pointer")
                self.assertEqual(kept.joinpath("default").read_bytes(), original)
                # Another ride can win while the X11 copy is being drawn. Do not publish a mixed set.
                with patch.object(tidy.x11, "in_use", side_effect=["HyprBro-Pink", "HyprBro-Ice"]):
                    self.assertFalse(tidy.x11.sync(icons))
                self.assertEqual(kept.joinpath("default").read_bytes(), original)
                self.assertEqual(len(theme_cache.parked("cursors")), 1)
                with patch.object(tidy, "BUDGET", 100_000):
                    self.assertEqual(tidy.main([str(icons), "--all"]), 0)
                self.assertTrue(naming.usable(ice) and mine.is_dir())
                self.assertFalse(naming.usable(pink))
                self.assertEqual(theme_cache.parked("cursors"), [])
                # Drawn before another screen was plugged in: shown again at once, not replaced by a still one.
                draw("ice", scale=2)
                theme_cache.settle("cursors", lambda folder: False)
                self.assertEqual(make.have(str(icons), deck, looks.target(deck, "full"), "full"), ["stale HyprBro-Ice", "later"])
                # A second Deck uses the same name and sizes with different art. Never point at the old colors.
                other = dict(deck, palette=dict(deck["palette"], bg="#123456"))
                target = looks.target(other, "full")
                self.assertEqual(make.have(str(icons), other, target, "full", allow_stale=False), ["later"])
                deck["palette"]["bg"] = "#123456"
                still = draw("ice", variant="still")
                with patch.dict(os.environ, XDG_DATA_HOME=temp), patch.object(sys, "path", [str(ROOT / "fit/toolkit"), *sys.path]):
                    import fitapply
                    self.assertEqual(fitapply.installed_theme(other, "full-send"), still.name)
                (still / "hyprcursors/default.hlc").unlink()
                self.assertEqual(make.have(str(icons), other, looks.target(other, "still"), "still"), ["later"])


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
        chosen = {"font_ui": "Inter 13", "font_mono": "JetBrains Mono 14", "font_ui_size": 13, "font_mono_size": 14}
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

    def test_bigger_and_smaller_text_step_from_the_size_in_use(self):
        def say(word):  # bro names the Deck in use before it runs a part of BrOS
            os.environ["HYPRBRO_DECK"] = str(self.home / ".local/state/hyprbro/deck.json")
            run = subprocess.run([sys.executable, "-B", ROOT / "fit/customize/appearance.py", "set", "fit.font_ui_size", word],
                                 text=True, timeout=30, capture_output=True)
            self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
        say("smaller")
        self.check_fonts({"font_ui_size": 9})
        self.lb("set", "fit.font_ui_size", "20", "--all", "--no-apply")
        self.lb("ride", "golden-era", "--no-hooks")
        say("bigger")
        self.check_fonts({"font_ui_size": 22})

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
        self.assertEqual(count, 23)


if __name__ == "__main__":
    unittest.main()
