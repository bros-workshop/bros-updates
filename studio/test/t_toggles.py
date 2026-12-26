"""Toggles uses the desktop owners, and never writes on a guessed or stale reading."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "studio"))
os.environ.update(HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE="1")
import system_controls as controls
from model import Catalog


def installed(home, *names):
    """A catalog of the shipped page files, as an install lays them out."""
    folder = Path(home) / "hyprbro/customize"
    folder.mkdir(parents=True, exist_ok=True)
    for path in ROOT.glob("*/customize/*.json"):
        if not names or path.stem in names:
            (folder / path.name).write_bytes(path.read_bytes())
    with patch.dict(os.environ, XDG_DATA_HOME=str(home)):
        return controls.settings()


def cards(result):
    return [*result["first"], *(card for group in result["groups"] for card in group["cards"])]


class Launched(Exception):
    pass


class Toggles(unittest.TestCase):
    def opened(self, *args):
        """What a link starts: the window with its page and key, or None for a panel of the bar."""
        def start(path, argv):
            if Path(path).name == "bro-studio":
                raise Launched([word for word in argv[1:]])
            raise Launched(["toggles/" + os.environ["TOGGLES_PAGE"], os.environ.get("TOGGLES_KEY", "")])
        with patch.dict(os.environ), patch.object(os, "execv", side_effect=start), \
                patch.object(os, "execvp", side_effect=start):
            try:
                controls.main(list(args))
            except Launched as launch:
                return launch.args[0]

    def setUp(self):
        self.events = []
        self.states = {"wifi": False, "bluetooth": True}
        self.enterContext(patch.object(controls.afterglow, "msg", side_effect=self.message))
        self.enterContext(patch.object(controls.time, "sleep"))
        self.enterContext(patch.object(controls, "network_read", side_effect=self.network))

    def network(self, *args):
        if args == ("TYPE,STATE", "device", "status"):
            return "ethernet:connected\nwifi:disconnected"
        self.assertEqual(args, ("WIFI", "radio"))
        return "enabled" if self.states["wifi"] else "disabled"

    def message(self, command, *args, **kw):
        self.events.append([command, *args])
        if command == "status":
            return True, '{"barVisible":true}', ""
        if command == "settings-open":
            return True, "ok", ""
        if command == "wifi-status":
            return True, "on\n" if self.states["wifi"] else "off\n", ""
        if command == "bluetooth-devices":
            return True, json.dumps({"adapter": {"powered": self.states["bluetooth"]},
                                     "devices": [{"group": "connected"}, {"group": "saved"}]}), ""
        if command == "afterglow-status":
            return True, json.dumps(dict(state="off", warmth=35, softness=35, softness_matched=True,
                                         every_evening=False, schedule="evening", evening="20:00", morning="07:00")), ""
        if command == "panel-open":
            return True, "", ""
        if command in ("wifi-enable", "bluetooth-disable"):
            self.states[command.split("-")[0]] = command == "wifi-enable"
            return True, "", ""
        raise AssertionError(command)

    def test_open_panels_without_enabling_or_scanning(self):
        for area in ("bluetooth", "mixer", "wifi"):
            controls.main(["toggles", area])
        self.assertEqual(self.events, [["panel-open", "hyprbro/topshelf:" + panel]
                                       for panel in ("bluetooth", "audio", "wifi")])

    def test_radio_requires_readback(self):
        self.assertEqual(controls.snapshot("bluetooth")["label"], "1 connected")
        controls.change_radio("bluetooth", False)
        controls.change_radio("wifi", True)
        self.assertEqual(self.events[1:], [["bluetooth-devices"], ["bluetooth-disable"],
                                         ["bluetooth-devices"], ["wifi-status"], ["wifi-enable"],
                                         ["wifi-status"]])
        with self.assertRaises(ValueError):
            controls.change_radio("wifi", True)
        self.assertEqual(self.events.count(["wifi-enable"]), 1)

    def test_wifi_never_infers_radio_power_from_missing_readings(self):
        for devices, label in [("", "Unavailable"), ("bad", "Unavailable"), ("ethernet:connected", "No adapter")]:
            with patch.object(controls, "network_read", return_value=devices):
                self.assertEqual(controls.snapshot("wifi"), {"label": label})
                with self.assertRaises(ValueError):
                    controls.change_radio("wifi", True)
        self.assertEqual(self.events, [])
        with patch.object(controls, "network_read", side_effect=["wifi:unavailable", "unknown"]):
            self.assertEqual(controls.snapshot("wifi"), {"label": "Unavailable"})

    def test_wifi_connection_and_power_are_distinct_and_writes_need_both_owners(self):
        self.assertEqual(controls.snapshot("wifi")["label"], "Wi-Fi is off")
        self.states["wifi"] = True
        self.assertFalse(controls.snapshot("wifi")["connected"])
        with patch.object(controls, "network_read", side_effect=["wifi:connected", "enabled"] * 2):
            self.states["wifi"] = False
            self.assertEqual(controls.snapshot("wifi"), dict(on=True, connected=True, canChange=False, label="Connected"))
            with self.assertRaises(ValueError):
                controls.change_radio("wifi", False)
        self.assertNotIn(["wifi-disable"], self.events)

    def test_bluetooth_absent_unreadable_and_disconnected(self):
        for doc, label in [({"service": "unavailable"}, "Service unavailable"),
                           ({"adapter": None}, "No adapter"), ({}, "Unavailable"),
                           ({"adapter": {"powered": True}, "devices": []}, "On · Not connected"),
                           ({"adapter": {"powered": False}, "devices": []}, "Bluetooth is off")]:
            with patch.object(controls, "shell", return_value=json.dumps(doc)):
                result = controls.snapshot("bluetooth")
                self.assertEqual(result["label"], label)
                self.assertFalse(result.get("connected"))
                self.assertEqual("on" in result, bool(doc.get("adapter")))

    def test_bluetooth_software_block_can_be_cleared_but_hardware_block_cannot(self):
        def blocked(kind):
            return json.dumps({"adapter": {"blocked": kind, "powered": False}, "devices": []})
        on = json.dumps({"adapter": {"powered": True}, "devices": []})
        with patch.object(controls, "shell", side_effect=[blocked("soft"), "ok", on]) as shell:
            controls.change_radio("bluetooth", True)
            self.assertEqual([c.args[0] for c in shell.call_args_list],
                             ["bluetooth-devices", "bluetooth-enable", "bluetooth-devices"])
        with patch.object(controls, "shell", return_value=blocked("hard")) as shell:
            with self.assertRaises(ValueError):
                controls.change_radio("bluetooth", True)
            shell.assert_called_once_with("bluetooth-devices")

    def test_desktop_routes_follow_running_shell_even_during_upgrade(self):
        catalog = Catalog.__new__(Catalog)
        catalog.pages = {}
        with tempfile.TemporaryDirectory() as d:
            marker = Path(d) / "bros-capabilities"
            marker.write_text("prism_toast 1\nstudio_settings 1\n")
            with patch.dict(os.environ, TS_NOCTALIA_CAPS=str(marker)):
                def visible():
                    return {c["id"] for c in cards(controls.home(catalog))} & controls.DESKTOP_PAGES
                self.assertFalse(visible())
                for page in controls.DESKTOP_PAGES:
                    controls.route(page)
                    self.assertEqual(self.events[-1], ["settings-open", page])
                with patch.object(controls.afterglow, "msg", return_value=(False, "", "")):
                    self.assertEqual(visible(), controls.DESKTOP_PAGES)
                    marker.write_text("prism_toast 1\n")
                    self.assertFalse(visible())
                status = '{"barVisible":true,"bros_studio_settings":1}'
                with patch.object(controls.afterglow, "msg", return_value=(True, status, "")):
                    self.assertEqual(visible(), controls.DESKTOP_PAGES)

    def test_the_home_has_a_card_for_what_is_installed(self):
        data = self.enterContext(tempfile.TemporaryDirectory())
        few = controls.home(installed(data, "fit", "zone"))
        shown = {card["id"] for card in cards(few)}
        self.assertIn("fit", shown)
        self.assertFalse({"zone", "bruddy", "boombox"} & shown)
        # A setting that is not in Toggles opens Studio there.
        self.assertIn(("@studio", "zone", "saver"), {(r["id"], r["key"], r.get("option")) for r in few["results"]})
        result = controls.home(installed(data))
        for group in result["groups"]:
            self.assertTrue(group["title"] and group["cards"])
        placed = {name for _, names in controls.GROUPS for name in names} | set(controls.FIRST)
        own = [card["id"] for card in cards(result)]
        self.assertEqual(len(own), len(set(own)))
        self.assertLessEqual(set(own), placed, "a card without a group lands under the last heading")
        for card in cards(result):
            self.assertTrue(card["title"] and 0 < len(card["detail"].split()) <= 3, card)
        self.assertFalse(set(controls.WITHIN) & set(own))

    def test_every_setting_opens_in_the_window_it_is_in(self):
        data = self.enterContext(tempfile.TemporaryDirectory())
        catalog = installed(data)
        self.enterContext(patch.object(controls, "settings", return_value=catalog))
        # Its old address, its new one, and a page that has settings in both.
        for link, place in (
                (("open", "@studio", "zone", "ac.idle"), ["--toggles", "saving", "zone.ac.idle"]),
                (("toggles", "zone"), ["--toggles", "saving", "zone.ac.idle"]),
                (("open", "@studio", "zone"), ["--studio", "zone"]),
                (("open", "@studio", "boombox"), ["--toggles", "boombox"]),
                (("open", "@studio", "bigbro", "desk"), ["--toggles", "bigbro", "desk"]),
                (("open", "@studio", "welcome", "motion"), ["--toggles", "motion", "welcome.motion"]),
                (("open", "@studio", "welcome", "route"), ["--toggles", "walkthrough", "welcome.route"]),
                (("open", "@studio", "topshelf", "charger_sound"), ["--toggles", "boombox", "topshelf.charger_sound"]),
                (("open", "@studio", "topshelf", "toasts"), ["--studio", "popups", "messages"]),
                (("toggles", "notices", "notifications.swipe"), ["--studio", "notices", "notifications.swipe"]),
                (("toggles", "notices"), ["--toggles", "notices"]),
                (("open", "@studio", "notices"), ["--studio", "notices"]),
                (("toggles", "fit", "look"), ["--studio", "fit", "look"]),
                (("toggles", "fit"), ["--toggles", "fit"]),
                (("open", "@studio", "studio"), ["--toggles", "studio"]),
                (("open", "@studio"), []),
                (("open", "@studio", "clock", "clock.zone"), ["toggles/clock", "clock.zone"]),
                (("toggles", "clock"), ["toggles/clock", ""]),
                (("open", "@studio", "afterglow"), ["toggles/afterglow", ""]),
                # What the card says.
                (("toggles", "send"), ["--toggles", "saving"]),
                (("toggles", "Big", "Bro"), ["--toggles", "bigbro"]),
                (("toggles", "less", "motion"), ["--toggles", "motion"]),
                (("toggles", "caps", "lock"), ["toggles/caps", ""]),
                (("toggles", "keyboard"), ["--toggles", "keyboard"]),
                (("open", "@studio", "energy"), ["--toggles", "saving"]),
                (("open", "@studio", "popups"), ["--studio", "popups"])):
            with self.subTest(link=link):
                self.assertEqual(self.opened(*link), place)
        self.assertIsNone(self.opened("open", "@studio", "topshelf", "bluetooth_panel"))
        self.assertEqual(self.events[-1], ["panel-open", "hyprbro/topshelf:bluetooth"])
        # Every result of a search leads to a page that has it.
        for result in controls.home(catalog)["results"]:
            window, page, key = ("studio", result["key"], result.get("option", "")) if result["id"] == "@studio" else \
                ("toggles", result["id"], result["key"])
            if page in controls.OWN:
                continue
            self.assertEqual(catalog.place(page, key, window), (window, page, key), result)

    def test_unavailable_or_incomplete_light_has_no_editable_state(self):
        for state in ("unsupported", "refused", "off", "unknown"):
            with patch.object(controls.afterglow, "request", return_value={"state": state, "warmth": 30}):
                current = controls.afterglow_editor(["read"])["current"]
                self.assertNotIn("state", current)
                self.assertEqual(current["label"], "Unavailable")

    def test_mixer_reads_the_effective_output_from_the_public_state(self):
        graph = {"default": {"output": {"chosen": "headset", "effective": "speakers"}},
                 "devices": [{"kind": "input", "name": "mic", "volume": 80, "mute": True},
                             {"kind": "output", "name": "speakers", "volume": 62, "mute": False}]}
        with patch.dict(os.environ, PIPEWIRE_REMOTE="test"), patch.object(controls.subprocess, "run") as run:
            run.return_value.stdout = json.dumps(graph)
            self.assertEqual(controls.snapshot("mixer"), {"level": 62, "label": "62%"})
            self.assertEqual(run.call_args.args[0][1:], ["state", "--json"])
            graph["devices"][1]["volume"] = None
            run.return_value.stdout = json.dumps(graph)
            self.assertEqual(controls.snapshot("mixer"), {"label": "Level unknown"})
            graph["devices"][1]["mute"] = True
            run.return_value.stdout = json.dumps(graph)
            self.assertEqual(controls.snapshot("mixer")["label"], "Muted")
            graph["devices"].pop()
            run.return_value.stdout = json.dumps(graph)
            self.assertEqual(controls.snapshot("mixer")["label"], "No output")

    def test_unavailable_hard_block_and_lost_write(self):
        for name, response in (("wifi", "unknown"), ("bluetooth", '{"adapter":{"blocked":"hard"}}'),
                               ("bluetooth", '{"adapter":{"powered":"false"}}')):
            with patch.object(controls.afterglow, "msg", return_value=(True, response, "")) as msg:
                with self.assertRaises(ValueError):
                    controls.change_radio(name, True)
                self.assertEqual(msg.call_count, 1)
        with patch.dict(controls.READ, wifi=lambda: {"on": False}):
            with self.assertRaisesRegex(ValueError, "confirmed"):
                controls.change_radio("wifi", True)
        self.assertEqual(self.events, [["wifi-enable"]])

    def test_night_light_preview_and_city_search_are_read_only(self):
        preview = controls.afterglow_editor(["read"])
        self.assertEqual(preview["current"]["warmth"], 35)
        self.assertEqual(len(preview["curve"]), 101)
        self.assertGreater(preview["curve"][0][0], preview["curve"][-1][0])
        self.assertIn("Lisbon, Portugal", controls.afterglow_editor(["cities", "Lisbon"])["choices"])
        self.assertEqual(self.events, [["afterglow-status"]])

    def test_desk_setup_opens_the_review_from_studio_and_toggles_search(self):
        catalog = installed(self.enterContext(tempfile.TemporaryDirectory()), "bigbro")
        _, _, pick = catalog.get("bigbro", "desk")
        self.assertEqual(pick["argv"], ["bro", "bigbro", "desk"])
        self.assertTrue(Path(pick["preview"]["image"].replace("{root}", str(ROOT))).is_file())
        links = controls.home(catalog)["results"]
        self.assertTrue(any(x["id"] == "bigbro" and x["key"] == "desk" for x in links))

    def test_forgetting_the_clipboard_is_found_in_toggles(self):
        found = controls.home(installed(self.enterContext(tempfile.TemporaryDirectory()), "privacy"))
        switch = next(r for r in found["results"] if r["key"] == "privacy.forget")
        card = next(c for group in found["groups"] for c in group["cards"] if c["id"] == switch["id"] == "privacy")
        for word in ("clipboard", "forget", "history"):
            self.assertIn(word, switch["terms"].lower())
            self.assertIn(word, card["terms"].lower())

    def test_the_tour_shows_the_home_toggles_opens_on(self):
        drawn = (ROOT / "walkthrough/ui/PracticeToggles.qml").read_text()
        names = re.search(r"readonly property var names: \(\{(.*?)\n    \}\)", drawn, re.S)[1]
        names = json.loads("{" + names.rstrip().rstrip(",") + "}")
        with patch.object(controls, "desktop_capability", return_value=True):
            home = controls.home(installed(self.enterContext(tempfile.TemporaryDirectory())))
        row = lambda card: [card["id"], card["title"], card["detail"]]
        self.assertEqual(names.pop(""), [row(card) for card in home["first"]])
        self.assertEqual(names, {group["title"]: [row(card) for card in group["cards"]] for group in home["groups"]})

    def test_the_clock_page_finds_its_words_without_the_settings_catalog(self):
        # This test's own imports would hide a missing path, so ask a fresh Python.
        done = subprocess.run([sys.executable, "-IB", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import system_controls, clock_form;"
                               " sys.exit('model' in sys.modules)", str(ROOT / "studio")], capture_output=True, text=True,
                              env=dict(os.environ, HYPRBRO_ROOT=str(ROOT)))
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_a_held_slider_shows_on_the_screen_and_saves_nothing(self):
        said = [(True, '{"state": "off"}', ""), (True, '{"state": "off", "error": "Another program has it."}', ""), (False, "", "unknown command")]
        with patch.object(controls.afterglow, "msg", side_effect=said) as msg, patch("builtins.print") as out, \
                patch.object(sys, "stdin", ["70 matched\n", "70 40\n", "0 0\n", "--help x\n", "70\n"]):
            controls.main(["light", "try"])
        self.assertEqual([c.args for c in msg.call_args_list], [("afterglow-try", "70", "matched"), ("afterglow-try", "70", "40"), ("afterglow-try", "0", "0")])
        self.assertEqual([c.args[0] for c in out.call_args_list], ["true", "false", "false", "false", "false"])

    def test_clock_is_a_page_of_toggles_and_reads_its_owner_again_after_a_change(self):
        catalog = self.enterContext(patch.object(controls, "settings")).return_value
        catalog.place.return_value = "toggles", "clock", "clock.zone"
        catalog.pages = {"clock": ({"own_editor": True}, None)}
        with patch.dict(os.environ), patch.object(os, "execvp", side_effect=SystemExit) as run:
            with self.assertRaises(SystemExit):
                controls.main(["toggles", "clock", "clock.zone"])
            self.assertEqual((os.environ["TOGGLES_PAGE"], os.environ["TOGGLES_KEY"]), ("clock", "clock.zone"))
            self.assertTrue(run.call_args.args[1][-1].endswith("/toggles/shell.qml"))
        now = {"clock.zone": "America/Denver", "clock.internet": True, "clock.server": "time.cloudflare.com"}
        bar = {"form": "%-d %^b %-I:%M %p", "own": True, "style": "one-line", "rooms": [["eDP-1", 6, 0.84, False]]}
        said = [subprocess.CompletedProcess([], 0, text, "") for text in ("It’s set.\n", json.dumps(now), json.dumps(bar), "Inter")]
        with patch.object(controls.subprocess, "run", side_effect=said) as run:
            reply = controls.clock(["set", "internet", "on"])
        self.assertEqual([c.args[0][1:] for c in run.call_args_list], [["set", "internet", "on"], ["get"], ["clock"], ["-f", "%{family[0]}", "sans-serif"]])
        self.assertEqual(reply["said"], "It’s set.")
        shown = reply["current"].pop("bar")
        self.assertEqual(reply["current"], dict(zone="America/Denver", internet=True, server="time.cloudflare.com",
                                                twelve=True))
        self.assertEqual([part["part"] for part in shown["lines"][0] if part["part"]], ["day", "month", "hour", "minute", "half"])
        self.assertEqual([screen for screen, _ in shown["less"]], ["eDP-1"])
        self.assertIs(shown["twelve"], True)     # which of the two hour buttons is on
        refused = subprocess.CompletedProcess([], 1, "", "Setting the clock needs your password.\n")
        with patch.object(controls.subprocess, "run", return_value=refused):
            with self.assertRaisesRegex(ValueError, "needs your password"):
                controls.clock(["set", "internet", "on"])

    def test_home_base_shows_what_the_lock_screen_saved(self):
        now = {"networks": [{"uuid": "one", "name": "Home", "rule": "connected"}], "chosen": 1, "now": "connected", "at": "one"}
        said = [subprocess.CompletedProcess([], 0, text, "") for text in ("Home Base: Home.\nAnd more.\n", json.dumps(now))]
        with patch.object(controls.subprocess, "run", side_effect=said) as run:
            self.assertEqual(controls.home_base(["set", "connected", "one"]), {"said": "Home Base: Home.", "current": now})
        self.assertEqual([c.args[0][1:] for c in run.call_args_list], [["set", "connected", "one"], ["read"]])
        refused = subprocess.CompletedProcess([], 1, "", "Anybody can copy an open network.\n")
        with patch.object(controls.subprocess, "run", return_value=refused):
            with self.assertRaisesRegex(ValueError, "copy an open network"):
                controls.home_base(["set", "connected", "two"])
            for args in ([], ["set", "always", "one"], ["set", "connected"], ["ask", "0"]):
                with self.assertRaisesRegex(ValueError, "Choose a network"):
                    controls.home_base(args)
        # What a shell says about a missing program is not for people.
        broken = "/somewhere/bro-home-base: line 13: /somewhere/bouncer: No such file or directory\n"
        for args, code in ((["read"], 127), (["read"], 1), (["clear"], 126)):
            with patch.object(controls.subprocess, "run", return_value=subprocess.CompletedProcess([], code, "", broken)):
                with self.assertRaisesRegex(ValueError, "^The lock screen’s settings couldn’t be read.$"):
                    controls.home_base(args)

    def test_launchers_do_not_execute_arbitrary_links(self):
        for area, key in (("hardware", "../command"), ("wifi", "scan"), ("fit", "../look"), ("bogus", "")):
            with self.assertRaises(ValueError):
                controls.route(area, key)
        with patch.dict(os.environ), patch.object(os, "execvp", side_effect=SystemExit) as run:
            with self.assertRaises(SystemExit):
                controls.main(["hardware", "keyboard"])
            self.assertEqual(os.environ["TOGGLES_PAGE"], "hardware")
            self.assertEqual(os.environ["HARDWARE_PAGE"], "keyboard")
            self.assertTrue(run.call_args.args[1][-1].endswith("/toggles/shell.qml"))
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    unittest.main()
