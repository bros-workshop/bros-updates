"""A short-lived view of the compositor. A window title never leaves the clients reply."""
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import time

from lingo import state
import app_names
import diagnose as desktop
from readings import read


def integer(n):
    if type(n) is not int or abs(n) >= 2**31:
        raise ValueError
    return n


def birth(pid):
    try:
        return int(read(Path(f"/proc/{pid}/stat")).rsplit(")", 1)[1].split()[19])
    except (OSError, IndexError, ValueError):
        return None


def workspace(row):
    # The only named workspace we can move anything to comes from a live
    # monitor, never from a search term. Reject every dispatcher metacharacter.
    number = integer(row["id"])
    if number > 0:
        return str(number)
    name = row["name"]
    if not number or not re.fullmatch(r"[\w -]{1,48}", name):
        raise ValueError
    return "name:" + name


@dataclass(frozen=True)
class Screen:
    number: int
    desk: str
    rect: tuple
    built_in: bool

    @classmethod
    def parse(cls, row):
        x, y = integer(row["x"]), integer(row["y"])
        w, h = integer(row["width"]), integer(row["height"])
        if integer(row.get("transform", 0)) % 2:
            w, h = h, w
        scale = row["scale"]
        if type(scale) not in (int, float) or not .25 <= scale <= 8 or min(w, h) <= 0:
            raise ValueError
        return cls(integer(row["id"]), workspace(row["activeWorkspace"]),
                   (x, y, math.floor(w / scale), math.floor(h / scale)),
                   row["name"].startswith(("eDP-", "LVDS-", "DSI-")))

    def visible(self, rect):
        x, y, w, h = rect
        left, top, width, height = self.rect
        return (min(left + width, x + w) - max(left, x) >= min(w, 32)
                and min(top + height, y + h) - max(top, y) >= min(h, 32))


@dataclass(frozen=True)
class Window:
    address: str
    pid: int
    born: int
    app: str
    name: str
    monitor: int
    desk: str
    minimized: bool
    hidden: bool
    floating: bool
    rect: tuple
    grouped: bool

    @classmethod
    def parse(cls, row):
        address, pid = row["address"], integer(row["pid"])
        if pid <= 0 or not re.fullmatch(r"0x[0-9a-f]{1,16}", address) or int(address, 16) == 0:
            return None
        app = app_names.clean(row.get("class")) or app_names.clean(row.get("initialClass"))
        if not app or not re.fullmatch(r"[\w .+()-]{1,80}", app) or not (born := birth(pid)):
            return None
        program = app_names.launcher(app) or app_names.lookup(app, app.split(".")[-1])
        name = program.name if program else app.removesuffix(".exe").split(".")[-1].replace("_", " ")
        if not name.strip():
            return None
        area = row["workspace"]
        special = area["name"].split(":")[0] == "special"
        desk = area["name"] if special else workspace(area)
        rect = tuple(map(integer, (*row["at"], *row["size"])))
        if len(rect) != 4 or min(rect[2:]) <= 0:
            return None
        grouped = len(row.get("grouped", ())) > 1
        minimized = bool(row.get("minimized") or special or row.get("hidden") and not grouped)
        return cls(address, pid, born, app, name, integer(row["monitor"]), desk, minimized,
                   bool(row.get("hidden")), row["floating"] is True, rect, grouped)

    @property
    def parked(self):
        return self.desk.split(":")[0] == "special"

    def same(self, other):
        return other and (self.address, self.pid, self.born, self.app) == (
            other.address, other.pid, other.born, other.app)


@dataclass(frozen=True)
class Layout:
    instance: str
    here: Screen
    screens: tuple
    windows: tuple

    def screen(self, window):
        return next((s for s in self.screens if s.number == window.monitor), None)

    def stranded(self, window):
        return not self.screen(window) or window.floating and not any(s.visible(window.rect) for s in self.screens)

    def bring(self, window):
        return self.stranded(window) or window.parked

    def get(self, target):
        return next((item for item in self.windows if target.same(item)), None)


def snapshot():
    sig = state.hypr_sig()
    if not sig:
        return None
    try:
        monitors = json.loads(desktop.compositor("-j", "monitors", instance=sig) or "null")
        clients = json.loads(desktop.compositor("-j", "clients", instance=sig) or "null")
        if type(monitors) is not list or type(clients) is not list:
            return None
        screens = {Screen.parse(row): row.get("focused") for row in monitors if not row.get("disabled")}
        here, = [screen for screen, focused in screens.items() if focused]
        swallowed = {c.get("swallowing") for c in clients if c.get("swallowing")}
        rows = []
        for client in clients:
            if client.get("mapped") is not True or client.get("address") in swallowed:
                continue
            try:
                if item := Window.parse(client):
                    order = integer(client.get("focusHistoryID", -1))
                    rows.append((order if order >= 0 else 2**31, item))
            except (AttributeError, ValueError, KeyError, TypeError):
                continue
        return Layout(sig, here, tuple(screens), tuple(w for _, w in sorted(rows, key=lambda row: row[0])))
    except (AttributeError, ValueError, KeyError, TypeError, OSError):
        return None


def show(layout, target, *, release=None):
    """Same focus and raise as Top Shelf. Only rescue a single stranded or parked window."""
    scene = snapshot()
    if not scene or scene.instance != layout.instance or scene.here != layout.here or scene.screens != layout.screens:
        return None
    if scene.get(target) != target:
        return None
    if release:
        release()
    selector = f'window = "address:{target.address}"'

    def dispatch(action, extra=""):
        # A window can close during a move. Never fall back to the focused window.
        if state.hypr_sig() != scene.instance or birth(target.pid) != target.born:
            return False
        result = desktop.compositor("dispatch", f"hl.dsp.{action}({{{selector}{extra}}})", instance=scene.instance)
        return bool(result and result.strip() == "ok")

    here = scene.here
    current = target
    if scene.bring(target):
        if target.grouped:
            return False
        if target.desk != here.desk or target.monitor != here.number:
            if not dispatch("window.move", f', workspace = "{here.desk}", follow = false'):
                return False
            after = snapshot()
            current = after.get(target) if after and after.here == here and after.instance == scene.instance else None
            if not current or current.desk != here.desk or current.monitor != here.number:
                return False
        if current.floating and not here.visible(current.rect):
            left, top, width, height = here.rect
            x, y = left + max(0, (width - current.rect[2]) // 2), top + max(0, (height - current.rect[3]) // 2)
            if not dispatch("window.move", f", x = {x}, y = {y}"):
                return False
    if not dispatch("focus"):
        return False
    if current.floating:
        dispatch("window.alter_zorder", ', mode = "top"')
    for pause in (0, .05, .12, .2):
        if pause:
            time.sleep(pause)
        try:
            active = json.loads(desktop.compositor("-j", "activewindow", instance=scene.instance) or "{}")
            if active.get("address") != target.address or active.get("pid") != target.pid:
                continue
        except (ValueError, TypeError, AttributeError):
            return False
        final = snapshot()
        visible = final.get(target) if final and final.instance == scene.instance else None
        if (visible and not visible.hidden and not visible.minimized and not final.stranded(visible)
                and visible.monitor == final.here.number and visible.desk == final.here.desk):
            return True
    return False
