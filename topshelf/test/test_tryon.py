"""Trying the bar on: the shell reads what a save would write, whatever ends it brings the saved bar back, and Keep
saves everything in one step."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import select
import socket
import subprocess
import sys
import threading
import time
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

TOP = Path(__file__).resolve().parents[1]
HUSH = "enable_notification_sounds = false\n"
DECKS = TOP.parent / "longboard/decks"


class Wearer:
    """Studio's end of the line."""
    def __init__(self, env):
        self.process = subprocess.Popen([sys.executable, "-I", TOP / "lib/tryon.py"], env=env, text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def say(self, **line):
        self.process.stdin.write(json.dumps(line) + "\n")
        self.process.stdin.flush()
        return self.hear()

    def hear(self):
        if not select.select([self.process.stdout], [], [], 5)[0]:
            raise AssertionError("no answer")
        return json.loads(self.process.stdout.readline())

    def end(self, kill=False):
        if kill:
            self.process.kill()
        self.process.stdin.close()
        self.process.wait(5)
        self.process.stdout.close()


class TryOn(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory(dir=Path.home())))
        self.run = Path(self.enterContext(TemporaryDirectory(prefix="t", dir="/tmp")))
        stubs = self.home / "bin"
        stubs.mkdir()
        (stubs / "noctalia").write_text("#!/bin/sh\n")
        (stubs / "noctalia").chmod(0o755)
        (stubs / "gdbus").write_text(f"#!/bin/sh\nshift 8\necho \"$@\" >> {self.home}/bus\necho '(uint32 7,)'\n")
        (stubs / "gdbus").chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{stubs}:/usr/bin", "LANG": "C.UTF-8", "HYPRBRO_ROOT": str(TOP.parent),
                    "XDG_RUNTIME_DIR": str(self.run), "WAYLAND_DISPLAY": "wayland-t", "HYPRBRO_NOCTALIA_OK": "1"}
        self.config = self.home / ".config/noctalia"
        self.config.mkdir(parents=True)
        (self.config / "config.toml").write_bytes((TOP.parent / "core/base/noctalia/config.toml").read_bytes())
        self.deck = self.home / ".local/state/hyprbro/deck.json"
        self.deck.parent.mkdir(parents=True)
        self.local = self.home / ".config/hyprbro/topshelf.json"
        self.ride("golden-era")
        self.listen = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.listen.close)
        self.listen.bind(str(self.run / "noctalia-wayland-t.sock"))
        self.listen.listen()
        self.asked, self.quiet = [], "off"
        threading.Thread(target=self.shell, daemon=True).start()

    def shell(self):
        """The part of the shell this needs: `look-set` is answered when the files are read."""
        while True:
            try:
                caller, _ = self.listen.accept()
            except OSError:
                return
            with caller:
                said = caller.recv(4096)
                self.asked.append(said.decode())
                if said == b"look-set":
                    self.drawn = self.read()
                    caller.sendall(b"ok\n")
                elif said == b"notification-dnd-status":
                    caller.sendall(self.quiet.encode() + b"\n")

    def read(self):
        """The bar's settings as the shell finds them: every regular *.toml, and what the link stands in for."""
        self.read_at = time.time_ns()
        there = [p for p in sorted(self.config.glob("*.toml")) if p.is_file()]
        link = self.config / "topshelf.try.toml"
        if link not in there:
            return (self.config / "topshelf.toml").read_text()
        host = tomllib.loads(link.read_text())["include"]
        assert not host["autoload"]
        assert [p.name for p in map(Path, host["files"])] == ["config.toml", "layer"], host
        layer, = Path(host["files"][1]).glob("*.toml")
        return layer.read_text()

    def bro(self, *words):
        subprocess.run([TOP / "bin/bro-shelf", *words], env=self.env, check=True, capture_output=True, text=True)

    def ride(self, name):
        self.deck.write_bytes((DECKS / name / "deck.json").read_bytes())
        subprocess.run([TOP / "hooks/deck", self.deck], env=self.env, check=True, capture_output=True)

    def written(self):
        return (self.config / "topshelf.toml").read_text()

    def loud(self, layer):
        """While a notification style is tried, the sample comes without its sound."""
        return layer.replace(f"\n[audio]\n{HUSH}", "").replace(HUSH, "")

    def wearer(self):
        w = Wearer(self.env)
        self.assertTrue(w.say(hello=True)["live"])
        self.addCleanup(lambda: w.process.poll() is None and w.end(kill=True))
        return w

    def assert_home(self):
        """The saved bar is what the shell reads, and nothing of a try is left."""
        for _ in range(1000):      # up to 10 s on a busy computer
            if not (self.config / "topshelf.try.toml").is_symlink():
                if (self.config / "topshelf.toml").stat().st_mtime_ns > self.read_at:
                    self.drawn = self.read()      # the shell reads a file that changes, without being asked
                if self.drawn == self.written():
                    break
            time.sleep(.01)
        self.assertEqual(self.drawn, self.written())
        self.assertFalse((self.config / "topshelf.try.toml").is_symlink())
        self.assertEqual([p.name for p in self.run.iterdir()], ["noctalia-wayland-t.sock"])

    def test_bar_page_and_words_use_one_undo(self):
        initial = dict(battery_skin="boost", notify_style="prism_deck", segments=7, prism_title="weave",
                       prism_body="filament", prism_meta="dust", weather=False, meter_style="ring",
                       meter_layout="four-questions", show_usage=True, clock_style="two-lines")
        self.local.parent.mkdir(exist_ok=True, parents=True)
        self.local.write_text(json.dumps(initial))
        self.ride("golden-era")
        unchanged, saved = self.local.read_bytes(), self.written()
        w = self.wearer()
        bar = w.say(hello=True)["bar"]
        self.assertFalse(bar["changed"])
        self.assertEqual(bar["name"], "Four questions")
        self.assertIn("usage", [p["piece"] for p in bar["lanes"]["right"]])
        self.assertEqual(self.written(), saved)
        self.assertEqual(self.local.read_bytes(), unchanged)
        look = dict(op="look", piece="internet", look="wakes-up")
        w.say(piece=dict(look, peek=True))
        self.assertIn("internet:wakes-up", self.drawn)
        w.say(peek=None)
        self.assert_home()
        self.assertTrue(w.say(piece=look)["bar"]["changed"])
        self.assertEqual(self.local.read_bytes(), unchanged)
        moved = w.say(piece=dict(op="move", piece="clock", lane="middle"))
        self.assertEqual(moved["bar"]["lanes"]["middle"][0]["piece"], "clock")
        self.assertEqual(w.say(piece=dict(op="undo"))["bar"]["lanes"]["middle"], [])
        self.assertTrue(w.say(keep=True)["ok"])
        self.assertEqual(json.loads(self.local.read_text()), dict(initial, looks={"internet": "wakes-up"}))
        w.end()
        self.bro("undo")
        self.assertEqual(json.loads(self.local.read_text()), initial)
        self.bro("move", "clock", "middle")
        w = self.wearer()
        self.assertTrue(w.say(piece={"op": "undo"})["ok"])
        self.assertEqual(json.loads(self.local.read_text()), initial)
        w.say(piece=look)
        w.end(kill=True)
        self.assert_home()
        self.assertEqual(self.written(), saved)

    def test_a_try_is_what_a_save_writes(self):
        picks = {"profile": "arcade", "opacity": 40, "corners": "cut", "battery_skin": "hearts", "notify_style": "island",
                 "clock_size": "large", "battery_colors": None, "meter_layout": "spine"}
        for name in sorted(p.parent.name for p in DECKS.glob("*/deck.json")):
            with self.subTest(name):
                self.local.unlink(missing_ok=True)
                self.ride(name)
                saved, w = self.written(), self.wearer()
                reply = w.say(wear=picks)
                self.assertTrue(reply["ok"] and reply["live"], reply)
                tried = self.loud(self.drawn)
                self.assertNotEqual(tried, saved)
                self.assertEqual(self.written(), saved)
                self.assertFalse(self.local.exists())
                receipt = w.say(keep=True)["receipt"]
                self.assertEqual(self.written(), tried)
                self.assert_home()
                self.assertTrue(w.say(undo=receipt)["ok"])
                self.assertEqual(self.written(), saved)     # the shell watches that file
                w.end()

    def test_one_at_a_time_is_the_same_as_the_command(self):
        for key, value in {"island_events": ["notifications", "media"], "notify_style": "classic", "pill_finish": "crystal",
                           "workspaces": "dots", "placement": "floating", "clock_style": "two-lines"}.items():
            with self.subTest(key):
                self.local.unlink(missing_ok=True)
                self.ride("golden-era")
                w = self.wearer()
                self.assertTrue(w.say(wear={key: value})["ok"])
                tried = self.loud(self.drawn)
                w.end()
                self.assert_home()
                self.bro("set", key, json.dumps(value))
                self.assertEqual(self.written(), tried)

    def test_putting_things_back(self):
        self.bro("set", "opacity", "30")
        saved, w = self.local.read_bytes(), self.wearer()
        reply = w.say(wear={"opacity": 80, "corners": "cut"})
        self.assertEqual(reply["picked"], ["opacity", "corners"])
        self.assertEqual(reply["worn"]["opacity"], {"saved": 30, "now": 80})
        self.assertEqual(w.say(wear={"opacity": 30})["picked"], ["corners"])
        w.say(unset="corners")
        self.assert_home()
        reply = w.say(unset="opacity")     # the Deck's own is a change from what is saved
        self.assertEqual(reply["picked"], ["opacity"])
        self.assertNotEqual(self.drawn, self.written())
        self.assertEqual(w.say(off=True)["picked"], [])
        self.assert_home()
        self.assertEqual(self.local.read_bytes(), saved)

    def test_pointing_is_not_putting_on(self):
        w = self.wearer()
        self.assertTrue(w.say(peek={"corners": "cut"})["ok"])
        self.assertNotEqual(self.drawn, self.written())
        w.say(peek=None)
        self.assert_home()
        w.say(wear={"opacity": 40})
        worn = self.drawn
        w.say(peek={"corners": "cut"})
        self.assertNotEqual(self.drawn, worn)
        w.say(peek=None)
        self.assertEqual(self.drawn, worn)
        w.say(peek={"corners": "cut"})
        w.say(keep=True)
        self.assertEqual(self.written(), worn)

    def test_where_the_parts_are(self):
        w = self.wearer()
        clock = lambda **values: w.say(peek=values)["spots"][""].get("clock") or w.say(peek=values)["spots"][""]["ts_clock"]
        self.assertEqual(clock()[0], "start")
        self.assertEqual(clock(clock_position="center")[:2], ["center", 0])
        self.assertEqual(clock(profile="neon")[0], "end")
        self.assertLess(clock(clock_style="two-lines")[2], clock(clock_style="one-line")[2])
        spots = w.say(peek={"placement": "floating", "side_margin": 30})["spots"][""]
        self.assertGreater(spots["ts_power"][1], w.say(peek=None)["spots"][""]["ts_power"][1])

    def test_a_clock_written_shorter_for_one_screen_is_still_the_clock(self):
        rig = self.home / "rig.json"
        rig.write_text(json.dumps({"monitors": [{"connector": c, "preferred_mode": m, "scale": 1} for c, m in
                                                (("DP-1", "2560x1440"), ("eDP-1", "1280x720"))]}))
        self.env["HYPRBRO_RIG"] = str(rig)
        self.bro("set", "clock_form", json.dumps("%A %-d %B %Y  %-I:%M:%S %p"))
        there = self.wearer().say(peek={"clock_style": "two-lines", "profile": "hud"})["spots"]
        self.assertTrue("ts_clock_edp_1" in self.drawn, "the same clock fits both")
        self.assertEqual(there["eDP-1"]["ts_clock"][2], there[""]["ts_clock"][2])

    def test_a_typed_clock_replaces_an_older_pick(self):
        self.bro("set", "clock_date", '"hide"')
        self.bro("set", "clock_form", '"%H:%M"')
        self.assertEqual(json.loads(self.local.read_text()), {"clock_form": "%H:%M"})

    def test_the_island_opens_for_a_moment(self):
        w = self.wearer()
        for what, card in (({"island_events": "charging"}, "plugged"), ({"island_width": None}, "media"), ({"island": True}, "volume")):
            w.say(play=what)
            self.assertEqual(self.asked[-1], "plugin hyprbro/topshelf:pulse all demo " + card)
        self.assertNotIn("look-set", self.asked)
        w.say(wear={"island": False})
        self.assertFalse(w.say(play={"island_events": "charging"})["ok"])

    def test_a_notification_comes_and_goes(self):
        w = self.wearer()
        bus = lambda: [line.split("Notifications.")[1].split()[0] for line in (self.home / "bus").read_text().splitlines()]
        w.say(play={"prism_exit_glint": 100})
        self.assertEqual(bus(), ["Notify"])
        end = time.monotonic() + 4
        while len(bus()) < 2 and time.monotonic() < end:
            time.sleep(.05)
        self.assertEqual(bus(), ["Notify", "CloseNotification"])
        w.say(play={"prism_title": "loom"})
        self.assertIn(HUSH, self.drawn)
        self.assertEqual(self.loud(self.drawn), self.written())
        w.say(peek=None)
        self.assert_home()
        self.assertEqual(bus()[2:], ["Notify", "CloseNotification"])
        self.quiet = "on"
        self.assertFalse(w.say(play={"notify_style": "prism"})["ok"])

    def test_every_ending_brings_the_saved_bar_back(self):
        for kill in (False, True):
            with self.subTest(kill=kill):
                w = self.wearer()
                w.say(wear={"opacity": 40})
                self.assertNotEqual(self.drawn, self.written())
                w.end(kill)
                self.assert_home()

    def test_something_else_goes_first(self):
        for other in (lambda: self.bro("set", "clock_size", "large"), lambda: self.ride("vaporwave")):
            w = self.wearer()
            w.say(wear={"opacity": 40})
            other()
            self.assertTrue(w.hear()["ended"])
            self.assert_home()
            receipt = w.say(wear={"opacity": 50}) and w.say(keep=True)["receipt"]
            self.bro("set", "opacity", "60")
            self.assertFalse(w.say(undo=receipt)["ok"])
            self.assertEqual(json.loads(self.local.read_text())["opacity"], 60)
            w.end()

    def test_a_wrong_value_changes_nothing(self):
        w = self.wearer()
        for wrong in ({"profile": "cockpitx"}, {"nothing": 1}):
            reply = w.say(wear=wrong)
            self.assertFalse(reply["ok"], reply)
            self.assertEqual(reply["picked"], [])
        self.assertFalse(w.say(peek={"profile": "cockpitx"})["ok"])
        self.assertFalse((self.config / "topshelf.try.toml").is_symlink())

    def test_no_shell_to_try_it_on(self):
        self.listen.close()
        (self.run / "noctalia-wayland-t.sock").unlink()
        w = Wearer(self.env)
        self.addCleanup(w.end)
        self.assertFalse(w.say(hello=True)["live"])


if __name__ == "__main__":
    unittest.main()
