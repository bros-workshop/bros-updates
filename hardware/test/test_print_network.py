"""One explicit printer search, with recurring searches held in this release."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import gi
gi.require_version("NM", "1.0")
from gi.repository import NM

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib import print_discovery, print_network as net, printer_ready, printer_setup, printing
from hardware.test.test_printer_setup import FakeCups, INFO, DEVICE


class NetworkFixture(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=root, XDG_RUNTIME_DIR=root))
        self.client, self.wifi, self.device, self.ap = Mock(), Mock(), Mock(), Mock()
        self.client.get_dbus_name_owner.return_value = ":1.5"
        self.client.get_active_connections.return_value = [self.wifi]
        self.client.get_activating_connection.return_value = None
        self.client.get_connectivity.return_value = NM.ConnectivityState.FULL
        self.wifi.get_connection_type.return_value = "802-11-wireless"
        self.wifi.get_path.return_value = "/connections/1"
        self.wifi.get_state.return_value = NM.ActiveConnectionState.ACTIVATED
        self.wifi.get_uuid.return_value = "saved-profile"
        self.profile = self.wifi.get_connection()
        self.profile.get_uuid.return_value = "saved-profile"
        self.profile.get_setting_connection().get_zone.return_value = None
        self.profile.get_setting_wireless_security().get_key_mgmt.return_value = "sae"
        self.wifi.get_devices.return_value = [self.device]
        self.wifi.get_dhcp4_config.return_value = self.wifi.get_dhcp6_config.return_value = None
        self.wifi.get_ip4_config().get_gateway.return_value = "192.168.1.1"
        self.device.get_active_access_point.return_value = self.ap
        self.device.get_metered.return_value = NM.Metered.GUESS_NO
        self.ap.get_mode.return_value = getattr(NM, "80211Mode").INFRA
        self.ap.get_ssid().get_data.return_value = b"Living room"
        self.ap.get_bssid.return_value = "00:11:22:33:44:55"
        self.enterContext(patch.object(NM.Client, "new", return_value=self.client))
        self.seat = Mock(return_value=True, path="/session/1")
        self.api = FakeCups()
        self.api.getDefault = lambda: "Personal"
        self.api.getPrinterAttributes = lambda *a, **kw: INFO
        self.enterContext(patch.object(printing.PrintDesk, "local", return_value=printing.PrintDesk(self.api)))
        self.browse = self.enterContext(patch.object(printer_setup, "_browse", return_value=[DEVICE]))
        self.enterContext(patch.object(print_discovery, "_usb", return_value=[]))
        self.show = self.enterContext(patch.object(printer_ready, "notify", return_value=True))
        self.enterContext(patch.object(print_discovery, "_configure",
            side_effect=lambda api, name, uri, moving, attrs: self.api.add(name, "bros" + uri)))
        self.probe = Mock(return_value=INFO)
        factory = printer_setup.PrinterSetup
        self.enterContext(patch.object(printer_setup, "PrinterSetup",
            side_effect=lambda api, **kw: factory(api, probe=self.probe, **kw)))

    def event(self):
        link = net.current()
        if link:
            printer_ready.network_pass(self.seat, link)


class Once(NetworkFixture):
    def test_same_rules_with_cups_and_saved_or_trusted_networks(self):
        from hardware.lib import print_window, print_pack
        self.enterContext(patch.object(print_pack, "connect"))
        self.assertFalse(net.AUTOMATIC_DISCOVERY)
        saved = net.folder() / net.digest("saved-profile")
        saved.parent.mkdir(parents=True)
        for zone, answer in [(None, ""), (None, "no"), (None, "yes"), ("home", "yes"), ("trusted", "yes")]:
            with self.subTest(zone=zone, answer=answer):
                if answer:
                    saved.write_text(answer)
                self.profile.get_setting_connection().get_zone.return_value = zone
                before = {p: p.read_bytes() for p in net.folder().iterdir()}
                self.browse.reset_mock()
                self.assertIsNone(net.offer())
                self.assertIsNone(net.current())
                self.event()
                self.wifi.get_path.return_value += "1"
                self.event()
                self.assertFalse(print_window.discover_local(self.seat))
                self.browse.assert_not_called()
                self.assertTrue(print_discovery.find(self.seat))
                self.browse.assert_called_once()
                self.assertTrue(print_window.discover_local(self.seat, manual=True))
                self.assertEqual(self.browse.call_count, 2)
                print_window.discover_local(self.seat)
                self.event()
                self.assertEqual(self.browse.call_count, 2)
                self.assertEqual({p: p.read_bytes() for p in net.folder().iterdir()}, before)
                self.api.calls.clear()
                self.api.rows.clear()

    def test_hardware_with_existing_cups_waits_for_confirmed_search(self):
        from hardware.lib import actions, official_driver, print_pack, ui_printing
        self.seat.return_value = actions.Session()
        self.enterContext(patch.object(ui_printing, "Seat", return_value=self.seat))
        self.enterContext(patch.object(ui_printing.shutil, "which", return_value="available"))
        self.enterContext(patch.object(printer_setup, "_FIELDS", Path(__file__)))
        self.enterContext(patch.object(print_pack, "connect"))
        self.enterContext(patch.object(official_driver.Offers, "scan"))
        owner = ui_printing.local(printing.PrintDesk(self.api))
        self.assertTrue(owner.network_setup)
        self.addCleanup(owner.close)
        for confirm in (False, True):
            owner.send({"op": "read"})
            self.assertIsNone(owner.home)
            choice = next(c for c in owner.state["choices"] if c["op"] == "hardware.printer.find")
            owner.send({"op": "select", "choice": choice["key"]})
            review = owner.state["review"]["key"]
            self.browse.assert_not_called()
            if confirm:
                owner.send({"op": "accept", "review": review})
            else:
                owner.send({"op": "read"})
                owner.send({"op": "accept", "review": review})
                self.browse.assert_not_called()
        self.browse.assert_called_once()
        self.probe.assert_not_called()
        self.assertFalse(self.api.calls)
        self.assertFalse(net.folder().exists())

    def test_stale_offer_and_automatic_wakeup_cannot_bypass_release_hold(self):
        previous = net.observe(self.client, NM)
        self.assertTrue(previous.ask)
        with patch.object(net, "current", return_value=previous):
            self.assertFalse(net.answer(previous, True, self.seat))
            self.assertFalse(net.answer(previous, False, self.seat))
        self.assertFalse(net.folder().exists())
        self.profile.get_setting_connection().get_zone.return_value = "home"
        old = net.observe(self.client, NM)
        self.assertTrue(old.trusted)
        with patch.object(net, "current", return_value=old):
            printer_ready.network_pass(self.seat, old)
        self.browse.assert_not_called()
        self.assertFalse(self.api.calls)
        self.assertFalse((Path(os.environ["XDG_RUNTIME_DIR"]) / "bros-print-network").exists())


class Home(NetworkFixture):
    def setUp(self):
        super().setUp()
        # Keep the dormant recurring-discovery behavior under regression test.
        self.enterContext(patch.object(net, "AUTOMATIC_DISCOVERY", True))

    def test_yes_is_scoped_and_the_ready_notice_survives_reconnect(self):
        self.event()
        self.browse.assert_not_called()
        self.assertFalse(net.choose(net.offer(), True, self.seat, self.seat.path))
        self.event()
        self.browse.assert_called_once()
        self.assertEqual(len(self.api.calls), 1)
        self.wifi.get_path.return_value = "/connections/2"
        self.event()
        self.assertEqual(self.browse.call_count, 2)
        self.show.assert_called_once_with("Workshop", True)
        self.assertEqual(len(self.api.calls), 1)
        self.wifi.get_uuid.return_value = self.profile.get_uuid.return_value = "another-profile"
        self.assertTrue(net.offer())
        self.event()
        self.assertEqual(self.browse.call_count, 2)

    def test_no_stays_no_and_stale_yes_cannot_approve_the_next_network(self):
        link = net.offer()
        self.wifi.get_path.return_value = "/connections/3"
        self.assertFalse(net.answer(link, True, self.seat))
        self.assertTrue(net.answer(net.offer(), False, self.seat))
        self.wifi.get_path.return_value = "/connections/4"
        self.assertIsNone(net.offer())
        self.event()
        self.browse.assert_not_called()

    def test_mesh_and_home_names_still_offer(self):
        self.ap.get_bssid.return_value = "02:11:22:33:44:55"
        for name in (b"Headphones", b"Pixel", b"Galaxy", b"Galaxy House", b"Pixel Palace", b"Pixel 5G"):
            self.ap.get_ssid().get_data.return_value = name
            self.assertTrue(net.offer(), name)

    def test_find_and_look_again_search_once_without_changing_no_or_unmarked(self):
        from hardware.lib import print_window, print_pack
        self.enterContext(patch.object(print_pack, "connect"))
        for declined in (False, True):
            if declined:
                self.assertTrue(net.answer(net.offer(), False, self.seat))
            before = {p: p.read_bytes() for p in net.folder().glob("*")}
            self.browse.reset_mock()
            wizard = printer_setup.PrinterSetup(self.api, browse=lambda: print_discovery.find(self.seat))
            self.assertEqual([item.label for item in wizard.find()], ["printer.local"])
            self.browse.assert_called_once()
            self.assertTrue(print_window.discover_local(self.seat, manual=True))
            self.assertEqual(self.browse.call_count, 2)
            self.assertEqual({p: p.read_bytes() for p in net.folder().glob("*")}, before)
            self.assertEqual(len(self.api.calls), 1)
            self.api.calls.clear()
            self.api.rows.clear()

    def test_manual_search_checks_seat_and_activation_even_without_internet(self):
        self.client.get_connectivity.return_value = NM.ConnectivityState.LIMITED
        self.seat.return_value = False
        self.assertFalse(print_discovery.find(self.seat))
        self.browse.assert_not_called()
        self.seat.return_value = True
        self.assertTrue(print_discovery.find(self.seat))
        def move():
            self.wifi.get_path.return_value = "/connections/2"
            return [DEVICE]
        self.browse.side_effect = move
        self.assertFalse(print_discovery.find(self.seat))

    def test_no_prompt_for_hotspots_open_or_sign_in_networks(self):
        for method, value in (
            (self.ap.get_ssid().get_data, b"Chris's iPhone"),
            (self.ap.get_ssid().get_data, b"Pixel 9"),
            (self.ap.get_ssid().get_data, b"Galaxy S24 Ultra"),
            (self.ap.get_ssid().get_data, b"AndroidAP32ca"),
            (self.wifi.get_ip4_config().get_gateway, "172.20.10.1"),
            (self.device.get_metered, NM.Metered.GUESS_YES),
            (self.device.get_metered, NM.Metered.YES),
            (self.client.get_connectivity, NM.ConnectivityState.PORTAL),
            (self.profile.get_setting_wireless_security, None),
            (self.profile.get_setting_wireless_security().get_key_mgmt, "owe"),
        ):
            with self.subTest(value=value):
                before = method.return_value
                method.return_value = value
                self.assertIsNone(net.offer())
                self.event()
                method.return_value = before
        self.browse.assert_not_called()

    def test_dispatcher_interrupts_a_running_look(self):
        pulse = Path(os.environ["XDG_RUNTIME_DIR"]) / "network"
        pulse.touch()
        self.profile.get_setting_connection().get_zone.return_value = "home"
        link = net.current()
        script = "import sys,time; open(sys.argv[1], 'w').close(); time.sleep(8)"
        with patch.object(net, "PULSE", pulse), net.watching(link), \
                patch.object(net, "current", side_effect=[link, None]):
            with self.assertRaises(printing.Changed):
                printer_setup._run([sys.executable, "-IB", "-c", script, str(pulse)], 2)

    def test_lock_and_network_change_stop_before_probe_or_write(self):
        self.profile.get_setting_connection().get_zone.return_value = "home"
        self.seat.return_value = False
        self.event()
        self.browse.assert_not_called()
        self.seat.return_value = True
        def move():
            self.wifi.get_path.return_value = "/connections/2"
            return [DEVICE]
        self.browse.side_effect = move
        self.event()
        self.probe.assert_not_called()
        self.browse.side_effect = None
        def move_again(uri):
            self.wifi.get_path.return_value = "/connections/3"
            return INFO
        self.probe.side_effect = move_again
        self.event()
        self.assertFalse(self.api.calls)
        self.show.assert_not_called()


if __name__ == "__main__":
    unittest.main()
