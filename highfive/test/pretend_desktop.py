"""A pretend desktop for the helper: login service, compositor, bar and camera, each in its own temporary folder."""
# testguard: not-an-entry-point
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

LOGIN = "org.freedesktop.login1"
ROOT, SESSION = "/org/freedesktop/login1", "/org/freedesktop/login1/session/_31"
XML = """<node><interface name="org.freedesktop.login1.Manager">
<method name="GetSessionByPID"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
<property name="PreparingForSleep" type="b" access="read"/><signal name="PrepareForSleep"><arg type="b"/></signal>
</interface><interface name="org.freedesktop.login1.Session"><signal name="Lock"/>
<property name="Active" type="b" access="read"/><property name="LockedHint" type="b" access="read"/>
<property name="Remote" type="b" access="read"/></interface></node>"""


def wait(for_, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := for_():
            return value
        time.sleep(.005)
    return for_()


class Desktop:
    def __init__(self, tools, models):
        self.tools, self.models = Path(tools), models
        self.home = Path(tempfile.mkdtemp(prefix="hf-", dir="/tmp"))
        self.runtime, self.state = self.home / "run", self.home / "state"
        hypr = self.runtime / "hypr/test"
        hypr.mkdir(parents=True)
        self.state.mkdir()
        self.draws = True          # the bar draws the sign
        self.fullscreen = False
        self.answer = "ok"         # what Kickflip says to a pickup
        self.said = []             # what Kickflip was told
        self.drawn = []            # when the bar drew the sign
        self.children, self.running = [], True
        self.send(game=False, level="full-send")
        (hypr / "hyprland.lock").write_text(f"{os.getpid()}\nwayland-t\n")
        self.serve(hypr / ".socket.sock", self.compositor)
        self.serve(self.runtime / "noctalia-wayland-t.sock", self.shell)
        self.login()
        threading.Thread(target=self.bar, daemon=True).start()
        self.env = dict(PATH="/usr/bin", HOME=str(self.home), XDG_RUNTIME_DIR=str(self.runtime), HYPRBRO_STATE=str(self.state),
                        HYPRLAND_INSTANCE_SIGNATURE="test", DBUS_SYSTEM_BUS_ADDRESS=self.address)

    def send(self, **values):
        (self.state / "send-desktop.json").write_text(json.dumps(values))

    def serve(self, path, answer):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.listen(8)

        def work():
            while self.running:
                try:
                    peer, _ = server.accept()
                except OSError:
                    return
                with peer:
                    text = peer.recv(4096).decode()
                    try:
                        peer.sendall(answer(text).encode())
                    except OSError:
                        pass
        threading.Thread(target=work, daemon=True).start()

    def compositor(self, text):
        if text.startswith("/kickflip hand "):
            self.said.append((time.monotonic(), *text.split()[2:]))
            return self.answer
        return json.dumps(dict(id=1, hasfullscreen=self.fullscreen)) + "\n\n" + json.dumps(
            [dict(id=0, name="OTHER", focused=False, dpmsStatus=True, reserved=[0, 35, 0, 0], activeWorkspace=dict(name="2")),
             dict(id=1, name="HERE", focused=True, dpmsStatus=True, reserved=[0, 35, 0, 0], activeWorkspace=dict(name="1"))], indent=4)

    def output(self):  # the display with the bar
        return "HERE"

    def shell(self, text):
        return '{"barVisible": true, "locked": false}' if text == "status" else "ok"

    def bar(self):
        # What topshelf/plugin/hands.luau does, without a screen.
        while self.running:
            try:
                word, stamp, _ = (self.runtime / "bro-hands-request").read_text().split()
                if self.draws and abs(time.time() * 1000 - int(stamp)) < 800:
                    (self.runtime / "bro-hands-frame").write_text(f"{word} {time.time() * 1000:.0f} {self.output()}")
                    self.drawn.append(time.monotonic())
            except (OSError, ValueError):
                pass
            time.sleep(.1)

    def login(self):
        bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address", f"--address=unix:path={self.home}/bus"],
                               stdout=subprocess.PIPE, text=True)
        self.children.append(bus)
        self.address = bus.stdout.readline().strip()
        self.props = dict(PreparingForSleep=False, Active=True, LockedHint=False, Remote=False)
        ready = threading.Event()

        def work():
            context = GLib.MainContext.new()
            context.push_thread_default()
            self.bus = Gio.DBusConnection.new_for_address_sync(
                self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            manager, session = Gio.DBusNodeInfo.new_for_xml(XML).interfaces
            read = lambda bus, who, path, interface, name: GLib.Variant("b", self.props[name])  # noqa: E731
            self.bus.register_object(ROOT, manager, lambda *a: a[-1].return_value(GLib.Variant("(o)", (SESSION,))), read, None)
            self.bus.register_object(SESSION, session, None, read, None)
            self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                               GLib.Variant("(su)", (LOGIN, 0)), None, 0, 1000, None)
            ready.set()
            while self.running:
                context.iteration(False) or time.sleep(.002)
        threading.Thread(target=work, daemon=True).start()
        assert ready.wait(5)

    def signal(self, path, interface, name, body=None):
        self.bus.emit_signal(None, path, f"{LOGIN}.{interface}", name, body)
        self.bus.flush_sync(None)

    def lock(self):
        self.signal(SESSION, "Session", "Lock")

    def sleep(self):
        self.signal(ROOT, "Manager", "PrepareForSleep", GLib.Variant("(b)", (True,)))

    def switch_user(self):
        self.props["Active"] = False
        self.bus.emit_signal(None, SESSION, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (f"{LOGIN}.Session", {"Active": GLib.Variant("b", False)}, [])))

    def camera(self, clip, seed=1):
        return Run(self, [str(self.tools / "play-clip"), clip, str(seed), str(self.pipe())])

    def pipe(self):
        path = self.home / "camera"
        if not path.exists():
            os.mkfifo(path)
        return path

    def hands(self, what, *more):
        return Run(self, [str(self.tools / "highfive"), what, "--models", self.models, "--pretend", str(self.pipe()), *more])

    def close(self):
        self.running = False
        for child in reversed(self.children):
            if child.poll() is None:
                child.send_signal(signal.SIGKILL)
            child.wait()
        shutil.rmtree(self.home)


class Run:
    """A program and what it said, with the time of each line."""

    def __init__(self, desktop, command):
        self.lines = []
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=desktop.env)
        desktop.children.append(self.child)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.child.stdout:
            self.lines.append((time.monotonic(), line.strip()))

    def said(self, start, seconds=6):
        return wait(lambda: next(((t, w) for t, w in self.lines if w.startswith(start)), None), seconds)

    def ended(self, seconds=6):
        self.child.wait(seconds)
        self.reader.join(1)
        return self.lines[-1] if self.lines else (0, "")
