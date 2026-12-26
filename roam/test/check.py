import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
import socket

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import roam as r
import page
import radio
import watch as w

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


class PageTest(unittest.TestCase):
    """What the page says, with the same rules that move the PC."""
    def setUp(self):
        self.f = Fixture()
        c = self.f.client
        c.get_nm_running.return_value = c.wireless_get_enabled.return_value = True
        self.f.ap.get_ssid.return_value.get_size.return_value = 4
        for p in (patch.object(radio, "uptime", side_effect=lambda: self.f.now), patch.object(page, "uptime", side_effect=lambda: self.f.now),
                  patch.object(page, "paused", return_value=False), patch.object(page, "gaming", return_value=False),
                  patch.object(page, "config", return_value=dict(r.DEFAULT)), patch.object(page, "state", return_value={})):
            p.start()
            self.addCleanup(p.stop)

    def say(self):
        return page.look(self.f.client)

    def test_the_network_its_signal_and_the_others(self):
        self.f.other.get_strength.return_value = 50
        self.assertEqual(self.say(), dict(title="test", band="2.4 GHz", signal=42, others=[50], moves=True))
        self.f.other.get_strength.return_value = 76
        self.assertIn("next look", self.say()["next"])
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        page.state.return_value = dict(boot=boot, attempt=self.f.now - 60)
        self.assertIn("tried to move", self.say()["next"])
        page.state.return_value = dict(boot=boot, attempt=self.f.now - 200)
        self.assertIn("next look", self.say()["next"])

    def test_why_it_stays(self):
        page.gaming.return_value = True
        self.assertIn("30%", self.say()["stays"])
        self.assertNotIn("moves", self.say())
        self.f.ap.get_strength.return_value = 25
        self.assertNotIn("stays", self.say())
        page.paused.return_value = True
        self.assertIn("Roam is off", self.say()["stays"])
        self.assertNotIn("moves", self.say())
        page.paused.return_value = False
        self.f.device.get_access_points.return_value = [self.f.ap]
        self.assertEqual((self.say()["others"], self.say()["stays"]), ([], "Your PC stays on this one."))
        self.f.device.get_metered.return_value = r.NM.Metered.YES
        self.assertIn("metered", self.say()["stays"])
        self.assertNotIn("others", self.say())

    def test_the_middle_choice_is_what_roam_starts_with(self):
        plan = json.loads((Path(page.__file__).parent / "customize/roam.json").read_text())["own_page"]
        self.assertEqual({k: v for k, v in plan["paces"][1].items() if k in r.DEFAULT}, {k: r.DEFAULT[k] for k in ("margin", "cooldown")})
        for pace in plan["paces"]:
            r.check(r.DEFAULT | {k: pace[k] for k in ("margin", "cooldown")})

    def test_every_refusal_has_the_rules_own_words(self):
        rules = Path(radio.__file__).read_text()
        for why in page.STAYS:
            self.assertIn(f'"{why}"', rules)

    def test_without_a_connection_there_is_no_signal(self):
        c = self.f.client
        self.f.device.get_state.return_value = r.NM.DeviceState.DISCONNECTED
        self.assertEqual(self.say()["title"], "Not on Wi-Fi")
        c.wireless_get_enabled.return_value = False
        self.assertEqual(self.say()["title"], "Wi-Fi is off")
        c.get_devices.return_value = []
        self.assertEqual(self.say()["title"], "No Wi-Fi here")
        c.get_nm_running.return_value = False
        self.assertNotIn("signal", self.say())

    def test_it_reads_and_ends_with_the_page(self):
        """A new answer once, nothing for a change that changes nothing, and gone when the page closes its input."""
        ours, theirs = os.pipe()
        said, stdin = [], os.dup(0)
        os.dup2(ours, 0)
        self.addCleanup(os.dup2, stdin, 0)
        bus = self.f.client.get_dbus_connection.return_value

        def subscribe(*args):
            tell, later = args[-1], page.GLib.timeout_add
            later(50, lambda: tell() or tell() or False)
            later(500, lambda: setattr(self.f.ap.get_strength, "return_value", 40) or tell() or False)
            later(1000, lambda: os.close(theirs) or False)
        bus.signal_subscribe.side_effect = subscribe
        with patch.object(r.NM.Client, "new", return_value=self.f.client), \
                patch("builtins.print", side_effect=lambda line, **_: said.append(json.loads(line))):
            page.follow()
        self.assertEqual([s["signal"] for s in said], [42, 40])
        bus.call_sync.assert_not_called()


