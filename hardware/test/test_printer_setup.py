"""Simulated DNS-SD and local scheduler responses. No real printer or network."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import plistlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import printer_setup as setup
from lib.printing import Changed, PrintError, PrintDesk, Unverified


DEVICE = "ipp://printer.local:631/ipp/print"
SECURE = "ipps://printer.local:631/ipp/print"
UID = "urn:uuid:af57ad1c-61de-463d-bbdc-eb1acae947e6"
INFO = {
    "printer-uuid": UID, "printer-name": "Workshop", "printer-state": 3,
    "printer-is-accepting-jobs": True, "ipp-versions-supported": ["1.1", "2.0"],
    "operations-supported": [2, 4, 11], "document-format-supported": "image/pwg-raster",
}


class FakeCups:
    def __init__(self):
        self.rows = {}
        self.calls = []
        self.accepting = True
        self.shared = False

    def getPrinters(self):
        return self.rows.copy()

    def getPrinterAttributes(self, name, *, requested_attributes):
        assert name in self.rows
        return {"printer-uuid": "queue-id", "printer-is-accepting-jobs": self.accepting}

    def add(self, name, uri):
        self.calls.append((name, uri))
        assert name not in self.rows
        self.rows[name] = {"device-uri": uri, "printer-state": 3, "printer-is-shared": self.shared}


class PrinterSetupTest(unittest.TestCase):
    def setUp(self):
        self.clock = 100.
        self.origins, self.queries = [DEVICE, SECURE], []
        self.facts = dict(INFO)
        self.cups = FakeCups()

        def browse():
            self.queries.append("browse")
            return self.origins

        def probe(uri):
            self.queries.append(uri)
            return self.facts

        self.wizard = setup.PrinterSetup(self.cups, browse=browse, probe=probe,
                                         add=self.cups.add, clock=lambda: self.clock)

    def pending(self):
        offer = self.wizard.by_address(SECURE)
        checked = self.wizard.check(offer.token)
        return self.wizard.preview(checked.token)

    def test_no_scans_before_request_or_connection_before_selection(self):
        self.origins += ["ipp://PRINTER.local./ipp/print", "printer.local", "file:///ignored", DEVICE]
        self.assertEqual(self.queries, [])
        plain, secure = self.wizard.find()
        self.assertEqual(self.queries, ["browse"])
        self.assertFalse(plain.encrypted)
        self.assertTrue(secure.encrypted)
        self.assertEqual(plain.label, "printer.local")
        checked = self.wizard.check(secure.token)
        self.assertEqual(self.queries, ["browse", SECURE])
        self.assertEqual(checked.queues, ())
        self.assertTrue(checked.can_add)
        self.assertEqual(checked.state, "Ready")
        self.assertNotIn(UID, str(checked))
        self.assertNotIn(SECURE, str(checked))
        self.assertFalse(self.cups.calls)

    def test_missing_post_add_permission_does_not_offer_to_add_again(self):
        for method in ("getPrinters", "getPrinterAttributes"):
            for code in (403, 0x1000):
                with self.subTest(method=method, code=code):
                    self.cups.rows.clear()
                    self.cups.calls.clear()
                    draft = self.pending()
                    read = getattr(self.cups, method)

                    def interrupted(*args, **kwargs):
                        if self.cups.calls:
                            raise RuntimeError(code, "private address")
                        return read(*args, **kwargs)

                    with patch.object(self.cups, method, interrupted):
                        with self.assertRaises(Unverified) as result:
                            self.wizard.confirm(draft.token)
                        self.assertNotIn("private", str(result.exception))
                        with self.assertRaises(Changed):
                            self.wizard.confirm(draft.token)
                    self.assertEqual(self.cups.calls, [(draft.name, SECURE)])
                    self.assertFalse(self.wizard.check(self.wizard.by_address(SECURE).token).can_add)

    def test_driverless_queue_is_private_single_use_and_verified(self):
        preview = self.pending()
        self.assertFalse(self.cups.calls)
        self.assertTrue(preview.encrypted)
        self.assertFalse(preview.shared)
        result = self.wizard.confirm(preview.token)
        self.assertEqual(self.queries, [SECURE, SECURE])
        self.assertEqual(result, preview.name)
        self.assertEqual(self.cups.calls, [(result, SECURE)])
        with self.assertRaises(Changed):
            self.wizard.confirm(preview.token)
        again = self.wizard.check(self.wizard.by_address(SECURE).token)
        self.assertFalse(again.can_add)
        self.assertEqual(again.queues, (result,))
        with self.assertRaises(Changed):
            self.wizard.preview(again.token)
        self.assertEqual(len(self.cups.calls), 1)

    def test_dns_alias_and_known_uuid_do_not_create_duplicates(self):
        self.cups.rows["Office"] = {"device-uri": "ipp://PRINTER.local./ipp/print"}
        offer, secure = self.wizard.find()
        self.assertEqual(self.wizard.check(offer.token).queues, ("Office",))
        self.assertEqual(self.wizard.check(secure.token).queues, ("Office",))
        self.cups.rows["Office"]["device-uri"] = "dnssd://Office._ipp._tcp.local./?uuid=" + UID[9:]
        self.assertEqual(self.wizard.check(secure.token).queues, ("Office",))
        self.assertFalse(self.cups.calls)

    def test_no_remote_hosts_credentials_queries_or_localhost_from_discovery(self):
        addresses = ("ipp://name:password@printer.local/x", "file:///tmp/invalid", "ipp://bad.example/x",
                     "https://printer.local/x", "ipp://printer.local/a?username=someone",
                     "ipp://printer.local/x#y", "ipp://printer.local:65536/x", "ipp://[invalid/x",
                     "ipp://printer.local/a/../b", "ipp://printer.local/a\nmore", "ipp://224.0.0.5/x",
                     "ipp://0.0.0.0/", "ipp://printer.local:0/x", "-p", "ipp://[::]/x")
        for address in addresses:
            with self.subTest(address=address), self.assertRaises(PrintError):
                self.wizard.by_address(address)
        self.origins = [*addresses, "ipp://127.0.0.1:632/ipp/print"]
        self.assertFalse(self.wizard.find())
        self.assertEqual(self.queries, ["browse"])
        for addr in ("ipp://127.0.0.1:61324/ipp/print", "ipps://[fd00::1]:631/print", "ipp://192.168.3.6/"):
            self.wizard.by_address(addr)
        self.assertEqual(self.queries, ["browse"])

    def test_unknown_or_legacy_printer_is_not_promised_automatic_setup(self):
        offer, _ = self.wizard.find()
        for missing in ("printer-uuid", "document-format-supported", "operations-supported", "ipp-versions-supported"):
            self.facts = dict(INFO)
            del self.facts[missing]
            checked = self.wizard.check(offer.token)
            self.assertFalse(checked.can_add)
            self.assertEqual(checked.state, "Can’t set up automatically")
            with self.assertRaises(Changed):
                self.wizard.preview(checked.token)
        self.assertFalse(self.cups.calls)

    def test_printer_stall_and_unavailable_are_different(self):
        offer, _ = self.wizard.find()
        self.facts.update({"printer-state": 5, "printer-state-reasons": ["media-jam-error"]})
        checked = self.wizard.check(offer.token)
        self.assertEqual(checked.state, "Paper jam")
        with patch.object(self.wizard, "_probe", side_effect=PrintError("Offline")), self.assertRaises(PrintError):
            self.wizard.check(offer.token)
        self.assertFalse(self.cups.calls)

    def test_new_printer_at_old_address_and_queue_collisions_fail_closed(self):
        for change in ("identity", "case", "address", "unknown", "missing-capability"):
            self.facts = dict(INFO)
            self.cups.rows.clear()
            draft = self.pending()
            if change == "identity":
                self.facts["printer-uuid"] = "91078364-55d3-420f-91c7-3f275bd5f13c"
            elif change == "case":
                self.cups.rows[draft.name.upper()] = {"device-uri": DEVICE}
            elif change == "address":
                self.cups.rows["Other"] = {"device-uri": SECURE}
            elif change == "unknown":
                self.cups.rows["Unknown"] = {}
            else:
                self.facts["ipp-versions-supported"] = "1.1"
            with self.subTest(change=change), self.assertRaises(PrintError):
                self.wizard.confirm(draft.token)
        self.assertFalse(self.cups.calls)

    def test_no_success_after_partial_or_failed_setup(self):
        for failure in ("shared", "not accepting", "missing"):
            self.cups.rows.clear()
            self.cups.shared = failure == "shared"
            self.cups.accepting = failure != "not accepting"
            draft = self.pending()
            if failure == "missing":
                self.wizard._add = lambda name, uri: None
            with self.subTest(failure=failure), self.assertRaises(PrintError):
                self.wizard.confirm(draft.token)
            with self.assertRaises(Changed):
                self.wizard.confirm(draft.token)

    def test_setup_shares_the_scheduler_and_never_downgrades_to_detect_duplicates(self):
        desk = PrintDesk(self.cups, clock=lambda: self.clock)
        setup_desk = desk.setup()
        self.cups.rows["Workshop"] = {"device-uri": DEVICE}
        with patch.object(setup_desk, "_probe", return_value=INFO) as asked:
            item = setup_desk.by_address(SECURE)
            self.assertFalse(asked.called)
            checked = setup_desk.check(item.token)
            self.assertFalse(checked.can_add)
            self.assertEqual(checked.queues, ("Workshop",))
            with self.assertRaises(Changed):
                setup_desk.preview(checked.token)
            asked.assert_called_once_with(SECURE)
        self.assertEqual(self.cups.calls, [])

    def test_two_queues_on_one_server_are_separate(self):
        self.cups.rows["Front"] = {"device-uri": DEVICE + "-front"}
        self.cups.rows["Back"] = {"device-uri": DEVICE.replace(":631", ":8631")}
        item = self.wizard.by_address(SECURE)
        self.assertTrue(self.wizard.check(item.token).can_add)

    def test_an_expired_device_at_another_address_does_not_claim_a_new_queue(self):
        old = self.wizard.by_address("ipp://10.22.1.1/ipp/print")
        self.wizard.check(old.token)
        self.cups.rows["Old"] = {"device-uri": "ipp://10.22.1.1/ipp/print"}
        self.clock += 60
        item = self.wizard.by_address(SECURE)
        self.assertTrue(self.wizard.check(item.token).can_add)

    def test_invalid_literal_addresses_are_discarded_before_probing(self):
        for address in ("[fd00::1]printer.local", "printer.local[fd00::1]", "[fd00::1]:",
                        "[fd00::1]:65536", "printer.local:006311", "10.0.0.1.", "10:0:0:1",
                        "10.0.0.1:0", "192.168.8.1:", "printer.local.", "[127.0.0.1]"):
            with self.subTest(address=address):
                item = setup._endpoint("ipp://" + address + "/ipp/print")
                if address == "printer.local.":
                    self.assertEqual(item, DEVICE)
                else:
                    self.assertIsNone(item)
        self.assertFalse(self.queries)

    def test_use_address_is_explicit_local_and_checked_twice(self):
        with patch.object(setup, "_run", return_value=(0, b"printer.local\t192.168.0.4\n")) as run:
            offer, secure = self.wizard.find()
            self.assertFalse(self.wizard.check(offer.token).fixed_address)
            with self.assertRaises(PrintError):
                self.wizard.check(secure.token, use_address=True)
            self.assertFalse(run.called)
            choice = self.wizard.check(offer.token, use_address=True)
            self.assertTrue(choice.fixed_address)
            draft = self.wizard.preview(choice.token)
            self.assertTrue(draft.fixed_address)
            self.assertFalse(draft.shared)
            self.assertEqual(run.call_count, 1)
            self.assertFalse(self.cups.calls)
            name = self.wizard.confirm(draft.token)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[0], ["avahi-resolve", "-4", "-n", "printer.local"])
            self.assertEqual(self.cups.calls, [(name, "ipp://192.168.0.4:631/ipp/print")])
            self.assertEqual(self.wizard.check(offer.token).queues, (name,))

    def test_ambiguous_or_changed_address_never_receives_an_automatic_request(self):
        offer, _ = self.wizard.find()
        for answer in ("printer.local 127.0.0.1", "printer.local 192.168.1.5 extra",
                       "printer.local 8.8.8.8", "another.local 192.168.4.2", "",
                       "printer.local 10.2.0.3\nprinter.local 10.2.0.4", "printer.local bad.local"):
            with self.subTest(answer=answer), patch.object(setup, "_run", return_value=(0, answer.encode())):
                with self.assertRaises(PrintError):
                    self.wizard.check(offer.token, use_address=True)
        for bad in (1, "yes", "false", None):
            with self.assertRaises(PrintError):
                self.wizard.check(offer.token, use_address=bad)
        self.assertEqual(self.queries, ["browse"])
        with patch.object(setup, "_run", side_effect=[(0, b"printer.local 10.2.0.3"),
                                                       (0, b"printer.local 10.2.0.4")]):
            choice = self.wizard.check(offer.token, use_address=True)
            draft = self.wizard.preview(choice.token)
            with self.assertRaises(Changed):
                self.wizard.confirm(draft.token)
        self.assertEqual(self.queries, ["browse", "ipp://10.2.0.3:631/ipp/print"])
        self.assertFalse(self.cups.calls)

    def test_fallback_does_not_duplicate_the_old_service(self):
        self.cups.rows["Office"] = {"device-uri": SECURE}
        with patch.object(setup, "_run", return_value=(0, b"printer.local 10.2.0.3")):
            choice = self.wizard.check(self.wizard.find()[0].token, use_address=True)
        self.assertFalse(choice.can_add)
        self.assertEqual(choice.queues, ("Office",))

    def test_driverless_requires_a_real_operation_id(self):
        self.facts["operations-supported"] = [True, 2.0, "2"]
        self.assertFalse(self.wizard.check(self.wizard.by_address(SECURE).token).can_add)

    def test_bad_attribute_container_is_a_read_error(self):
        for body in (None, "ab", {}, ["meta", INFO], [{"header": True}, ["a"]]):
            row = {"Successful": True, "Operation": "Get-Printer-Attributes"}
            if body is not None:
                row["ResponseAttributes"] = body
            value = plistlib.dumps({"Tests": [row]})
            with patch.object(setup, "_run", return_value=(0, value)), self.assertRaises(PrintError):
                setup._probe(DEVICE)

    def test_no_stale_or_canceled_approval(self):
        for close in (self.wizard.discard, self.wizard.find, lambda: setattr(self, "clock", self.clock + 60)):
            draft = self.pending()
            close()
            with self.assertRaises(Changed):
                self.wizard.confirm(draft.token)
        self.assertFalse(self.cups.calls)

    def test_attribute_reply_bounds_and_shape(self):
        envelope = {"Tests": [{"Successful": True, "Operation": "Get-Printer-Attributes",
                               "ResponseAttributes": [{}, INFO]}]}
        with patch.object(setup, "_run", return_value=(0, plistlib.dumps(envelope))) as run:
            self.assertEqual(setup._probe(DEVICE), INFO)
            self.assertEqual(run.call_args.args[0][4], DEVICE)
        for reply in (b"no", b"<plist>", b"", plistlib.dumps({}), plistlib.dumps({"Tests": []})):
            with patch.object(setup, "_run", return_value=(0, reply)), self.assertRaises(PrintError):
                setup._probe(DEVICE)

    def test_local_operation_has_no_default_or_share_switch(self):
        with patch.object(setup, "_run", return_value=(0, b"")) as run:
            setup._add("Office", SECURE)
            self.assertEqual(run.call_args.args[0],
                             ["lpadmin", "-h", "/run/cups/cups.sock", "-p", "Office", "-E",
                              "-v", SECURE, "-m", "everywhere", "-o", "printer-is-shared=false"])
        with patch.object(setup, "_run", return_value=(1, b"")), self.assertRaises(PrintError):
            setup._add("Office", SECURE)

    def test_tool_output_limit_and_timeout(self):
        with self.assertRaisesRegex(PrintError, "too much"):
            setup._run([sys.executable, "-I", "-c", "print('a'*270000)"], 3)
        with self.assertRaisesRegex(PrintError, "timed out"):
            setup._run([sys.executable, "-I", "-c", "import time; time.sleep(1)"], .04)



class AutomaticTest(unittest.TestCase):
    def test_same_device_across_usb_wifi_sleep_and_changed_address(self):
        from lib import print_discovery as discovery
        cups = FakeCups()
        cups.getJobs = lambda **kw: {}
        probe = lambda uri: INFO
        wizard = setup.PrinterSetup(cups, probe=probe)
        changes = []

        def apply(name, uri, moving, attrs):
            changes.append((uri, moving))
            uri = "bros" + uri
            if moving:
                cups.rows[name]["device-uri"] = uri
            else:
                cups.add(name, uri)

        usb = "ipp://127.0.0.1:60001/ipp/print"
        moved = "ipp://192.168.1.7:631/ipp/print"
        for wired, network in (([usb], [DEVICE, SECURE]), ([], []), ([], [moved]), ([], [moved])):
            groups = discovery.sights(wired, network, probe, float("inf"))
            discovery.reconcile(wizard, groups, apply, lambda: True)
        self.assertEqual(changes, [(usb, False), (moved, True)])
        self.assertEqual(len(cups.rows), 1)

    def test_first_default_only_when_there_is_none(self):
        for existing in (None, "Saved"):
            cups = FakeCups()
            cups.getDefault = lambda: existing
            selected = []
            wizard = setup.PrinterSetup(cups, probe=lambda uri: INFO, add=cups.add, first=selected.append)
            preview = wizard.preview(wizard.check(wizard.by_address(SECURE).token).token)
            self.assertEqual(preview.changes_default, not existing)
            wizard.confirm(preview.token)
            self.assertEqual(selected, [] if existing else [preview.name])

    def test_unknown_network_is_never_browsed(self):
        from lib import print_discovery as discovery
        with patch.object(discovery, "_usb", return_value=[]), patch.object(setup, "_browse") as browse, \
                patch.object(setup, "_run", return_value=(0, b"")):
            discovery.refresh(setup.PrinterSetup(FakeCups()), lambda: True)
            browse.assert_not_called()


if __name__ == "__main__":
    unittest.main()
