"""Event-driven Hyprland placement for the desktop pet's floor and bar slice."""
import ctypes
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import selectors
import signal
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bruddy_settings import DESKTOP_PET, paths, read, settings

EVENTS = {
    b"workspace", b"workspacev2", b"activewindowv2", b"openwindow", b"closewindow",
    b"movewindow", b"movewindowv2", b"changefloatingmode", b"fullscreen", b"pin",
    b"monitoradded", b"monitoraddedv2", b"monitorremoved", b"focusedmon", b"focusedmonv2",
    b"activespecial", b"activespecialv2", b"moveworkspace", b"configreloaded",
    b"openlayer", b"closelayer",
}
URGENT = {b"fullscreen", b"workspace", b"workspacev2", b"activespecial", b"activespecialv2",
          b"monitorremoved", b"focusedmon", b"focusedmonv2"}
WATCHED = {"deck.json", "send", "send.json", "bailed", "bruddy.json", "preferences.json"}
BAR_NAMES = {"noctalia-bar", "qoopa-bar", "waybar", "hyprbro-bar"}
EDGE = 8


@dataclass(frozen=True)
class Berth:
    output: str
    x: int
    y: int
    width: int
    height: int
    scale: int
    gaze: str


def overlap(rect, other):
    x, y, w, h = rect
    a, b, c, d = other
    return x < a+c and a < x+w and y < b+d and b < y+h


def window_rect(win):
    x, y = win["at"]
    w, h = win["size"]
    return x, y, w, h


def workspace(win):
    return win.get("address") or win.get("id")


def choose(monitors, clients, layers, focus, height):
    monitors = [m for m in monitors if not m.get("disabled") and m.get("dpmsStatus", True)]
    m = next((monitor for monitor in monitors if monitor.get("focused")), None)
    if not m:
        return
    ws = {workspace(m["activeWorkspace"]), workspace(m.get("specialWorkspace", {}))} - {None, 0, ""}
    active = [w for w in clients if w.get("mapped") and not w.get("hidden") and (
        workspace(w["workspace"]) in ws or (w.get("pinned") and w["monitor"] == m["id"]))]
    if any(w.get("fullscreen", 0) & 2 and w["monitor"] == m["id"] for w in active):
        return
    scale = m["scale"]
    if not .5 <= scale <= 6:
        return
    w, h = m["width"], m["height"]
    if m.get("transform", 0) % 2:
        w, h = h, w
    w, h = int(w / scale), int(h / scale)
    ox, oy = m["x"], m["y"]
    aw, ah = round(height * 1.5), round(height * 1.42)
    if w < aw + 2*EDGE or h < ah + 2*EDGE:
        return

    output_layers = layers.get(m["name"], {}).get("levels", {})
    if not isinstance(output_layers, dict):
        return
    obstacles = [window_rect(client) for client in active]
    ledges = []
    for level, entries in output_layers.items():
        for layer in entries:
            name = layer["namespace"]
            if name.startswith(("hyprbro-zone", "hyprbro-saver")):
                return
            if name.startswith("hyprbro-bruddy") or level == "0" or name in ("hyprbro-rain", "hyprpaper", "swww", "cursor-fluid"):
                continue
            rect = layer["x"], layer["y"], layer["w"], layer["h"]
            obstacles.append(rect)
            x, y, width, _ = rect
            if (name in BAR_NAMES or name.startswith("noctalia-bar-")) and y >= oy + ah + EDGE and width >= aw + 2*EDGE:
                ledges.extend(((x+width-aw-EDGE, y-ah), (x+EDGE, y-ah)))
    ledges.extend(((ox+w-aw-EDGE, oy+h-ah-EDGE), (ox+EDGE, oy+h-ah-EDGE)))
    for x, y in ledges:
        if not (ox <= x and oy <= y and x+aw <= ox+w and y+ah <= oy+h):
            continue
        if any(overlap((x, y, aw, ah), obstacle) for obstacle in obstacles):
            continue
        f = next((client for client in active if client.get("address") == focus), None)
        gaze = "standing"
        if f:
            place, _, width, _ = window_rect(f)
            gaze = "left" if place + width / 2 < x + aw / 2 else "right"
        return Berth(m["name"], x-ox, y-oy, aw, ah, round(scale*120), gaze)


def request(ipc, command):
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(.5)
        peer.connect(str(ipc / ".socket.sock"))
        peer.sendall(("j/" + command).encode("ascii"))
        with peer.makefile("rb") as stream:
            data = stream.read(2**22 + 1)
        if len(data) > 2**22:
            raise ValueError("compositor snapshot too large")
        return json.loads(data)


def names(fd):
    data = os.read(fd, 65536)
    offset = 0
    while offset + 16 <= len(data):
        _, mask, _, size = struct.unpack_from("iIII", data, offset)
        offset += 16
        yield "*" if mask & 0x4000 else os.fsdecode(data[offset:offset+size].rstrip(b"\0"))
        offset += size


