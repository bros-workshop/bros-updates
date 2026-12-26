"""bro wifi against a stand-in nmcli: on, off and airplane mode, the way back in every answer, and the sentences."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lingo/lib"))
from lingo import grammar  # noqa: E402

FAKE = r"""#!/usr/bin/env bash
cd "$FAKE_WIFI"
[ ! -e down ] || exit 8
case "$*" in
    "-t -f WIFI-HW,WIFI,WWAN radio") cat radio ;;
    "-t -f TYPE device") cut -d: -f1 device ;;
    "-t -f TYPE,STATE,CONNECTION device") cat device ;;
    "radio "*)
        echo "$*" >> calls
        [ ! -e stuck ] || exit 0
        IFS=: read -r hardware wifi wwan < radio
        [ "$3" = on ] && now=enabled || now=disabled
        [ "$2" = wifi ] || wwan=$now
        echo "$hardware:$now:$wwan" > radio ;;
    *) exit 2 ;;
esac
"""


class Wifi(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.box = Path(box.name)
        (self.box / "nmcli").write_text(FAKE)
        (self.box / "nmcli").chmod(0o755)
        self.put(radio="enabled:enabled:enabled", device="wifi:connected:Corner\\: Cafe\nloopback:connected (externally):lo")

    def put(self, **files):
        for name, text in files.items():
            (self.box / name).write_text(text + "\n")

    def bro(self, *words):
        env = dict(os.environ, PATH=f"{self.box}:{os.environ['PATH']}", FAKE_WIFI=str(self.box))
        done = subprocess.run([ROOT / "topshelf/bin/bro-wifi", *words], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stderr, "")
        return done.returncode, done.stdout.strip()

    def calls(self):
        path = self.box / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def test_off_and_on_say_the_way_back(self):
        self.assertEqual(self.bro(), (0, "Wi-Fi is on and connected to Corner: Cafe."))
        code, said = self.bro("off")
        self.assertEqual(code, 0)
        self.assertIn("Wi-Fi is off. To turn it back on: bro wifi on", said)
        self.assertIn("already off", self.bro("off")[1])
        self.assertIn("bro wifi on", self.bro()[1])
        code, said = self.bro("on")
        self.assertEqual(code, 0)
        self.assertIn("bro wifi off", said)
        self.assertEqual(self.calls(), ["radio wifi off", "radio wifi on"])

    def test_airplane_mode_is_the_panels_tile(self):
        code, said = self.bro("airplane", "on")
        self.assertEqual(code, 0)
        self.assertIn("bro airplane mode off", said)
        self.assertIn("Airplane mode is on", self.bro()[1])
        self.assertEqual(self.bro("airplane", "off")[0], 0)
        self.assertEqual(self.calls(), ["radio all off", "radio all on"])

    def test_what_a_sentence_cannot_change_is_said(self):
        self.put(radio="disabled:enabled:enabled")
        code, said = self.bro("on")
        self.assertEqual(code, 1)
        self.assertIn("switch or key", said)
        self.put(radio="enabled:disabled:enabled", stuck="")
        code, said = self.bro("on")
        self.assertEqual(code, 1)
        self.assertIn("didn't change", said)
        self.put(device="ethernet:connected:Wired")
        self.assertIn("no Wi-Fi adapter", self.bro("off")[1])
        self.put(down="")
        self.assertIn("isn't answering", self.bro()[1])

    def test_sentences(self):
        for words, argv in {
            "turn off wifi": ["wifi", "off"], "turn my wi-fi off": ["wifi", "off"], "wifi off": ["wifi", "off"],
            "turn wifi on": ["wifi", "on"], "turn my wifi back on": ["wifi", "on"], "turn on the wi-fi": ["wifi", "on"],
            "airplane mode on": ["wifi", "airplane", "on"], "turn off airplane mode": ["wifi", "airplane", "off"],
            "is my wifi on": ["wifi", "status"], "show my wifi": ["hardware", "wifi"],
        }.items():
            matches, status = grammar.resolve(words)
            self.assertEqual((status, matches and matches[0].argv), ("ok", argv), words)


if __name__ == "__main__":
    unittest.main()
