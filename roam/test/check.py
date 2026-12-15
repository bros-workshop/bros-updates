import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import roam as r
import radio

class Fixture:
    def __init__(self):
        self.client = Mock()
        self.client.get_dbus_name_owner.return_value = ":1.1"
        self.device = Mock(spec=r.NM.DeviceWifi)
        self.ap = self.radio("1", 42, 2412)
        self.other = self.radio("2", 76, 5180)
        self.profile = Mock()
        self.profile.get_path.return_value = "/profile/1"
        self.device.get_path.return_value = "/device/1"
        self.profile.get_setting_wireless_security.return_value.get_key_mgmt.return_value = "sae"
        self.profile.get_setting_wireless.return_value.get_bssid.return_value = None
        self.client.get_devices.return_value = [self.device]
        d = self.device
        d.get_state.return_value = r.NM.DeviceState.ACTIVATED
        d.get_mode.return_value = self.ap.get_mode()
        d.get_active_access_point.return_value = self.ap
        d.get_access_points.return_value = [self.ap, self.other]
        d.get_active_connection.return_value.get_connection.return_value = self.profile
        d.get_active_connection.return_value.get_path.return_value = "/session/1"
        d.get_applied_connection.return_value = self.profile, 1
        d.get_metered.return_value = r.NM.Metered.NO
        self.now = 101
        self.scan(100)

    def scan(self, second):
        self.now = second + 1
        self.device.get_last_scan.return_value = second * 1000
        self.other.get_last_seen.return_value = second

    def radio(self, name, strength, frequency):
        ap = Mock()
        ap.get_ssid.return_value.equal.side_effect = lambda ssid: ssid.get_data() == b"test"
        ap.get_ssid.return_value.get_data.return_value = b"test"
        ap.get_mode.return_value = getattr(r.NM, "80211Mode").INFRA
        ap.get_path.return_value = "/org/freedesktop/NetworkManager/AccessPoint/" + name
        ap.get_strength.return_value = strength
        ap.get_frequency.return_value = frequency
        for f in (ap.get_flags, ap.get_rsn_flags, ap.get_wpa_flags):
            f.return_value = 1
        ap.get_bssid.return_value = "02:00:00:00:00:0" + name
        return ap