def send_policy(state):
    if (state / "bailed").exists():
        return "locked-in"
    decision = read(state / "send.json")
    inputs = decision.get("inputs")
    if decision.get("level") == "locked-in" or isinstance(inputs, dict) and inputs.get("games"):
        return "locked-in"
    try:
        current = (state / "send").read_text().strip()
    except OSError:
        current = "full-send"
    return current if current in {"full-send", "chill"} else "locked-in"


class Session:
    def __init__(self, selector, storage):
        self.selector = selector
        self.storage = storage
        self.child = None
        self.key = None
        self.requested = None
        self.deck = {}
        self.height = 72
        self.density = 1
        self.sleeping = False
        self.suppressed = False
        self.deadline = None
        self.action = None
        self.last_look = 0
        self.played = False

    def stop(self):
        if self.child:
            self.selector.unregister(self.child.stdout)
            self.child.stdin.close()
            self.child.terminate()
            try:
                self.child.wait(timeout=.3)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
            self.child.stdout.close()
        if self.key:
            for file in self.storage.glob("*.png"):
                file.unlink()
        self.child = self.key = self.requested = self.deadline = self.action = None
        self.sleeping = False
        self.suppressed = False

    def show(self, pose):
        if not self.child or self.suppressed or self.requested == pose:
            return
        from actor import put
        put(self.storage, self.deck, self.height, pose, self.density)
        self.child.stdin.write((pose + "\n").encode())
        self.requested = pose

    def place(self, berth, deck, cfg, level):
        height = int(cfg["height"])
        # Gaze changes do not move the same surface.
        key = (berth.output, berth.x, berth.y, berth.width, berth.height, berth.scale, deck, height, level)
        if key == self.key:
            if self.action in {"start", "shoe"} and (cfg["motion"] == "reduced" or cfg["idle_moments"] == "off"):
                self.action = self.deadline = None
                self.show("standing")
            now = time.monotonic()
            if (not self.suppressed and not self.sleeping and not self.action and not self.played and
                level != "chill" and cfg["idle_moments"] == "on" and cfg["motion"] != "reduced"):
                self.action, self.deadline = "start", now + 30
            if not self.sleeping and not self.action and now - self.last_look >= 25:
                self.show("eye_" + berth.gaze if cfg["motion"] == "reduced" and berth.gaze != "standing" else berth.gaze)
                self.last_look = now
            return
        self.stop()
        self.key, self.deck, self.height = key, deck, height
        self.density = math.ceil(berth.scale / 120)
        lib = Path(os.getenv("HYPRBRO_LIB", Path.home() / ".local/lib/hyprbro"))
        executable = os.getenv("HYPRBRO_BRUDDY_SURFACE", str(lib / "bruddy/surface"))
        argv = [executable, berth.output, str(self.storage), str(berth.x), str(berth.y),
                str(berth.width), str(berth.height), str(berth.scale), "30000" if level == "chill" else "60000"]
        self.child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.selector.register(self.child.stdout, selectors.EVENT_READ, "surface")
        pose = berth.gaze
        if cfg["motion"] == "reduced" and pose != "standing":
            pose = "eye_" + pose
        self.show(pose)
        self.last_look = time.monotonic()
        if level != "chill" and cfg["idle_moments"] == "on" and cfg["motion"] != "reduced" and not self.played:
            self.action, self.deadline = "start", time.monotonic() + 30

    def surface_event(self):
        line = self.child.stdout.readline().strip()
        if not line:
            self.stop()
        elif line == b"hidden":
            self.suppressed = True
            self.requested = self.action = self.deadline = None
        elif line == b"visible" and self.suppressed:
            self.suppressed = False
            self.show("sleep" if self.sleeping else "standing")
        elif line == b"sleep":
            self.sleeping = True
            self.action = self.deadline = None
            self.show("sleep")
        elif line == b"wake" and not self.suppressed:
            self.sleeping = False
            self.action, self.deadline = "wake", time.monotonic() + 3

    def tick(self):
        now = time.monotonic()
        if self.deadline is None or now < self.deadline:
            return
        if self.action in ("start", "shoe"):
            from actor import idle
            clip, frames = idle()
            if self.action == "start":
                self.played = True
                self.action, self.started = "shoe", now
            index = int((now - self.started) * len(frames) / clip.duration)
            if index < len(frames):
                self.show(f"idle_{index}")
                self.deadline = self.started + (index + 1) * clip.duration / len(frames)
                return
        if self.action in {"pickup", "held"}:
            if self.action == "pickup":
                self.show("held")
                self.action, self.deadline = "held", now + 1.15
            else:
                self.show("rising")
                self.action, self.deadline = "release", now + .14
            return
        self.deadline = self.action = None
        self.show("sleep" if self.sleeping else "standing")


