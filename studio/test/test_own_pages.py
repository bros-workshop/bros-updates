"""Pages with a build of their own (studio/ui/OwnPage.qml), offscreen: the real page and the real owner, used by hand."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]

# Wearing a level needs a running desktop. This one says yes, and keeps through the real owner.
WEAR = """import json, subprocess, sys
worn, bro = {}, sys.argv[1]
def save(key, value):
    name = key.removeprefix("send.")
    subprocess.run([bro, "send", *(["unset", name] if value is None else ["set", name, value])], check=True, stdout=2)
for line in sys.stdin:
    (said, value), = json.loads(line).items()
    reply = {"ok": True}
    if said == "hello": reply["live"] = True
    elif said == "wear": worn = {k: {"saved": "full-send", "now": v} for k, v in value.items()}
    elif said == "keep":
        for key, what in worn.items(): save(key, what["now"])
        reply["receipt"], worn = {key: None for key in worn}, {}
    elif said == "undo":
        for key, prior in value.items(): save(key, prior)
    elif said == "off": worn = {}
    print(json.dumps(reply | ({} if said == "hello" else {"worn": worn, "picked": list(worn)})), flush=True)
"""


# Stands in for the network a page listens to. It ends with the page, like the real one.
READS = """import json, sys
said = {"title": "Home", "band": "5 GHz", "signal": 62, "others": [71, 48], "moves": True, "asked": 0}
print(json.dumps(said), flush=True)
for line in sys.stdin:
    said["asked"] += 1
    print(json.dumps(said), flush=True)
"""


# An owner that is too busy to answer the first time.
LATE = """import os, sys
if not os.path.exists(sys.argv[1]):
    open(sys.argv[1], "w").close()
    sys.exit("busy")
os.execv(sys.argv[2], sys.argv[2:])
"""


class OwnPages(unittest.TestCase):
    def walk(self, route, page, check, more=None, power=1, late=False):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        home = Path(box.name)
        ui = home / "ui"
        shutil.copytree(ROOT / "studio/ui", ui)
        shutil.copy(Path(__file__).with_name("OwnPageJourney.qml"), ui)
        shell = ui / "shell.qml"
        shell.write_text(shell.read_text().replace("    id: app\n", """    id: app
    OwnPageJourney { parent: win.contentItem; studio: app; host: adaptiveView; route: "ROUTE" }
""".replace("ROUTE", route), 1))
        pages, data = home / "data/hyprbro/customize", json.loads((ROOT / page).read_text().replace("{root}", str(ROOT)))
        pages.mkdir(parents=True)
        for near in (ROOT / b for b in ("zone/customize/zone.json", "peaceout/customize/power.json",
                                        "topshelf/plugin/assets/customize/topshelf.json", "studio/customize/studio.json")):
            if near.is_file():
                (pages / near.name).write_text(near.read_text().replace("{root}", str(ROOT)))
        if "reads" in data["own_page"]:
            (home / "reads.py").write_text(READS)
            data["own_page"]["reads"] = ["python3", "-IB", str(home / "reads.py")]
        if late:
            (home / "late.py").write_text(LATE)
            data["store"]["get"] = ["python3", "-IB", str(home / "late.py"), str(home / "asked"), str(ROOT / "bin/bro"), *data["store"]["get"][1:]]
        if "try_on" in data:
            (home / "wear.py").write_text(WEAR)
            data["try_on"] = ["python3", "-IB", str(home / "wear.py"), str(ROOT / "bin/bro")]
        (pages / Path(page).name).write_text(json.dumps(data))
        for name, facts in (("ADP0", {"type": "Mains", "online": power}),
                            ("BAT0", {"type": "Battery", "status": "Charging" if power else "Discharging", "capacity": 72})):
            (home / "sys" / name).mkdir(parents=True)
            for fact, value in facts.items():
                (home / "sys" / name / fact).write_text(f"{value}\n")
        (home / "run").mkdir(mode=0o700)
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "LANG": "C.UTF-8", "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_NO_LIVE": "1",
               "HYPRBRO_ALLOW_SPLIT_HOME": "1", "HYPRBRO_MOTION": "less", "HYPRBRO_SEND_SYSFS": str(home / "sys"),
               "HYPRBRO_SEND_DBUS": "0", "STUDIO_BRO": str(ROOT / "bin/bro"), "STUDIO_ADAPTIVE": "1", "STUDIO_SURFACE": "toggles",
               "STUDIO_PAGE": data["id"], "XDG_RUNTIME_DIR": str(home / "run"), "XDG_CONFIG_HOME": str(home / ".config"),
               "XDG_STATE_HOME": str(home / ".local/state"), "XDG_DATA_HOME": str(home / "data"), "XDG_CACHE_HOME": str(home / "cache"),
               "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic"} | (more or {})
        env |= {k: v for k, v in os.environ.items() if k.startswith("HYPRBRO_TESTGUARD")}
        studio = subprocess.Popen(["timeout", "400", "qs", "-p", str(shell)], cwd=home, env=env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said, seen = [], []
        for line in studio.stdout:
            said.append(line)
            if " AT " in line:
                seen.append(line.split(" AT ")[1].strip())
                with self.subTest(place=seen[-1], step=len(seen)):
                    check(seen[-1], home)
        studio.wait(10)
        studio.stdout.close()
        text = "".join(said)
        self.assertIn("OWN_PASS", text, text)
        for trouble in ("Binding loop", "ReferenceError", "TypeError", "Unable to assign"):
            self.assertNotIn(trouble, text)
        return seen

    def test_energy(self):
        def check(place, home):
            file = home / ".config/hyprbro/send.toml"
            send = tomllib.loads(file.read_text()) if file.is_file() else {}
            zone = home / ".config/hyprbro/zone.toml"
            zone = tomllib.loads(zone.read_text()) if zone.is_file() else {}
            wanted = {"kept": {"on_ac": "chill"}, "games": {"on_ac": "chill", "gaming": "chill"}}.get(place, {})
            self.assertEqual(send.get("auto", {}), wanted)
            self.assertEqual(send.get("chill", {}).get("keep", []), ["fluid"] if place == "held" else [])
            self.assertEqual(zone.get("battery", {}).get("suspend", 900), 1800 if place == "asleep" else 900)
        seen = self.walk("energy", "send/customize/saving.json", check, late=True)
        self.assertEqual(seen, ["start", "trying", "start", "kept", "games", "kept", "start", "held", "start", "asleep", "start"])

    def test_roam(self):
        def check(place, home):
            file = home / ".config/hyprbro/roam.toml"
            saved = tomllib.loads(file.read_text()) if file.is_file() else {}
            wanted = {"eager": (10, 60), "five": (17, 300), "stay": (30, 600), "signal": (30, 600), "read": (30, 600)}.get(place, (17, 180))
            self.assertEqual((saved.get("margin", 17), saved.get("cooldown", 180)), wanted)
            self.assertEqual(saved.get("bands", "higher"), "signal" if place == "signal" else "higher")
        seen = self.walk("roam", "roam/customize/roam.json", check)
        self.assertEqual(seen, ["start", "eager", "start", "five", "stay", "signal", "stay", "read"])


if __name__ == "__main__":
    unittest.main()
