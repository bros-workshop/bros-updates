import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from compression import zstd
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib import print_pack
from hardware.lib.print_pack import Pack, identity, connect, generic


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.device = "MFG:Example;MDL:Desk 10;CMD:POSTSCRIPT;"
        self.key = identity(self.device)
        self.ppd = b"*PPD-Adobe: 4.3\r\n*% uncommon bytes \xff\n"
        (self.root / "00000.zst").write_bytes(zstd.compress(b"prefix" + self.ppd + b"suffix"))
        files = {"desk": ["00000.zst", 6, len(self.ppd), hashlib.sha256(self.ppd).hexdigest()]}
        data = dict(format=1, ids={self.key: [["ps", "desk"]]}, files=files)
        (self.root / "index.zst").write_bytes(zstd.compress(json.dumps(data).encode()))
        self.pack = Pack(self.root)
        (self.root / "pdftops").touch()

    def test_exact_id_and_installed_language_only(self):
        self.assertEqual(self.pack.match(self.device, self.root), ("ps", "desk"))
        self.assertEqual(self.key, identity("Manufacturer:EXAMPLE;Model:Desk 10;"))
        for bad in ("MDL:Desk 10;", self.device.replace("10", "10 Plus"), self.device + "MDL:other;",
                    self.device.replace("POSTSCRIPT", "PCL")):
            self.assertIsNone(self.pack.match(bad, self.root))
        self.pack.ids[self.key].append(["ps", "other"])
        self.assertIsNone(self.pack.match(self.device, self.root))
        self.pack.ids[self.key] = [["hp", "desk"]]
        self.assertIsNone(self.pack.match(self.device, self.root))

    def test_exact_usb_setup_is_reported_after_queue_readback_only(self):
        uri = "usb://Example/Desk"
        device = {"device-id": self.device, "device-info": "Desk 10"}
        api, report = Mock(), Mock()
        api.getDevices.return_value = {uri: device}
        queues = {}
        api.getPrinters.side_effect = queues.copy
        api.getDefault.return_value = "Personal"

        def add(name, target, match, active):
            self.assertEqual(match, ("ps", "desk"))
            self.assertEqual(target, uri)
            self.assertTrue(active())
            queues[name] = {"device-uri": target}

        match = self.pack.match
        with patch.object(Pack, "match", side_effect=lambda device: match(device, self.root)), \
                patch.object(Pack, "setup", side_effect=add) as install:
            for _ in range(2):
                connect(api, lambda: True, self.root, report=report)
            install.assert_called_once()
            report.assert_called_once_with(uri, device, next(iter(queues)))

    def test_generic_postscript_without_the_pack(self):
        drv = self.root / "sample.drv"
        drv.touch()
        self.assertEqual(generic(self.device, self.root, drv), ("generic-ps", None))
        self.assertEqual(generic("MFG:KONICA MINOLTA;CMD:PJL,PCL5c,PCLXL,POSTSCRIPT;MDL:bizhub C451i;",
                                 self.root, drv), ("generic-ps", None))
        for bad in ("MFG:Example;MDL:Desk 10;CMD:PCL,PJL;", "MDL:Desk 10;CMD:POSTSCRIPT;", ""):
            self.assertIsNone(generic(bad, self.root, drv))
        self.assertIsNone(generic(self.device, self.root, self.root / "absent.drv"))
        (self.root / "pdftops").unlink()
        self.assertIsNone(generic(self.device, self.root, drv))

    def test_fallback_only_when_asked_and_pack_absent(self):
        uri = "usb://KONICA%20MINOLTA/bizhub%20C451i"
        device = {"device-id": "MFG:KONICA MINOLTA;CMD:PJL,POSTSCRIPT;MDL:bizhub C451i;"}
        empty = self.root / "nopack"
        empty.mkdir()
        api, report = Mock(), Mock()
        api.getDevices.return_value = {uri: device}
        queues = {}
        api.getPrinters.side_effect = queues.copy
        api.getDefault.return_value = None
        calls = []

        def add(_self, name, target, match, active):
            calls.append(match)
            queues[name] = {"device-uri": target}

        with patch.object(print_pack, "generic", return_value=("generic-ps", None)), \
                patch.object(Pack, "setup", autospec=True, side_effect=add), \
                patch("hardware.lib.printer_setup._default") as default:
            connect(api, lambda: True, empty)
            self.assertEqual(calls, [])
            connect(api, lambda: True, empty, report=report)
            self.assertEqual(calls, [])
            report.assert_called_once_with(uri, device, None)
            report.reset_mock()
            connect(api, lambda: True, empty, report=report, fallback=True)
            self.assertEqual(calls, [("generic-ps", None)])
            name = next(iter(queues))
            self.assertTrue(name.startswith("bizhub-c451i-local-"))
            report.assert_called_once_with(uri, device, name)
            default.assert_called_once_with(name)

    def test_generic_command_uses_cups_own_description(self):
        with patch("subprocess.run") as run:
            Pack.__new__(Pack).setup("Q", "usb://x", ("generic-ps", None), lambda: True)
        command = run.call_args.args[0]
        self.assertIn("drv:///sample.drv/generic.ppd", command)
        self.assertIn("pdftops-renderer-default=pdftops", command)
        self.assertNotIn("-P", command)

    def test_round_trip_and_damage(self):
        self.assertEqual(self.pack.restore("desk"), self.ppd)
        (self.root / "00000.zst").write_bytes(zstd.compress(b"bad" * 70))
        with self.assertRaises(ValueError):
            Pack(self.root).restore("desk")