class Test(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        for p in (patch.object(r.NM.Client, "new", return_value=self.f.client),
                  patch.object(radio, "uptime", side_effect=lambda: self.f.now),
                  patch.object(r, "uptime", side_effect=lambda: self.f.now),
                  patch.dict(os.environ, HYPRBRO_NO_LIVE="0"),
                  patch.object(r, "counters", return_value=0),
                  patch.object(r, "seamless", return_value=True)):
            p.start()
            self.addCleanup(p.stop)
        self.run_cmd = self.enterContext(patch.object(r.subprocess, "run", return_value=Mock(returncode=0)))
        self.prev = {}

    def sample(self):
        self.prev, _ = r.sample(self.prev, "auto")

    def test_sticky(self):
        self.sample()
        self.sample()
        self.run_cmd.assert_not_called()
        self.f.scan(112)
        self.sample()
        self.run_cmd.assert_called_once()
        self.f.scan(120)
        self.sample()
        self.assertIn("cooling", self.prev["reason"])

    def test_pingpong(self):
        for n, strength in enumerate([75, 46, 75, 46]):
            self.f.scan(100+n*12)
            self.f.other.get_strength.return_value = strength
            self.sample()
        self.run_cmd.assert_not_called()

    def test_passive_recording(self):
        fixture = json.loads(Path(__file__).with_name("observation.json").read_text())
        self.f.device.get_access_points.return_value = [self.f.ap]
        for seconds, signal in zip(fixture["seconds"], fixture["signal"]):
            self.f.now = 100 + seconds
            self.f.ap.get_strength.return_value = signal
            self.sample()
        self.run_cmd.assert_not_called()

    def test_manual_fallback(self):
        with patch.object(r, "seamless", return_value=False):
            self.sample()
            self.f.scan(115)
            self.prev, token = r.sample(self.prev, "check")
            bus = self.f.client.get_dbus_connection.return_value
            bus.call_sync.assert_not_called()
            self.prev, _ = r.sample(self.prev, "confirmed", token)
            args = bus.call_sync.call_args.args
            self.assertEqual(args[3], "ActivateConnection")
            self.assertEqual(args[4].unpack(), ("/profile/1", "/device/1", self.f.other.get_path()))
            self.run_cmd.assert_not_called()

    def test_panel_validates_fresh_candidate_and_owner(self):
        first, _ = r.sample({}, "check")
        with patch.object(r, "state", return_value=first):
            self.assertFalse(r.panel_status()["stronger"])
        self.f.scan(115)
        report, _ = r.sample(first, "check")
        with patch.object(r, "state", return_value=report):
            data = r.panel_status()
            self.assertEqual(data["bssid"], self.f.ap.get_bssid())
            self.assertTrue(data["stronger"])
            self.assertTrue(data["can_hop"])
            self.assertEqual(data["token"], [report["context"], "2", "seamless"])
            report["attempt"] = self.f.now
            cooling = r.panel_status()
            self.assertTrue(cooling["stronger"])
            self.assertFalse(cooling["can_hop"])
            self.assertIn("cooling", cooling["reason"])
            report["attempt"] = -10000
            with patch.object(r, "paused", return_value=True):
                self.assertEqual(r.panel_status(), {})
            with patch.dict(os.environ, HYPRBRO_NO_LIVE="1"):
                self.assertEqual(r.panel_status(), {})
            self.f.client.get_dbus_name_owner.return_value = ":1.2"
            self.assertEqual(r.panel_status(), {})
            self.f.client.get_dbus_name_owner.return_value = ":1.1"
            self.f.other.get_strength.return_value = 44
            self.assertFalse(r.panel_status()["stronger"])
            self.f.now = 145
            self.assertEqual(r.panel_status(), {})
        self.run_cmd.assert_not_called()

    def test_terminal_rechecks_the_panels_candidate(self):
        with patch.object(r, "evaluate", return_value=("Ready", (["new owner"], "7", "seamless"))) as check, \
                patch.dict(os.environ, HYPRBRO_ROAM_PANEL_TOKEN='[["old owner"],"7","seamless"]'), \
                patch.object(sys, "argv", ["bro-roam", "now"]), patch("builtins.print") as output:
            r.main()
        check.assert_called_once_with("check")
        self.assertIn("candidate changed", output.call_args.args[0])
        self.run_cmd.assert_not_called()

    def test_old_observation(self):
        self.sample()
        self.f.scan(115)
        self.f.other.get_last_seen.return_value = 100
        self.sample()
        self.assertFalse(self.prev["candidates"])

    def test_guards(self):
        for member, val in [(self.f.device.get_metered, r.NM.Metered.YES),
                            (self.f.profile.get_setting_wireless.return_value.get_bssid, "pinned"),
                            (self.f.profile.get_setting_ip4_config.return_value.get_method, "shared")]:
            prior = member.return_value
            member.return_value = val
            with self.assertRaises(ValueError):
                radio.eligible(self.f.client)
            member.return_value = prior
        for member, val in [(self.f.other.get_ssid.return_value.get_data, b"other"),
                            (self.f.other.get_rsn_flags, 7), (self.f.other.connection_valid, False),
                            (self.f.device.get_access_points, [self.f.ap])]:
            prior = member.return_value
            member.return_value = val
            self.assertEqual(radio.eligible(self.f.client)[-1], [])
            member.return_value = prior

    def test_decision(self):
        rows = [dict(id="1", strength=73, band=5),dict(id="2", strength=75, band=2.4)]
        for game, busy in ((True, False), (False, True)):
            self.assertIsNone(r.decide(45, rows, r.DEFAULT, game, busy)[0])
            self.assertIsNotNone(r.decide(25, rows, r.DEFAULT, game, busy)[0])
        self.assertEqual(r.decide(45, rows, r.DEFAULT, False, False)[0]["id"], "1")

    def test_root(self):
        ns = dict(vars(radio), __name__="test")
        exec((Path(__file__).resolve().parents[1] / "root-main.py").read_text(), ns)
        for args in ([], ["9"], ["AA;bad"], ["02:00:00:00:00:09"], ["x", "y"]):
            self.assertNotEqual(ns["main"](args), 0)
        self.run_cmd.assert_not_called()
        self.run_cmd.return_value.stdout = b"OK\n"
        self.assertEqual(ns["main"](["2"]), 0)
        self.assertEqual(self.run_cmd.call_args.args[0][-1], self.f.other.get_bssid())

class StubBus:
    def __init__(self):
        self.handlers = {}

    def connect(self, event, callback):
        self.handlers[event] = callback

    def get_devices(self):
        return []

def quiet_bus():
    bus, loop = StubBus(), r.GLib.MainLoop()
    callbacks = []
    def callback():
        callbacks.append(time.monotonic())
        if len(callbacks) == 1:
            bus.handlers["device-removed"](bus, object())
        elif len(callbacks) == 2:
            print("quiet", flush=True)
    r.listen(bus, loop, callback)

if __name__ == "__main__":
    if sys.argv[1:] == ["idle"]:
        quiet_bus()
    else:
        unittest.main()
