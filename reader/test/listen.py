# testguard: not-an-entry-point (imported by t_heard.py)
"""Hear a page the way a screen reader does: over the accessibility bus, from outside the program.

`Ear` starts an accessibility bus of its own, never the desktop's, and lends it to one program.
`walk()` returns what is on it. No window opens and nothing makes a sound.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

import gi
gi.require_version("Atspi", "2.0")

CONF = "/usr/share/defaults/at-spi2/accessibility.conf"
# What a person can press, fill in or move. Each of these must say what it is.
PRESSED = {"button", "push button", "toggle button", "check box", "radio button", "combo box", "entry", "text",
           "password text", "slider", "spin button", "link", "menu item", "page tab", "list item", "switch"}


def bridge(folder):
    """Build the piece Qt's off-screen platform lacks (bridge.cpp). None without a compiler and Qt's private headers."""
    ready = os.environ.get("BROS_TEST_BRIDGE")
    if ready:
        return ready
    here, out = Path(__file__).parent, Path(folder)
    headers = sorted(Path("/usr/include/qt6/QtGui").glob("6*/QtGui/private/qspiaccessiblebridge_p.h"))
    if not headers or not shutil.which("g++") or not shutil.which("pkg-config"):
        return None
    version = headers[-1].parents[2].name
    out.mkdir(parents=True, exist_ok=True)
    parts = ["Qt6Gui", "Qt6DBus", "Qt6Qml", "Qt6Quick"]
    flags = lambda *what: subprocess.run(["pkg-config", *what, *parts], check=True, text=True,
                                         capture_output=True).stdout.split()
    private = [f"-I/usr/include/qt6/{part}/{version}{tail}" for part in ("QtGui", "QtCore", "QtQml", "QtQuick") for tail in ("", "/" + part)]
    subprocess.run(["g++", "-O0", "-fPIC", "-shared", "-std=c++20", *flags("--cflags"), *private,
                    here / "bridge.cpp", "-o", out / "bridge.so", *flags("--libs")], check=True)
    return str(out / "bridge.so")


class Ear:
    def __init__(self, folder, bridge=None):
        folder = Path(folder)
        self.bridge, self.missed = bridge, folder / "unheard.json"
        folder.mkdir(parents=True, exist_ok=True)
        conf = folder / "bus.conf"
        conf.write_text(Path(CONF).read_text().replace("unix:dir=/tmp", f"unix:path={folder}/bus"))
        self.address = f"unix:path={folder}/bus"
        self.bus = subprocess.Popen(["dbus-daemon", f"--config-file={conf}", "--nofork", "--print-address"],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                    env={**os.environ, "AT_SPI_BUS_ADDRESS": self.address})
        self.bus.stdout.readline()
        self.programs = []
        # libatspi reads the address once, when it is first used.
        os.environ["AT_SPI_BUS_ADDRESS"] = self.address
        from gi.repository import Atspi
        self.atspi = Atspi
        Atspi.init()
        Atspi.set_timeout(4000, 8000)

    def environment(self):
        """What a program needs to speak here, off screen."""
        return {"AT_SPI_BUS_ADDRESS": self.address, "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "GTK_A11Y": "atspi",
                "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic",
                "BROS_UNHEARD": str(self.missed),
                **({"LD_PRELOAD": self.bridge} if self.bridge else {})}

    def start(self, argv, env, log):
        program = subprocess.Popen(argv, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT,
                                   start_new_session=True)
        self.programs.append(program)
        return program

    def windows(self):
        desk = self.atspi.get_desktop(0)
        desk.clear_cache()
        found = []
        for i in range(desk.get_child_count()):
            app = desk.get_child_at_index(i)
            if app is not None:
                found += [app.get_child_at_index(n) for n in range(app.get_child_count())]
        return [w for w in found if w is not None]

    def walk(self, node=None, depth=0):
        """Every element on the bus, parents first: depth, role, name, what it says beyond that, its states."""
        if node is None:
            return [line for window in self.windows() for line in self.walk(window)]
        try:
            states = node.get_state_set()
            has = lambda s: states.contains(getattr(self.atspi.StateType, s))
            line = {"depth": depth, "role": node.get_role_name(), "name": (node.get_name() or "").strip(),
                    "about": (node.get_description() or "").strip(), "shown": has("SHOWING") and has("VISIBLE"),
                    "focusable": has("FOCUSABLE"), "focused": has("FOCUSED"), "enabled": has("ENABLED"),
                    "checked": has("CHECKED"), "actions": []}
            action = node.get_action_iface()
            if action:
                line["actions"] = [self.atspi.Action.get_action_name(action, n)
                                   for n in range(self.atspi.Action.get_n_actions(action))]
            rows = [line]
            for i in range(node.get_child_count()):
                child = node.get_child_at_index(i)
                if child is not None:
                    rows += self.walk(child, depth + 1)
            return rows
        except Exception as gone:  # the page changed under the walk
            return [{"depth": depth, "role": "gone", "name": str(gone), "about": "", "shown": False, "focusable": False,
                     "focused": False, "enabled": False, "checked": False, "actions": []}]

    def settled(self, ready=lambda rows: len(rows) > 3, seconds=20):
        """The tree once `ready` says so and two walks in a row agree."""
        end, last = time.monotonic() + seconds, None
        while time.monotonic() < end:
            rows = self.walk()
            if rows == last and ready(rows):
                return rows
            last = rows
            time.sleep(.4)
        return last or []

    def unheard(self):
        """What is on the page and not on the bus: `press` can be pressed, `mouse` has no key, `text` is never read."""
        return json.loads(self.missed.read_text()) if self.missed.exists() else []

    def close(self):
        for program in self.programs:
            if program.poll() is None:
                os.killpg(program.pid, signal.SIGTERM)
                try:
                    program.wait(5)
                except subprocess.TimeoutExpired:
                    os.killpg(program.pid, signal.SIGKILL)
                    program.wait()
        self.bus.terminate()
        self.bus.wait(5)


def silent(rows):
    """What a person can press, reach by key or fill in, on screen, that has no name."""
    return [r for r in rows if r["shown"] and not r["name"] and not (r["role"] == "password text" and r["about"]) and (r["role"] in PRESSED or r["focusable"])
            and r["role"] not in ("scroll bar", "window", "frame", "panel", "filler", "application", "scroll pane", "list", "dialog")]


def said(rows):
    """The page in words, in the order a reader meets it."""
    return "\n".join("%s%s%s%s%s" % ("  " * r["depth"], r["role"], ": " + r["name"] if r["name"] else "",
                                     " (%s)" % r["about"] if r["about"] else "",
                                     "" if r["shown"] else " [hidden]") for r in rows)
