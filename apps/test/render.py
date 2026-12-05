#!/usr/bin/env python3
"""Drive the real Quickshell window offscreen with the same package stubs as run.py."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import ROOT, VLC, make_world


INSTRUMENT = """
    property int captureStep: 0
    readonly property string scenario: Quickshell.env("APPS_SCENARIO")

    function capture(name, next) {
        app.captureStep = -1;
        content.grabToImage(result => {
            if (!result.saveToFile(Quickshell.env("APPS_SHOTS") + "/" + name + ".png"))
                console.error("Could not save " + name);
            next();
        });
    }

    Timer {
        interval: 25
        repeat: true
        running: app.scenario === "normal" && app.changing
        property bool captured: false
        onTriggered: {
            if (captured || app.percent !== 18)
                return;
            captured = true;
            content.grabToImage(result => result.saveToFile(Quickshell.env("APPS_SHOTS") + "/downloading.png"));
        }
    }

    Timer {
        interval: 60
        running: true
        repeat: true
        onTriggered: {
            if (worker.running || app.captureStep === -1)
                return;
            if (app.scenario === "offline" && app.offline) {
                app.capture("offline", () => Qt.quit());
                return;
            }
            if (app.scenario === "empty" && !app.rows.length && !app.error) {
                app.capture("nothing-found", () => Qt.quit());
                return;
            }
            if (app.scenario === "failure" && app.error.includes("disk space")) {
                app.capture("failed", () => Qt.quit());
                return;
            }
            const step = app.captureStep++;
            if (step === 0 && app.scenario === "failure" && app.rows.length === 2) {
                app.dispatch("details", app.rows[0].ref, "user", false);
                app.captureStep = 2;
            } else if (step === 0 && app.rows.length === 9) {
                app.capture("discover", () => {
                    field.text = "discord";
                    app.search();
                    app.captureStep = 1;
                });
            } else if (step === 1 && app.rows.length === 2) {
                app.capture("search", () => {
                    app.dispatch("details", app.rows[0].ref, "user", false);
                    app.captureStep = 2;
                });
            } else if (step === 2 && app.selected?.size === "97.4 MB" && app.scenario === "failure") {
                app.dispatch("add", app.selected.ref, "user", false);
            } else if (step === 2 && app.selected?.size === "97.4 MB") {
                app.capture("details", () => {
                    app.dispatch("add", app.selected.ref, "user", false);
                    app.captureStep = 3;
                });
            } else if (step === 3 && app.selected?.installed && app.ready) {
                app.capture("installed", () => {
                    app.dispatch("open", app.selected.ref, "user", false);
                    app.captureStep = 4;
                });
            } else if (step === 4 && app.status === "Opened Discord.") {
                app.showTab(true);
            } else if (step === 5 && app.rows.length === 2) {
                app.capture("your-apps", () => {
                    app.dispatch("remove", app.rows[0].ref, "user", false);
                    app.captureStep = 6;
                });
            } else if (step === 6 && app.rows.length === 1 && app.status.includes("was removed")) {
                Qt.quit();
            } else {
                console.error("Unexpected Apps render state: " + step + " " + app.status + " " + app.error);
                Qt.quit();
            }
        }
    }
"""


def main():
    destination = Path(sys.argv[1]).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    for scenario, names in {
        "normal": ("discover", "search", "details", "downloading", "installed", "your-apps"),
        "offline": ("offline",), "empty": ("nothing-found",), "failure": ("failed",),
    }.items():
        render(destination, scenario, names)


def render(destination, scenario, names):
    with tempfile.TemporaryDirectory(prefix="render-", dir=os.environ["APPS_TEST_SCRATCH"]) as work:
        path = Path(work)
        home = path / "home"
        env = make_world(home)
        env["APPS_SCENARIO"] = scenario
        if scenario in {"normal", "failure"}:
            (home / "slow").touch()
        if scenario == "offline":
            (home / "offline").touch()
        if scenario == "empty":
            env["HYPRBRO_APPS_QUERY"] = "neversuchapp"
        if scenario == "failure":
            env["HYPRBRO_APPS_QUERY"] = "discord"
            (home / "no-space").touch()
        (home / "installed").write_text(f"{VLC}\n")
        (home / "runtime").mkdir(mode=0o700)
        deck = path / "deck.json"
        palette = {"bg": "#0c101e", "surface": "#181e30", "fg": "#eef2ff",
                   "muted": "#a6b0ca", "accent": "#54f4da", "accent2": "#ac88ff", "warn": "#ffcc76"}
        deck.write_text(json.dumps({"palette": palette}))
        env.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                   QT_QUICK_CONTROLS_STYLE="Basic", XDG_RUNTIME_DIR="/proc/self/cwd/runtime",
                   HYPRBRO_DECK=str(deck), APPS_SHOTS=str(destination))
        ui = path / "ui"
        shutil.copytree(ROOT / "apps/ui", ui)
        shell = ui / "shell.qml"
        shell.write_text(shell.read_text().replace("    id: app\n", "    id: app\n" + INSTRUMENT))
        result = subprocess.run(["qs", "-p", shell], env=env, cwd=home, text=True, capture_output=True, timeout=20)
        (destination / (scenario + ".log")).write_text(result.stdout + result.stderr)
        captures = [destination / (name + ".png") for name in names]
        if (result.returncode or "ERROR" in result.stdout + result.stderr
                or not all(path.is_file() and path.stat().st_size > 1000 for path in captures)):
            raise SystemExit(result.stdout + result.stderr)


if __name__ == "__main__":
    main()
