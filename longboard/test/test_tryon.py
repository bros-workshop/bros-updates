"""Trying window settings on: whatever ends it, the desktop is as it was, and only Keep saves."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import select
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
HYPRCTL = """#!/usr/bin/python3 -I
import os, socket, sys
words = sys.argv[1:]
if "eval" in words:
    with socket.socket(socket.AF_UNIX) as sock:
        sock.connect(os.environ["XDG_RUNTIME_DIR"] + "/hypr/test/.socket.sock")
        sock.sendall(b"/eval " + words[words.index("eval") + 1].encode())
        print(sock.makefile().read())
else:
    print("ok")
"""


class Desktop:
    """The compositor's two sockets, with desktop.lua behind them and its clock running."""
    def __init__(self, folder):
        folder.mkdir(parents=True)
        self.lock, self.hearing, self.lua, self.open = threading.RLock(), [], None, True
        self.start()
        self.calls, self.events = socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX)
        for sock, name, serve in (self.calls, ".socket.sock", self.answer), (self.events, ".socket2.sock", self.hearing.append):
            sock.bind(str(folder / name))
            sock.listen()
            threading.Thread(target=self.listen, args=(sock, serve), daemon=True).start()
        threading.Thread(target=self.clock, daemon=True).start()

    def start(self):
        self.lua = subprocess.Popen(["lua", Path(__file__).with_name("desktop.lua")], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def listen(self, sock, serve):
        while True:
            try:
                serve(sock.accept()[0])
            except OSError:
                return

    def answer(self, sock):
        with sock:
            asked = sock.recv(1 << 20).decode()
            if asked == "j/animations":
                plain = {"enabled": True, "speed": 1, "bezier": "default", "style": ""}
                reply = json.dumps([[plain | {"name": "global", "overridden": True}, plain | {"name": "windows", "overridden": False}]])
            else:
                reply = self.ask(asked.removeprefix("/eval "))
            sock.sendall(reply.encode())

    def ask(self, code):
        with self.lock:
            text = code.encode()
            self.lua.stdin.write(b"%d\n%s" % (len(text), text))
            self.lua.stdin.flush()
            said, events = [self.lua.stdout.read(int(self.lua.stdout.readline())).decode() for _ in range(2)]
            for line in filter(None, events.split("\n")):
                self.tell(line)
            return said

    def tell(self, event):
        for sock in self.hearing:
            try:
                sock.sendall(event.encode() + b"\n")
            except OSError:
                pass

    def clock(self):
        while True:
            with self.lock:
                if not self.open:
                    return
                self.ask("tick()")
            time.sleep(0.02)

    def values(self):
        # Kickflip's `profile` is a sentence about the last save, for its status page.
        return dict(line.split("\t") for line in self.ask("return dump()").splitlines() if "kickflip.profile" not in line)

    def reload(self, folder):
        """The saved files are read again, in a new Lua state."""
        with self.lock:
            self.stop()
            self.start()
            for file in sorted(folder.glob("*.lua")):
                said = self.ask(f'dofile("{file}")')
                assert said == "ok", said
        self.tell("configreloaded>>")

    def stop(self):
        self.lua.stdin.close()
        self.lua.wait(5)
        self.lua.stdout.close()

    def close(self):
        with self.lock:
            self.open = False
            self.stop()
            self.ask = lambda code: "error: gone"
        for sock in (self.calls, self.events, *self.hearing):
            sock.close()


class Helper:
    """Studio's end of the line."""
    def __init__(self, env, page="windows"):
        self.process = subprocess.Popen([sys.executable, "-I", str(ROOT / "longboard/customize/try-on.py"), page],
                                        env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def say(self, **line):
        self.process.stdin.write(json.dumps(line) + "\n")
        self.process.stdin.flush()
        return self.hear()

    def hear(self):
        # Only for a helper that never answers, so a busy computer gets its time.
        if not select.select([self.process.stdout], [], [], 120)[0]:
            raise AssertionError("no answer")
        return json.loads(self.process.stdout.readline())

    def end(self, how="close"):
        if how == "kill":
            self.process.kill()
        self.process.stdin.close()
        self.process.wait(10)
        self.process.stdout.close()


class Bench(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory(dir=Path.home())))
        run = Path(self.enterContext(TemporaryDirectory(prefix="t", dir="/tmp")))
        self.state, self.config = self.home / ".local/state/hyprbro", self.home / ".config"
        (self.state / "installed").mkdir(parents=True)
        for part in ("core", "longboard", "send"):
            (self.state / "installed" / part).write_text("time=test\n")
        stubs = self.home / "bin"
        stubs.mkdir()
        for name, text in {"hyprctl": HYPRCTL, "noctalia": "#!/bin/sh\necho '{}'\n", "systemctl": "#!/bin/sh\nexit 1\n"}.items():
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        self.env = {
            # The slow end of a Deck change would go on after the test.
            "HYPRBRO_RIDE_SYNC": "1",
            "HOME": str(self.home), "PATH": f"{stubs}:/usr/bin", "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": str(run), "HYPRBRO_TEST": "1",
            "XDG_CONFIG_HOME": str(self.config), "XDG_STATE_HOME": str(self.home / ".local/state"), "XDG_DATA_HOME": str(self.home / "data"),
            "XDG_CACHE_HOME": str(self.home / "cache"), "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_HYPR_SIG": "test", "HYPRLAND_INSTANCE_SIGNATURE": "test"}
        self.desktop = Desktop(run / "hypr/test")
        self.addCleanup(self.desktop.close)
        self.bro("deck", "ride", "golden-era")
        self.desktop.reload(self.config / "hypr/hyprbro")
        self.before, self.was_saved = self.desktop.values(), self.saved()
        self.assertIn("decoration.rounding", self.before)

    def bro(self, *words):
        done = subprocess.run([ROOT / "bin/bro", *words], env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def saved(self):
        file = self.config / "hyprbro/deck-overrides.json"
        return json.loads(file.read_text())["decks"] if file.exists() else {}

    def back(self, how, to=None):
        for _ in range(150):
            if self.desktop.values() == (to or self.before) and self.desktop.ask("return tostring(BrosTrial and next(BrosTrial.saved))") == "nil":
                break
            time.sleep(0.02)
        now, to = self.desktop.values(), to or self.before
        self.assertEqual({k: (to.get(k), now.get(k)) for k in now.keys() | to if now.get(k) != to.get(k)}, {}, how)


class TryOn(Bench):
    OUTFIT = {"_resolved.looks.borders": "hellfire", "_resolved.looks.glass": "clear", "window.rounding": 33}

    def dress(self, helper, outfit=OUTFIT):
        self.assertTrue(helper.say(hello=True)["live"])
        said = helper.say(wear=outfit)
        self.assertTrue(said["ok"], said)
        self.assertEqual(self.saved(), self.was_saved)
        now = self.desktop.values()
        self.assertNotEqual(now, self.before)
        return now

    def test_every_end_gives_the_desktop_back(self):
        for how in ("off", "close", "kill"):
            with self.subTest(how=how):
                helper = Helper(self.env)
                self.assertEqual(self.dress(helper)["decoration.rounding"], "33")
                if how == "off":
                    helper.say(off=True)
                else:
                    helper.end(how)
                self.back(how)
                if how == "off":
                    helper.end()
                self.assertEqual(self.saved(), self.was_saved)

    def test_something_else_goes_first(self):
        helper = Helper(self.env)
        self.dress(helper)
        self.desktop.ask("hl.config({ decoration = { rounding = 3 } })")
        self.assertTrue(helper.hear()["ended"])
        theirs = self.before | {"decoration.rounding": "3"}
        self.back("only the other change stays", theirs)
        # The page goes on from there.
        self.assertTrue(helper.say(wear={"window.rounding": 20})["ok"])
        helper.end("kill")
        self.back("and the next trial ends there too", theirs)

    def test_a_change_of_something_else_passes(self):
        helper = Helper(self.env)
        self.dress(helper)
        self.assertTrue(helper.say(wear={"window.rounding": None})["ok"])
        worn = self.desktop.values()
        self.assertEqual(worn["decoration.rounding"], self.before["decoration.rounding"], "one thing taken off")
        self.assertNotEqual(worn, self.before)
        self.assertEqual(self.desktop.ask("hl.config({ cursor = { zoom_factor = 2 } })"), "ok")
        self.assertEqual(self.desktop.values(), worn | {"cursor.zoom_factor": "2"})
        helper.end()
        self.back("only the trial went", self.before | {"cursor.zoom_factor": "2"})

    def test_the_gray_deck_wears_and_keeps_a_look(self):
        self.bro("deck", "ride", "business")
        self.desktop.reload(self.config / "hypr/hyprbro")
        self.before = self.desktop.values()
        helper = Helper(self.env)
        self.assertTrue(helper.say(hello=True)["live"])
        said = helper.say(wear={"_resolved.looks.glass": "clear"})
        self.assertTrue(said["ok"], said)
        self.assertEqual(self.saved(), {})
        worn = self.desktop.values()
        self.assertNotEqual(worn, self.before)
        kept = helper.say(keep=True)
        self.assertTrue(kept["ok"], kept)
        self.assertIn("window", self.saved()["business"])
        self.desktop.reload(self.config / "hypr/hyprbro")
        self.back("saved is what was tried", worn)
        helper.end()

    def test_a_named_desktop_and_one_that_is_gone(self):
        helper = Helper(self.env)
        self.dress(helper)
        for desk, name in (("1", "1"), ("desktop", "name:desktop")):
            with self.subTest(desk=desk):
                self.desktop.ask(f'hl.dispatch(hl.dsp.focus({{ workspace = "{name}" }}))')
                self.assertEqual(self.desktop.ask(
                    'BrosTrial.show({ pid = 7, title = "BrOS Studio", samples = { front = { 1, 2, 30, 40, "sample" } } }) return sample_rule'),
                    name + " silent", "the samples open where Studio is")
                self.assertEqual(self.desktop.ask("BrosTrial.turn() return where()"), "2", "the turn goes to the next desktop")
                for _ in range(100):
                    if self.desktop.ask("return where()") != "2":
                        break
                    time.sleep(0.02)
                self.assertEqual(self.desktop.ask("return where()"), desk, "and comes back, though this one was empty meanwhile")
        helper.end()
        self.back("closed")

    def test_the_settings_are_read_again(self):
        helper = Helper(self.env)
        self.dress(helper)
        self.desktop.reload(self.config / "hypr/hyprbro")
        self.assertTrue(helper.hear()["ended"])
        self.back("reload")
        self.assertTrue(helper.say(wear=self.OUTFIT)["ok"])
        helper.end("kill")
        self.back("killed after a reload")
        self.assertEqual(self.saved(), self.was_saved)

    def test_keep_and_undo(self):
        helper = Helper(self.env)
        worn = self.dress(helper)
        kept = helper.say(keep=True)
        self.assertTrue(kept["ok"], kept)
        self.back("what was worn stays", worn)
        self.assertEqual(self.saved()["golden-era"]["window"]["rounding"], 33)
        self.desktop.reload(self.config / "hypr/hyprbro")
        self.back("saved is what was tried", worn)
        self.assertTrue(helper.say(undo=kept["receipt"])["ok"])
        self.back("undo")
        self.assertEqual(self.saved(), self.was_saved)
        helper.end()

    def test_a_trial_of_effects_is_what_saving_them_gives(self):
        # A trial and the part's own hook work the values out separately. They must agree, or Keep would change the look.
        for part, outfit in (("drip", {"close_pool": ["shatter"], "shatter_force": "violent", "fire_colors": ["#ff0000", "#00ff00"]}),
                                    ("kickflip", {"backdrop": "rain", "settle": "pop", "holo": 1.1})):
            with self.subTest(part=part):
                (self.state / "installed" / part).write_text("time=test\n")
                library = self.home / f".local/lib/hyprbro/{part}"
                library.mkdir(parents=True)
                (library / "current").write_text("module.so\n")
                (library / "module.so").touch()
                install = ["bash", ROOT / part / "hooks/install", "--fragment"]
                subprocess.run(install, env=self.env, check=True, capture_output=True)
                self.desktop.reload(self.config / "hypr/hyprbro")
                self.before = self.desktop.values()
                helper = Helper(self.env, part)
                worn = self.dress(helper, outfit)
                self.assertTrue(helper.say(keep=True)["ok"])
                subprocess.run(install, env=self.env, check=True, capture_output=True)
                self.desktop.reload(self.config / "hypr/hyprbro")
                self.back("saved is what was tried", worn)
                self.assertIn(part, self.saved()["golden-era"])
                helper.end()
                self.was_saved = self.saved()


if __name__ == "__main__":
    unittest.main()
