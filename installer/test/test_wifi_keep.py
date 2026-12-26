"""A network joined during setup is there on the installed PC, password included, readable by root alone."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "erase"))
import wifi_keep

JOINED = """[connection]
id=Home of Someone
uuid=6b2f0a0c-52a4-4b1f-9a55-0a1b2c3d4e5f
type=wifi
interface-name=wlan0
permissions=user:liveuser:;

[wifi]
mode=infrastructure
ssid=Home of Someone

[wifi-security]
key-mgmt=wpa-psk
psk=correct = horse; battery

[ipv4]
method=auto
"""


class Keep(unittest.TestCase):
    def test_the_joined_networks_come_along(self):
        with tempfile.TemporaryDirectory() as folder:
            live, target = Path(folder, "live"), Path(folder, "target")
            live.mkdir()
            for name, text in {
                    "Home of Someone": JOINED,
                    "Cafe": "[connection]\nid=Cafe\ntype=wifi\n\n[wifi]\nssid=Cafe\n",
                    "Office": JOINED.replace("wpa-psk", "wpa-eap").replace("psk=", "x="),
                    "Asked every time": JOINED.replace("psk=correct = horse; battery", "psk-flags=2"),
                    "Wired": JOINED.replace("type=wifi", "type=ethernet")}.items():
                (live / f"{name}.nmconnection").write_text(text)
            said = io.StringIO()
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                self.assertEqual(wifi_keep.keep(target, (live, Path(folder, "none"))), 2)
                self.assertEqual(wifi_keep.keep(target, (live,)), 0, "one that is there already stays as it is")
            self.assertEqual(said.getvalue(), "")
            kept = target / "etc/NetworkManager/system-connections"
            self.assertEqual({path.stem for path in kept.iterdir()}, {"Home of Someone", "Cafe"})
            self.assertEqual(kept.stat().st_mode & 0o777, 0o700)
            home = kept / "Home of Someone.nmconnection"
            self.assertEqual(home.stat().st_mode & 0o777, 0o600)
            self.assertEqual(home.read_text(), JOINED.replace("interface-name=wlan0\npermissions=user:liveuser:;\n", ""))

    def test_setup_does_it(self):
        source = (Path(wifi_keep.__file__).with_name("apply.py")).read_text()
        self.assertIn("    wifi_keep.keep(target)\n", source.partition("\ndef configure(")[2].partition("\ndef ")[0])


if __name__ == "__main__":
    unittest.main()