RADIO, OTHER = ("/org/freedesktop/NetworkManager/AccessPoint/" + n for n in "12")


def network(strength=42, other=30, scan=None, metered=4, state=100):
    """What NetworkManager shows for one laptop and two radios of the same network."""
    scan = int(radio.uptime()) - 1 if scan is None else scan
    ap = dict(Ssid=[1], Mode=2, Flags=1, WpaFlags=0, RsnFlags=1, LastSeen=scan)
    return {"/device/1": {w.DEVICE: dict(DeviceType=2, State=state, Metered=metered, ActiveConnection="/session/1"),
                          w.WIRELESS: dict(ActiveAccessPoint=RADIO, AccessPoints=[RADIO, OTHER], LastScan=scan * 1000, Mode=2)},
            RADIO: {w.RADIO: dict(ap, Strength=strength, Frequency=2412)},
            OTHER: {w.RADIO: dict(ap, Strength=other, Frequency=5180)}}


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(w.dbus, "Bus"))
        self.saved, self.runs = {}, []
        self.enterContext(patch.object(w, "state", side_effect=lambda: dict(self.saved)))
        self.enterContext(patch.object(w, "write_report", side_effect=lambda report, _: self.save(report)))
        self.answer = lambda key: dict(context=key, reason="checked")
        self.watch = w.Watcher(self.evaluate)

    def save(self, report):
        self.saved = report

    def evaluate(self):
        self.runs.append(1)
        self.save(self.answer([self.watch.boot, "/session/1", RADIO, ":1.1"]))

    def see(self, **changes):
        self.watch.objects = lambda: (":1.1", network(**changes))
        self.watch.update()
        return len(self.runs)

    def test_weaker_radios_never_start_the_evaluator(self):
        self.assertEqual(self.see(), 1)      # A new link is always checked against its profile.
        self.assertEqual(self.see(other=50), 1)
        self.assertEqual(self.saved["reason"], "No compatible radio clears the signal margin.")
        self.assertEqual(self.saved["count"], 0)
        self.assertEqual(self.see(other=76), 2)

    def test_changed_rules_are_checked_again(self):
        self.see()
        self.assertEqual(self.see(metered=1), 2)
        self.see()
        self.watch.relevant(dict(type=w.dbus.SIGNAL, member="Updated", body=()))
        self.assertEqual(self.see(), 4)

    def test_a_refused_link_stays_quiet_for_a_while(self):
        self.answer = lambda key: dict(reason="The profile is pinned or unavailable.")
        self.assertEqual([self.see(), self.see(other=76)], [1, 1])
        self.watch.recheck = 0
        self.assertEqual(self.see(), 2)
        self.answer = lambda key: dict(reason="Network information or handoff unavailable.")
        self.watch.recheck = 0
        self.assertEqual([self.see(), self.see()], [3, 4])

    def test_no_link(self):
        self.assertEqual(self.see(state=30), 0)
        self.assertEqual(self.saved["reason"], "Waiting for one connected Wi-Fi interface.")

    def test_follows_strength_only_while_a_scan_is_fresh(self):
        self.see()
        self.assertIn(RADIO, self.watch.strength)
        self.see(scan=int(radio.uptime()) - 40)
        self.assertIsNone(self.watch.strength)

    def test_unrelated_signals_are_ignored(self):
        def signal(**values):
            return dict(type=w.dbus.SIGNAL, member="PropertiesChanged", body=(w.WIRELESS, values, []))
        self.assertFalse(self.watch.relevant(signal(Bitrate=1)))
        self.assertFalse(self.watch.relevant(signal(AccessPoints=[])))
        self.assertTrue(self.watch.relevant(signal(LastScan=1)))


def quiet_bus():
    """The real wait loop on a bus that says nothing."""
    ours, theirs = socket.socketpair()
    with patch.object(w.dbus, "Bus") as bus:
        bus.return_value.fileno = ours.fileno
        bus.return_value.pending = []
        watch = w.Watcher(None)
        watch.update = lambda: print("quiet", flush=True)
        watch.run()

if __name__ == "__main__":
    if sys.argv[1:] == ["idle"]:
        quiet_bus()
    else:
        unittest.main()
