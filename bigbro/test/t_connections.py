"""tools/testguard run python3 -IB bigbro/test/t_connections.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import ROOT, SessionCase
from hardware.lib import ui_inventory
from hardware.test.test_gamepads import Tree
import connections
import decision
import words as w

STATUS = "nmcli -t -f DEVICE,TYPE,STATE device status"
RADIO = "nmcli -t -f WIFI radio"
CACHE = "nmcli -t -f DEVICE,IN-USE,SSID,SIGNAL device wifi list --rescan no"
BT = "noctalia msg bluetooth-devices"


class ConnectionChecks(SessionCase):
    def setUp(self):
        super().setUp()
        self.tree = Tree(Path.home())
        self.proc = Path.home() / "proc"
        (self.proc / "net").mkdir(parents=True)
        self.replies = {STATUS: "wlan0:wifi:connected", RADIO: "enabled", CACHE: "wlan0:*:Studio:62", BT: ""}
        self.calls = []
        self.now = 0
        self.s.devices.links = connections.Connections(
            root=self.tree.root, proc=self.proc, run=self.owner, time=lambda: self.now)

    def owner(self, *args):
        self.calls.append(" ".join(args))
        # Any new verb, including an implicit rescan, fails the test.
        return self.replies[self.calls[-1]]

    def add(self, name="wlan0", **attrs):
        card = self.tree.make("class/net/" + name, type="1", **attrs)
        (card / "device").symlink_to(self.tree.make("devices/pci/" + name))
        if name.startswith("wlan"):
            (card / "wireless").mkdir()
        return card

    def route(self, *items):
        (self.proc / "net/route").write_text("".join(
            f"{name} 00000000 1010A8C0 0003 0 0 {metric} 00000000 0 0 0\n" for name, metric in items))

    def test_no_card_or_services_and_never_a_write(self):
        info = self.ask("My wifi isn't working")
        self.assertEqual(info["title"], w.RADIO["missing"][0])
        self.assertEqual(info.get("ability"), "network.wifi")
        self.assertIn(w.RETRY, info["written"])
        self.assertFalse(self.calls)
        self.add()
        self.replies[STATUS] = ""
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected page or command")):
            info = self.pick(info, w.RETRY)
            self.assertEqual(info["title"], w.RADIO["unknown"][0])
            self.assertEqual(self.ask("Do not turn Wi-Fi on")["title"], w.LEAVE)
            self.assertNotIn("testing", self.ask("Wi-Fi doesn't work and hide my battery"))
        self.assertFalse(self.local.exists())

    def test_off_idle_software_and_physical_switch_are_different(self):
        self.add()
        self.replies[RADIO] = "disabled"
        self.assertEqual(self.ask("Why can't I get on Wi-Fi?")["title"], w.RADIO["off"][0])
        self.replies.update({RADIO: "enabled", STATUS: "wlan0:wifi:disconnected"})
        phrase = "Am I connected to Wi-Fi or is the radio just on?"
        self.assertEqual(self.ask(phrase)["title"], w.RADIO["idle"][0])
        path = self.tree.make("class/rfkill/rfkill1", type="wlan", hard=0, soft=1)
        self.tree.make("class/rfkill/rfkill2", type="bluetooth", hard=1, soft=1)
        self.assertEqual(self.ask("Why does Wi‑Fi say it’s blocked?")["title"], w.RADIO["software"][0])
        (path / "hard").write_text("1")
        self.assertEqual(self.ask("My wireless connection is down")["title"], w.RADIO["hardware"][0])
        self.assertNotIn(CACHE, self.calls)
        self.replies[STATUS] = "wlan0:wifi:connected"
        blocked = self.ask("Why is Wi-Fi blocked?")
        self.assertEqual(blocked["title"], w.RADIO["hardware"][0])
        self.assertNotIn("Studio", blocked["written"])

    def test_named_network_hides_nearby_data_and_compares_on_request_only(self):
        self.add()
        self.route(("wlan0", 80))
        self.replies[CACHE] = "wlan0:*:Cafe\\:East:78\nwlan0: :Secret:83"
        route = self.send("choose", id="network")
        self.assertEqual(route["title"], w.ROUTE_ONE.format(links=w.WIFI))
        self.assertEqual(len(route["choices"]), 3)
        view = self.pick(route, w.WIFI)
        self.assertIn("Cafe:East", view["spoken"])
        self.assertNotIn("Secret", str(view))
        self.assertIn(w.SIGNAL_ONCE.format(value=78), view["body"])
        self.calls.clear()
        self.send("sample")
        self.send("sample")
        self.assertFalse(self.calls)
        self.now += 8
        self.replies[CACHE] = "wlan0:*:Cafe\\:East:31"
        compare = self.ask("Has the Wi-Fi signal been dropping?")
        self.assertIn("78% 8 seconds ago", compare["body"])
        self.assertIn("31%", compare["body"])
        self.assertIn(w.WIFI_NEAR, compare["body"])
        self.assertEqual(self.calls, [STATUS, RADIO, CACHE])
        self.send("fold")
        self.send("open")
        self.now += 4
        self.assertIn(w.SIGNAL_ONCE.format(value=31), self.ask("WiFi")["body"])

    def test_no_history_across_network_changes_ambiguity_or_a_gap(self):
        self.add()
        self.ask("Wi-Fi")
        self.now = 2
        self.replies[CACHE] = "wlan0:*:House:88"
        view = self.ask("Wi Fi")
        self.assertIn(w.SIGNAL_ONCE.format(value=88), view["body"])
        self.now = 63
        self.assertIn(w.SIGNAL_ONCE.format(value=88), self.pick(view, w.RETRY)["body"])
        self.replies[CACHE] += "\nwlan0:*:Other:20"
        answer = self.ask("Why is Wi-Fi slow?")
        self.assertNotIn("House", answer["written"])
        self.assertNotIn("Other", answer["written"])
        self.assertNotIn("88%", answer["written"])

    def test_ethernet_carrier_speed_before_and_after(self):
        self.add()
        cable = self.add("eth0", carrier=0, speed=1000, duplex="full")
        self.route(("wlan0", 600))
        self.replies[STATUS] += "\neth0:ethernet:disconnected"
        view = self.ask("What speed did this network cable negotiate?")
        self.assertEqual(view["title"], w.CABLE["disconnected"][0])
        self.assertNotIn("1,000", view["written"])
        (cable / "carrier").write_text("1")
        self.replies[STATUS] = self.replies[STATUS].replace("disconnected", "connected")
        self.route(("wlan0", 600), ("eth0", 100))
        self.now = 8
        view = self.ask("Did plugging in the cable switch me to Ethernet?")
        self.assertIn("1,000 Mb/s", view["title"])
        self.assertIn(w.DUPLEX["full"], view["title"])
        self.assertIn(w.CABLE_PREVIOUS.format(links=w.WIFI), view["body"])
        self.assertIn(w.ROUTE_ONE.format(links=w.WIRED), view["body"])
        self.assertEqual(self.ask("Which connection am I using right now?")["title"],
                         w.ROUTE_ONE.format(links=w.WIRED))

    def test_equal_cost_different_families_reject_routes_and_local_tunnel(self):
        self.add()
        self.add("eth0", carrier="1")
        self.route(("wlan0", 20), ("eth0", 20))
        self.assertIn("Ethernet, Wi-Fi", self.ask("Am I using Wi-Fi or Ethernet?")["title"])
        self.route(("wlan0", 50), ("eth0", 20))
        null = "0" * 32
        (self.proc / "net/ipv6_route").write_text(
            f"{null} 00 {null} 00 {null} 00000010 0 0 00000001 tun0\n"
            f"{null} 00 {null} 00 {null} 00000001 0 0 00000201 bad\n")
        answer = self.ask("I'm offline")
        self.assertIn("Ethernet, tun0", answer["title"])
        self.assertNotIn("bad", answer["title"])
        self.assertNotIn("on the internet", answer["written"])

    def test_bluetooth_named_links_only_without_addresses_or_discovery(self):
        self.replies[BT] = json.dumps({"adapter": {"powered": True}, "devices": [
            {"name": "Buds", "connected": True, "battery": 80, "address": "02:01:04:AA:BB:CC"},
            {"name": "Old", "paired": True, "connected": False, "address": "02:01:04:33:44:55"},
            {"name": "Stranger", "connected": False}]})
        result = self.ask("Which Bluetooth devices are actually connected?")
        self.assertIn("Buds", result["written"])
        self.assertIn("Buds", result["spoken"])
        for item in ("AA:BB", "Old", "Stranger"):
            self.assertNotIn(item, repr(result))
        self.replies[BT] = '{"adapter":{"powered":false}}'
        self.assertEqual(self.ask("Is Bluetooth turned on?")["title"], w.BT_STATES["Radio off"][0])
        self.assertEqual(self.calls, [BT, BT])
        self.assertIsNone(connections.intent("move discord to my bluetooth headphones"))

    def test_direct_bluetooth_controls_require_a_click(self):
        with patch("devices.subprocess.run") as run:
            run.return_value.returncode = 0
            card = self.ask("Is Bluetooth turned on?")
            run.assert_not_called()
            self.assertTrue(self.pick(card, w.BT_CONTROLS)["handoff"])
            self.assertEqual(run.call_args.args[0], [str(ROOT / "bin/bro"), "bluetooth", "open"])
            self.pick(card, w.BT_CONTROLS)
            run.assert_called_once()
            run.return_value.returncode = 1
            card = self.ask("Which Bluetooth devices are connected?")
            self.assertEqual(self.pick(card, w.BT_CONTROLS)["title"], w.BT_UNAVAILABLE)

    def test_a_request_to_change_something_is_not_a_question_about_it(self):
        for text, name in (("turn off wifi", "plugged.wifi"), ("wi-fi off", "plugged.wifi"), ("airplane mode on", "plugged.airplane"),
                           ("eject my usb drive", "plugged.eject")):
            self.assertEqual(self.s.actions["plugged"].intent(decision.normalized(text))[0], name)
            self.assertIsNone(connections.intent(text))
        self.assertEqual(connections.intent("is my wifi on"), "network.wifi")
        self.assertEqual(connections.intent("switch to ethernet"), "network.ethernet")

    def test_page_only_on_click_and_in_status_mode(self):
        with patch("subprocess.Popen") as popen:
            self.ask("Is Bluetooth turned on?")
            self.ask(w.OPEN_HARDWARE)
            popen.assert_not_called()
            card = self.ask("Which Bluetooth devices are connected?")
            self.assertTrue(self.pick(card, w.OPEN_HARDWARE)["handoff"])
            popen.assert_called_once()
            self.assertEqual(popen.call_args.args[0], [str(ROOT / "bin/bro"), "hardware", "bluetooth"])
            self.assertEqual(popen.call_args.kwargs["env"]["HYPRBRO_HARDWARE_STATUS_ONLY"], "1")
            self.pick(card, w.OPEN_HARDWARE)
            popen.assert_called_once()
        with patch.dict(os.environ, HYPRBRO_HARDWARE_STATUS_ONLY="1"):
            self.assertIsNone(ui_inventory.live_page().open_printers)
        with patch.dict(os.environ, HYPRBRO_HARDWARE_STATUS_ONLY=""):
            self.assertIs(ui_inventory.live_page().open_printers, ui_inventory.ui_printing.local)


if __name__ == "__main__":
    unittest.main()
