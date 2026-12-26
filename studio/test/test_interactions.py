#!/usr/bin/env python3
"""Drive Studio's real Qt controls offscreen with a sandboxed owner."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
OWNER = """import json
from pathlib import Path
import sys
import time

root = Path.cwd()
settings = root / "home/config/hyprbro/fixture.json"
preview = root / "preview-active"
if sys.argv[1] == "status":
    # The slowest answer there is: read while something is tried on, given after that is over.
    seen = False
    for _ in range(40):
        seen = seen or preview.exists()
        if seen and not preview.exists():
            break
        time.sleep(.05)
    print("true" if seen else "false")
    raise SystemExit(0)
if sys.argv[1] == "outputs":
    time.sleep(.6)
    path = root / "outputs.json"
    print(json.dumps({"output_overrides": json.loads(path.read_text())}))
    raise SystemExit(0)
values = sys.argv[1:3]
if len(sys.argv) > 3:
    values.append(json.loads(sys.argv[3]))
with (root / "journal.jsonl").open("a") as journal:
    journal.write(json.dumps(values) + "\\n")
operation = values[0]
if operation == "set" and values[1] == "outputs":
    (root / "outputs.json").write_text(json.dumps(values[2]))
elif operation == "set":
    data = json.loads(settings.read_text()) if settings.exists() else {}
    data["app_rules" if values[1] == "per_app" else values[1]] = values[2]
    settings.write_text(json.dumps(data))
elif operation == "unset":
    settings.unlink(missing_ok=True)
elif operation == "try":
    preview.touch()
    time.sleep(.3)
elif operation == "revert":
    preview.unlink()
"""


def audit(root):
    studio = root / "studio"
    shutil.copytree(REPO / "studio/ui", studio / "ui")
    (studio / "model.py").symlink_to(REPO / "studio/model.py")
    for part in ("core", "welcome"):
        (root / part).symlink_to(REPO / part)
    owner = root / "owner.py"
    owner.write_text(OWNER)
    journal = root / "journal.jsonl"
    journal.touch()

    def argv(*words):
        return [sys.executable, str(owner), *words]

    home = root / "home"
    state = home / "state"
    config = home / "config"
    data = home / "data"
    pages = data / "hyprbro" / "customize"
    pages.mkdir(parents=True)
    (config / "hyprbro").mkdir(parents=True)
    poster = root / "fixture-poster.png"
    poster_color = (36, 189, 115)
    Image.new("RGB", (32, 18), poster_color).save(poster)
    opts = [{"type": "choice", "key": "look", "label": "Look", "default": "a",
             "choices": [{"value": "a", "label": "Alpha"},
                         {"value": "b", "label": "Bravo", "preview": {"image": str(poster)}}]}]
    page = {"contract": 1, "title": "Fixture", "sections": [{"title": "Choices", "options": opts}],
            "store": {"local": "~/.config/hyprbro/fixture.json", "set": argv("set", "{key}", "{json}"),
                      "unset": argv("unset", "{key}"), "deck_key": None},
            "try": argv("try", "{key}", "{json}"),
            "after_try": {"status": argv("status"), "keep": argv("set", "{key}", "{json}"),
                          "revert": argv("revert", "{key}", "{json}")}}
    for suffix in ("a", "b"):
        page_id = f"fixture-{suffix}"
        (pages / f"{page_id}.json").write_text(json.dumps(dict(page, id=page_id, title=f"Fixture {suffix.upper()}")))
    scroll_options = [{"key": f"control-{i}", "type": "toggle", "label": f"Control {i}", "default": False}
                      for i in range(25)]
    scroll_options[0] = {"key": "scroll-choice", "type": "choice", "label": "Scroll choice",
                         "default": "tile-0", "layout": "tiles",
                         "choices": [{"value": f"tile-{i}", "label": f"Tile {i}"} for i in range(25)]}
    scroll_page = dict(page, id="fixture-scroll", title="Fixture Scroll",
                       sections=[{"title": "Choices", "options": scroll_options}])
    (pages / "fixture-scroll.json").write_text(json.dumps(scroll_page))
    def option(file, key):
        page = json.loads((REPO / file).read_text())
        return next(o for section in page["sections"] for o in section["options"] if o["key"] == key)

    rules = option("drip/customize/drip.json", "per_app")
    meters = option("topshelf/plugin/assets/customize/topshelf.json", "meter_color_overrides")
    wallpaper = option("bouncer/customize/bouncer.json", "wallpaper")
    fixture = dict(page, id="fixture-controls", sections=[{"title": "Controls", "options": [rules, meters, wallpaper]}])
    (pages / "fixture-controls.json").write_text(json.dumps(fixture))
    outputs = option("bouncer/customize/bouncer.json", "outputs")
    outputs["set"] = argv("set", "{key}", "{json}")
    display_page = dict(page, id="fixture-displays", store={"get": argv("outputs")},
                        sections=[{"title": "Displays", "options": [outputs]}])
    (pages / "fixture-displays.json").write_text(json.dumps(display_page))
    (root / "outputs.json").write_text(json.dumps({"eDP-1": {"ambient": "off"}}))
    (root / "images").mkdir()
    shutil.copyfile(REPO / "bouncer/customize/previews/wallpaper-sample.jpg", root / "images/Chosen image.jpg")
    (root / "topshelf").symlink_to(REPO / "topshelf")
    runtime = root / "runtime"
    runtime.mkdir(mode=0o700)
    env = {
        "HOME": str(home), "HYPRBRO_ROOT": str(root), "HYPRBRO_NO_LIVE": "1",
        "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "STUDIO_PAGE": "fixture-a", "STUDIO_BRO": "/usr/bin/false",
        "XDG_RUNTIME_DIR": str(runtime), "XDG_CONFIG_HOME": str(config), "XDG_DATA_HOME": str(data),
        "XDG_STATE_HOME": str(state), "XDG_CACHE_HOME": str(home / "cache"),
        "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic",
    }

    shell = studio / "ui" / "shell.qml"
    instrument = """
    StudioInteractions {
        parent: win.contentItem
        studio: app
        studioWindow: win.surface
        rail: rail
        rows: rowList
        grid: choicesGrid
        stage: stage
        previewFrame: frame
    }
