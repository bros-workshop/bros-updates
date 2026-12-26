import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
"""The April prank: the day it picks, what stops it, and that nobody hears of it beforehand."""
import datetime
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

RAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIN))
import holidays as h
import april

ROOT = RAIN.parent


def at(text, zone="America/Los_Angeles"):
    os.environ["TZ"] = zone
    time.tzset()
    return time.mktime(datetime.datetime.fromisoformat(text).timetuple())


class Day(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)

    def live(self, prank, start, minutes, *, clear=lambda now: True, every=1):
        """Somebody turns to a window every `every` minutes. -> the minute it came, or None."""
        ring = None
        for step in range(int(minutes * 6)):
            now = start + step * 10
            if every and step % (6 * every) == 0:
                prank.heard(now)
                ring = ring if ring else now
            if ring is not None and now >= ring or prank.due and ring is None:
                year, ring = prank.look(now, lambda: clear(now))
                if year:
                    return step / 6
        return None

    def test_it_comes_in_the_middle_of_an_ordinary_day_and_once(self):
        came = set()
        for seed in range(40):
            record = self.state / str(seed)
            prank = h.Prank(record, seed)
            minute = self.live(prank, at("2027-04-01 09:30:00"), 200)
            self.assertTrue(20 <= minute <= 92, minute)
            came.add(round(minute))
            self.assertEqual(h.read(record / h.RECORD), {"april": 2027})
            # Not again that day, and not by another watcher.
            self.assertIsNone(self.live(prank, at("2027-04-01 13:00:00"), 200))
            self.assertIsNone(self.live(h.Prank(record, seed + 1), at("2027-04-01 17:00:00"), 200))
        self.assertGreater(len(came), 25)
        self.assertIsNotNone(self.live(h.Prank(self.state / "1", 3), at("2028-04-01 09:30:00"), 200))

    def test_the_record_is_written_first_and_keeps_the_fireworks(self):
        (self.state / h.RECORD).write_text('{"fireworks": 2027}')
        prank = h.Prank(self.state, 1)
        self.live(prank, at("2027-04-01 09:30:00"), 200, clear=lambda now: self.assertNotIn("april", h.read(self.state / h.RECORD)) or True)
        self.assertEqual(h.read(self.state / h.RECORD), {"fireworks": 2027, "april": 2027})

    def test_no_other_day(self):
        for day in ("2027-03-31 10:00:00", "2027-04-02 10:00:00", "2027-01-04 10:00:00", "2027-12-31 20:00:00"):
            prank = h.Prank(self.state, 1)
            self.assertIsNone(self.live(prank, at(day), 200))
            self.assertIsNone(prank.due)
        # It is the first here, wherever here is.
        for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago", "Asia/Kolkata"):
            self.assertEqual(h.april(at("2027-04-01 00:00:00", zone)), 2027)
            self.assertIsNone(h.april(at("2027-03-31 23:59:59", zone)))
            self.assertIsNone(h.april(at("2027-04-02 00:00:00", zone)))

    def test_never_at_the_start_and_not_at_night(self):
        prank = h.Prank(self.state, 1)
        self.assertIsNone(self.live(prank, at("2027-04-01 00:10:00"), 180))
        self.assertIsNone(prank.due)
        # Somebody who only looked at the clock and left doesn't get it, and neither does an empty chair.
        for used in (1, 11):
            prank = h.Prank(self.state, 1)
            start = at("2027-04-01 09:00:00")
            for k in range(used):
                prank.heard(start + k)
            for minute in range(0, 600):
                self.assertIsNone(prank.look(start + minute * 60, lambda: True)[0])
        prank = h.Prank(self.state, 1)
        for k in range(100):
            prank.heard(start + k)
        self.assertIsNone(prank.look(prank.due + 1, lambda: True)[0])
        prank.heard(prank.due + 200)  # back at the desk
        self.assertEqual(prank.look(prank.due + 210, lambda: True)[0], 2027)

    def test_it_waits_for_a_call_to_end(self):
        prank = h.Prank(self.state, 5)
        start = at("2027-04-01 09:00:00")
        free = start + 150 * 60
        minute = self.live(prank, start, 300, clear=lambda now: now >= free)
        self.assertTrue(150 <= minute <= 152, minute)

    def test_a_clock_that_jumps_and_a_night_asleep(self):
        # Set back by five hours: it doesn't wait those five hours. Set ahead: it still wants somebody there.
        prank = h.Prank(self.state, 2)
        prank.heard(at("2027-04-01 14:00:00"))
        self.assertTrue(20 <= self.live(prank, at("2027-04-01 09:00:00"), 200) <= 92)
        prank = h.Prank(self.state / "b", 2)
        prank.heard(at("2027-04-01 09:00:00"))
        self.assertIsNone(prank.look(at("2027-04-01 15:00:00"), lambda: True)[0])
        # Asleep from March into April: the first look on the day finds nobody yet, and the day after it is over.
        prank = h.Prank(self.state / "c", 2)
        self.assertEqual(prank.look(at("2027-03-31 23:50:00"), lambda: True), (None, None))
        self.assertEqual(prank.look(at("2027-04-01 07:55:00"), lambda: True), (None, None))
        prank.heard(at("2027-04-01 10:00:00"))
        self.assertEqual(prank.look(at("2027-04-02 08:00:00"), lambda: True), (None, None))
        self.assertIsNone(prank.due)

    def test_systemd_asks_on_that_day_until_it_has_been(self):
        env = os.environ | {"HYPRBRO_STATE": str(self.state), "HYPRBRO_DECK": "/nonexistent"}
        due = lambda hour: subprocess.run([RAIN / "due", hour], env=env).returncode == 0
        self.assertEqual([due(one) for one in ("033123", "040100", "040110", "040123", "040200")], [False, True, True, True, False])
        (self.state / h.RECORD).write_text(json.dumps({"april": time.localtime().tm_year}))
        self.assertFalse(due("040110"))
        (self.state / h.RECORD).write_text(json.dumps({"april": time.localtime().tm_year - 1}))
        self.assertTrue(due("040110"))
        (self.state / h.SETTING).write_text('{"enabled": false}')
        self.assertFalse(due("040110"))
        self.assertIn("OnCalendar=*-04-01 00:00:00", (RAIN / "hooks/install").read_text())


