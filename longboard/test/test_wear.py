"""Trying a wallpaper on: whatever ends it, the picture, the set, the fit and the colors are as they were."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import importlib.util
import json
from pathlib import Path
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("bench", ROOT / "longboard/test/test_tryon.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

# The shell, as far as a wallpaper goes: what it was told last, in one file.
SHELL = """#!/usr/bin/python3 -I
import fcntl, json, os, sys, time
from pathlib import Path
file = Path(os.environ["HOME"]) / "shell.json"
words = sys.argv[1:]
if words[0] == "theme":
    Path(words[words.index("-o") + 1]).write_text('{"primary": "#112233"}')
    sys.exit()
lock = open(file.with_suffix(".lock"), "w")
fcntl.flock(lock, fcntl.LOCK_EX)
said = json.loads(file.read_text()) if file.exists() else {"wallpaper": {"": ""}, "colors": "wallpaper m3-tonal-spot", "config": {}}
word, rest = words[1], words[2:]
if (slow := file.with_name("slow")).exists() and word in slow.read_text().split(): time.sleep(5)
if word == "status": print("{}")
elif word == "wallpaper-get": print(said["wallpaper"].get(rest[0] if rest else "", said["wallpaper"][""]))
elif word == "wallpaper-set":
    for name in rest[:-1] or ["", "ONE", "TWO"]: said["wallpaper"][name] = rest[-1]
