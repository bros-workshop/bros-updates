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

    def test_brother_and_epson_need_their_program_and_its_box(self):
        for kind, wrapper, program in (("brlaser", "bros-brlaser", "rastertobrlaser"), ("epson", "bros-epson", "epson-escpr-wrapper")):
            self.pack.ids[self.key] = [[kind, "desk"]]
            plain = self.device.replace("POSTSCRIPT", "PJL")
            self.assertIsNone(self.pack.match(plain, self.root))
            (self.root / wrapper).touch()
            self.assertIsNone(self.pack.match(plain, self.root))
            (self.root / "filters").mkdir(exist_ok=True)
            (self.root / "filters" / program).touch()
            self.assertEqual(self.pack.match(plain, self.root), (kind, "desk"))
        self.pack.ids[self.key] = [["brlaser", "desk"]]
        self.assertIsNone(self.pack.match(self.device, self.root))

    def test_a_queue_gets_the_box_and_the_paper_of_the_region(self):
        both, one = b"*PageSize Letter: x\n*PageSize A4: x\n", b"*PageSize A4: x\n"
        for size, offered, option in ((b"Letter", both, True), (b"A4", both, True), (b"Letter", one, False)):
            body = offered + b'*cupsFilter: "application/vnd.cups-raster 0 rastertobrlaser"\n'
            given = []
            with patch.object(Pack, "restore", return_value=body), patch.object(print_pack, "paper", return_value=size), \
                    patch("subprocess.run", side_effect=lambda command, **_: given.extend(
                        (command, Path(command[command.index("-P") + 1]).read_bytes()))):
                self.pack.setup("Q", "usb://x", ("brlaser", "desk"), lambda: True)
            command, ppd = given
            self.assertIn(b' 0 bros-brlaser"', ppd)
            self.assertEqual("PageSize=" + size.decode() in command, option)
        for height, size in ((b"279\n", b"Letter"), (b"297\n", b"A4"), (b"", b"A4")):
            with patch("subprocess.run", return_value=Mock(stdout=height)):
                self.assertEqual(print_pack.paper(), size)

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
        for said in ("Adobe PostScript 3", "Adobe Level 3 PostScript", "PS3"):
            self.assertEqual(generic(f"MFG:Xerox;MDL:Phaser 8560DN;CMD:{said},PJL;", self.root, drv), ("generic-ps", None))
        for bad in ("MFG:Example;MDL:Desk 10;CMD:PCL,PJL;", "MDL:Desk 10;CMD:POSTSCRIPT;", ""):
            self.assertIsNone(generic(bad, self.root, drv))
        # The two laser languages come after it. PCL 6 needs the pack's own filter, PCL 5 only CUPS's.
        laser = "MFG:Example;MDL:Desk 10;CMD:PJL,PCL5e,PCLXL;"
        self.assertIsNone(generic(laser, self.root, drv, self.pack))
        (self.root / "rastertohp").touch()
        self.assertEqual(generic(laser, self.root, drv, self.pack), ("generic-pcl", None))
        self.pack.files["bros/pcl6.ppd"] = self.pack.files["desk"]
        (self.root / "filters").mkdir()
        (self.root / "filters/rastertopclxl").touch()
        self.assertEqual(generic(laser, self.root, drv, self.pack), ("pcl6", "bros/pcl6.ppd"))
        self.assertEqual(generic(laser.replace("PCLXL", "POSTSCRIPT"), self.root, drv, self.pack), ("generic-ps", None))
        self.pack.ids[self.key] = [["pcl6", "bros/pcl6.ppd"]]
        self.assertEqual(self.pack.match(laser, self.root), ("pcl6", "bros/pcl6.ppd"))
        self.assertIsNone(self.pack.match(self.device, self.root))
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
        with patch("subprocess.run") as run, patch.object(print_pack, "paper", return_value=b"A4"):
            Pack.__new__(Pack).setup("Q", "usb://x", ("generic-pcl", None), lambda: True)
        self.assertEqual(run.call_args.args[0][-6:], ["-m", "drv:///sample.drv/generpcl.ppd", "-o", "Resolution=600dpi", "-o", "PageSize=A4"])

    def test_the_builder_keeps_what_a_printer_can_reach_once_and_in_english(self):
        from hardware.print.pack import Builder
        root = self.root / "built"
        root.mkdir()
        builder = Builder(root)
        for language in ("English", "German"):
            builder.add(language, b'*LanguageVersion: %s\n' % language.encode(), "ps", [self.device])
        builder.add("two", b"*LanguageVersion: English\nA\n", "ps", ["MFG:Example;MDL:Unclear;"])
        builder.add("three", b"*LanguageVersion: English\nB\n", "ps", ["MFG:Example;MDL:Unclear;"])
        builder.add("unreachable", b"*LanguageVersion: English\n", "ps")
        builder.finish()
        pack = Pack(root)
        self.assertEqual(pack.match(self.device, self.root), ("ps", "English"))
        self.assertEqual((list(pack.files), list(pack.ids)), (["English"], [self.key]))

    def test_hp_descriptions_that_lose_black_use_plain_rgb(self):
        from hardware.print.pack import whole
        body = b'*hpPrinterLanguage: "%s"\n*ColorModel RGB/Color: "<</cupsColorSpace 17/cupsBitsPerColor 8>>setpagedevice"\n'
        self.assertEqual(whole(body % b"pcl3gui2"), (body % b"pcl3gui2").replace(b"17", b"1"))
        self.assertEqual(whole(body % b"lidil"), body % b"lidil")

    def test_only_descriptions_everyone_may_pass_on_are_packed(self):
        from hardware.print.pack import free
        grant = b"""*% Copyright 2008 Example Corp. All rights reserved.
*% Redistribution of this file, with or without modification, is permitted
*% provided that the following conditions are met:
*% - Redistributions of this file must reproduce the above copyright notice, this list of
*%   conditions and the following disclaimer in the file and documentation and/or other materials
*%   provided with the distribution.
"""
        self.assertTrue(free(grant + b"*PPD: x"))
        self.assertTrue(free(b"""*% Copyright (C) Example Corp. 2016.
*% This program is free software; you can redistribute it and/or modify it under the terms of the GNU General Public
*% License as published by the Free Software Foundation, either version 2 of the License or, at your option, any later version.
"""))
        for doubt in (b"*% (c) Example Corp.", grant.replace(b"*%", b"%"), grant.replace(b"is permitted", b"is not permitted"),
                      grant + b"*% Copyright 2006 Adobe Systems Incorporated.",
                      grant + b"*% This software may not be provided or otherwise\n*%  made available to any other person."):
            self.assertFalse(free(doubt))

    def test_round_trip_and_damage(self):
        self.assertEqual(self.pack.restore("desk"), self.ppd)
        (self.root / "00000.zst").write_bytes(zstd.compress(b"bad" * 70))
        with self.assertRaises(ValueError):
            Pack(self.root).restore("desk")


if __name__ == "__main__":
    unittest.main()