"""
    content = shell.read_text()
    if content.count("    id: app\n") != 1:
        raise ValueError("Could not attach an interaction fixture to Studio")
    shell.write_text(content.replace("    id: app\n", "    id: app\n" + instrument))
    shutil.copyfile(Path(__file__).with_name("StudioInteractions.qml"), shell.with_name("StudioInteractions.qml"))
    # Start the offscreen platform chooser in the directory with our single image.
    editor = shell.with_name("TextEditor.qml")
    editor.write_text(editor.read_text().replace("id: filePicker", "id: filePicker\n        currentFolder: "
                                                  + json.dumps((root / "images").as_uri())))
    run = subprocess.run(["qs", "-p", str(shell)], cwd=root, env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, timeout=400)
    print(run.stdout, end="")
    if run.returncode or "STUDIO_INTERACTIONS_PASS" not in run.stdout:
        raise RuntimeError(f"Studio interaction fixture failed. Owner journal:\n{journal.read_text()}")
    if (root / "preview-active").exists():
        raise RuntimeError("Studio left the owner preview active")
    with Image.open(root / "stage-result.png") as captured:
        pixel = captured.convert("RGB").getpixel((captured.width // 2, captured.height // 2))
        if pixel != poster_color:
            raise RuntimeError(f"Expected the selected poster in the preview stage, got {pixel}")


FIELD = """
    Timer {
        property int looks: 0
        interval: 200; running: true; repeat: true
        function field(item) {
            if (!item.visible) return null
            if (item instanceof TextField) return item
            for (const child of item.children) { const found = field(child); if (found) return found }
            return null
        }
        onTriggered: {
            const big = win.surface.width === 1280 && win.surface.height === 760
            if (!big) { win.surface.width = 1280; win.surface.height = 760 }
            const typed = field(stageScroll.contentItem), low = typed && typed.mapToItem(stageScroll, 0, typed.height).y
            if (big && typed && low > 0 && low <= stageScroll.height) { console.log("FIELD_IN_VIEW"); Qt.quit() }
            else if (++looks > 400) { console.log("FIELD_OUT_OF_VIEW", low, stageScroll.height, big); Qt.quit() }
        }
    }
