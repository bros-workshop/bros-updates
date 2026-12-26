"""The real program on a pretend desktop: where words land, and every time they must not. SPEAKEASY_TOOLS holds speakeasy, pretend and pictures."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

TOOLS, HERE = Path(os.environ["SPEAKEASY_TOOLS"]), Path(__file__).resolve().parent
A, B = "0xaaa", "0xbbb"


def wait(what, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := what():
            return value
        time.sleep(.005)
    return what()


class Desk:
    """A compositor's sockets, the ears and the pretend app, in a folder of their own."""
    def __init__(self, box=None, sound=None, **window):
        self.home = Path(tempfile.mkdtemp(prefix="se-", dir="/tmp"))
        self.run = Path(os.environ["XDG_RUNTIME_DIR"]) if sound else self.home / "run"     # the real ears insist on the sandbox's own
        (self.run / "hypr/t").mkdir(parents=True, exist_ok=True)
        self.window = dict(address=A, **{"class": "app"}, pid=1, xwayland=False, at=[0, 0], size=[1920, 1080], monitor=0) | window
        self.locked, self.textinput, self.events, self.ears = False, "unknown request", None, None
        self.told, self.lines, self.children = [], [], []
        self.env = dict(PATH="/usr/bin", HOME=str(self.home), XDG_RUNTIME_DIR=str(self.run), HYPRLAND_INSTANCE_SIGNATURE="t", SPEAKEASY_EARS="/bin/true")
        self.listen(self.run / "hypr/t/.socket.sock", self.question)
        self.listen(self.run / "hypr/t/.socket2.sock", lambda s: setattr(self, "events", s))
        if sound:
            ears = self.home / "ears"
            ears.write_text(f"#!/bin/sh\nexec '{sys.executable}' -B '{HERE}/pretend_ears.py' {sound} 2>'{self.home}/trouble'\n")
            ears.chmod(0o700)
            self.env = dict(os.environ, **dict(HYPRLAND_INSTANCE_SIGNATURE="t"), SPEAKEASY_EARS=str(ears))
        else:
            self.listen(self.run / "bro-speakeasy.sock", self.hear)
        self.app = self.start("pretend", stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=lambda: [self.lines.append(line.rstrip("\n")) for line in self.app.stdout], daemon=True).start()
        self.env["WAYLAND_DISPLAY"] = wait(lambda: self.lines and self.lines[0]).split()[1]
        if box is not None:
            self.order("box " + box)

    def start(self, name, **more):
        self.children.append(subprocess.Popen([str(TOOLS / name)], env=self.env, **more))
        return self.children[-1]

    def listen(self, path, serve):
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(path))
        server.listen(8)

        def accept():
            while True:
                try:
                    client = server.accept()[0]
                except OSError:
                    return
                threading.Thread(target=serve, args=(client,), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()

    def question(self, s):
        asked = s.recv(512).decode()
        answer = {"j/activewindow": lambda: json.dumps(self.window) if self.window else "{}", "j/locked": lambda: json.dumps(dict(locked=self.locked)),
                  "j/monitors": lambda: json.dumps([dict(id=0, width=1920, height=1080, scale=1, x=0, y=0, transform=0)]),
                  "j/textinput": lambda: self.textinput}.get(asked, lambda: "ok")()
        s.sendall(answer.encode())
        s.close()

    def hear(self, s):
        self.ears = s
        for line in s.makefile():
            self.told.append(line.rstrip("\n"))

    def order(self, line):
        self.app.stdin.write(line + "\n")
        self.app.stdin.flush()

    def key(self, state):
        new = self.run / "key.next"
        new.write_text(state)
        new.rename(self.run / "bro-speakeasy-key")

    def say(self, line):
        self.ears.sendall((line + "\n").encode())

    def go_to(self, address, **window):
        self.window = dict(self.window, address=address, **window)
        wait(lambda: self.events).sendall(f"activewindowv2>>{address[2:]}\n".encode())
        time.sleep(.05)

    def hold(self):
        self.key("down")
        self.sign = self.start("speakeasy")
        return self

    def talk(self):
        self.hold()
        assert wait(lambda: "hold" in self.told), f"the microphone was asked for: {self.told}, {self.lines}"
        self.say("open")
        self.say("words Hello there")
        time.sleep(.1)
        return self

    def let_go(self, text):
        self.key("up")
        assert wait(lambda: any(line.startswith("release") for line in self.told)), self.told
        self.say("final " + text)
        return self

    def over(self):
        return self.sign.wait(20) == 0

    def boxed(self):
        return "".join(line[4:] for line in self.lines if line.startswith("box "))

    def keyed(self):
        return "".join(line[4:] for line in self.lines if line.startswith("key "))

    def untouched(self):
        return not self.boxed() and not self.keyed()

    def close(self):
        for child in self.children:
            child.kill()
            child.wait()
        self.app.stdin.close()
        self.app.stdout.close()
        shutil.rmtree(self.home)


class Sign(unittest.TestCase):
    def desk(self, *a, **k):
        d = Desk(*a, **k)
        self.addCleanup(d.close)
        return d

    def test_words_land_in_the_box_at_the_cursor(self):
        d = self.desk("0 0 I think").talk().let_go(r" that’s right.\nReally.")
        self.assertTrue(d.over())
        self.assertEqual(d.boxed(), r" that’s right.\nReally.")
        self.assertEqual(d.keyed(), "")
        self.assertIn("sign popup", d.lines)
        self.assertIn("release box I think", d.told)

    def test_an_app_that_reports_no_box_gets_real_keys_and_no_shortcut_hears_them(self):
        text = 'Meet at 7:30? Bring "both" (A & B) - $5 each, ok_100%!'
        d = self.desk(xwayland=True).talk().let_go(text)
        self.assertTrue(d.over())
        self.assertEqual(d.keyed(), text)
        self.assertFalse([line for line in d.lines if line.startswith("shortcut")])
        self.assertIn("sign layer", d.lines)
        self.assertEqual([line for line in d.lines if line.startswith("grab")], ["grab on", "grab off"])

    def test_keys_pressed_meanwhile_come_after(self):
        d = self.desk(xwayland=True).talk().let_go("word " * 60)
        wait(lambda: "grab on" in d.lines)
        d.order("press 30")
        self.assertTrue(d.over())
        self.assertEqual(d.keyed(), "word " * 60)
        self.assertEqual([line for line in d.lines if line.startswith(("yours", "key"))][-2:], ["yours 30 1", "yours 30 0"])

    def test_never_into_a_password_box(self):
        for box in ("8 0", "9 0", "0 64", "0 128"):
            with self.subTest(box):
                d = self.desk(box).hold()
                self.assertTrue(d.over())
                self.assertNotIn("hold", d.told)        # the microphone was never asked for
                self.assertTrue(d.untouched())

    def test_a_box_that_turns_secret_while_talking_gets_nothing(self):
        d = self.desk("0 0").talk()
        d.order("box 8 0")
        time.sleep(.1)
        d.key("up")
        self.assertTrue(d.over())
        self.assertTrue(d.untouched())

    def test_another_window_waits_and_asks(self):
        d = self.desk("0 0").talk()
        d.go_to(B)
        d.let_go("Hello there.")
        time.sleep(.5)
        self.assertTrue(d.untouched())
        self.assertIsNone(d.sign.poll())
        d.key("down")                                   # “Put it here”
        self.assertTrue(d.over())
        self.assertEqual(d.boxed(), "Hello there.")

    def test_a_tossed_question_leaves_nothing(self):
        d = self.desk("0 0").talk()
        d.go_to(B)
        d.let_go("Hello there.")
        time.sleep(.3)
        d.key("cancel")
        self.assertTrue(d.over())
        self.assertTrue(d.untouched())

    def test_changing_windows_halfway_stops_the_typing(self):
        d = self.desk(xwayland=True).talk().let_go("word " * 200)
        wait(lambda: len(d.keyed()) > 40)
        d.go_to(B)
        wait(lambda: "grab off" in d.lines)
        time.sleep(.3)
        self.assertLess(len(d.keyed()), 1000)
        self.assertIsNone(d.sign.poll())
        d.key("down")
        self.assertTrue(d.over())
        self.assertEqual(d.keyed(), "word " * 200)      # the rest went where it was sent

    def test_escape_throws_it_away(self):
        d = self.desk("0 0").talk()
        d.key("cancel")
        self.assertTrue(d.over())
        self.assertIn("drop", d.told)
        self.assertTrue(d.untouched())

    def test_nothing_on_the_lock_screen(self):
        d = self.desk("0 0").talk()
        d.locked = True
        d.let_go("Hello there.")
        self.assertTrue(d.over())
        self.assertTrue(d.untouched())

    def test_firefox_going_silent_means_ask(self):
        for desk in (self.desk(**{"class": "firefox"}), self.desk(**{"class": "discord"})):
            if desk.window["class"] == "discord":
                desk.textinput = '{"reports": true, "enabled": false}'      # what the patched desktop can say about any app
            desk.talk().let_go("Hello there.")
            time.sleep(.5)
            self.assertTrue(desk.untouched())
            self.assertIsNone(desk.sign.poll())
            desk.key("cancel")
            self.assertTrue(desk.over())

    def test_a_terminal_is_told_apart_and_never_gets_a_line_break(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        d = self.desk("0 0", pid=os.getpid()).talk().let_go("one two")
        self.assertTrue(d.over())
        self.assertIn("release terminal", [line.rstrip() for line in d.told])
        d = self.desk(pid=os.getpid()).talk().let_go(r"one\ntwo")
        self.assertTrue(d.over())
        self.assertEqual(d.keyed(), "one two")

    def test_the_whole_way_from_sound_to_text(self):
        d = self.desk("0 0", sound="/dev/null").hold()
        time.sleep(2.5)
        d.key("up")
        self.assertTrue(d.over())
        self.assertEqual(d.boxed(), r"Hello there.\nHow are you?", (d.home / "trouble").read_text())

    def test_the_sign_wears_the_deck(self):
        drawn = set()
        for deck in ("golden-era", "vaporwave", "hellfire"):
            with tempfile.TemporaryDirectory() as folder:
                subprocess.run([TOOLS / "pictures", HERE.parents[1] / "longboard/decks" / deck / "deck.json", "1", folder], check=True)
                drawn.add((Path(folder) / "open.png").read_bytes())
        self.assertEqual(len(drawn), 3)

    def test_a_tap_opens_nothing_and_ends(self):
        d = self.desk("0 0")
        d.key("down")
        d.sign = d.start("speakeasy")
        d.key("up")
        self.assertTrue(d.over())
        self.assertTrue(d.untouched())

    def test_the_speech_kit_comes_after_a_yes_and_the_sign_goes(self):
        d = self.desk("0 0").hold()
        wait(lambda: "warm" in d.told)
        d.say("kit Typing by voice needs the speech kit: a 154 MB download, once.")
        time.sleep(.2)
        d.key("up")
        time.sleep(.2)
        self.assertNotIn("kit", d.told)
        d.key("down")
        self.assertTrue(wait(lambda: "kit" in d.told))
        d.key("up")
        d.say("getting Getting the speech kit: 1% of 154 MB.")
        self.assertTrue(d.over())
        self.assertTrue(d.untouched())
        d = self.desk("0 0").hold()
        wait(lambda: "warm" in d.told)
        d.say("kit Typing by voice needs the speech kit: a 154 MB download, once.")
        time.sleep(.2)
        d.key("cancel")
        self.assertTrue(d.over())
        self.assertNotIn("kit", d.told)

    def test_when_the_ears_die_so_does_the_sign(self):
        d = self.desk("0 0").talk()
        d.ears.shutdown(socket.SHUT_RDWR)
        self.assertTrue(d.over())
        self.assertTrue(d.untouched())


if __name__ == "__main__":
    # The cases share nothing and mostly wait, so they run side by side.
    def one(case):
        result = unittest.TestResult()
        case.run(result)
        return case, result.failures + result.errors
    cases = [case for case in unittest.defaultTestLoader.loadTestsFromTestCase(Sign) if not sys.argv[1:] or case.id().split(".")[-1] in sys.argv[1:]]
    with ThreadPoolExecutor(5) as pool:
        bad = [(case, trouble) for case, trouble in pool.map(one, cases) if trouble]
    for case, trouble in bad:
        print("FAIL", case.id(), *(text for _, text in trouble), sep="\n")
    print(f"{len(cases) - len(bad)} of {len(cases)} passed")
    sys.exit(bool(bad or not cases))