class Desktop:
    """What april.py asks of Halfpipe, and what it says to it."""

    def __init__(self, runtime):
        self.home = Path(runtime) / "hypr/test"
        self.home.mkdir(parents=True, exist_ok=True)
        self.monitors = [{"id": 0, "name": "A", "focused": True, "activeWorkspace": {"id": 1}, "reserved": [0, 50, 0, 0], "dpmsStatus": True}]
        self.clients, self.layers, self.told, self.ears = [], {}, [], []
        self.door, self.news = (socket.socket(socket.AF_UNIX) for _ in range(2))
        for name in (".socket.sock", ".socket2.sock"):
            (self.home / name).unlink(missing_ok=True)
        self.door.bind(str(self.home / ".socket.sock"))
        self.news.bind(str(self.home / ".socket2.sock"))
        for one, answer in ((self.door, self.answer), (self.news, self.ears.append)):
            one.listen(8)
            threading.Thread(target=self.serve, args=(one, answer), daemon=True).start()

    @staticmethod
    def serve(door, answer):
        while True:
            try:
                answer(door.accept()[0])
            except OSError:
                return

    def answer(self, line):
        with line:
            asked = line.recv(65536).decode()
            if asked.startswith("eval "):
                self.told.append(asked[5:])
                line.sendall(b"ok")
            else:
                line.sendall(json.dumps(getattr(self, asked.removeprefix("j/"))).encode())

    def close(self):
        for one in (self.door, self.news, *self.ears):
            one.close()


