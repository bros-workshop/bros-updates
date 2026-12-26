"""Try settings on in Studio, offscreen: the real page and the real owner, with a stand-in for the effects program."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fluid = load("fluid_tryon", "fluid/test/test_tryon.py")
windows = load("windows_tryon", "longboard/test/test_tryon.py")


@contextlib.contextmanager
def saying(path, count):
    """The hand waits until this step has been looked at, however slow the computer is."""
    try:
        yield
    finally:
        fresh = path.with_suffix(".new")
        fresh.write_text(str(count))
        fresh.replace(path)


class Journey(fluid.TryOn):
    # Only the setup is shared. Its own tests run with Fluid's.
    for name in [n for n in dir(fluid.TryOn) if n.startswith("test_")]:
        locals()[name] = None
    del name

    def saved(self):
        """A save keeps a note beside it (mouse.pending) until it's done, so let it finish."""
        pending = Path(self.env["HYPRBRO_STATE"]) / "fluid/mouse.pending"
        end = time.monotonic() + 30
        while pending.exists():
            self.assertLess(time.monotonic(), end, "a save never finished")
            time.sleep(0.02)
        return super().saved()

    def test_by_hand(self):
        ui = self.home / "ui"
        shutil.copytree(ROOT / "studio/ui", ui)
        shutil.copy(Path(__file__).with_name("TryOnJourney.qml"), ui)
        shell = ui / "shell.qml"
        shell.write_text(shell.read_text().replace("    id: app\n", """    id: app
    TryOnJourney { parent: win.contentItem; studio: app; host: adaptiveView; windowRef: win.surface }
""", 1))
        pages = self.home / "data/hyprbro/customize"
        pages.mkdir(parents=True)
        for page in ("fluid/customize/mouse.json", "fluid/customize/fluid.json", "studio/customize/studio.json",
                     "core/customize/workspaces.json"):
            (pages / Path(page).name).write_text((ROOT / page).read_text().replace("{root}", str(ROOT)))
        looked = self.home / "looked"
        env = self.env | {
            "HYPRBRO_ROOT": str(ROOT), "STUDIO_BRO": str(ROOT / "bin/bro"), "STUDIO_ADAPTIVE": "1", "HYPRBRO_MOTION": "less",
            "TRYON_LOOKED": str(looked), "XDG_DATA_HOME": str(self.home / "data"), "XDG_CACHE_HOME": str(self.home / "cache"),
            "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic"}
        before = self.saved()
        studio = subprocess.Popen(["qs", "-p", str(shell)], cwd=self.home, env=env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said, seen = [], []
        for line in studio.stdout:
            said.append(line)
            if " AT " not in line:
                continue
            place = line.split(" AT ")[1].strip()
            seen.append(place)
            with self.subTest(place=place, step=len(seen)), saying(looked, len(seen)):
                shown = {"start": None, "kept": "sakura", "applied": "hellfire"}.get(place, place)
                self.assert_shows(shown)
                if place not in ("kept", "applied"):
                    self.assertEqual(self.saved(), before)
                    continue
                want = {"effect": "sakura", "params": {"sakura": {"amount": 0.9}}} if place == "kept" else {"effect": "hellfire", "params": {}}
                # The last save happens after the page is gone, and writes one file after the other.
                for _ in range(200):
                    files = {Path(k).name: v for k, v in self.saved().items()}
                    state = json.loads(files.get("mouse.json", "{}"))
                    if state == want and want["effect"].encode() in files.get("config.effect", b""):
                        break
                    time.sleep(.1)
                self.assertEqual(state, want)
                if place == "applied" and len(seen) > 10:
                    # The next trial starts from here, once nothing is still being written.
                    before = None
                    while before != (now := self.saved()):
                        before = now
                        time.sleep(.3)
        studio.wait(10)
        studio.stdout.close()
        text = "".join(said)
        self.assertIn("TRYON_PASS", text, text)
        for trouble in ("Binding loop", "ReferenceError", "TypeError"):
            self.assertNotIn(trouble, text)
        self.assertEqual(seen, ["start", "hellfire", "start", "start", "sakura", "kept", "start", "start",
                                "applied", "start", "applied"])
        # The window closed with Sakura on.
        self.assert_shows("hellfire")
        self.assertEqual(self.saved(), before)


# A hand on one slider after another, and then a drag that never ends.
DRAG = """    id: app
    Timer {
        property int step: 0
        interval: 40; repeat: true; running: true
        onTriggered: {
            const room = app.fitting
            if (!app.pages.length || adaptiveView.writing || app.page.facts_pending) return
            if (step === 0) adaptiveView.openPage("windows")
            else if (step === 1) { if (!room.live) return; room.wear("_resolved.looks.borders", "hellfire") }
            else if (step === 5) adaptiveView.select("window.border_colors")
            else if (step === 15) adaptiveView.select("window.opacity_active")
            else if (step > 25) room.wear("window.opacity_active", 0.4 + step % 50 / 100)
            if (++step === 45) console.log("AT", app.option.key)
        }
    }
"""


class Killed(windows.Bench):
    def test_studio_dies_in_a_drag(self):
        ui = self.home / "ui"
        shutil.copytree(ROOT / "studio/ui", ui)
        shell = ui / "shell.qml"
        shell.write_text(shell.read_text().replace("    id: app\n", DRAG, 1))
        pages = self.home / "data/hyprbro/customize"
        pages.mkdir(parents=True)
        for page in ("longboard/customize/windows.json", "studio/customize/studio.json"):
            (pages / Path(page).name).write_text((ROOT / page).read_text().replace("{root}", str(ROOT)))
        env = self.env | {"STUDIO_BRO": str(ROOT / "bin/bro"), "STUDIO_ADAPTIVE": "1", "QT_QPA_PLATFORM": "offscreen",
                          "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic"}
        studio = subprocess.Popen(["qs", "-p", str(shell)], cwd=self.home, env=env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said = []
        for line in studio.stdout:
            said.append(line)
            if " AT " in line:
                break
        text = "".join(said)
        self.assertIn("AT window.opacity_active", text, text)
        for trouble in ("Binding loop", "ReferenceError", "TypeError"):
            self.assertNotIn(trouble, text)
        now = self.desktop.values()
        for key in ("general.col.active_border", "decoration.active_opacity"):
            self.assertNotEqual(now[key], self.before[key])
        studio.kill()
        studio.wait()
        studio.stdout.close()
        self.back("Studio was killed")
        self.assertEqual(self.saved(), self.was_saved)


if __name__ == "__main__":
    unittest.main()
