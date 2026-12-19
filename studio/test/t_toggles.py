"""Toggles uses the desktop owners, and never writes on a guessed or stale reading."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "studio"))
os.environ.update(HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE="1")
import system_controls as controls


class Toggles(unittest.TestCase):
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
        self.assertEqual(controls.snapshot("wifi")["label"], "Radio off")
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
                           ({"adapter": {"powered": False}, "devices": []}, "Radio off")]:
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
        catalog = controls.Catalog.__new__(controls.Catalog)
        catalog.pages = {}
        with tempfile.TemporaryDirectory() as d:
            marker = Path(d) / "bros-capabilities"
            marker.write_text("prism_toast 1\nstudio_settings 1\n")
            with patch.dict(os.environ, TS_NOCTALIA_CAPS=str(marker)):
                def visible():
                    return {c["id"] for c in controls.home(catalog)["cards"]} & controls.DESKTOP_PAGES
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

    def test_only_installed_mixed_keys_create_a_card(self):
        catalog = controls.Catalog.__new__(controls.Catalog)
        page = {"sections": [{"options": [{"key": "enabled"}]}]}
        catalog.pages = {"bruddy": (page, None)}
        result = controls.home(catalog)
        self.assertNotIn("bruddy", [c["id"] for c in result["cards"]])
        self.assertTrue(any(r["id"] == "studio" and r["key"] == "bruddy" for r in result["results"]))
        page["sections"][0]["options"].append({"key": "screen_awareness"})
        self.assertEqual([c["key"] for c in controls.home(catalog)["cards"] if c["id"] == "bruddy"],
                         ["screen_awareness"])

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
        data = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.home())))
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=str(data)))
        folder = data / "hyprbro/customize"
        folder.mkdir(parents=True)
        (folder / "bigbro.json").write_bytes((ROOT / "bigbro/customize/bigbro.json").read_bytes())
        catalog = controls.Catalog()
        _, _, pick = catalog.get("bigbro", "desk")
        self.assertEqual(pick["argv"], ["bro", "bigbro", "desk"])
        self.assertTrue(Path(pick["preview"]["image"].replace("{root}", str(ROOT))).is_file())
        links = controls.home(catalog)["results"]
        self.assertTrue(any(x["id"] == "studio" and x["key"] == "bigbro" and x.get("option") == "desk"
                            for x in links))

    def test_launchers_do_not_execute_arbitrary_links(self):
        for area, key in (("hardware", "../command"), ("wifi", "scan"), ("fit", "look"), ("bogus", "")):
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