class Show(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp", prefix="bros-april-")  # A socket's path has to be short.
        self.addCleanup(folder.cleanup)
        self.box = Path(folder.name)
        (self.box / "bin").mkdir()
        qs = self.box / "bin/qs"
        qs.write_text(f'#!/bin/sh\necho "$$ $BRO_APRIL" >> {self.box}/shown\nexec sleep 30\n')
        qs.chmod(0o755)
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        os.environ |= {"PATH": f"{self.box}/bin:{os.environ['PATH']}", "XDG_RUNTIME_DIR": str(self.box), "HYPRLAND_INSTANCE_SIGNATURE": "test",
                       "HYPRBRO_STATE": str(self.box), "HYPRBRO_SEND_SYSFS": str(self.box / "power")}
        self.desktop = Desktop(self.box)
        self.addCleanup(self.desktop.close)
        self.graph = []
        april.PAUSE, april.trouble.next, april.trouble.call = .05, 0, False
        h.audio_graph, whole = lambda: self.graph, h.audio_graph
        self.addCleanup(setattr, h, "audio_graph", whole)

    def shown(self, count):
        for _ in range(100):
            lines = (self.box / "shown").read_text().splitlines() if (self.box / "shown").exists() else []
            if len(lines) >= count:
                break
            time.sleep(.05)
        self.assertEqual(len(lines), count)
        pid, said = lines[-1].split(" ", 1)
        return int(pid), json.loads(said)

    def start(self, *args):
        self.problem = None

        def run():
            try:
                april.main(list(args))
            except april.Problem as problem:
                self.problem = str(problem)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    def ended(self, pid):
        for _ in range(100):
            try:
                if not Path(f"/proc/{pid}/cmdline").read_bytes():
                    return True
            except OSError:
                return True
            time.sleep(.05)
        return False

    def test_it_plays_to_the_end_and_leaves_nothing(self):
        thread = self.start()
        pid, setup = self.shown(1)
        self.assertEqual((setup["screen"], setup["bar"], setup["only"], setup["lineup"][0][0]), ("A", 50, None, "license"))
        time.sleep(.2)
        self.assertRegex(self.desktop.told[0], r'\Aif bros_april then bros_april:remove\(\) end bros_april = hl.bind\("Escape", hl.dsp.event\("bros-april-escape"\), \{ non_consuming = true \}\)\Z')
        os.kill(pid, signal.SIGTERM)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertIn(":remove()", self.desktop.told[-1])
        self.assertEqual(len(self.desktop.told), 2)
        # A replay is not the real one.
        self.assertFalse((self.box / h.RECORD).exists())
        self.assertIsNone(self.problem)

    def test_everything_more_important_ends_it_and_the_reveal_comes_later(self):
        film = {"mapped": True, "hidden": False, "fullscreen": 2, "workspace": {"id": 1}}
        call = [{"type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Stream/Input/Audio", "application.process.id": 1}}}]
        power = self.box / "power/BAT0"
        power.mkdir(parents=True)
        (power / "type").write_text("Battery")
        (power / "capacity").write_text("9")

        def battery(on):
            (power / "status").write_text("Discharging" if on else "Charging")

        def lock(on):
            (self.box / "bouncer.sock").touch() if on else (self.box / "bouncer.sock").unlink()
        cases = {"film": lambda on: self.desktop.clients.append(film) if on else self.desktop.clients.clear(),
                 "call": lambda on: self.graph.extend(call) if on else self.graph.clear(), "battery": battery, "lock": lock,
                 "saver": lambda on: self.desktop.layers.update({"A": {"levels": {"3": [{"namespace": "hyprbro-saver"}]}}} if on else {"A": {}})}
        count = 0
        for name, turn in cases.items():
            with self.subTest(name):
                april.trouble.next = 0
                thread = self.start("real", "2027")
                pid, setup = self.shown(count + 1)
                self.assertIsNone(setup["only"])
                time.sleep(.1)
                april.trouble.next = 0
                turn(True)
                self.assertTrue(self.ended(pid))
                time.sleep(.3)
                self.shown(count + 1)  # nothing while it lasts
                april.trouble.next = 0
                turn(False)
                pid, setup = self.shown(count + 2)
                self.assertEqual(setup["only"], "reveal")
                os.kill(pid, signal.SIGTERM)
                thread.join(5)
                self.assertFalse(thread.is_alive())
                count += 2
                # And who asks for it meanwhile hears why not.
                april.trouble.next = 0
                turn(True)
                self.start().join(5)
                self.assertRegex(self.problem or "", r"\A[A-Z].*\.\Z")
                turn(False)
                self.shown(count)

    def test_two_at_once(self):
        thread = self.start()
        pid, _ = self.shown(1)
        self.start().join(5)
        self.assertEqual(self.problem, "It’s already on your screen.")
        os.kill(pid, signal.SIGTERM)
        thread.join(5)

    def test_it_dies_with_its_program(self):
        program = subprocess.Popen([sys.executable, "-IB", RAIN / "april.py"], stdin=subprocess.DEVNULL)
        pid, _ = self.shown(1)
        program.kill()
        program.wait()
        self.assertTrue(self.ended(pid))

    def test_without_a_desktop_it_says_so(self):
        del os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        self.start().join(5)
        self.assertEqual(self.problem, "This needs your desktop. Try again after signing in.")

    def test_every_year_has_its_cards(self):
        for year, lineup in april.years().items():
            self.assertRegex(year, r"\A20\d\d\Z")
            self.assertEqual(lineup, sorted(lineup, key=lambda one: one[1]))
            self.assertLessEqual(lineup[-1][1], 120)