def main():
    config, state = paths()
    for path in (config, state):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    signature = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    if not signature or "/" in signature:
        raise ValueError("invalid compositor instance")
    if os.getenv("HYPRBRO_NO_LIVE") == "1" and not runtime.resolve().is_relative_to(Path.home().parent.resolve()):
        raise ValueError(f"{DESKTOP_PET} needs a private runtime in a sandbox")
    ipc = runtime / "hypr" / signature
    local = runtime / "hyprbro"
    local.mkdir(mode=0o700, exist_ok=True)
    action_path = local / f"bruddy-action.{signature}"
    deck_path = Path(os.getenv("HYPRBRO_DECK", state / "deck.json"))
    WATCHED.add(deck_path.name)
    selector = selectors.DefaultSelector()
    socket_events = socket.socket(socket.AF_UNIX)
    socket_events.connect(str(ipc / ".socket2.sock"))
    selector.register(socket_events, selectors.EVENT_READ, "hypr")
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), f"{DESKTOP_PET} cannot watch settings")
    for path in {config, state, local, deck_path.parent}:
        if libc.inotify_add_watch(fd, os.fsencode(path), 0x3CC) < 0:
            raise OSError(ctypes.get_errno(), f"{DESKTOP_PET} cannot watch settings")
    selector.register(fd, selectors.EVENT_READ, "files")
    def terminate(_signum, _frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, terminate)
    hidden, focus, buffer = False, "", b""
    action_path.unlink(missing_ok=True)
    dirty = time.monotonic()
    with TemporaryDirectory(dir=local, prefix="bruddy-") as directory:
        session = Session(selector, Path(directory))
        try:
            while True:
                now = time.monotonic()
                if dirty is not None and now >= dirty:
                    dirty = None
                    cfg = settings(config / "bruddy.json")
                    level = send_policy(state)
                    if hidden or cfg["enabled"] != "on" or level == "locked-in":
                        session.stop()
                    else:
                        try:
                            monitors, clients, layers = (request(ipc, q) for q in ("monitors", "clients", "layers"))
                            if not focus:
                                active = request(ipc, "activewindow")
                                focus = active.get("address", "")
                            berth = choose(monitors, clients, layers, focus, int(cfg["height"]))
                            if berth:
                                session.place(berth, read(deck_path), cfg, level)
                            else:
                                session.stop()
                        except (OSError, TypeError, KeyError, ValueError, AttributeError) as exc:
                            if os.getenv("HYPRBRO_BRUDDY_DEBUG") == "1":
                                print(f"{DESKTOP_PET} placement unavailable: {type(exc).__name__}", file=sys.stderr)
                            session.stop()
                session.tick()
                when = [d for d in (dirty, session.deadline) if d is not None]
                timeout = max(0, min(when)-time.monotonic()) if when else None
                for key, _ in selector.select(timeout):
                    if key.data == "hypr":
                        data = socket_events.recv(65536)
                        if not data:
                            return
                        *lines, buffer = (buffer + data).split(b"\n")
                        if len(buffer) > 65536:
                            return
                        for line in lines:
                            event, _, value = line.partition(b">>")
                            if event in {b"openlayer", b"closelayer"} and b"hyprbro-bruddy" in value:
                                continue
                            if event in EVENTS:
                                dirty = time.monotonic() + .18
                            if event in URGENT or (event == b"openlayer" and b"hyprbro-zone" in value):
                                session.stop()
                            if event == b"activewindowv2":
                                address = value.split(b",", 1)[0].decode("ascii", errors="ignore").removeprefix("0x")
                                focus = "0x" + address if address else ""
                    elif key.data == "files":
                        changed = set(names(fd))
                        if changed & (WATCHED | {"*"}):
                            if not changed.isdisjoint({"bailed", "send", "send.json", "bruddy.json", "*"}):
                                if send_policy(state) == "locked-in" or settings(config / "bruddy.json")["enabled"] != "on":
                                    session.stop()
                            dirty = time.monotonic()
                        if action_path.name in changed and action_path.exists():
                            action = read(action_path).get("action")
                            action_path.unlink(missing_ok=True)
                            if action == "hide":
                                hidden = True
                                session.stop()
                            elif action == "return":
                                hidden = False
                            elif action == "pick" and session.child and not (session.sleeping or session.suppressed):
                                session.show("rising")
                                session.action, session.deadline = "pickup", time.monotonic()+.14
                            dirty = time.monotonic()
                    elif session.child and key.fileobj is session.child.stdout:
                        try:
                            session.surface_event()
                        except (OSError, ValueError):
                            session.stop()
        finally:
            session.stop()
            selector.close()
            socket_events.close()
            os.close(fd)


if __name__ == "__main__":
    main()
