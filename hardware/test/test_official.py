import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.pin import print_filter, print_official as hp
from hardware.lib import official_driver as ui


class Official(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(hp, "HOME", self.root))
        self.enterContext(patch.object(hp, "HELPER", Path(__file__)))
        self.api = Mock()
        self.api.getPrinters.return_value = {}
        self.uri = "usb://HP/DeskJet?serial=abcdefgh"
        self.api.getDevices.return_value = {self.uri: {"device-id": "MFG:HP;MDL:DeskJet 3700 series;"}}
        self.name = hp.queue("3700", self.uri)
        self.admin = Mock()

    def test_no_download_on_scan_unknown_id_or_lock(self):
        self.assertIsNone(hp.model("MFG:HP;MDL:DeskJet 3700 series Plus;"))
        self.assertIsNone(hp.model("MFG:HP;MDL:DeskJet 3700 series;MDL:LaserJet;"))
        self.assertIsNone(hp.model("MFG:HP;MDL:LaserJet 1020;"))
        offers = ui.Offers(self.api, Mock(return_value=True))
        with patch.object(ui, "download") as fetch:
            offers.scan()
            self.assertNotIn(self.uri, repr(offers.entries))
            offers.apply("unknown")
            offers.access.return_value = False
            offers.apply(offers.entries[0][-1]["key"])
            fetch.assert_not_called()

    def test_install_remove_refuse_changed_or_busy(self):
        ppd = b'*cupsFilter: "application/vnd.cups-raster 0 hpcups"\n*ColorModel RGB/Color: "<</cupsColorSpace 17/cupsBitsPerColor 8>>"'
        self.enterContext(patch.object(hp, "FILTER", hp.digest(b"ok")))
        self.enterContext(patch.dict(hp.MODELS, {"3700": hp.digest(ppd)}))
        body = (2).to_bytes(4) + b"ok" + ppd
        with self.assertRaises(ValueError):
            hp.configure(self.api, self.name, body + b"extra", admin=self.admin)
        self.admin.assert_not_called()
        hp.configure(self.api, self.name, body, admin=self.admin)
        ready = (self.root / self.name / "driver.ppd").read_bytes()
        self.assertIn(b"bros-hp", ready)
        self.assertIn(b"<</cupsColorSpace 1/", ready)  # Or black never reaches the paper.
        self.api.getPrinters.return_value[self.name] = {"device-uri": self.uri}
        with self.assertRaises(ValueError):
            hp.configure(self.api, self.name, None, admin=self.admin)
        self.api.getJobs.return_value = {}
        hp.configure(self.api, self.name, None, admin=self.admin)
        self.assertFalse((self.root / self.name).exists())
        self.assertEqual(self.admin.call_count, 2)

    def test_filter_confined(self):
        cmd = print_filter.command(self.name, ["7", "private", "secret", "1", ""])
        for forbidden in ("private", "secret", "/home", "/run", "--share-net"):
            self.assertNotIn(forbidden, cmd)
        self.assertIn("--unshare-all", cmd)
        self.assertEqual(cmd[cmd.index("--hostname") + 1], "localhost")  # HP's driver puts the PC's name in every job.
        self.assertIn("--clearenv", cmd)
        with self.assertRaises(ValueError):
            print_filter.command("../bad", [""] * 5)
        queue = "Desk-10-local-" + "a" * 16
        for driver, program in (("bros-brlaser", "/filters/rastertobrlaser"), ("bros-epson", "/filters/epson-escpr-wrapper")):
            cmd = print_filter.command(queue, ["7", "private", "secret", "1", ""], driver)
            self.assertEqual(cmd[cmd.index("--") + 1:], [program, "7", "cups", "Document", "1", ""])
            seen = {cmd[i + 1] for i, word in enumerate(cmd) if word == "--ro-bind"}
            self.assertLessEqual(seen, {"/usr/lib", "/usr/bin/sh", "/usr/share/bros-print/pack/filters", f"/etc/cups/ppd/{queue}.ppd"})
            for forbidden in ("private", "secret", "--share-net", "--bind"):
                self.assertNotIn(forbidden, cmd)
            with self.assertRaises(ValueError):
                print_filter.command(self.name, [""] * 5, driver)

    def test_cancel_failed_download_and_retry(self):
        offers = ui.Offers(self.api, lambda: True)
        with patch.object(ui.subprocess, "run") as privileged, patch.object(ui, "download") as fetch:
            for failure, words in [(InterruptedError(), "canceled"), (OSError(), "failed")]:
                offers.scan()
                fetch.side_effect = failure
                result = offers.apply(offers.entries[0][-1]["key"])
                self.assertIn(words, result)
                self.assertIn("unchanged", result)
                privileged.assert_not_called()
            offers.scan()
            fetch.side_effect = None
            fetch.return_value = b"wrong file"
            self.assertIn("failed", offers.apply(offers.entries[0][-1]["key"]))
            privileged.assert_not_called()

    def test_switch_to_hp_and_back(self):
        self.api.getPrinters.return_value = {"Desk": {"device-uri": self.uri}}
        self.api.getDefault.return_value = "Desk"
        offers = ui.Offers(self.api, lambda: True)
        with patch.object(ui.subprocess, "run") as elevated, patch.object(ui, "download") as fetch, \
                patch.object(hp, "payload", return_value=b"verified"), patch.object(ui.printer_setup, "_default") as select:
            offers.scan()
            self.assertTrue(offers.entries[0][-1]["separate"])
            self.assertIn("in use", offers.apply(offers.entries[0][-1]["key"]))
            select.assert_called_once_with(self.name)
            self.api.getDefault.return_value = self.name
            self.api.getPrinters.return_value[self.name] = {"device-uri": self.uri}
            (self.root / self.name).mkdir()
            (self.root / self.name / "driver.ppd").touch()
            offers.scan()
            self.assertIn("again", offers.apply(offers.entries[0][-1]["key"]))
            select.assert_called_with("Desk")
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(elevated.call_count, 2)


if __name__ == "__main__":
    unittest.main()
