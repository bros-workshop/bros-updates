"""The real window, off screen: it loads as people start it, hears about an arriving file, and takes the port with it."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE / "lib"), str(HERE / "test")]


async def life():
    import app
    import heic
    import network
    from pretend import Phone
    network.firewall = lambda: False
    app.ROOTS = Path(os.environ["HOME"], "root")
    for mark in (app.ROOTS / "on", app.state() / "on"):
        mark.parent.mkdir(parents=True)
        mark.touch()
    desk = app.Desk(port=0, find=lambda: {"interface": "lo", "address": "127.0.0.1", "network": "127.0.0.0/8",
                                          "wireless": True, "name": "Home", "open": False})
    desk.follow_network = lambda: asyncio.sleep(0)
    job = asyncio.ensure_future(desk.run())
    while not desk.guests:
        await asyncio.sleep(.05)
        if job.done():
            raise SystemExit("the window never came")
    print("CAME", flush=True)
    phone = Phone(desk.code.address("127.0.0.1", desk.listening))
    await asyncio.to_thread(phone.hello)
    await asyncio.to_thread(phone.send, "skate spots.txt", b"the drained pool" * 200, 1 << 20, "text/plain")
    await asyncio.to_thread(phone.send, "IMG_1.HEIC", await asyncio.to_thread(heic.make, "testsrc2=size=1000x700", 2, 2, 1000, 700), 1 << 20, "image/heic")
    for _ in range(400):
        if all(getattr(a, "preview", None) is not None for a in desk.arrivals):
            break
        await asyncio.sleep(.05)
    await asyncio.sleep(2)     # long enough to fly
    print("LANDED", len([a for a in desk.arrivals if a.path]), "SEEN", len([a for a in desk.arrivals if a.preview]), flush=True)
    port, window = desk.listening, next(int(p) for p in Path(f"/proc/{os.getpid()}/task/{os.getpid()}/children").read_text().split()
                                        if b"shell.qml" in Path(f"/proc/{p}/cmdline").read_bytes())
    os.kill(window, 15)
    await asyncio.wait_for(job, 15)
    with socket.socket() as knock:
        print("SHUT" if knock.connect_ex(("127.0.0.1", port)) else "STILL OPEN", flush=True)


CARD = """
import QtQuick
import Quickshell
ShellRoot {
    Window {
        id: test
        visible: true; width: 1180; height: 760
        Loader { id: page; focus: true; anchors.fill: parent; Component.onCompleted: setSource("PAGE", {now: {}, focus: true}) }
        Connections { target: page.item; function onAsk(message) { if (["letters", "on", "off", "iphone"].includes(message.op)) console.log("ASKED", JSON.stringify(message)) } }
        function find(item, name) {
            if (item.objectName === name) return item
            for (const child of [...(item.contentItem ? [item.contentItem] : []), ...(item.children || [])]) { const it = find(child, name); if (it) return it }
            return null
        }
        property var states: STATES
        Timer {
            interval: 400; repeat: true; running: true
            onTriggered: {
                if (!test.states.length) { Qt.quit(); return }
                const state = test.states.shift()
                if (state.power) {
                    page.item.now = Object.assign({phones: [], notices: "off", calm: true}, state)
                    const line = test.find(page.item, "line")
                    if (line && line.text) console.log("SAID", line.text)
                    for (const name of ["on", "takeout", "off", "pick", "bluetooth"]) {
                        const button = test.find(page.item, name)
                        if (button && button.visible && button.enabled) { console.log("SEEN", state.power, name + (button.activeFocus ? ", Enter does it" : "")); if (name !== "pick" && !state.start) button.click() }
                    }
                    return
                }
                page.item.now = {phones: [{id: "a", name: "Pixel", kind: "android", here: true}], notices: "off", android: {state: state, word: state === "different" ? "" : "3F2A 91C7"}, calm: true}
                page.item.pairing = true
                for (const name of ["same", "different", "notices", "again"]) {
                    const button = test.find(page.item, name)
                    if (button && button.visible) { console.log("SEEN", state, name); if (name === "same" || name === "different") button.click() }
                }
            }
        }
    }
}
"""


class Window(unittest.TestCase):
    def card(self, states):
        with tempfile.TemporaryDirectory() as box, tempfile.TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"]) as run:  # a socket's path has room for 107 letters
            card = Path(box, "shell.qml")
            card.write_text(CARD.replace("PAGE", (HERE / "ui/Phone.qml").as_uri()).replace("STATES", json.dumps(states)))
            done = subprocess.run(["timeout", "20", "qs", "-p", str(card)], stdin=subprocess.DEVNULL, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  env=dict(os.environ, HOME=box, XDG_RUNTIME_DIR=run, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"))
        self.assertEqual(done.returncode, 0, done.stdout)
        return re.findall(r"(?:SEEN|SAID|ASKED) .*", done.stdout)

    def test_off_there_is_one_button(self):
        """Nothing else to press while Phone is off, and nothing at all while the password card is up."""
        self.assertEqual(self.card([{"power": "off"}, {"power": "turning on"}, {"power": "off", "why": "left"}, {"power": "on"}, {"power": "turning off"}]),
                         ["SEEN off on, Enter does it", 'ASKED {"op":"on"}', "SEEN off on, Enter does it", 'ASKED {"op":"on"}', "SEEN off takeout", 'ASKED {"op":"off"}',
                          "SEEN on off", 'ASKED {"op":"off"}', "SEEN on pick"])

    def test_the_letters_take_a_yes_or_a_no(self):
        """The two buttons beside the letters, and nothing else to press until one of them is."""
        both = ["SEEN {0} same", 'ASKED {{"op":"letters","same":true,"word":"3F2A 91C7"}}', "SEEN {0} different", 'ASKED {{"op":"letters","same":false}}']
        self.assertEqual(self.card(["asking", "accepted", "matched", "different"]),
                         [line.format(state) for state in ("asking", "accepted") for line in both] + ["SEEN matched notices", "SEEN different notices", "SEEN different again"])

    def test_the_iphone_page_says_what_is_so_and_asks_to_be_found_only_while_it_is_open(self):
        import app
        rows = self.card([{"power": "on", "start": "iphone", "notices": word, "iphone": app.said(word)} for word in ("off", "dark", "sound", "allow", "on")]
                         + [{"power": "off", "start": "iphone", "notices": "off"}])
        self.assertEqual([r for r in rows if "iphone" in r], ['ASKED {"op":"iphone","on":true}', 'ASKED {"op":"iphone","on":false}'])
        self.assertIn("SEEN on bluetooth", rows)
        self.assertFalse([r for r in self.card([{"power": "on", "start": "android", "notices": "off", "android": {"state": "looking"}}]) if "iphone" in r])
        self.assertEqual([r for r in rows if r.startswith("SAID")], [f"SAID {app.said(word)['line']}" for word in ("dark", "sound", "allow", "on")])
        self.assertEqual(set(app.IPHONE), {"off", "asleep"} | set(re.findall(r'"(\w+)"', re.search(r"tell\(!S\.powered.*", (HERE / "notices/iphone.c").read_text())[0])))

    def test_it_opens_and_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as box, tempfile.TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"]) as run:  # a socket's path has room for 107 letters
            env = dict(os.environ, HOME=box, XDG_CONFIG_HOME=f"{box}/.config", HYPRBRO_STATE=f"{box}/state", XDG_RUNTIME_DIR=run,
                       QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
            done = subprocess.run([sys.executable, "-IB", __file__, "--life"], env=env, stdin=subprocess.DEVNULL, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=50)
        for word in ("CAME", "LANDED 2 SEEN 1", "SHUT"):
            self.assertIn(word, done.stdout)
        self.assertEqual([l for l in done.stdout.splitlines() if re.search(r"\b(WARN|ERROR)\b|TypeError|ReferenceError", l)], [])


if __name__ == "__main__":
    asyncio.run(life()) if sys.argv[1:] == ["--life"] else unittest.main()
