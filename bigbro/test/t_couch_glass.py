"""tools/testguard run python3 -IB bigbro/test/t_couch_glass.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

# The real glass and the real worker, offscreen, with a stand-in for the microphone and the voice.
# COUCH_SHOTS=folder keeps a picture of every card. COUCH_ONLY picks a case by part of its name.
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SHOTS = os.environ.get("COUCH_SHOTS", "")
EAR = r'''
import json, os, sys, time
said = json.loads(os.environ["COUCH_SAID"])
log = open(os.environ["COUCH_LOG"], "a")
turn = 0
def emit(**event): print(json.dumps(event), flush=True)
def arm():
    global turn
    turn += 1
    emit(arm=turn, handsfree=True, wake=True)
time.sleep(.6)
arm()
for line in sys.stdin:
    event = json.loads(line)
    print(json.dumps(event), file=log, flush=True)
    if event.get("start") == turn:
        emit(listening=turn)
        if not said:
            time.sleep(.3)
            emit(idle=True)  # eight quiet seconds
            continue
        line = said.pop(0)
        emit(partial=line[:len(line) // 2])
        time.sleep(.5)
        emit(processing=True)
        emit(final=line, turn=turn, **({"follow": True} if turn > 1 else {}))
    elif event.get("turn") == turn and "answer" in event:
        emit(speaking=True)
        time.sleep(float(os.environ.get("COUCH_HOLD", "1.2")))
        emit(idle=True)
        if not event["answer"].get("last"):
            arm()
'''
WORKER = r'''
"""The real worker with one made-up pad. Its buttons follow COUCH_PAD: [style vendor, name, [[after, button, down], ...]]."""
import json, os, sys, threading, time, types
from pathlib import Path
ROOT = Path(os.environ["HYPRBRO_ROOT"])
sys.path.insert(0, str(ROOT / "bigbro"))
import session, pad_answer
vendor, name, script = json.loads(os.environ["COUCH_PAD"])
node = Path.home() / "pad"
(node / "id").mkdir(parents=True)
(node / "id/vendor").write_text(vendor)
pad = types.SimpleNamespace(node=node, name=name, port=types.SimpleNamespace(index=0, rdev=0))
opened = []
def connect(pad):
    out, into = os.pipe2(os.O_NONBLOCK)
    opened.append(into)
    if len(opened) == 1:
        def play():
            for after, kind, number, value in script:
                time.sleep(after)
                try:
                    os.write(opened[-1], pad_answer.EVENT.pack(0, value, kind, number))
                except OSError:
                    pass
        threading.Thread(target=play, daemon=True).start()
    return out, ((0x130, 0x131, 0x133), (0, 1, 0x10, 0x11))
class Worker(session.Session):
    def __init__(self, push=None):
        super().__init__(push)
        self.devices.pads = lambda: [pad]
        self.connect_pad = connect
session.Session = Worker
session.main()
'''
HOOK = '''
    Item {
        id: probe
        property int count: 0
        function small(item, found) {
            if (!item.visible) return found
            if (item.text !== undefined && item.truncated) found.push(item.text)
            for (const child of item.children) small(child, found)
            return found
        }
        Timer {
            interval: 650; running: app.couchCard && !app.waiting && !app.closing && (app.speaking || app.listening)
            onTriggered: {
                const name = ++probe.count
                console.log("CARD", JSON.stringify({n: name, title: app.view.title, waits: app.reviewing, cut: probe.small(dashboard, [])}))
                const out = Quickshell.env("COUCH_SHOTS")
                if (out) lens.grabToImage(r => console.log("SHOT", r.saveToFile(out + "/" + Quickshell.env("COUCH_NAME") + "-" + name + ".png")))
                const press = Quickshell.env("COUCH_PRESS")
                if (press && app.reviewing) Qt.callLater(() => events.keyClick(Number(press), Qt.NoModifier, -1))
            }
        }
        TestEvent { id: events }
        Timer {
            interval: 420; running: !!app.held.hold
            onTriggered: {
                const out = Quickshell.env("COUCH_SHOTS")
                if (out) lens.grabToImage(r => r.saveToFile(out + "/" + Quickshell.env("COUCH_NAME") + "-held.png"))
            }
        }
        Connections {
            target: app
            function onViewChanged() { console.log("RESULT " + (app.view.kind || "") + " " + (app.view.title || "")) }
        }
    }
'''


def glass(folder):
    """The shipped shell in an ordinary window. Only what needs a compositor is taken out."""
    ui = folder / "ui"
    shutil.copytree(ROOT / "bigbro/ui", ui)
    shell = ui / "shell.qml"
    text = shell.read_text()
    for pattern in (r"import Quickshell\.(?:Wayland|Hyprland)\n", r" +WlrLayershell\..*\n", r" +exclusionMode: .*\n",
                    r" +anchors\.top: true\n +margins\.top: .*\n", r" {8}screen: \{\n.*?\n {8}\}\n", r" {8}mask: Region \{\n.*?\n {8}\}\n"):
        text, count = re.subn(pattern, "", text, flags=re.S if "?" in pattern else 0)
        assert count, pattern
    for old, new in (("PanelWindow {", "FloatingWindow {"), ("import QtQuick\n", "import QtQuick\nimport QtTest\n"),
                     ('Quickshell.env("HYPRBRO_ROOT") + "/bigbro/talk.py"', 'Quickshell.env("COUCH_EAR")'),
                     ("? 900 : 12000", "? 300 : 1500"),
                     ("        CrystalLens {\n", HOOK + "        CrystalLens {\n")):
        assert text.count(old) == 1, (old, text.count(old))
        text = text.replace(old, new)
    shell.write_text(text)
    return shell


class Glass(unittest.TestCase):
    def talk(self, *said, name, size=(1920, 1080), press="", pad=None, **settings):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        shell = glass(home)
        (home / "ear.py").write_text(EAR)
        if pad:
            (home / "worker.py").write_text(WORKER)
            text = shell.read_text()
            start = text.index('        command: ["python3", "-ISB"')
            shell.write_text(text[:start] + '        command: ["python3", "-IB", Quickshell.env("HOME") + "/worker.py"]\n' + text[text.index("\n", start) + 1:])
        config, state = home / ".config/hyprbro", home / ".local/state/hyprbro"
        config.mkdir(parents=True)
        state.mkdir(parents=True)
        (state / "send-desktop.json").write_text('{"game": false}')
        (state / "deck.json").write_text(json.dumps({"name": "fixture", "topshelf": {"show_battery": True}}))
        (config / "rig.json").write_text('{"power":{"battery":true}}')
        (config / "bigbro.json").write_text(json.dumps({"voice": False, **settings}))
        screen = home / "screen.json"
        screen.write_text(json.dumps({"screens": [dict(name="Sandbox", width=size[0], height=size[1], logicalDpi=96, logicalBaseDpi=96)]}))
        env = dict(HOME=str(home), PATH="/usr/bin:/bin", LANG="C.UTF-8", TZ="America/Los_Angeles",
                   HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE="1", HYPRBRO_CONFIG=str(config), HYPRBRO_STATE=str(state),
                   HYPRBRO_DECK=str(state / "deck.json"), HYPRBRO_RIG=str(config / "rig.json"),
                   XDG_CONFIG_HOME=str(home / ".config"), XDG_STATE_HOME=str(home / ".local/state"),
                   XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
                   XDG_RUNTIME_DIR=os.environ["XDG_RUNTIME_DIR"], QT_QUICK_BACKEND="software", QT_QUICK_CONTROLS_STYLE="Basic",
                   QT_QPA_PLATFORM="offscreen:configfile=" + str(screen), COUCH_EAR=str(home / "ear.py"),
                   COUCH_SAID=json.dumps(said), COUCH_LOG=str(home / "ear.log"), COUCH_SHOTS=SHOTS, COUCH_NAME=name,
                   COUCH_PRESS=str(press), COUCH_PAD=json.dumps(pad),
                   BROS_TIMER_SYSTEMD_RUN="/usr/bin/true", BROS_TIMER_SYSTEMCTL="/usr/bin/true",  # kept, never rings
                   **{k: v for k, v in os.environ.items() if k.startswith("HYPRBRO_TEST")})
        (Path(env["XDG_RUNTIME_DIR"]) / "bros-bigbro-put-back.json").unlink(missing_ok=True)
        try:
            run = subprocess.run(["qs", "-p", str(shell)], cwd=home, env=env, timeout=100, capture_output=True, text=True)
        except subprocess.TimeoutExpired as stuck:
            self.fail("It never closed by itself.\n" + (stuck.stdout or b"").decode())
        out = run.stdout + run.stderr
        if SHOTS:
            print(out)
        self.assertEqual(run.returncode, 0, out)
        for bad in ("Binding loop", "ReferenceError", "TypeError", "is not defined"):
            self.assertNotIn(bad, out)
        self.result = [line.partition("RESULT ")[2].split("\x1b")[0] for line in out.splitlines() if "RESULT " in line]
        cards = [json.loads(line.partition("CARD ")[2].split("\x1b")[0]) for line in out.splitlines() if "CARD {" in line]
        heard = [json.loads(line) for line in (home / "ear.log").read_text().splitlines()]
        for card in cards:
            self.assertEqual(card["cut"], [], card["title"])
        return cards, [e["answer"]["spoken"] for e in heard if "answer" in e], out

    def test_a_conversation_from_the_couch_ends_by_itself(self):
        cards, spoken, out = self.talk("Set a timer for ten minutes.", "Put it back.", "Hide the battery", name="chat")
        self.assertIn("10 minutes", spoken[0])
        self.assertIn("anceled", spoken[1])
        self.assertEqual(len(spoken), 3)
        self.assertFalse(any(card["waits"] for card in cards), cards)

    def test_a_card_that_waits_takes_a_key(self):
        cards, spoken, _ = self.talk("Turn off check every file", name="waits", press=0x01000004)
        self.assertTrue(any(card["waits"] for card in cards), cards)

    def test_three_choices_and_a_goodbye(self):
        cards, spoken, _ = self.talk("Set a timer", "That's all", name="picks", size=(1366, 768))
        self.assertEqual(spoken[0], "How long?")
        self.assertEqual(len(spoken), 2)

    def test_a_controller_answers(self):
        """A tap does nothing, a hold does. On Nintendo's pad yes is on the right. The D-pad picks."""
        south, east = 0, 1
        self.talk("Turn off check every file", name="pad-xbox",
                  pad=["045e", "Xbox Wireless Controller", [[.6, 1, south, 1], [.2, 1, south, 0], [.3, 1, south, 1], [1.2, 1, south, 0]]])
        self.assertEqual([r for r in self.result if r.startswith("result")], ["result Check every file  ·  Off"])

    def test_a_controller_says_no_and_picks(self):
        south, east, hat = 0, 1, 3
        self.talk("Turn off check every file", name="pad-nintendo", pad=["057e", "Pro Controller", [[.6, 1, south, 1], [1.2, 1, south, 0]]])
        self.assertFalse([r for r in self.result if r.startswith("result")], self.result)
        self.talk("Set a timer", name="pad-picks", pad=["054c", "DualSense", [[.6, 2, hat, 1], [.1, 2, hat, 0], [.3, 1, south, 1], [1.2, 1, south, 0]]])
        self.assertIn("result Timer  ·  10 minutes", self.result)


if __name__ == "__main__":
    unittest.main(argv=None if not os.environ.get("COUCH_ONLY") else [__file__, "-k", os.environ["COUCH_ONLY"]])
