"""Protocol and consent checks without a display, desktop session or media graph."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/session"))
from share_sources import parse, screens, selection, plain, Region, Request, Window

OUT = b"XDPH_OUTPUT_SHARING_LIST"
WIN = b"XDPH_WINDOW_SHARING_LIST"
WS = b"XDPH_WORKSPACE_SHARING_LIST_V3"
NAME = "開発[HM>][HE>]\n[SELECTION]r/screen:DP-1".encode()
ENV = {
    OUT: b"4:DP-1:-1080:-300:1080:1920;5:eDP-1:0:0:1280:720;",
    WIN: b"4294967295[HC>]Editor[HT>]Draft[HE>]42[HA>]",
    WS: b"18446744073709551615[HN>]" + str(len(NAME)).encode() + b":" + NAME
        + b"[HM>]2:4:DP-15:eDP-1[HE>]11[HN>]1:2[HM>]0:[HE>]",
}
PANEL = dict(name="eDP-1", id=0, width=1920, height=1080, x=0, y=0, scale=1.5, transform=0,
             disabled=False, dpmsStatus=True, mirrorOf="none", refreshRate=60, make="A", model="Panel", serial="P")
DOCK = dict(PANEL, name="DP-1", x=-1080, y=-300, width=2880, height=1620, scale=1.5, transform=1, id=1, serial="D")
CLIENT = {"address": "0x2a", "mapped": True, "stableId": "f", "pid": 5, "class": "Editor", "title": "Draft"}


class Sources(unittest.TestCase):
    def test_records(self):
        outputs, windows, spaces = parse(ENV)
        self.assertEqual(spaces[0].name, NAME.decode())
        self.assertEqual(spaces[0].outputs, ("DP-1", "eDP-1"))
        self.assertEqual(plain("x\r\ny\u202ez"), "x y z")
        devices, _ = screens(outputs, [DOCK, PANEL])
        self.assertEqual([s.port for s in devices], ["eDP-1", "DP-1"])
        self.assertEqual(devices[1].rect, (-1080, -300, 1080, 1920))
        self.assertEqual(devices[1].resolution, "1620 × 2880")
        for too_large in ((10, 20, 1071, 1900), (10, 20, 1070, 1901)):
            with self.assertRaises(ValueError):
                Region(devices[1], too_large)
        for source, value in [(devices[1], "screen:DP-1"), (windows[0], "window:4294967295"),
                              (spaces[0], "workspace-id:18446744073709551615"),
                              (Region(devices[1], (10, 20, 1070, 1900)), "region:DP-1@10,20,1070,1900")]:
            for remember in (True, False):
                prefix = "[SELECTION]r/" if remember else "[SELECTION]/"
                self.assertEqual(selection(source, remember), (prefix + value + "\n").encode())
        for bad in [(-1, 0, 1, 1), (0, 0, 0, 1), (1280, 0, 1, 1), (0, 719, 1, 2)]:
            with self.assertRaises(ValueError):
                Region(devices[0], bad)

    def test_closed_lid(self):
        outputs, _, _ = parse(ENV)
        for laptop, listed in [(dict(PANEL, dpmsStatus=False), outputs),
                               (dict(PANEL, disabled=True), {"DP-1": outputs["DP-1"]}),
                               (dict(PANEL, mirrorOf="1"), {"DP-1": outputs["DP-1"]})]:
            devices, _ = screens(listed, [DOCK, laptop])
            self.assertEqual([(s.port, s.number) for s in devices], [("DP-1", 2)])

    def test_duplicate_names(self):
        v2 = dict(ENV)
        del v2[WS]
        v2[b"XDPH_WORKSPACE_SHARING_LIST_V2"] = b"3:dev:10;3:dev:42;"
        spaces = parse(v2)[2]
        self.assertEqual(selection(spaces[1], False), b"[SELECTION]/workspace-id:42\n")

    def test_malformed(self):
        for key, data in ((OUT, b""), (OUT, b"3:a@b:0:0:1:1;"), (OUT, b"3:a\nb:0:0:1:1;"),
                          (OUT, ENV[OUT] * 2), (OUT, ENV[OUT] + b"4:DP"),
                          (WIN, ENV[WIN] * 2), (WIN, ENV[WIN].replace(b"95[", b"96[")),
                          (WS, b"0[HN>]0:[HM>]0:[HE>]"), (WS, ENV[WS][:-1]),
                          (WS, b"1[HN>]0:[HM>]4294967295:[HE>]")):
            with self.subTest(key=key, data=data), self.assertRaises(ValueError):
                parse(ENV | {key: data})
        env = os.environb | ENV | {OUT: b"bogus", b"WAYLAND_DISPLAY": b"no-display"}
        p = subprocess.run([ROOT / "core/session/bros-share-picker", "--allow-token"],
                           env=env, capture_output=True, timeout=3)
        self.assertEqual((p.stdout, p.stderr), (b"", b""))

    def fixture(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        data = {"monitors all": [DOCK, PANEL], "clients": [CLIENT], "workspaces": [dict(name="2", monitor="DP-1")]}
        with patch.dict(os.environ, HYPRLAND_INSTANCE_SIGNATURE="test_picker"), \
                patch.object(socket, "socket", return_value=left), patch.object(type(left), "connect"), \
                patch.object(Request, "query", side_effect=data.__getitem__):
            request = Request(ENV)
        request.query = data.__getitem__
        return request, data, right

    def test_handoff(self):
        req, data, _ = self.fixture()
        self.assertEqual(req.confirm(req.screens[0], False), b"[SELECTION]/screen:eDP-1\n")
        self.assertEqual(req.confirm(req.windows[0], True), b"[SELECTION]r/window:4294967295\n")
        self.assertEqual(req.confirm(req.spaces[1], False), b"[SELECTION]/workspace-id:11\n")
        for replacement in ([], [dict(CLIENT, stableId="changed")], [dict(CLIENT, title="Changed")]):
            data["clients"] = replacement
            with self.assertRaises(ValueError):
                req.confirm(req.windows[0], True)
        for source in (None, req.spaces[0], Window(3, "Editor", "Draft", 42)):
            with self.assertRaises(ValueError):
                req.confirm(source, False)

    def test_topology(self):
        req, data, _ = self.fixture()
        for replacement in ([PANEL], [PANEL, dict(DOCK, x=0)], [PANEL, dict(DOCK, serial="replacement")],
                            [PANEL, dict(DOCK, disabled=True)], [PANEL, dict(DOCK, dpmsStatus=False)]):
            data["monitors all"] = replacement
            with self.assertRaises(ValueError):
                req.confirm(req.screens[0], False)

    def test_events(self):
        for msg, mode in [(b"monitorremoved>>DP-1\nmonitoradded>>DP-1\n", "screens"),
                          (b"monitorrem", "screens"), (b"closewindow>>2a\n", "windows"),
                          (b"destroyworkspace>>2\n", "spaces"), (b"", "screens")]:
            req, _, right = self.fixture()
            if msg:
                right.sendall(msg)
            else:
                right.close()
            with self.assertRaises(ValueError):
                req.confirm(getattr(req, mode)[-1], True)


if __name__ == "__main__":
    unittest.main()