class LittleBro(unittest.TestCase):
    """What he does about the button that works. Only his picture is left out here."""

    def watch(self, pill, seconds=26, then=None):
        """-> (what happened, how far he had the button from its place, him). `pill(t)` is whether it is there."""
        sys.path.insert(0, str(RAIN / "april"))
        import pet
        bro = pet.Pet()
        bro.frame, bro.renderer.handle, bro.cut = lambda dt: {"x": 0, "y": 0}, True, (0, 0, 1, 1)
        self.addCleanup(setattr, bro.renderer, "handle", None)
        bro.arrive_with({"desk": [1280, 720], "height": 112, "density": 1, "half": 88, "lines": dict.fromkeys(
            ("front", "back", "first", "second", "there", "brought", "after"), "YOUR AD HERE")})
        happened, away = [], []
        for step in range(seconds*20):
            if then and step == 20*20:
                then(bro)
            bro.pill = pill(step/20)
            reply = bro.next(.05)
            happened += reply["events"]
            away += [reply["pill"]] if "pill" in reply else []
        return happened, away, bro

    def test_the_button_never_moves_once_it_is_there(self):
        self.assertEqual(self.watch(lambda t: t > 3)[:2], ([], []))

    def test_he_brings_it_if_nobody_else_did(self):
        happened, away, _ = self.watch(lambda t: False)
        self.assertEqual(happened, ["pill", "pat"])
        self.assertGreater(away[0], 500)
        self.assertEqual((sorted(away, reverse=True), away[-1]), (away, 0))

    def test_he_makes_room(self):
        _, _, bro = self.watch(lambda t: True, then=lambda bro: bro.aside(91))
        self.assertEqual((round(bro.x), bro.facing, bro.held), (91, 1, 1))


class Hush(unittest.TestCase):
    """`bro april fools` is in no list. Whoever finds it was told by a friend."""
    LISTS = ("lingo", "rain/customize", "rain/README.md", "studio/share", "studio/ui", "core/whats-new", "bigbro", "walkthrough", "docs/ARCADE.md")

    def test_no_list_mentions_it(self):
        found = subprocess.run(["grep", "-rilE", r"april.?fool|rain/april|bro april|april.{0,20}(prank|joke)", *(str(ROOT / one) for one in self.LISTS if (ROOT / one).exists())],
                               stdout=subprocess.PIPE, text=True).stdout.split()
        self.assertEqual(found, [])

    def test_bro_finds_it_and_help_does_not(self):
        env = os.environ | {"PATH": "/usr/bin", "HYPRBRO_ROOT": str(ROOT)}
        env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        run = lambda *words: subprocess.run([ROOT / "bin/bro", *words], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for words in (("april", "fools"), ("April", "Fools")):
            self.assertIn("This needs your desktop", run(*words).stdout)
        for words in (("help",), ("april",), ("april", "--help"), ("april", "fool"), ("help", "april"), ("holidays",), ("holidays", "--help"), ("help", "holidays")):
            self.assertNotRegex(run(*words).stdout.lower().replace("bro april", "").replace(" ".join(words), ""), "fools|prank", words)


if __name__ == "__main__":
    unittest.main()