"""


RIDE = """
    Process {
        id: ride
        command: ["sh", "-c", "printf hellfire > longboard/current; printf '{\\"name\\": \\"hellfire\\"}' > deck.json"]
        workingDirectory: Quickshell.env("XDG_STATE_HOME") + "/hyprbro"
    }
    Timer {
        property int looks: 0
        property bool saved: false
        interval: 200; running: true; repeat: true
        onTriggered: {
            const p = pages.find(x => x.id === "longboard"), o = p && options(p).find(x => x.key === "palette.accent")
            if (++looks > 400) { console.log("DECK_STILL", ridingDeck.name); Qt.quit() }
            else if (looks === 10) ride.running = true
            else if (looks > 15 && o && !saved) { saved = true; write("set", "#ff8800", false, true, p, o) }
            else if (saved && ridingDeck.name === "hellfire" && errors[rowId(p, o)]) { console.log("DECK_READ_AGAIN"); Qt.quit() }
        }
    }
"""


PAINT = """
    Timer {
        property int looks: 0
        interval: 200; running: true; repeat: true
        onTriggered: {
            const e = adaptiveView.editor
            if (++looks > 400) { console.log("NOT_PAINTED", e?.painting, e?.candidate, e?.draft); Qt.quit() }
            else if (e?.swatch && e.supported && !e.draft && !e.blocked) e.change("#ff8800")
            else if (e?.draft && e.candidate === "#ff8800" && e.canSave) { console.log("PAINTED"); Qt.quit() }
        }
    }
"""


# Little Bro's page is open when his stage finds that this PC has no 3D graphics (there is no renderer here).
DRESS = """
    Timer {
        property bool offered: false
        interval: 50; repeat: true; running: true
        onTriggered: {
            const has = app.options(app.page).some(o => o.key === "costume")
            if (has) offered = true
            else if (offered && app.page.id === "bruddy") { console.log("COSTUME_LEFT_OUT"); Qt.quit() }
        }
    }
"""


# A song is longer than a login sound. It opens on its loud part, and a drag moves the part that plays.
SONG = """
    TestEvent { id: hand }
    Timer {
        property int looks: 0
        property real from: -1
        interval: 200; running: true; repeat: true
        function find(item, test) {
            if (!item) return null
            if (test(item)) return item
            for (const child of item.children) { const found = find(child, test); if (found) return found }
            return null
        }
        onTriggered: {
            if (++looks > 140) { console.log("SONG_NOT_PICKED", from, JSON.stringify(app.errors)); return Qt.quit() }
            const stage = find(win.contentItem, item => item.visible && item.sample !== undefined && item.span !== undefined)
            const words = find(win.contentItem, item => item.visible && item.objectName === "words")
            if (!stage || !words || adaptiveView.editor.blocked) return
            if (!words.text) { words.text = Quickshell.env("SONG"); words.textEdited(); return }
            if (!stage.parts) return
            if (from < 0) {
                from = stage.start
                const area = find(stage, item => item.grip !== undefined), x = (from + stage.length / 2 - stage.edge) / stage.span * area.width
                hand.mousePress(area, x, 20, Qt.LeftButton, Qt.NoModifier, -1)
                hand.mouseMove(area, x + area.width / 7, 20, -1, Qt.LeftButton, Qt.NoModifier)
                hand.mouseRelease(area, x + area.width / 7, 20, Qt.LeftButton, Qt.NoModifier, -1)
                return
            }
            const draft = adaptiveView.editor.adjustment, moved = stage.start - from
            console.log(Math.abs(from - 7.3) < .1 && Math.abs(moved - 2.5) < .1 && draft.endsWith("song.wav#t=" + stage.start) && words.text.endsWith("song.wav")
                ? "SONG_PICKED" : "SONG_WRONG", from, moved, draft, words.text)
            Qt.quit()
        }
    }
"""


# "bro open the release notes" lands on them. Back returns to the settings, and a second visit does the same.
NOTES = """
    Timer {
        property int looks: 0
        property int step: 0
        interval: 100; running: true; repeat: true
        onTriggered: {
            const view = adaptiveView, group = view.editor?.group
            const at = [option.key, !!group?.opened, view.overviewKey].join()
            if (++looks > 120) { console.log("NOTES_STUCK", step, at, page.facts_pending, page.fact_error); Qt.quit() }
            else if (!group || page.facts_pending || at !== (step % 2 ? "update.auto,false," : "notes,true,update.auto")) return
            else if (++step === 4) { console.log("NOTES_AND_BACK"); Qt.quit() }
            else if (step % 2) view.back()
            else view.select("notes")
        }
    }
