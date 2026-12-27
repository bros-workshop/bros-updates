"""Trying the pointer on: the real helper and the real drawing, told to a stand-in compositor that keeps what it hears."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]


class TryOn(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = self.home = Path(temp.name)
        # The private HOME may be too deep for a Unix socket. Use the guard's short runtime for IPC.
        runtime = tempfile.TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"])
        self.addCleanup(runtime.cleanup)
        sockdir = Path(runtime.name) / "hypr/stand-in"
        self.icons = home / ".local/share/icons"
        self.state = home / ".local/state/hyprbro"
        self.saved = home / ".config/hyprbro/deck-overrides.json"
        for folder in (self.icons, self.state, self.saved.parent, sockdir, home / "bin"):
            folder.mkdir(parents=True)
        for name in ("hyprctl", "gsettings", "systemctl", "notify-send"):
            (home / "bin" / name).write_text("#!/bin/sh\necho ok\n")
            (home / "bin" / name).chmod(0o755)
        self.env = {"PATH": f"{home}/bin:/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8", "HYPRBRO_ROOT": str(ROOT),
                    "XDG_RUNTIME_DIR": runtime.name, "HYPRBRO_HYPR_SIG": "stand-in", "GSETTINGS_BACKEND": "memory",
                    "HYPRBRO_FIT_SYNC": "1", "TMPDIR": str(home)}
        # Installed: the saved pointer, a still one because that is drawn sooner.
        self.mine = {"animation": "still", "look": "rainbow"}
        (self.state / "deck.json").write_text(json.dumps({"name": "vaporwave", "cursor": self.mine}))
        self.save(**self.mine)
        subprocess.run([sys.executable, str(ROOT / "fit/cursors/make.py"), "ensure"], env=self.env, check=True, stdout=subprocess.DEVNULL)
        self.heard = []
        self.mixes = []      # what the floppy pointer was told
        self.bends = True
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(sockdir / ".socket.sock"))
        server.listen()
        self.addCleanup(server.close)
        threading.Thread(target=self.compositor, args=(server,), daemon=True).start()
        self.helper = subprocess.Popen([sys.executable, "-I", str(ROOT / "fit/lib/tryon.py")], env=self.env, text=True, bufsize=1,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.close)

    def compositor(self, server):
        while True:
            try:
                asked, _ = server.accept()
            except OSError:
                return
            with asked:
                word, *rest = (words := asked.recv(4096).decode()).split()
                if "get_pointer_bends" in words and not self.bends:
                    asked.sendall(b"error: stiff")
                    continue
                if found := re.search(r'floppy = "(.*?)"', words):
                    self.mixes.append(found[1])
                if word == "/setcursor":
                    self.heard.append((rest[0], int(rest[1]), (self.icons / rest[0] / "manifest.hl").exists()))
                asked.sendall(b"ok")

    def close(self):
        self.helper.stdin.close()
        self.helper.wait(20)
        self.helper.stdout.close()

    def save(self, **cursor):
        self.saved.write_text(json.dumps({"all": {"cursor": cursor} if cursor else {}, "decks": {}}))

    def kept(self):
        return json.loads(self.saved.read_text())["all"].get("cursor") or {}

    def say(self, word, what=True):
        self.helper.stdin.write(json.dumps({word: what}) + "\n")
        return json.loads(self.helper.stdout.readline())

    def until(self, true):
        end = time.monotonic() + 180  # drawing a pointer takes this long on a busy machine
        while not true():
            self.assertLess(time.monotonic(), end, self.heard)
            time.sleep(.02)

    def ours(self):
        return [p.name for p in self.icons.iterdir() if "Trying" in p.name]

    def test_an_evening_of_trying(self):
        self.assertTrue(self.say("hello")["live"])
        shown = self.state / "fit/ride-pointer"
        shown.write_text("stand-in HyprBro-Rainbow-Still 48 1111111111111111")
        worn = self.say("wear", {"size": 96})
        self.assertFalse(shown.exists(), "a preview supersedes the previous Deck switch")
        self.assertEqual(worn["worn"], {"size": {"saved": 48, "now": 96}})
        self.assertEqual(self.heard, [("HyprBro-Rainbow-Still", 96, True)], "the pointer in use grows at once")
        self.until(lambda: "Trying" in self.heard[-1][0])
        self.assertEqual(self.say("wear", {"look": "chrome"})["picked"], ["size", "look"])
        self.until(lambda: len(self.heard) == 3)
        self.assertTrue(all(drawn for *_, drawn in self.heard), "only a finished pointer goes on")
        self.assertEqual({size for _, size, _ in self.heard}, {96})
        self.assertEqual(self.kept(), self.mine, "nothing is saved by trying")
        # Its saved value again takes that one off.
        self.assertEqual(self.say("wear", {"look": "rainbow"})["picked"], ["size"])
        self.assertEqual(self.say("off")["worn"], {})
        self.assertEqual(self.heard[-1], ("HyprBro-Rainbow-Still", 48, True))
        self.assertEqual(self.ours(), [])

        self.say("wear", {"look": "chrome", "stance": "goofy"})
        receipt = self.say("keep")["receipt"]
        self.assertEqual(self.kept(), self.mine | {"look": "chrome", "stance": "goofy"})
        self.assertEqual(self.ours(), [])
        self.assertTrue(self.say("undo", receipt)["ok"])
        self.assertEqual(self.kept(), self.mine, "a stance that was never set is unset again")
        self.assertFalse(self.say("wear", {"buttons": "lefty"})["ok"], "the mouse buttons are not for trying")

    def test_a_floppy_pointer_on_top_of_the_saved_one(self):
        self.say("hello")
        self.assertEqual(self.say("wear", {"floppy": True})["worn"], {"floppy": {"saved": False, "now": True}})
        self.assertTrue(self.say("wear", {"floppiness": 10})["ok"])
        self.assertEqual(self.mixes, ["D2 J4 B2 S7", "D7 J7 B4 S6"])
        self.assertLessEqual({name for name, *_ in self.heard}, {"HyprBro-Rainbow-Still"}, "its look and shape stay")
        self.say("off")
        self.assertEqual(self.mixes[-1], "")
        self.assertEqual(self.kept(), self.mine)
        self.say("wear", {"floppy": True})
        self.say("keep")
        self.assertEqual(self.kept(), self.mine | {"floppy": True})
        fragment = (self.home / ".config/hypr/hyprbro/30-fit.lua").read_text()
        self.assertIn('floppy = "D2 J4 B2 S7"', fragment)

    def test_why_a_floppy_pointer_stays_stiff(self):
        self.say("hello")
        self.bends = False
        self.assertIn("no place to bend", self.say("wear", {"floppy": True})["error"])
        self.assertTrue(self.say("wear", {"floppy": False})["ok"])
        self.bends = True
        calm = self.state / "welcome/preferences.json"
        calm.parent.mkdir()
        calm.write_text('{"motion": "less"}')
        self.assertIn("Less motion", self.say("wear", {"floppy": True})["error"])
        self.assertEqual(self.mixes[-1:], [""])

    def test_someone_else_goes_first(self):
        self.say("hello")
        self.say("wear", {"size": 96})
        self.save(**self.mine, size=64)
        self.assertTrue(json.loads(self.helper.stdout.readline())["ended"])
        self.assertEqual(self.heard[-1][1], 64)
        self.assertEqual(self.ours(), [])

    def test_a_crash_puts_the_saved_pointer_back(self):
        self.say("hello")
        self.say("wear", {"size": 96, "floppy": True})
        self.until(lambda: "Trying" in self.heard[-1][0])
        self.assertEqual(self.mixes, ["D2 J4 B2 S7"])
        os.kill(self.helper.pid, signal.SIGKILL)
        self.until(lambda: self.heard[-1][:2] == ("HyprBro-Rainbow-Still", 48) and not self.ours())
        self.assertEqual(self.mixes[-1], "")


if __name__ == "__main__":
    unittest.main()