elif word == "color-scheme-get": print(said["colors"])
elif word == "color-scheme-set": said["colors"] = " ".join(rest)
elif word == "config-get": print(said["config"].get(rest[0], '"crop"'))
elif word == "config-set": said["config"][rest[0]] = rest[1]
whole = file.with_suffix(".new")
whole.write_text(json.dumps(said))
whole.replace(file)
"""
SCREENS = [{"name": name, "x": at, "y": 0, "width": 1920, "height": 1080, "scale": 1, "transform": 0,
            "activeWorkspace": {"id": desk}} for name, at, desk in (("ONE", 0, 1), ("TWO", 1920, 5))]
SET, KEY, MODE, FILL = "plugin.kickflip.wallpapers", "wallpaper.deck", "wallpapers.mode", "noctalia.wallpaper_fill"


class Wear(bench.Bench):
    def setUp(self):
        text = bench.HYPRCTL
        self.addCleanup(setattr, bench, "HYPRCTL", text)
        bench.HYPRCTL = text.replace('else:\n', f'elif "monitors" in words:\n    print({json.dumps(json.dumps(SCREENS))})\nelse:\n')
        super().setUp()
        stub = self.home / "bin/shell"
        stub.write_text(SHELL)
        stub.chmod(0o755)
        self.env["HYPRBRO_NOCTALIA"] = str(stub)
        for deck in ("business", "golden-era"):      # the bench has told another shell of its Deck already
            self.bro("deck", "ride", deck)
        self.desktop.reload(self.config / "hypr/hyprbro")
        self.kickflip("")

    def kickflip(self, panels):
        """What Kickflip's own part of a ride leaves in the compositor."""
        self.desktop.ask(f'hl.config({{ ["{SET}"] = "{panels}", ["plugin.kickflip.wallpaper_fit"] = "cover" }})')
        self.settle()

    def settle(self):
        self.word = self.left()
        self.before, self.was_saved, self.was = self.desktop.values(), self.saved(), self.shell()

    def shell(self):
        said = json.loads((self.home / "shell.json").read_text())
        said["config"].setdefault("wallpaper.fill_mode", '"crop"')
        return said

    def helper(self):
        helper = bench.Helper(self.env, "wallpapers")
        said = helper.say(hello=True)
        self.assertTrue(said.get("live"), said)
        return helper

    def wear(self, helper, **values):
        said = helper.say(wear={{"picture": KEY, "mode": MODE, "fill": FILL}[k]: v for k, v in values.items()})
        self.assertTrue(said["ok"] and said["live"], said)
        return said["worn"]

    def undressed(self, how):
        for _ in range(1200):      # a minute, for a busy computer
            if self.shell() == self.was and self.left() == self.word:
                break
            time.sleep(.05)
        self.assertEqual(self.shell(), self.was, how)
        self.assertEqual(self.saved(), self.was_saved, how)
        self.back(how)
        self.assertFalse((self.state / "longboard/colors-held").exists(), how)
        self.assertEqual(self.left(), self.word, how)
        self.assertNotIn("fill_mode", json.loads(self.borrowed.read_text()) if self.borrowed.exists() else {}, how)

    def left(self):
        """The word for the next sign-in, if the shell has still to hear something."""
        file = self.state / "longboard/noctalia-pending"
        return file.read_text() if file.exists() else ""

    @property
    def borrowed(self):
        return self.state / "longboard/wallpaper-preferences-before"

    def test_every_end_gives_the_wallpaper_back(self):
        for how in ("off", "close", "kill"):
            with self.subTest(how=how):
                helper = self.helper()
                worn = self.wear(helper, picture="bros:mikes-shot")
                self.assertEqual(worn[KEY], {"saved": "deck:golden-era", "now": "bros:mikes-shot"})
                now = self.shell()
                self.assertNotEqual(now["wallpaper"], self.was["wallpaper"])
                self.assertEqual(now["colors"], "custom hyprbro-hold", "the bar keeps its colors meanwhile")
                self.assertEqual(self.saved(), self.was_saved)
                worn = self.wear(helper, picture="deck:golden-era:continuation", fill="fit")
                self.assertEqual(worn[MODE]["now"], "continuation")
                panels = self.desktop.values()[SET].split(";")
                self.assertGreater(len(panels), 1)
                shown = self.shell()
                self.assertEqual([shown["wallpaper"][name] for name in ("ONE", "TWO")], [panels[0], panels[4 % len(panels)]])
                self.assertEqual(shown["config"]["wallpaper.fill_mode"], '"fit"')
                if how == "off":
                    helper.say(off=True)
                    helper.end()
                else:
                    helper.end(how)
                self.undressed(how)

    def test_a_slow_shell_still_keeps_its_colors(self):
        (self.home / "slow").write_text("color-scheme-get color-scheme-set wallpaper-get")
        helper = self.helper()
        self.wear(helper, picture="bros:mikes-shot")
        self.assertEqual(self.shell()["colors"], "custom hyprbro-hold")
        (self.home / "slow").unlink()
        helper.end()
        self.undressed("slow")

    def test_back_to_what_was_saved(self):
        helper = self.helper()
        self.wear(helper, picture="bros:mikes-shot")
        self.assertEqual(self.wear(helper, picture="deck:golden-era"), {})
        self.undressed("picked the saved one again")
        said = helper.say(wear={KEY: "bros:no-such-picture"})
        self.assertFalse(said["ok"])
        self.undressed("nothing by that name")
        helper.end()

    def test_keep_and_undo(self):
        helper = self.helper()
        self.wear(helper, picture="bros:mikes-shot", fill="stretch")
        shown = self.shell()
        kept = helper.say(keep=True)
        self.assertTrue(kept["ok"], kept)
        now = self.shell()
        self.assertEqual(now["wallpaper"], shown["wallpaper"], "the same picture, so nothing moves")
        self.assertEqual(now["config"]["wallpaper.fill_mode"], '"stretch"')
        self.assertEqual(now["colors"], self.was["colors"], "the colors follow the picture again")
        mine = self.saved()["golden-era"]
        self.assertEqual((mine["wallpapers"]["mode"], mine["noctalia"]["wallpaper_fill"]), ("single", "stretch"))
        self.assertEqual(json.loads((self.state / "deck.json").read_text())["wallpaper"], now["wallpaper"][""])
        undone = helper.say(undo=kept["receipt"])
        self.assertTrue(undone["ok"], undone)
        helper.end()
        self.undressed("undo")

    def test_keep_a_set(self):
        helper = self.helper()
        self.wear(helper, mode="continuation")
        panels = self.desktop.values()[SET]
        kept = helper.say(keep=True)
        self.assertTrue(kept["ok"], kept)
        self.assertEqual(self.saved()["golden-era"]["wallpapers"], {"mode": "continuation"})
        self.assertEqual(self.desktop.values()[SET], "", "the trial is over; Kickflip's own part of the ride sets it")
        self.kickflip(panels)
        # One picture over a saved set: the compositor lets go of the set meanwhile.
        self.assertEqual(self.wear(helper, picture="bros:mikes-shot")[MODE], {"saved": "continuation", "now": "single"})
        self.assertEqual(self.desktop.values()[SET], "")
        helper.end("kill")
        self.undressed("a set is saved")

    def test_a_ride_goes_first(self):
        helper = self.helper()
        self.wear(helper, picture="bros:mikes-shot", fill="fit")
        self.bro("deck", "ride", "hackerman")
        self.assertTrue(helper.hear()["ended"])
        helper.end()
        now = self.shell()
        deck = json.loads((self.state / "deck.json").read_text())
        self.assertEqual(deck["name"], "hackerman")
        self.assertEqual(now["wallpaper"][""], deck["wallpaper"])
        self.assertNotIn("hyprbro-hold", now["colors"])
        self.assertEqual(now["config"]["wallpaper.fill_mode"], '"crop"')
        self.assertFalse((self.state / "longboard/colors-held").exists())


if __name__ == "__main__":
    unittest.main()
