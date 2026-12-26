import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
"""The calendar, the once-a-year record and every reason to wait."""
import datetime
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest

RAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIN))
import holidays as h


def at(text, zone="America/Los_Angeles"):
    """Seconds since 1970 for a local time in this zone, which becomes the PC's own."""
    os.environ["TZ"] = zone
    time.tzset()
    return time.mktime(datetime.datetime.fromisoformat(text).timetuple())


class Days(unittest.TestCase):
    def test_a_moving_picture_starts_it_on_any_day(self):
        """Every living wallpaper in scenes.json counts, so a new one never waits for somebody to add its name."""
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "HYPRBRO_STATE": d, "HYPRBRO_DECK": f"{d}/deck.json"}
            living = list(json.loads((RAIN / "scenes.json").read_text()))
            for name, wanted in [(n, 0) for n in ("rain", "blossoms", *living)] + [("still", 1), (None, 1)]:
                deck = {"wallpaper": "wallpaper.jpg", **({"live": {"wallpaper": name}} if name else {})}
                Path(d, "deck.json").write_text(json.dumps(deck))
                self.assertEqual(subprocess.run([RAIN / "due", "070412"], env=env).returncode, wanted, name)

    def test_the_evening_begins_and_ends(self):
        for text, year in (("2026-12-31 17:59:59", None), ("2026-12-31 18:00:00", 2027), ("2026-12-31 23:59:59", 2027),
                           ("2027-01-01 00:00:00", 2027), ("2027-01-01 00:59:59", 2027), ("2027-01-01 01:00:00", None),
                           ("2026-07-04 22:00:00", None), ("2027-12-31 20:00:00", 2028), ("2026-12-30 23:00:00", None)):
            found = h.new_year(at(text))
            self.assertEqual(found and found[1], year, text)
            if found:
                self.assertEqual(found[0], at(f"{year}-01-01 00:00:00"))

    def test_midnight_is_this_pcs_own_wherever_it_is(self):
        # The same moment is New Year's Eve in one place and long past in another.
        now = at("2027-01-01 00:00:10", "Pacific/Auckland")
        self.assertEqual(h.new_year(now)[0], now - 10)
        os.environ["TZ"] = "America/Los_Angeles"
        self.assertIsNone(h.new_year(now))  # three in the morning on December 31
        self.assertEqual(h.next_evening(now), at("2026-12-31 18:00:00"))
        self.assertEqual(h.next_evening(at("2026-12-20 12:00:00")), at("2026-12-24 18:00:00"))
        self.assertEqual(h.next_evening(at("2026-12-31 18:00:00")), at("2027-04-01 00:00:00"))
        self.assertEqual(h.next_evening(at("2027-04-01 00:00:00")), at("2027-12-24 18:00:00"))
        for zone in ("Asia/Kolkata", "Pacific/Kiritimati", "Pacific/Pago_Pago", "Africa/Casablanca", "UTC"):
            self.assertEqual(h.new_year(at("2027-01-01 00:20:00", zone)), (at("2027-01-01 00:00:00", zone), 2027))

    def test_systemd_and_python_name_the_same_hours(self):
        """rain/due answers for systemd, and the timer names the first hour."""
        env = os.environ | {"HYPRBRO_STATE": "/nonexistent", "HYPRBRO_DECK": "/nonexistent"}
        hour = datetime.datetime(2026, 12, 22)
        ask, want = [], []
        while hour < datetime.datetime(2027, 1, 3):
            ask.append(hour.strftime("%m%d%H"))
            now = at(hour.isoformat(" "))
            want.append(h.new_year(now) is not None or h.christmas(now) is not None)
            hour += datetime.timedelta(hours=1)
        got = [subprocess.run([RAIN / "due", one], env=env).returncode == 0 for one in ask]
        self.assertEqual(got, want)
        self.assertEqual(sum(want), 7 + 30)
        for day in (24, 31):
            self.assertIn(f"OnCalendar=*-12-{day} {h.EVENING}:00:00", (RAIN / "hooks/install").read_text())
        for hour in ("033123", "070412", "060100"):
            self.assertEqual(subprocess.run([RAIN / "due", hour], env=env).returncode, 1)

    def test_christmas_begins_and_ends(self):
        over = at("2026-12-26 00:00:00")
        for text, falls in (("2026-12-24 17:59:59", False), ("2026-12-24 18:00:00", True), ("2026-12-25 00:00:00", True),
                            ("2026-12-25 23:59:59", True), ("2026-12-26 00:00:00", False), ("2026-01-24 20:00:00", False)):
            self.assertEqual(h.christmas(at(text)), over if falls else None, text)
        # Christmas in Auckland is still the 24th in Los Angeles, and there it is before six.
        now = at("2026-12-25 12:00:00", "Pacific/Auckland")
        self.assertEqual(h.christmas(now), at("2026-12-26 00:00:00", "Pacific/Auckland"))
        os.environ["TZ"] = "America/Los_Angeles"
        self.assertIsNone(h.christmas(now))

    def test_the_switch_and_a_moving_deck_reach_systemd(self):
        with tempfile.TemporaryDirectory() as folder:
            state, deck = Path(folder), Path(folder) / "deck.json"
            env = os.environ | {"HYPRBRO_STATE": folder, "HYPRBRO_DECK": str(deck)}
            asks = lambda hour: subprocess.run([RAIN / "due", hour], env=env).returncode == 0
            deck.write_text('{"live": {}}')
            self.assertTrue(asks("123120"))
            (state / h.SETTING).write_text('{"enabled": false}\n')
            self.assertFalse(asks("123120"))
            self.assertFalse(h.enabled(state))
            deck.write_text('{"live": {"wallpaper": "rain"}}')
            self.assertTrue(asks("123120") and asks("070112"))


