"""XDPH 1.5 source records. Keep display text separate from the wire identities."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import socket
import time


def require(ok):
    if not ok:
        raise ValueError("Invalid or stale share request")


def plain(text):
    # Titles go to plain GTK labels, never markup, a command line or stdout.
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


@dataclass(frozen=True)
class Screen:
    port: str
    rect: tuple
    number: int
    name: str
    resolution: str

    @property
    def label(self):
        return f"{self.number}  ·  {self.name}  ·  {self.port}"


@dataclass(frozen=True)
class Window:
    token: int
    app: str
    title: str
    address: int

    @property
    def label(self):
        return f"{plain(self.app) or 'Window'}  ·  {plain(self.title) or 'Untitled'}"


@dataclass(frozen=True)
class Workspace:
    token: int
    name: str
    outputs: tuple

    @property
    def label(self):
        where = "  ·  " + ", ".join(map(plain, self.outputs)) if self.outputs else ""
        return f"Workspace {plain(self.name) or '—'}{where}"


@dataclass(frozen=True)
class Region:
    screen: Screen
    box: tuple

    def __post_init__(self):
        x, y, w, h = self.box
        require(all(type(i) is int for i in self.box) and min(x, y) >= 0 and min(w, h) > 0
                and x + w <= self.screen.rect[2] and y + h <= self.screen.rect[3])

    @property
    def label(self):
        x, y, w, h = self.box
        return f"{self.screen.label}  ·  {w} × {h} at ({x}, {y})"


class Records:
    """XDPH lengths count bytes, even for names containing UTF-8 or delimiters."""

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def __bool__(self):
        return self.pos < len(self.data)

    def take(self, sep):
        end = self.data.index(sep, self.pos)
        start, self.pos = self.pos, end + len(sep)
        return self.data[start:end]

    def number(self, sep, low=0, high=2**32 - 1):
        s = self.take(sep)
        require(len(s) <= 20 and re.fullmatch(rb"-?[0-9]+", s))
        n = int(s)
        require(low <= n <= high)
        return n

    def field(self):
        size = self.number(b":")
        start = self.pos
        self.pos += size
        require(self.pos <= len(self.data))
        return self.data[start:self.pos].decode()

    def expect(self, literal):
        require(self.data.startswith(literal, self.pos))
        self.pos += len(literal)


def parse(env):
    outputs, windows, spaces = {}, {}, {}
    r = Records(env[b"XDPH_OUTPUT_SHARING_LIST"])
    while r:
        name = r.field()
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name) and name not in outputs)
        r.expect(b":")
        outputs[name] = (r.number(b":", -2**31, 2**31-1), r.number(b":", -2**31, 2**31-1),
                         r.number(b":", 1, 2**31-1), r.number(b";", 1, 2**31-1))

    r = Records(env[b"XDPH_WINDOW_SHARING_LIST"])
    while r:
        token = r.number(b"[HC>]")
        app, title = r.take(b"[HT>]").decode(), r.take(b"[HE>]").decode()
        address = r.number(b"[HA>]", 0, 2**64-1)
        require(token not in windows and ">]" not in app and ">]" not in title)
        windows[token] = Window(token, app, title, address)

    v3 = b"XDPH_WORKSPACE_SHARING_LIST_V3" in env
    r = Records(env[b"XDPH_WORKSPACE_SHARING_LIST_V3" if v3 else b"XDPH_WORKSPACE_SHARING_LIST_V2"])
    while r:
        if v3:
            token = r.number(b"[HN>]", 1, 2**64-1)
            name = r.field()
            r.expect(b"[HM>]")
            ports = tuple(r.field() for _ in range(r.number(b":")))
            r.expect(b"[HE>]")
        else:
            name, ports = r.field(), ()
            r.expect(b":")
            token = r.number(b";", 1, 2**64-1)
        require(token not in spaces)
        spaces[token] = Workspace(token, name, ports)

    require(outputs)
    return outputs, list(windows.values()), list(spaces.values())


def screens(outputs, monitors):
    """Use the same numbers as Displays, including gaps for disabled panels."""
    def internal(m):
        return m["name"].startswith(("eDP-", "LVDS-", "DSI-"))

    result = []
    topology = {}
    seen = set()
    for i, m in enumerate(sorted(monitors, key=lambda m: (not internal(m), m["name"])), 1):
        port = m["name"]
        require(port not in topology)
        topology[port] = tuple(m[key] for key in (
            "id", "make", "model", "serial", "width", "height", "x", "y", "scale", "transform",
            "disabled", "mirrorOf", "dpmsStatus", "refreshRate"))
        if m["disabled"] or m["mirrorOf"] not in ("", "none"):
            continue
        w, h = m["width"], m["height"]
        if m["transform"] % 2:
            w, h = h, w
        scale = m["scale"]
        require(scale > 0)
        rect = (m["x"], m["y"], int(w / scale + .5), int(h / scale + .5))
        require(outputs.get(port) == rect)
        seen.add(port)
        if not m["dpmsStatus"]:
            continue
        label = "Laptop" if internal(m) else plain(m["model"] or m["make"]) or "Display"
        result.append(Screen(port, rect, i, label, f"{w} × {h}"))
    require(result and seen == outputs.keys())
    return result, topology


def window_identity(window, clients):
    # XDPH sanitizes title and class, and sends the compositor address as a
    # decimal uint64. Never accidentally serialize that address as the token.
    def sanitize(text):
        return re.sub(r"""['"$`]""", " ", text).replace(">]", "> ")

    matches = [(c["address"], c["stableId"], c["pid"]) for c in clients
               if c["mapped"] and (not window.address or int(c["address"], 16) == window.address)
               and sanitize(c["class"]) == window.app and sanitize(c["title"]) == window.title]
    return matches[0] if len(matches) == 1 else None


def selection(source, remember):
    if isinstance(source, Screen):
        item = "screen:" + source.port
    elif isinstance(source, Window):
        item = f"window:{source.token}"
    elif isinstance(source, Workspace):
        item = f"workspace-id:{source.token}"
    elif isinstance(source, Region):
        item = "region:" + source.screen.port + "@" + ",".join(map(str, source.box))
    else:
        raise ValueError("No selection")
    return ("[SELECTION]" + ("r" if remember else "") + "/" + item + "\n").encode("ascii")


class Request:
    """Only alive while XDPH waits for this one answer."""

    def __init__(self, env):
        self.outputs, windows, self.spaces = parse(env)
        signature = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        require(signature not in (".", "..") and re.fullmatch(r"[A-Za-z0-9_.-]+", signature))
        self.root = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / signature
        require(self.root.is_absolute())
        self.events = socket.socket(socket.AF_UNIX)
        self.events.settimeout(1)
        self.events.connect(str(self.root / ".socket2.sock"))
        self.events.setblocking(False)
        self.partial = b""
        self.closed = set()
        self.spaces_changed = False
        self.screens, self.topology = screens(self.outputs, self.query("monitors all"))
        clients = self.query("clients") if windows else []
        self.identities = {w: ident for w in windows if (ident := window_identity(w, clients))}
        self.windows = list(self.identities)

    def query(self, name):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(1)
            sock.connect(str(self.root / ".socket.sock"))
            sock.sendall(b"j/" + name.encode("ascii"))
            data = bytearray()
            end = time.monotonic() + 1
            while part := sock.recv(65536):
                data.extend(part)
                require(len(data) <= 8 << 20 and time.monotonic() < end)
        rows = json.loads(data)
        require(isinstance(rows, list))
        return rows

    def drain(self):
        # A replug on the same connector can leave identical final geometry.
        # Latch removals even if both notifications precede the next redraw.
        while True:
            try:
                data = self.events.recv(65536)
            except BlockingIOError:
                return
            require(data)
            *lines, self.partial = (self.partial + data).split(b"\n")
            require(len(self.partial) < 65536)
            for line in lines:
                what, _, value = line.partition(b">>")
                require(not what.startswith((b"monitorremoved", b"monitoradded")))
                if what == b"closewindow":
                    self.closed.add(int(value, 16))
                if what in (b"destroyworkspace", b"moveworkspace", b"renameworkspace"):
                    self.spaces_changed = True

    def valid(self, source):
        if isinstance(source, Window):
            ident = self.identities.get(source)
            return bool(ident and int(ident[0], 16) not in self.closed)
        if isinstance(source, Workspace):
            return not self.spaces_changed and source in self.spaces
        return (source.screen if isinstance(source, Region) else source) in self.screens

    def confirm(self, source, remember):
        require(self.valid(source))
        if isinstance(source, Window):
            require(window_identity(source, self.query("clients")) == self.identities[source])
        if isinstance(source, Workspace):
            require(any(w["name"] == source.name and (not source.outputs or w["monitor"] in source.outputs)
                        for w in self.query("workspaces")))
        require(screens(self.outputs, self.query("monitors all"))[1] == self.topology)
        self.drain()
        require(not self.partial and self.valid(source))
        return selection(source, remember)
