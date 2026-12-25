"""Trying mouse settings on: whatever ends it, the saved look is back, and Keep saves the whole outfit in one step."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import select
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

FLUID = Path(__file__).resolve().parents[1]
MOUSE = [sys.executable, "-I", str(FLUID / "lib/mouse.py")]
PLASMA = [sys.executable, "-I", str(FLUID / "lib/plasma.py")]


class Wearer:
    """Studio's end of the line."""
    def __init__(self, env, *page):
        self.process = subprocess.Popen([*MOUSE, "wear", *page], env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def say(self, **line):
        self.process.stdin.write(json.dumps(line) + "\n")
        self.process.stdin.flush()
        return self.hear()

    def hear(self):
        if not select.select([self.process.stdout], [], [], 5)[0]:
            raise AssertionError("no answer")
        return json.loads(self.process.stdout.readline())

    def close(self):
        self.process.stdin.close()
        self.process.wait(5)
        self.process.stdout.close()

    def kill(self):
        self.process.kill()
        self.process.wait(5)
        self.process.stdin.close()
        self.process.stdout.close()


class TryOn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        built = cls.enterClassContext(TemporaryDirectory())
        cls.program = os.path.join(built, "tryon")
        subprocess.run(["cc", "-O1", "-Wall", "-Wextra", "-o", cls.program, FLUID / "test/tryon.c"], check=True)

    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory(dir=Path.home())))
        run = Path(self.enterContext(TemporaryDirectory(prefix="t", dir="/tmp")))
        stubs = self.home / "bin"
        stubs.mkdir()
        self.env = {
            "HOME": str(self.home), "PATH": f"{stubs}:/usr/bin", "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": str(run),
            "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_STATE_HOME": str(self.home / ".local/state"),
            "HYPRBRO_LIB": str(self.home / ".local/lib/hyprbro"), "HYPRBRO_STATE": str(self.home / ".local/state/hyprbro"),
            "HYPRBRO_DECK": str(self.home / "deck.json"), "HYPRBRO_HYPR_SIG": "test",
            "HYPRLAND_INSTANCE_SIGNATURE": "test",
        }
        self.config = self.home / ".config/cursor-fluid"
        self.config.mkdir(parents=True)
        (self.config / "config").write_text("# yours\n")
        binary = Path(self.env["HYPRBRO_LIB"]) / "fluid/cursor-fluid"
        binary.parent.mkdir(parents=True)
        # What `bro mouse` looks for in a build before it sends SIGHUP or saves an effect.
        binary.write_bytes(b"cursor-fluid: config reloaded\0cursor-fluid: effect '\0")
        self.ride("golden-era")
        self.drawn = self.home / "drawn"
        self.fluid = subprocess.Popen([self.program, self.drawn], env=self.env)
        self.addCleanup(self.stop)
        (stubs / "systemctl").write_text(
            f"#!/bin/sh\ncase \"$*\" in *show*) printf 'ActiveState=active\\nMainPID={self.fluid.pid}\\n';; esac\n")
        (stubs / "systemctl").chmod(0o755)
        self.until(self.drawn.exists, "it never started")

    def stop(self):
        self.fluid.kill()
        self.fluid.wait()

    def until(self, there, why):
        for _ in range(200):
            if there():
                return
            time.sleep(0.01)
        self.fail(why)

    def bro(self, *words, tool=MOUSE):
        subprocess.run([*tool, *words], env=self.env, check=True, capture_output=True, text=True)

    def ride(self, name):
        deck = FLUID.parent / "longboard/decks" / name / "deck.json"
        Path(self.env["HYPRBRO_DECK"]).write_text(deck.read_text())

    def saved(self):
        """Every settings file with a pick in it, as bytes. plasma.json is a copy made for reading."""
        folders = self.config, Path(self.env["HYPRBRO_STATE"]) / "fluid"
        return {str(p): p.read_bytes() for f in folders for p in sorted(f.glob("*"))
                if p.is_file() and p.name not in ("mouse.epochs", "plasma.json") and p.suffix != ".lock"
                and (p.name != "mouse.json" or any(json.loads(p.read_bytes()).values()))}

    def shows(self, effect):
        want = f"effect = {effect}" if effect else None
        lines = [l for l in self.drawn.read_text().splitlines() if l.startswith("effect =")]
        return (lines[-1:] == [want]) if want else not lines

    def assert_shows(self, effect):
        self.until(lambda: self.shows(effect), f"expected {effect}: {self.drawn.read_text()}")

    def trying(self, **more):
        wearer = Wearer(self.env)
        self.assertTrue(wearer.say(hello=True)["live"])
        reply = wearer.say(wear={"effect": "sakura", "sakura.amount": 0.9} | more)
        self.assertTrue(reply["ok"] and reply["live"], reply)
        self.assertIn("effect", reply["worn"])
        self.assert_shows("sakura")
        return wearer

    def test_whatever_ends_it_the_saved_look_is_back(self):
        self.bro("set", "effect", "hellfire")
        self.assert_shows("hellfire")
        before = self.saved()
        for end in (lambda w: w.say(off=True), Wearer.close, Wearer.kill):
            wearer = self.trying()
            self.assertEqual(self.saved(), before, "nothing about a trial is written down")
            end(wearer)
            self.assert_shows("hellfire")
            self.assertEqual(self.saved(), before)
            if wearer.process.poll() is None:
                wearer.close()

    def test_a_setting_never_made_stays_unmade(self):
        before = self.saved()
        wearer = self.trying(**{"fluid.swirl": 20})
        wearer.kill()
        self.assert_shows(None)
        self.assertEqual(self.saved(), before)

    def test_a_deck_change_or_a_save_elsewhere_ends_it(self):
        self.bro("set", "effect", "hellfire")
        for change, shown in ((lambda: self.bro("set", "effect", "zalgo"), "zalgo"),
                              (lambda: self.bro("reset", "effect"), None),
                              (lambda: (self.ride("hackerman"), self.bro("deck-sync")), "hackerman"),
                              # Saving what is saved already changes no file, and still ends it.
                              (lambda: self.bro("set", "effect", "hackerman"), "hackerman")):
            wearer = self.trying()
            change()
            self.assertEqual(wearer.hear(), {"ended": True})
            self.assert_shows(shown)
            self.assertEqual(wearer.say(off=True)["worn"], {})
            wearer.close()

    def test_a_power_saving_change_goes_under_it(self):
        wearer = self.trying()
        os.kill(self.fluid.pid, signal.SIGHUP)
        time.sleep(0.1)
        self.assertTrue(self.shows("sakura"))
        wearer.close()

    def test_keep_saves_the_whole_outfit_and_undo_takes_it_back(self):
        self.bro("set", "hellfire.embers", "9")
        before = self.saved()
        wearer = self.trying(**{"fluid.look": "neon", "adhd.shift": 7})
        reply = wearer.say(keep=True)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(reply["worn"], {})
        kept = self.saved()
        self.assert_shows("sakura")
        state = json.loads(next(v for k, v in kept.items() if k.endswith("mouse.json")))
        self.assertEqual(state["effect"], "sakura")
        self.assertEqual(state["params"]["sakura"], {"amount": 0.9})
        self.assertEqual(state["params"]["adhd"], {"shift": 7})
        self.assertEqual(state["params"]["hellfire"], {"embers": 9})
        self.assertIn(b"look = neon", next(v for k, v in kept.items() if k.endswith("config.look")))
        self.assertTrue(wearer.say(undo=reply["receipt"])["ok"])
        self.assertEqual(self.saved(), before)
        self.assert_shows(None)
        wearer.close()

    def test_keep_never_overwrites_what_changed_meanwhile(self):
        wearer = self.trying()
        self.bro("set", "effect", "zalgo")
        after = self.saved()
        self.assertEqual(wearer.hear(), {"ended": True})
        self.assertEqual(wearer.say(keep=True)["worn"], {})
        self.assertEqual(self.saved(), after)
        wearer.close()

    def test_the_saved_value_again_is_not_a_change(self):
        self.bro("set", "effect", "hellfire")
        wearer = self.trying()
        reply = wearer.say(wear={"effect": "hellfire", "sakura.amount": None})
        self.assertEqual(reply["worn"], {})
        self.assert_shows("hellfire")
        wearer.close()

    def test_a_bad_value_leaves_the_rest_on(self):
        wearer = self.trying()
        reply = wearer.say(wear={"sakura.amount": "lots"})
        self.assertFalse(reply["ok"])
        self.assertTrue(reply["error"])
        self.assertEqual(reply["worn"]["sakura.amount"]["now"], 0.9)
        wearer.close()

    def test_the_plasma_page_uses_its_own_names(self):
        self.bro("set", "effect", "plasma")
        before = self.saved()
        wearer = Wearer(self.env, "plasma")
        self.assertTrue(wearer.say(hello=True)["live"])
        reply = wearer.say(wear={"look": "silk", "swirl": 12})
        self.assertEqual((reply["picked"], reply["worn"]["swirl"]["now"]), (["look", "swirl"], 12), reply)
        self.assertEqual(self.saved(), before)
        receipt = wearer.say(keep=True)["receipt"]
        self.assertNotEqual(self.saved(), before)
        wearer.say(undo=receipt)
        self.assertEqual(self.saved(), before)
        self.bro("set", "effect", "sakura")
        self.assertFalse(wearer.say(wear={"swirl": 13})["live"])
        self.assertFalse(wearer.say(hello=True)["live"])
        wearer.close()

    def test_without_the_effects_program_there_is_nothing_to_try(self):
        self.stop()
        wearer = Wearer(self.env)
        reply = wearer.say(hello=True)
        self.assertFalse(reply["live"])
        self.assertTrue(reply["why"])
        wearer.close()


if __name__ == "__main__":
    unittest.main()
