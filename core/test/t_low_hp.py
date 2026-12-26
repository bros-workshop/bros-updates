#!/usr/bin/env python3
"""Low HP's settings and its try-on, against a stand-in for the desktop shell."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOL = [sys.executable, "-IB", str(ROOT / "core/lib/low_hp.py")]
# The shell keeps what differs from the house, answers with all of it, and writes down every try-on it is asked for.
SHELL = '''#!/usr/bin/env python3
import json, sys
from pathlib import Path
home = Path(__file__).parent
kept = home / "kept.json"
saved = json.loads(kept.read_text()) if kept.exists() else {}
_, _, word, *rest = sys.argv
if word == "low-battery-settings":
    for key, value in (json.loads(rest[0]) if rest else {}).items():
        saved.pop(key, None)
        if value is not None:
            saved[key] = value
    kept.write_text(json.dumps(saved))
    print(json.dumps({"battery": True, "on": True, "from": 15, "strength": 1.0, "color": "", "rest": False} | saved | {"own": list(saved), "error": ""}))
else:
    with (home / "shown").open("a") as log:
        log.write(" ".join(rest) + "\\n")
    print("ok")
'''


class LowHp(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(prefix="low-hp.")
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name)
        (self.home / "shell").write_text(SHELL)
        (self.home / "shell").chmod(0o700)
        self.battery = self.home / "power/BAT0"
        self.battery.mkdir(parents=True)
        (self.battery / "type").write_text("Battery\n")
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "HYPRBRO_NO_LIVE": "1",
                    "HYPRBRO_NOCTALIA": str(self.home / "shell"), "HYPRBRO_SEND_SYSFS": str(self.home / "power")}

    def bro(self, *words, ok=True):
        run = subprocess.run([*TOOL, *words], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0 if ok else 1, run.stderr)
        return (run.stdout if ok else run.stderr).strip()

    def kept(self):
        return json.loads((self.home / "kept.json").read_text())

    def test_settings(self):
        self.assertEqual(self.bro(), "Low HP is on. The edges start at 15%, in red, at 100% strength. They keep breathing.")
        self.assertEqual(json.loads(self.bro("get")), {"enabled": True, "from": 15, "strength": 100, "color": "red", "breathing": "always"})
        self.assertEqual(self.bro("off"), "Low HP is off.")
        self.assertEqual(self.bro("get", "enabled"), "off")
        self.bro("on")
        self.assertEqual(self.kept(), {}, "a default is saved as nothing")
        self.assertIn("start at 20%", self.bro("set", "from", "20 percent"))
        self.bro("set", "strength", "more")
        self.bro("set", "color", "deck")
        self.assertEqual(self.kept(), {"from": 20, "strength": 1.1, "color": "deck"})
        self.bro("set", "color", "FF8A4C")
        self.assertEqual(self.bro("get", "color"), "#ff8a4c")
        self.assertIn("then rest", self.bro("set", "breathing", "rest"))
        self.assertIs(self.kept()["rest"], True)
        self.assertEqual(self.bro("get", "breathing"), "rest")
        self.bro("set", "breathing", "always")
        self.assertNotIn("rest", self.kept())
        self.bro("set", "breathing", "breathe, then rest")
        self.bro("unset", "from")
        self.assertEqual(self.bro("get", "from"), "15")
        self.assertEqual(self.bro("unset"), "Low HP is on. The edges start at 15%, in red, at 100% strength. They keep breathing.")
        for wrong in (("set", "from", "3"), ("set", "strength", "300"), ("set", "color", "plaid"), ("set", "breathing", "sometimes"), ("sideways",)):
            self.assertNotIn("Traceback", self.bro(*wrong, ok=False))

    def test_no_battery(self):
        # A mouse has a battery too. It does not run this PC.
        (self.battery / "scope").write_text("Device\n")
        self.assertEqual(self.bro(ok=False), "This PC has no battery, so Low HP has nothing to show.")

    def test_try_on(self):
        helper = subprocess.Popen([*TOOL, "wear"], env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(helper.stdout.close)
        shown = self.home / "shown"

        def say(**line):
            shown.unlink(missing_ok=True)
            helper.stdin.write(json.dumps(line) + "\n")
            helper.stdin.flush()
            return json.loads(helper.stdout.readline())

        def last():
            return shown.read_text().splitlines()[-1]
        self.assertTrue(say(hello=True)["live"])
        say(play={"level": 7})
        self.assertFalse(shown.exists(), "the real screens wait for the person's first move")
        say(play={"level": 7, "wear": True})
        self.assertEqual(json.loads(last()), {"percent": 7, "plugged": False, "on": True, "from": 15, "strength": 1.0, "color": "", "rest": False})
        self.assertEqual(say(wear={"strength": 130})["worn"], {"strength": {"saved": 100, "now": 130}})
        self.assertEqual(json.loads(last())["strength"], 1.3)
        say(peek={"color": "deck"})
        self.assertEqual(json.loads(last())["color"], "deck")
        say(peek={"breathing": "rest"})
        self.assertIs(json.loads(last())["rest"], True)
        say(peek=None)
        self.assertEqual(json.loads(last())["color"], "")
        self.assertEqual(self.kept(), {}, "nothing is saved while it is tried on")
        say(play={"plugged": True})
        self.assertTrue(json.loads(last())["plugged"])
        reply = say(keep=True)
        self.assertEqual((reply["worn"], self.kept()), ({}, {"strength": 1.3}))
        say(undo=reply["receipt"])
        self.assertEqual(self.kept(), {})
        self.assertEqual(say(off=True)["worn"], {})
        self.assertEqual(last(), "off")
        # Closing Studio while something is on kills the helper. The real screens still come clean.
        say(wear={"from": 40})
        self.addCleanup(helper.stdin.close)
        shown.unlink()
        helper.kill()
        helper.wait(timeout=20)
        for _ in range(200):
            if shown.exists() and shown.read_text().endswith("\n"):
                break
            time.sleep(0.05)
        self.assertEqual(last(), "off")

    def test_a_save_elsewhere_ends_the_try_on(self):
        helper = subprocess.Popen([*TOOL, "wear"], env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(helper.stdout.close)
        for line in ({"hello": True}, {"wear": {"strength": 60}}):
            helper.stdin.write(json.dumps(line) + "\n")
            helper.stdin.flush()
            helper.stdout.readline()
        self.bro("set", "from", "25")
        self.assertTrue(json.loads(helper.stdout.readline())["ended"])
        helper.stdin.close()
        self.assertEqual(helper.wait(timeout=20), 0)
        self.assertEqual(self.kept(), {"from": 25})


if __name__ == "__main__":
    unittest.main()