class Night(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.fine = True
        self.asked = 0

    def evening(self, seed=1):
        return h.Evening(self.folder.name, seed)

    def clear(self):
        self.asked += 1
        return self.fine

    def play(self, begin, end, evening=None, jumps=()):
        """Live through these hours the way rain/watch.py does. jumps: [(at, seconds the clock moves then)]."""
        evening, now, end = evening or self.evening(), at(begin), at(end)
        jumps, seen, over = [(at(a), b) for a, b in jumps], [], 0
        while now < end:
            if over and now >= over:
                over = 0
            what, details, again = evening.look(now, self.clear, bool(over))
            if what:
                seen.append((what, now, details))
            if what == "show":
                over = (details["midnight"] or now) + 62
            if what == "stop":
                over = 0
            self.assertGreater(again, now, "it would never sleep")
            now = min(again, over) if over > now else again
            if jumps and now >= jumps[0][0]:
                now, jumps = jumps[0][0] + jumps[0][1], jumps[1:]
        return seen

    def test_a_whole_evening(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                Path(self.folder.name, h.RECORD).unlink(missing_ok=True)
                midnight = at("2027-01-01 00:00:00")
                seen = self.play("2026-12-31 18:00:00", "2027-01-01 02:00:00", self.evening(seed))
                shows = [s for s in seen if s[0] == "show"]
                self.assertEqual(len(shows), 1)
                self.assertEqual((shows[0][1], shows[0][2]), (midnight - h.CLIMB, {"year": 2027, "midnight": midnight}))
                far = [t for what, t, _ in seen if what == "volley"]
                self.assertLess(far[0] - at("2026-12-31 18:00:00"), 60)
                self.assertFalse([t for t in far if midnight - h.HUSH < t < midnight + h.SHOW], "the hush was broken")
                early = [t for t in far if t < midnight - 4 * 3600]
                late = [t for t in far if midnight - 3600 < t < midnight]
                self.assertGreater(len(late), 1.4 * len(early))  # an hour against two
                self.assertLess(len(far), 230)
                self.assertTrue(any(t > midnight for t in far))
                self.assertLess(max(far), midnight + h.STRAGGLERS + 300)
                self.assertEqual(json.loads(Path(self.folder.name, h.RECORD).read_text()), {"fireworks": 2027})
        self.assertNotEqual(self.play("2026-12-31 20:00:00", "2026-12-31 22:00:00", self.evening(1)),
                            self.play("2026-12-31 20:00:00", "2026-12-31 22:00:00", self.evening(2)))

    def test_it_waits_for_a_free_moment_and_then_gives_up(self):
        evening = self.evening()
        self.fine = False
        self.assertEqual(self.play("2026-12-31 23:50:00", "2027-01-01 00:20:00", evening), [])
        self.assertIsNone(evening.shown())
        self.fine = True
        seen = self.play("2027-01-01 00:20:00", "2027-01-01 00:24:00", evening)
        self.assertEqual([(s[0], s[2]) for s in seen][:1], [("show", {"year": 2027, "midnight": 0})])
        Path(self.folder.name, h.RECORD).unlink()
        self.fine = False
        self.assertEqual(self.play("2026-12-31 23:50:00", "2027-01-01 01:30:00"), [])
        self.assertIsNone(self.evening().shown())

    def test_a_call_in_the_middle_ends_it_for_good(self):
        evening, midnight = self.evening(), at("2027-01-01 00:00:00")
        self.assertEqual(evening.look(midnight - 11, self.clear)[0], "show")
        self.assertEqual(evening.look(midnight, self.clear, True)[0], None)
        self.fine = False
        self.assertEqual(evening.look(midnight + 6, self.clear, True)[0], "stop")
        self.fine = True
        self.assertFalse([s for s in self.play("2027-01-01 00:01:00", "2027-01-01 01:30:00", evening) if s[0] == "show"])

    def test_a_call_in_the_last_ten_seconds_only_puts_it_off(self):
        evening, midnight = self.evening(), at("2027-01-01 00:00:00")
        self.assertEqual(evening.look(midnight - 11, self.clear)[0], "show")
        self.fine = False
        self.assertEqual(evening.look(midnight - 5, self.clear, True)[0], "stop")
        self.assertIsNone(evening.shown())
        self.fine = True
        self.assertEqual(evening.look(midnight + 300, self.clear)[:2], ("show", {"year": 2027, "midnight": 0}))

    def test_the_record_comes_first(self):
        """The program can die at any moment. A new one never plays what an old one has started."""
        midnight = at("2027-01-01 00:00:00")
        first = self.evening()
        first.look(midnight - 11, self.clear)
        first.look(midnight, self.clear, True)
        self.assertEqual(self.evening().shown(), 2027)
        self.assertFalse([s for s in self.play("2027-01-01 00:00:05", "2027-01-01 01:30:00") if s[0] == "show"])
        # A late one is written down before it is even asked for.
        Path(self.folder.name, h.RECORD).unlink()
        late = self.evening()
        late.look(midnight + 100, self.clear)
        self.assertEqual(late.look(midnight + 100 + h.SETTLED, self.clear)[0], "show")
        self.assertEqual(self.evening().shown(), 2027)
        # A year later there is a new one.
        self.assertEqual(self.evening().look(at("2027-12-31 23:59:50"), self.clear)[1], {"year": 2028, "midnight": at("2028-01-01 00:00:00")})

    def test_a_clock_that_jumps(self):
        # Forward over midnight: the show comes late. Back over it: it isn't played again.
        shows = [s for s in self.play("2026-12-31 23:30:00", "2027-01-01 01:30:00", jumps=[("2026-12-31 23:40:00", 25 * 60)]) if s[0] == "show"]
        self.assertEqual([s[2]["midnight"] for s in shows], [0])
        shows = [s for s in self.play("2026-12-31 23:55:00", "2027-01-01 01:30:00", jumps=[("2027-01-01 00:10:00", -15 * 60)]) if s[0] == "show"]
        self.assertEqual(shows, [])
        Path(self.folder.name, h.RECORD).unlink()
        shows = [s for s in self.play("2026-12-31 23:55:00", "2027-01-01 01:30:00", jumps=[("2027-01-01 00:10:00", -15 * 60)]) if s[0] == "show"]
        self.assertEqual(len(shows), 1)

    def test_a_pc_asleep_over_midnight(self):
        for wakes, plays in (("2027-01-01 00:31:00", 1), ("2027-01-01 08:00:00", 0)):
            with self.subTest(wakes=wakes):
                Path(self.folder.name, h.RECORD).unlink(missing_ok=True)
                asleep = at(wakes) - at("2026-12-31 22:00:00")
                seen = self.play("2026-12-31 21:00:00", "2027-01-01 12:00:00", jumps=[("2026-12-31 22:00:00", asleep)])
                self.assertEqual(len([s for s in seen if s[0] == "show"]), plays)

    def test_not_while_somebody_is_still_signing_in(self):
        evening, now = self.evening(), at("2027-01-01 00:10:00")
        what, _, again = evening.look(now, self.clear)
        self.assertEqual((what, again), (None, now + h.SETTLED))
        self.assertEqual(evening.look(again, self.clear)[0], "show")

    def test_an_ordinary_day_costs_one_look(self):
        what, _, again = self.evening().look(at("2026-08-01 12:00:00"), self.clear)
        self.assertEqual((what, again, self.asked), (None, at("2026-12-24 18:00:00"), 0))


def window(full=0, space=1, **more):
    return {"mapped": True, "hidden": False, "fullscreen": full, "workspace": {"id": space}, "monitor": 0} | more


def node(kind, **props):
    return {"id": 9, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": kind} | props}}


class Moment(unittest.TestCase):
    screens = [{"name": "A", "activeWorkspace": {"id": 1}, "specialWorkspace": {"id": 0}, "dpmsStatus": True},
               {"name": "B", "activeWorkspace": {"id": 5}, "dpmsStatus": True}]

    def test_a_full_screen_app_game_or_film(self):
        self.assertFalse(h.full_screen(self.screens, [window(), window(1)]))
        self.assertTrue(h.full_screen(self.screens, [window(), window(2)]))
        self.assertTrue(h.full_screen(self.screens, [window(3, 5)]))  # on the other screen
        self.assertTrue(h.full_screen(self.screens, [window(2, 3, pinned=True)]))
        self.assertFalse(h.full_screen(self.screens, [window(2, 3), window(2, hidden=True), window(2, mapped=False)]))

    def test_a_call_a_camera_and_a_shared_screen(self):
        stranger = lambda pid: False
        self.assertFalse(h.on_air([node("Stream/Output/Audio"), node("Audio/Source"), node("Video/Source")], stranger))
        self.assertTrue(h.on_air([node("Stream/Input/Audio")], stranger))
        self.assertTrue(h.on_air([node("Stream/Input/Video")], stranger))
        self.assertTrue(h.on_air([node("Stream/Output/Audio", **{"media.role": "Communication"})], stranger))
        # A meter that listens to the speakers is no microphone, and neither is our own "Hey Bro".
        self.assertFalse(h.on_air([node("Stream/Input/Audio", **{"stream.capture.sink": True})], stranger))
        mine = [{"id": 4, "type": "PipeWire:Interface:Client", "info": {"props": {"application.process.id": 77}}},
                node("Stream/Input/Audio", **{"client.id": 4})]
        self.assertFalse(h.on_air(mine, lambda pid: pid == 77))
        self.assertTrue(h.on_air(mine, stranger))
        self.assertFalse(h.ours(None) or h.ours(os.getpid()) or h.ours("no"))

    def test_the_lock_screen_dark_screens_and_the_saver(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(h.away(self.screens, folder))
            self.assertTrue(h.away([m | {"dpmsStatus": False} for m in self.screens], folder))
            self.assertTrue(h.away([], folder))
            Path(folder, "bouncer.sock").touch()
            self.assertTrue(h.away(self.screens, folder))
        up = lambda name: {"A": {"levels": {"3": [{"namespace": name}]}}, "B": {"levels": {}}}
        self.assertTrue(h.curtain(up("hyprbro-zone")) and h.curtain(up("hyprbro-peace")))
        self.assertFalse(h.curtain(up("noctalia-notification")))

    def test_a_recording_and_the_lock_as_the_compositor_tells_them(self):
        a, b = self.screens
        self.assertFalse(h.watched([a, b | {"directScanoutBlockedBy": ["USER", "WINDOWED"]}]) or h.watched([a | {"directScanoutBlockedBy": None}]))
        self.assertTrue(h.watched([a, b | {"directScanoutBlockedBy": ["USER", "RECORD"]}]))
        self.assertTrue(h.away([a, b | {"solitaryBlockedBy": ["LOCK"]}], "/nonexistent"))

    def test_an_update(self):
        with tempfile.TemporaryDirectory() as home:
            locks = Path(home, "locks")
            locks.write_text("1: POSIX  ADVISORY  WRITE 10 00:2a:55 0 EOF\n")
            self.assertFalse(h.updating(home, locks))
            locks.write_text(f"1: FLOCK  ADVISORY  WRITE 10 00:2a:{os.stat(home).st_ino} 0 EOF\n")
            self.assertTrue(h.updating(home, locks))
            # And for real, the way core/lib/update.py holds it.
            script = "import fcntl,os,sys; fd=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY); fcntl.flock(fd,2); print(flush=True); input()"
            self.assertFalse(h.updating(home))
            with subprocess.Popen([sys.executable, "-c", script, home], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as held:
                held.stdout.readline()
                self.assertTrue(h.updating(home))
                held.communicate(b"\n")
            self.assertFalse(h.updating(home))

    def test_a_low_battery(self):
        with tempfile.TemporaryDirectory() as folder:
            def supply(name, **words):
                Path(folder, name).mkdir(exist_ok=True)
                for key, value in words.items():
                    Path(folder, name, key).write_text(f"{value}\n")
            self.assertFalse(h.low_battery(folder))
            supply("mouse", type="Battery", scope="Device", status="Discharging", capacity=3)
            self.assertFalse(h.low_battery(folder))
            supply("BAT0", type="Battery", status="Discharging", capacity=16)
            self.assertFalse(h.low_battery(folder))
            supply("BAT0", capacity=15)
            self.assertTrue(h.low_battery(folder))
            supply("BAT0", status="Charging")
            self.assertFalse(h.low_battery(folder))


class Snow(unittest.TestCase):
    screen = {"id": 0, "name": "A", "x": 100, "y": 0, "width": 1920, "height": 1080, "scale": 1.5, "transform": 0,
              "activeWorkspace": {"id": 1}, "specialWorkspace": {"id": 0}}

    def test_it_hears_of_the_windows_that_stay_put(self):
        def one(address, space=1, **more):
            return window(0, space, address=address, at=[110, 52], size=[630, 658]) | more
        self.assertEqual(h.snow_line(self.screen, [], "falls"), "1280.00;falls;=")
        self.assertEqual(h.snow_line(self.screen, [
            one("0xa"), one("0xb", 2), one("0xc", hidden=True), one("0xd", 2, pinned=True),
            one("0xe", floating=True), one("0xf", monitor=1), one("0x0", mapped=False)], "rests", "=ring"),
            "1280.00;rests;=ring;0xa,1,10,52,630,658;0xb,0,10,52,630,658;0xc,0,10,52,630,658;0xd,1,10,52,630,658")
        self.assertTrue(h.snow_line(self.screen | {"transform": 1}, [], "hides").startswith("720.00;"))


class Looks(unittest.TestCase):
    def test_colors_are_the_decks(self):
        self.assertEqual(h.colors({"rainbow": ["#FF0000", "#00ff00"], "accent": "#ff0000", "accent2": "#0000FF"}), "ff0000,00ff00,0000ff")
        self.assertEqual(h.colors({"rainbow": None, "accent": "red"}).count(","), 2)

    def test_every_picture_in_the_list_is_ours_and_wide(self):
        known = json.loads((RAIN / "skies.json").read_text())
        for name, place in known.items():
            if not name:
                continue
            data = (RAIN.parent / "longboard/decks" / name).read_bytes()
            i = 2
            while data[i + 1] not in (0xC0, 0xC1, 0xC2):
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
            tall, wide = struct.unpack(">HH", data[i + 5:i + 9])
            self.assertAlmostEqual(wide / tall, h.PICTURE, 2, name)
            if "snow" in place:
                self.assertRegex(h.winks(place, 1920, 1200), r"\A=(\w+,[0-9a-f]{1,6},[0-9a-f]{1,6}(,-?[\d.]+){5}/([\d.:,-]*)(;=|\Z))+", name)
            for kind, *rest in place.get("snow", ()):
                self.assertIn(kind, ("ring", "glow", "light", "slip", "lamp", "ledge", "eclipse", "crescent"), name)
                if kind in ("light", "slip", "ledge"):
                    self.assertEqual(rest[-1], sorted(rest[-1], key=lambda p: p[0]), name)
            if year := place.get("year"):
                self.assertIn(len(year), (2, 3), name)
                self.assertTrue(all(0 < one <= 1 for one in year), name)
            self.assertTrue(place.get("zones") or place.get("snow") or year, name)
            if "ridge" not in place:  # A picture of open space has no hills and no water.
                self.assertNotIn("water", place)
                continue
            ridge = place["ridge"]
            self.assertEqual((ridge[0][0], ridge[-1][0]), (0, 1))
            self.assertEqual(ridge, sorted(ridge, key=lambda p: p[0]))
            self.assertTrue(all(y < place["water"][0] for _, y in ridge), name)

    def test_what_a_picture_does_with_snow_follows_it_too(self):
        place = {"snow": [["ring", "#d8f6ff", [0, .6], [.7, 1], .5], ["lamp", "#ffc98a", [.7, .75], .1], ["light", "rainbow", .04, [[0, .5], [1, .6]]],
                          ["ledge", 3, [[.4, .6], [.5, .65]]]]}
        self.assertEqual(h.winks(place, 1920, 1080), "=ring,d8f6ff,d8f6ff,0,0.6,0.7,1.0,0.5/;=lamp,ffc98a,ffc98a,0.7,0.75,0.1,0,0/;"
                         "=light,0,0,0.04,0,0,0,0/0.0:0.5,1.0:0.6;=ledge,0,0,3,0,0,0,0/0.4:0.6,0.5:0.65")
        # A square screen shows the middle of it. A tall ledge stays as deep, a lamp reaches as far on the picture.
        self.assertIn("=lamp,ffc98a,ffc98a,0.8556,0.75,0.1,", h.winks(place, 1080, 1080))
        self.assertEqual({h.winks(known, 1920, 1080) for known in (None, {}, {"zones": []})}, {"="})

    def test_a_sky_follows_its_picture_to_another_shape_of_screen(self):
        place = {"zones": [[.1, .9, .2, .5]], "water": [.7, .5], "ridge": [[0, .5], [1, .6]]}
        self.assertEqual(h.sky(place, 1920, 1080), "0.1,0.9,0.2,0.5/0.7,0.5/0.0,0.5:1.0,0.6")
        self.assertEqual(h.sky(place, 2560, 1600), "0.0556,0.9444,0.2,0.5/0.7,0.5/-0.0556,0.5:1.0556,0.6")
        self.assertEqual(h.sky(place, 3440, 1440).split("/")[1], "0.7687,0.5")  # cropped above and below
        self.assertEqual(h.sky(place, 1920, 1080, hills=False), "/0.7,0.5/")
        self.assertEqual(h.sky(None, 1920, 1080), "//")
        # The year stands beside what the picture is about, wherever the crop puts that. Only the show needs to know.
        self.assertEqual(h.sky(place | {"year": [.25, .3, .8]}, 2560, 1600, hills=False), "/0.7,0.5//0.2222,0.3,0.8")
        self.assertEqual(h.sky({"year": [.25, .3]}, 1920, 1080, hills=False), "///0.25,0.3")
        self.assertEqual(h.sky({"year": [.25, .3]}, 1920, 1080), "//")


if __name__ == "__main__":
    unittest.main()