"""
STATUS = {"available": False, "_overrides": {f"update.{key}": True for key in ("auto", "channel", "source")},
          "update": {"version": "v2026.12.4", "channel": "stable", "source": "https://example.test", "auto": "on",
                     "result": "Up to date"}}


def studio_page(root, probe, wanted, owner="longboard", page="longboard", key="palette.accent", borrowed=(), **more):
    """Studio on one page, with a probe inside it."""
    ui = root / "ui"
    shutil.copytree(REPO / "studio/ui", ui)
    shell = ui / "shell.qml"
    shell.write_text(shell.read_text().replace("    id: app\n", "    id: app\n" + probe, 1).replace("import QtQuick\n", "import QtQuick\nimport QtTest\n", 1))
    pages = root / "data/hyprbro/customize"
    pages.mkdir(parents=True)
    (pages / f"{page}.json").write_text((REPO / owner / f"customize/{page}.json").read_text().replace("{root}", str(REPO)))
    for file in borrowed:
        (pages / Path(file).name).write_text((REPO / file).read_text().replace("{root}", str(REPO)))
    (root / "runtime").mkdir(mode=0o700)
    bro = root / "bro"
    bro.write_text(f"#!/bin/sh\necho '{json.dumps(more['status'])}'\n" if more else "#!/bin/sh\nexit 1\n")
    bro.chmod(0o700)
    state = root / "state/hyprbro"
    (state / "longboard").mkdir(parents=True)
    (state / "longboard/current").write_text("golden-era")
    (state / "deck.json").write_text('{"name": "golden-era"}')
    env = {
        "HOME": str(root), "HYPRBRO_ROOT": str(REPO), "HYPRBRO_NO_LIVE": "1", "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
        "STUDIO_PAGE": page, "STUDIO_KEY": key, "STUDIO_ADAPTIVE": "1", "STUDIO_BRO": str(bro),
        "STUDIO_SURFACE": more.get("surface", ""),
        "XDG_RUNTIME_DIR": str(root / "runtime"), "XDG_CONFIG_HOME": str(root / "config"), "XDG_DATA_HOME": str(root / "data"),
        "XDG_STATE_HOME": str(root / "state"), "XDG_CACHE_HOME": str(root / "cache"),
        "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic",
        "SONG": str(root / "song.wav"),
    }
    run = subprocess.run(["qs", "-p", str(shell)], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, timeout=400)
    if wanted not in run.stdout:
        raise RuntimeError(run.stdout)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="studio-qt-song.") as directory:
        with wave.open(directory + "/song.wav", "wb") as song:  # 20 quiet seconds with a loud part from 7.3
            song.setparams((1, 2, 8000, 0, "NONE", ""))
            song.writeframes(b"".join((400 if at < 58400 else 20000 if at % 40 < 20 else -20000).to_bytes(2, "little", signed=True)
                                      for at in range(160000)))
        studio_page(Path(directory), SONG, "SONG_PICKED", "boombox", "boombox", "custom-login",
                    ("drip/customize/drip.json", "topshelf/plugin/assets/customize/topshelf.json"))
    with tempfile.TemporaryDirectory(prefix="studio-qt-field.") as directory:
        # A sound file or a line of text is typed. Its field once sat below the picture, out of sight.
        studio_page(Path(directory), FIELD, "FIELD_IN_VIEW", "dropin", "boot", "dropin.limine.resolution")
    with tempfile.TemporaryDirectory(prefix="studio-qt-paint.") as directory:
        # A Deck cannot be tried on. Its colors are still picked, and wait for Save.
        studio_page(Path(directory), PAINT, "PAINTED")
    with tempfile.TemporaryDirectory(prefix="studio-qt-dress.") as directory:
        studio_page(Path(directory), DRESS, "COSTUME_LEFT_OUT", "bruddy", "bruddy", "head")
    with tempfile.TemporaryDirectory(prefix="studio-qt-notes.") as directory:
        studio_page(Path(directory), NOTES, "NOTES_AND_BACK", "core", "updates", "notes", status=STATUS, surface="toggles")
    with tempfile.TemporaryDirectory(prefix="studio-qt-ride.") as directory:
        # A save after a ride made elsewhere is refused, and Studio reads the new Deck by itself.
        studio_page(Path(directory), RIDE, "DECK_READ_AGAIN")
    with tempfile.TemporaryDirectory(prefix="studio-qt-interactions.") as directory:
        audit(Path(directory))
