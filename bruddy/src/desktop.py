"""Event-driven Hyprland placement and window terrain for the desktop pet."""
import time

STARTED = time.monotonic()

import argparse
from collections import deque
import ctypes
import fcntl
from contextlib import suppress
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
import secrets
import selectors
import signal
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import weakref

sys.path.insert(0, str(Path(__file__).resolve().parent))
from awareness import Awareness, REFRESH, T3_APPS, context
from bruddy_settings import DESKTOP_PET, note_drawing, paths, read, settings
from motion_events import EventStream, MAX_AGE, STOP_CUES
import terrain
import climb
import edges
import holes
import wander
from authored import is_authored
from figure import camp as camp_life, furnish
from figure.beats import BREATH_FRAMES, BREATH_SECONDS
from turn import Turn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "longboard/lib"))
from longboard.optin import less_motion

WATCHED = {"loader.json", "deck.json", "send", "send-desktop.json", "bailed", "bruddy.json", "preferences.json"}
BAR_NAMES = {"noctalia-bar", "qoopa-bar", "waybar", "hyprbro-bar"}
EDGE = 8
SETTLE = .3     # seconds a resting Then clip takes to ease back into the camp sit
SPOKEN_MOVES = {"shoe_tie": "shoe", "hacky_sack": "sack", "board_ride": "kickturn",
                "phone_scroll": "phone", "look_up": "look_up", "inspect": "window_study"}
SITTING_A_WHILE = 30   # enough for several breaths, before the first floor hobby


def phone_keys(stage):
    """One check of his phone. Keep the pickup, scroll and pocket, trimming the idle holds."""
    routine = camp_life.Routine()
    chair = stage >= furnish.CHAIR
    for phrase, first, last in (("take", 1, 36 if chair else 16), ("play", 1, 16),
                                ("away", 1 if chair else 9, 36 if chair else 32)):
        routine.current = "phone", phrase
        for step in range(first, last+1):
            if chair:
                yield furnish.phone_frame(routine, step, furnished=stage == furnish.WINDOW)
            else:
                yield routine.tile(step) or (0, None)


def camp_pose(body, key, head="fire"):
    if key == (0, None):
        return body
    if key[0] in ("settle_in", "recline", "cushion", "rise"):
        return furnish.seated(body, key)
    if key[0] == "chair_phone":
        return furnish.chair_phone(body, key[1], key[2])
    if key[0] == "chair_view":
        return furnish.chair_view(body, key[1], key[2], head)
    if key[0] == "unpack":
        return furnish.pose(body, key[1], key[2])
    return camp_life.perform(body, key)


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
                ledges.append((x, x+width, y-ah))
    ledges.append((ox, ox+w, oy+h-ah-EDGE))
    spots = ((right-aw-EDGE, y) for start, end, y in ledges
             for left, right in reversed(list(terrain.free_spans(start, end, y, y+ah, obstacles)))
             if right-left >= aw+2*EDGE)
    for x, y in spots:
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


def ask(ipc, command):
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(.5)
        peer.connect(str(ipc / ".socket.sock"))
        peer.sendall(command.encode("ascii"))
        with peer.makefile("rb") as stream:
            data = stream.read(2**22 + 1)
        if len(data) > 2**22:
            raise ValueError("compositor snapshot too large")
    return data


def request(ipc, command):
    return json.loads(ask(ipc, "j/" + command))


def world_choice(message, monitor, snapshot, points, canvas, shell=()):
    """Resolve a private placement cue against the active geometry frame."""
    exterior = [point for point in points if point.plane != "overlay"]
    if not exterior and points:
        # An unsampled bezel can be an open panel. Only exposed wallpaper
        # has known clearance while waiting for a new measurement.
        exterior = terrain.bottom_peeks(monitor, snapshot, points, canvas, shell)
    lean = len(message) == 7 and message[0] == "lean"
    if not lean and (len(message) not in (6, 9, 10) or message[0] != "camp"):
        return exterior
    try:
        output, window = map(int, message[1:3])
        if output != monitor["id"] or window != snapshot["focus"]:
            return exterior
        selected = next((w for w in snapshot["windows"] if w["id"] == window), None)
        if selected is None:
            return exterior
        x, y = map(float, message[3:5])
        left, top, width, height = selected["box"]
        # Geometry and private placement arrive independently. A previously
        # good camp may now straddle a split, or sit under a new window.
        if any(terrain.intersects(selected["box"], w["box"]) for w in snapshot["windows"] if w is not selected):
            return exterior
        if lean:
            look = tuple(map(int, message[5:]))
            if max(map(abs, look)) > 6:
                return exterior
            grip = terrain.side_lean(selected, x, y, look, canvas, terrain.monitor_bounds(monitor), shell)
            return [grip] if grip else exterior
        home, span, route = "", None, ""
        feature=0
        if len(message) == 9 or (len(message)==10 and message[5]!="ledge"):
            if len(message)==10:
                feature=float(message[9])
                if not left<=feature<=left+width:
                    return exterior
            home, route = message[5], message[8]
            span = tuple(map(float, message[6:8]))
            if (home not in ("rail", "bar", "room", "column")
                    or route not in ("float", "ride", "run", "hide", "drop", "fall", "fold", "climb_box", "slide", "gap")
                    or not left <= span[0] <= x <= span[1] <= left+width
                    or (home != "column" and y+canvas[1]*.25>top+height)
                    or (home == "column" and (route not in ("float", "hide") or
                        span[0]-canvas[0]/2 < left or span[1]+canvas[0]/2 > left+width))
                    or (route == "float" and home != "column")):
                return exterior
        ledge = None
        if len(message) == 10 and message[5] == "ledge":
            ledge = tuple(map(float, message[6:]))
            a, b, w, h = ledge
            if not (left <= a < x < a+w <= left+width and top <= b == y < b+h <= top+height):
                return exterior
        if home and home not in ("room", "column"):
            # Include dangling feet when a shelf or split changed after sampling.
            feet = (x, y+round(canvas[1]*.18))
            if not terrain.clear(feet, canvas, terrain.monitor_bounds(monitor), shell):
                return exterior
        if (terrain.clear((x, y), canvas, selected["box"], ()) and
                terrain.clear((x, y), canvas, terrain.monitor_bounds(monitor), shell, clip=True)):
            return [terrain.Contact(window, x, y, "overlay", facing=-1 if x > left+width/2 else 1,
                                    camp=True, walk_here=message[5] == "walk", ledge=ledge,
                                    home=home, span=span, route=route, feature=feature)]
    except (IndexError, KeyError, TypeError, ValueError):
        pass
    return exterior


def names(fd):
    data = os.read(fd, 65536)
    offset = 0
    while offset + 16 <= len(data):
        _, mask, _, size = struct.unpack_from("iIII", data, offset)
        offset += 16
        yield "*" if mask & 0x4000 else os.fsdecode(data[offset:offset+size].rstrip(b"\0"))
        offset += size


def motion_settings(config):
    cfg = settings(config / "bruddy.json")
    if less_motion():
        cfg["motion"] = "reduced"
    return cfg


def send_policy(state, games="yield", decision=None):
    if (state / "bailed").exists():
        return "locked-in"
    if decision is None:
        decision = read(state / "send-desktop.json")
    if decision.get("game") is True:
        if games == "show" and decision.get("mode") == "auto":
            return "chill"
        return "locked-in"
    if decision.get("level") == "locked-in":
        return "locked-in"
    try:
        current = (state / "send").read_text().strip()
    except OSError:
        current = "full-send"
    if current == "full-send" and (decision.get("power_saver") or decision.get("level") == "chill"):
        return "chill"
    return current if current in {"full-send", "chill"} else "locked-in"


@dataclass
class Motion:
    name: str
    start: terrain.Contact
    end: terrain.Contact
    began: float
    duration: float
    plane: str
    correction: tuple = (0, 0)
    corrected_at: float = 0
    entry: dict | None = None
    touchdown: float | None = None
    velocity_y: float = 0
    landed: bool = False
    event_elapsed: float = -1
    settle: float = 0    # seconds at the end spent easing from the clip's last pose into the camp rest pose
    passage: edges.Passage | edges.Climb | edges.Inspection | None = None
    left: tuple | None = None   # the picture it broke into, when he had his longboard out in it
    clip: dict | None = None    # named contact clip and its timing options
    base: dict | None = None    # an overlay emote: the pose he held when it began, which it blends over and back to
    then: str = ""             # the line's action, including while he gets up to do it
    window_plan: climb.Plan | climb.Inspection | None = None
    shown: bool = False        # at least one frame reached a visible surface

    @property
    def shelf_hop(self):
        return (self.name in {"stand_up", "perch"} and self.end.shelf is not None
                and self.start.point != self.end.point)


@dataclass
class Breath:
    """The rest of one breath, handed to the surface to play on the shared monotonic clock."""
    began: float
    period: float
    step: int          # the first of its steps
    keys: tuple        # the tile key of each step from there
    frames: list       # (tile name, joints) for the same steps
    x: int
    y: int

    def now(self, now):
        return max(0, min(len(self.keys)-1, int((now-self.began)/self.period+1e-6)))

    @property
    def end(self):
        return self.began+self.period*len(self.keys)

    def line(self):
        runs = []
        for name, _ in self.frames:
            if runs and runs[-1][0] == name:
                runs[-1][1] += 1
            else:
                runs.append([name, 1])
        tiles = " ".join(f"{name.removeprefix('terrain_')}:{steps}" for name, steps in runs)
        return f"*{round(self.began*1e9)} {round(self.period*1e9)} {self.x} {self.y} {tiles}"


class Tiles:
    """One anonymous ARGB32 store per surface, shared with its Wayland worker.

    The low 32 bits of a tile ID are its byte offset. The high bits identify
    the generation so a late frame can never show a recycled slot. Layout
    matches struct tile_header in surface.c.
    """
    header = struct.Struct("=QII")

    def __init__(self):
        self.fd = os.memfd_create("bruddy-tiles")
        self.close = weakref.finalize(self, os.close, self.fd)
        self.end = self.serial = 0
        self.free = {}
        self.live = {}

    def put(self, image, label="terrain"):
        image.flush()
        pixels = image.get_data()
        size = self.header.size + len(pixels)
        slots = self.free.setdefault(size, [])
        if slots:
            offset = slots.pop()
        else:
            offset = self.end
            self.end += size
            if self.end > 1 << 32:
                raise ValueError("Little Bro tile store full")
        self.serial += 1
        ident = (self.serial << 32) | offset
        header = self.header.pack(ident, image.get_width(), image.get_height())
        fcntl.lockf(self.fd, fcntl.LOCK_EX)
        try:
            if os.pwritev(self.fd, (header, pixels), offset) != size:
                raise OSError("incomplete Little Bro tile")
        finally:
            fcntl.lockf(self.fd, fcntl.LOCK_UN)
        name = f"{label}_{ident}"
        self.live[name] = offset, size
        return name

    def release(self, name):
        offset, size = self.live.pop(name)
        self.free[size].append(offset)


def fit(image, size):
    """Resample a drawing to the output's own pixels, once, where the surface used to do it for every frame."""
    if size in (None, (image.get_width(), image.get_height())):
        return image
    import cairo
    image.set_device_scale(1, 1)
    small = cairo.ImageSurface(cairo.FORMAT_ARGB32, *size)
    ctx = cairo.Context(small)
    ctx.scale(size[0]/image.get_width(), size[1]/image.get_height())
    ctx.set_source_surface(image)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.paint()
    return small


class Session:
    def __init__(self, selector, storage, pointer=None, visit=None, foley=None, events=None):
        self.selector = selector
        self.storage = storage
        self._tiles = None
        self.named = {}
        self.pointer = pointer
        self.visit = visit
        self.wandering, self.next_trip, self.last_trip = "little", None, None
        self.foley = foley
        self.attach_stream(events)
        self.events_allowed = True
        self.events_active = False
        self.child = self.key = self.requested = None
        self.arrival = None
        self.surface_visible = False
        from figure import Renderer
        from figure.clips import DesktopClips
        self.clips = DesktopClips()
        self.camp = camp_life.Routine()
        self.homes = furnish.Homes()
        self.stay = furnish.Stay()
        self.sitting_since = None
        self.renderer = Renderer()
        self.motion_mode, self.level, self.idle_enabled = "normal", "full-send", True
        self.look = ("house", "fire", False, 50, False, None, False, False)
        self.pastime = 0
        self.asked = None       # what someone asked for while he was busy, and how long he remembers
        self.deck = {}
        self.height = 72
        self.density = 1
        self.tile_size = None   # pixels his surface covers on the output
        self.sleeping = self.suppressed = False
        self.doze_pending = False
        self.deadline = self.action = None
        self.contact = self.animation = self.world = None
        self.held_clip = None
        self.held_base = None   # the host pose under a held overlay (the open umbrella), for its rest frame and its stow
        self.frame = 0
        self.furniture = None
        self.cached_frame = None
        self.chair_frames = []
        self.retired = deque()
        self.breath_cycle = 0
        self.rest_xy = None
        self.on_ac = True
        self.next_hobby = None
        self.breath_at = None
        self.breath_step = 0
        self.breath = None      # the part of a breath the surface is playing
        self.next_idle = self.idle_move = self.last_idle = None
        self.last_picture = None
        self.seated = False
        self.days = self.alone = None       # when he was last seen at it, and whether anybody else could be looking
        self.evening_at = math.inf
        self.board = 0          # 1 or -1: he is sitting on his longboard, facing that way, somewhere along a line
        self.gesture = 0
        self.after_stand = None
        self.pending_world = None
        self.last_look = 0
        self.last_reaction = 0
        self.inspect_after = 0
        self.ride_from = None
        self.last_touchdown = 0
        self.floor_pose = "standing"
        self.inside_mode = "edges"
        self.on_foot = True
        self.waiting_for_camp = False
        self.camp_ready_at = 0
        self.geometry_target = None
        self.menu = (), None
        self.hole, self.holes_seen, self.next_hole = None, set(), 0
        self.lean = self.peek = self.last_beat = None
        self.speech = None
        self.known_windows = None
        self.turn = None        # the desktop cube is turning under him
        self.idle_since = None
        self.dozed_at = None    # when a doze reached its rest frame, until he wakes from it
        self.backdrop = None    # luminance 0-1 of the page behind him; None draws no rim

    def attach_stream(self, events):
        self.events = events
        self.awareness = Awareness(events) if events else None

    @property
    def tiles(self):
        if self._tiles is None:
            self._tiles = Tiles()
        return self._tiles

    def unmount(self):
        child, self.child = self.child, None
        if child:
            try:
                with suppress(KeyError):
                    self.selector.unregister(child.stdout)
            finally:
                child.stdin.close()
                child.terminate()
                try:
                    child.wait(timeout=.3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                child.stdout.close()
        if self._tiles is not None:
            self._tiles.close()
            self._tiles = None
        self.named.clear()
        self.rest_xy = None
        self.retired.clear()
        self.chair_frames.clear()
        self.furniture = None
        self.key = self.requested = self.cached_frame = self.breath_at = self.breath = None
        self.breath_step = 0
        self.idle_move = None
        self.surface_visible = False

    def cancel_events(self):
        if self.awareness:
            self.awareness.clear(time.monotonic())
        if self.foley:
            self.foley.stop()
        if self.events and self.events_active:
            self.events.emit("cancel", time.monotonic())
        self.events_active = False

    def stop(self):
        self.turn = None
        self.known_windows = None
        self.stay = furnish.Stay()
        self.camp.cancel()
        self.clips.reset()
        if self.speech:
            self.speech.clear("stop")
        self.dozed_at = None
        self.cancel_events()
        self.unmount()
        self.deadline = self.action = self.contact = self.animation = self.world = None
        self.after_stand = self.last_picture = self.pending_world = None
        self.held_clip = self.held_base = None
        self.sleeping = self.suppressed = self.seated = False
        self.board = 0
        self.doze_pending = False
        self.last_touchdown = 0
        self.waiting_for_camp = False
        self.ride_from = None
        self.geometry_target = None
        self.menu = (), None
        self.lean = self.peek = None

    def set_game(self, game):
        if game and self.speech:
            self.speech.clear("game")
        if game and self.events_allowed:
            self.stay = furnish.Stay()
            self.cancel_events()
        self.events_allowed = not game

    def observe_windows(self, clients, now, *, address=None, box=None):
        """Chatty only. Seed each visit silently, even if the first snapshot is empty."""
        from speech import LEVELS
        speech = self.speech
        if (clients is None or not speech or speech.speaker.level != LEVELS["chatty"] or not speech.env
                or not self.contact or self.suppressed or not self.events_allowed):
            self.known_windows = None
            return
        first = self.known_windows is None
        if first:
            self.known_windows = set()
        x, y = self.contact.point
        known_source = self.contact.window in self.known_windows
        near = window_opens(clients, self.known_windows, address, box or (x, y-self.height, 1, self.height),
                            round(self.height*.6))
        if near and not first and speech.here:
            window = near[0]
            right = window["at"][0]+window["size"][0]/2 > x if box else window["at"][0] >= x
            target = window["address"] if not box and known_source and len(near) == 1 else None
            speech.window_opened(now, right, target)

    def update_awareness(self, enabled, window, output, metadata, now):
        if self.awareness:
            eligible = enabled and self.events_allowed and self.surface_visible and not self.suppressed
            self.awareness.update(context(window, output, metadata) if eligible else None, now)

    def terrain_event(self, message, previous):
        """Act on revocations in the socket callback, even without a geometry change."""
        if not message:
            return previous
        event = message[0]
        if self.turn and event in ("yield", "busy", "featureless"):
            return message  # the page he stands on is only a picture now, and the next one has just been asked
        snapshot = self.world.snapshot if self.world else {}
        active = [str(snapshot.get("monitor")), str(snapshot.get("focus"))]
        if event == "hush":
            if message[1:] == active and self.speech:
                # The compositor already released this reservation.
                self.speech.watched = None
                self.speech.clear("terrain")
            return previous  # A bubble has no authority to replace a contact.
        if event in ("yield", "busy") and message[1:] != active:
            # A cue and its revocation can arrive in one batch before a
            # first contact exists. Discard that queued cue as well.
            return message if message[1:] == previous[1:3] else previous
        if event in ("yield", "busy", "featureless"):
            if event != "busy" and self.speech:
                self.speech.watched = None
            # No departure clip on a revoked surface. An animation can be
            # between contacts, a peek can be holding a previous drawing.
            if isinstance(self.peek, holes.Visit) and not self.contact.camp:
                return message
            if (self.peek or self.lean or any(c and c.camp for c in
                    (self.contact, self.animation and self.animation.start, self.animation and self.animation.end))):
                self.stop()
            elif self.speech:
                self.speech.clear("terrain")
        return message

    def turned(self, words, tell):
        """Kickflip's cube, by way of the compositor module. world-ride.hpp has the words."""
        now = time.monotonic()
        if words[0] == "begin":
            self.turn = Turn(self, tell, now)
        elif self.turn:
            self.turn.event(words, now)

    def yield_camp(self, delay=.65):
        """Clear a camp before damage reaches its occupant."""
        contact = self.animation.end if self.animation else self.contact
        if contact and contact.camp:
            self.stay = furnish.Stay()
            self.clips.busy_until = time.monotonic()+5
            if self.on_foot and self.last_picture and not contact.home and not contact.gutter:
                _, point, facing = self.last_picture
                self.transfer(replace(contact, x=point[0], y=point[1], facing=facing), None, time.monotonic())
                return
            self.cancel_events()
            self.unmount()
            self.contact = self.animation = self.last_picture = None
            self.deadline = self.action = self.after_stand = None
            self.waiting_for_camp = True
            self.camp_ready_at = time.monotonic()+delay

    def catch_up(self, now=None):
        """Which step the surface has reached, for anything that draws or blends from what is on screen."""
        if self.breath:
            at = self.breath.now(time.monotonic() if now is None else now)
            self.breath_step = self.breath.step+at
            self.clips.joints = self.breath.frames[at][1]
            self.requested = self.tile_message(self.breath.frames[at][0], self.breath.x, self.breath.y)

    def play_breath(self, now):
        """Leave the rest of a breath to the surface once every step of it is drawn. False until then."""
        frames = self.cached_frame[1]
        if self.tile_key(BREATH_FRAMES-1) not in frames:
            return False
        keys = tuple(self.tile_key(step) for step in range(self.breath_step, BREATH_FRAMES))
        if not all(key in frames for key in keys):
            return False
        period = BREATH_SECONDS[self.breath_cycle]/BREATH_FRAMES
        breath = Breath(now, period, self.breath_step, keys, [frames[key] for key in keys], *self.rest_xy)
        self.clips.joints = breath.frames[0][1]
        self.send_pose(self.tile_message(breath.line()))
        self.breath, self.breath_at = breath, breath.end
        return True

    def end_breath(self, now):
        """Hold the step on screen and count the steps here again."""
        self.catch_up(now)
        breath, self.breath = self.breath, None
        self.breath_at = breath.began+breath.period*(self.breath_step-breath.step+1)
        held, self.requested = self.requested, None
        self.send_pose(held)

    def send_pose(self, message):
        if self.breath and message != self.requested:
            # The next step is due when it would have been.
            self.breath_at = self.breath.began+self.breath.period*(self.breath_step-self.breath.step+1)
            self.breath = None
        if self.child and not self.suppressed and message != self.requested:
            with suppress(BrokenPipeError):  # his display was unplugged: the surface's end of file stops him next
                self.child.stdin.write((message + "\n").encode())
            self.requested = message

    def show(self, pose):
        # A remount (new Deck, head, height or output) clears these. Light
        # can change on the same surface, so it is part of the key.
        key = pose, self.renderer.dimming
        if (not self.child or self.suppressed or self.lean or (self.contact and self.contact.gap)
                or (key in self.named and self.named[key] == self.requested)):
            return
        from actor import render
        sample = ("idle", 0, 0) if pose == "standing" else ("mapped", .65, 0)
        if key not in self.named:
            image = render(self.deck, self.height, pose, self.density,
                           renderer=self.renderer, sample=sample, look=self.look)
            self.named[key] = self.tiles.put(fit(image, self.tile_size), pose)
        self.rest_xy = None
        self.send_pose(self.named[key])

    def mount(self, point, plane):
        world = self.world
        ox, oy, _, _ = world.bounds
        w, h = world.canvas
        if self.contact and self.contact.gap and plane == "bottom":
            h = self.contact.gap
        x, y, _, _ = terrain.box(point, w, h, world.bounds if plane == "overlay" else None)
        x, y = round(x-ox), round(y-oy)
        if self.shelf():
            # The rig moves inside the tile when its padding reaches the bezel.
            y = max(0, y)
            plane = "overlay"
        scale = round(world.monitor["scale"]*120)
        output = world.monitor["name"]
        moving = plane != "bottom" or (self.contact and self.contact.gutter)
        anchor = None if moving else (x, y)
        if not moving and self.animation and self.animation.name == "kickturn":
            # A ride goes out and back on one floor. Send each tile's
            # margins to that surface instead of remounting it every frame.
            left, top, _, _ = terrain.box(self.animation.start.point, w, h)
            anchor = round(left-ox), round(top-oy)
        key = (output, anchor, w, h, scale,
               self.deck, self.height, self.level, self.look, plane)
        if key != self.key:
            self.unmount()
            self.key = key
            self.density = math.ceil(scale/120)
            self.tile_size = (w*scale+119)//120, (h*scale+119)//120
            lib = Path(os.getenv("HYPRBRO_LIB", Path.home() / ".local/lib/hyprbro"))
            executable = os.getenv("HYPRBRO_BRUDDY_SURFACE", str(lib / "bruddy/surface"))
            argv = [executable, output, f"tiles:{self.tiles.fd}", str(x), str(y), str(w), str(h), str(scale),
                    "30000" if self.level == "chill" else "60000"]
            if plane != "bottom":
                argv.append(plane)
            self.child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                                          pass_fds=(self.tiles.fd,))
            self.selector.register(self.child.stdout, selectors.EVENT_READ, "surface")
        return x, y

    def room_visible(self, point, cuts):
        # Never extend his permission to draw. A moving actor, occluder or
        # menu gets the plain tile immediately. Hobbies keep their scenery.
        c = self.contact
        return (c and c.point == point and not cuts and not self.quiet and self.idle_enabled
                and not self.peek and not self.renderer.failed)

    def set_furniture(self, point, cuts):
        stage, step = furnish.scene(self.stay.stage, self.stay.unpack, self.breath_step, self.stay.home)
        key = None
        if stage and self.room_visible(point, cuts):
            c = self.contact
            size = tuple(n*self.density for n in self.world.canvas)
            if self.stay.home is None:
                self.stay.home = self.homes.pick()
            key = (size, self.height, self.density, c.facing, self.look[1], bool(c.gutter), stage, step, self.stay.home)
        if self.furniture:
            if self.furniture[0] == key:
                return
            self.retired.append(f"terrain_{self.furniture[1]}")
            self.furniture = None
        if key:
            self.frame += 1
            name = self.tiles.put(fit(furnish.layer(*key), self.tile_size))
            self.furniture = key, int(name.removeprefix("terrain_"))

    def tile_message(self, *parts):
        scene = f"+{self.furniture[1]}\n" if self.furniture else ""
        return scene+" ".join(map(str, parts))

    def send_tile(self, name, x, y):
        self.send_pose(self.tile_message(name, x, y))

    def shelf(self):
        if self.animation:
            return self.animation.start.shelf or self.animation.end.shelf
        return self.contact and self.contact.shelf

    def draw(self, body, point, plane, facing, cache=None, sample=("mapped", .65, 0)):
        from actor import render
        if self.suppressed:
            return
        self.catch_up()
        x, y = self.mount(point, plane)
        motion, now = self.animation if not cache else None, time.monotonic()
        self.renderer.moving = motion and (*point, now, motion.began+motion.duration-now)
        offset = round(point[0] - (self.world.bounds[0]+x+self.world.canvas[0]/2), 2)
        masks = self.menu[0]+body.get("_behind", ())
        if self.contact and self.contact.ledge:
            masks += (self.contact.ledge,)
        shelf = self.shelf()
        if self.world.shell:
            tile = terrain.box(point, *self.world.canvas)
            masks += tuple(r for r in terrain.without_shelf(self.world.shell, shelf) if terrain.intersects(tile, r))
        # Keep one resting location warm through visits and gestures. A
        # different gaze, clipping edge or light needs its own set of tiles.
        ox, oy = self.world.bounds[:2]
        cuts = tuple((a-ox-x, b-oy-y, w, h) for a, b, w, h in masks)
        headroom = point[1]-oy if shelf else None
        signature = (cache, facing, offset, self.look, self.backdrop, cuts, self.renderer.dimming, headroom)
        if cache and (not self.cached_frame or self.cached_frame[0] != signature):
            if self.cached_frame:
                self.retired.extend(name for name, _ in self.cached_frame[1].values())
            self.chair_frames.clear()
            self.cached_frame = signature, {}
        frames = self.cached_frame[1] if cache else {}
        active = cache and self.can_breathe()
        # A bubble pauses the breath clock. Clear the prop but keep him on
        # the cushion through the reading hold and into any phone cue.
        still = (0, None)
        if (cache and not active and self.stay.stage == furnish.WINDOW and self.speech and self.speech.active
                and self.room_visible(point, cuts) and (self.camp_room() or self.clips.sitting)):
            still = ("cushion", 0, 0)
        # A home gets its little scene once. A command can end it between
        # breath ticks. Retire in drawing order to keep the last tiles live
        # through the surface's usual grace period.
        if self.chair_frames and not (active and self.stay.phrases and self.stay.phrases[0] in furnish.VIEW):
            for key in self.chair_frames:
                self.retired.append(self.cached_frame[1].pop(key)[0])
            self.chair_frames.clear()

        def tile_for(step):
            move = self.idle_move if step else None
            key = self.tile_key(step) if active else still
            if key in frames:
                return frames[key]
            self.frame += 1
            pose = body
            if isinstance(key[0], str):
                pose = camp_pose(body, key, self.look[1])
            elif key[0]:
                from figure.beats import idle_pose
                phase = key[0]/BREATH_FRAMES
                pose = dict(body, _breath=(phase, move == "shift"))
                if move and move != "shift":
                    pose["_idle"] = idle_pose(move, phase*12)
            image = render(self.deck, self.height, pose, self.density, facing=facing, offset_x=offset,
                           backdrop=self.backdrop, renderer=self.renderer, look=self.look, sample=sample,
                           headroom=headroom)
            if self.contact and self.contact.home in ("room", "column") and not self.renderer.failed:
                furnish.outline(image, self.density, self.height)
            if self.contact and self.contact.gap and plane == "bottom":
                image = edges.gap_frame(image, self.contact.gap, self.height, self.density)
            if "_margin" in body:
                # Even a wide Deck glow must fit the measured strip.
                w, h = self.world.canvas
                safe = body["_margin"]
                trim = (safe if facing > 0 else 0, 0, w-safe, h)
                pad = (h-self.height)//2
                edges.behind(image, (0, 0), self.density, [trim, (0, 0, w, pad), (0, h-pad, w, pad)])
            if masks:
                edges.behind(image, (ox+x, oy+y), self.density, masks)
            name = self.tiles.put(fit(image, self.tile_size))
            if not cache:
                self.retired.append(name)
            frames[key] = name, pose.get("_joints")
            if key[0] == "chair_view":
                self.chair_frames.append(key)
            return frames[key]

        self.rest_xy = (x, y) if cache else None
        name, self.clips.joints = tile_for(self.breath_step if active else 0)
        self.set_furniture(point, cuts)
        self.send_tile(name, x, y)
        # Leave a short grace period for a pending Wayland frame.
        while len(self.retired) > 4:
            self.tiles.release(self.retired.popleft())
        # Pre-render one tick ahead, without a burst of work on entry or
        # pointer movement. The next cycle needs no rendering at all.
        if active and 0 < self.breath_step < BREATH_FRAMES-1 and len(frames) > 1:
            tile_for(self.breath_step+1)
        from moves import held_base
        # What the next clip blends from: whole turns wrapped so a -360 ending hands off without a spin.
        self.last_picture = held_base(body), point, facing
        self.last_beat = body.get("_beat")

    @property
    def quiet(self):
        return self.motion_mode == "reduced" or self.level != "full-send" or self.sleeping or not self.events_allowed

    def can_breathe(self):
        return (self.surface_visible and not self.suppressed and not self.quiet and self.idle_enabled
                and self.contact and not self.animation and not self.peek and not self.menu[0]
                and not self.waiting_for_camp and not self.pending_world
                and (not self.lean or self.lean.reveal == 1)
                and self.action not in {"pickup", "held", "release", "wake", "grip"}
                and not (self.speech and self.speech.active))

    def rest(self):
        from moves import authored, pose, seat_offset, travel
        self.catch_up()
        contact = self.contact
        if not contact or self.suppressed:
            return
        if self.lean:
            self.lean.frame(self, time.monotonic())
            return
        self.board = self.board if contact.home else 0
        # Start counting only after arrival. Unmeasured corners, leaning,
        # shelves and the exposed strip below a window are never furnished.
        floor = contact.plane == "bottom" and not self.world.windows and not contact.gap
        if (self.stay.started is None and (self.camp_room() or floor) and self.idle_enabled
                and not self.quiet and not self.renderer.failed and not self.menu[0]):
            self.stay.started = time.monotonic()
        if contact.home:
            self.board = self.board if contact.home in wander.LINES else 0
            body, point, facing = wander.seat(contact, self.height, board=self.board)
            self.draw(body, point, contact.plane, facing, ("home",contact.home,self.board), ("mapped",0,1+body["_drop"]))
            return
        if contact.gap:
            body = pose("neutral")
            body.update(root_y=20, _beat=("peek_over", .8, {"reveal": 1}))
            if self.sleeping:
                body["eyes"] = "sleep"
            self.draw(body, contact.point, contact.plane, contact.facing, ("gap", self.sleeping))
            return
        if contact.ledge:
            self.draw(pose("neutral"), contact.point, contact.plane, contact.facing,
                      cache=("ledge",), sample=("idle", 0, 0))
            return
        if not self.quiet and self.clips.rest(self):
            return
        if contact.plane == "bottom" and not contact.camp:
            self.mount(contact.point, contact.plane)
            if self.action in ("wake", "pickup", "held", "release"):
                return
            if not self.world.windows and not self.quiet and self.idle_enabled:
                self.draw(pose("neutral"), contact.point, contact.plane, contact.facing,
                          cache=("standing",), sample=("idle", 0, 0))
                return
            focused = next((w for w in self.world.windows if w["id"] == self.world.snapshot.get("focus")), None)
            now = time.monotonic()
            if not self.sleeping and now-self.last_look >= 25:
                self.floor_pose = "standing"
                if focused:
                    x, _, w, _ = focused["box"]
                    self.floor_pose = "left" if x+w/2 < contact.x else "right"
                    if self.motion_mode == "reduced":
                        self.floor_pose = "eye_" + self.floor_pose
                self.last_look = now
            label = "sleep" if self.sleeping else self.floor_pose
            self.show(label)
            self.last_picture = pose("neutral"), contact.point, contact.facing
            return
        label = ("camp_sit" if contact.camp or (self.inside_mode != "edges" and contact.plane == "overlay")
                 else "seat" if self.seated else "neutral")
        point = contact.x, contact.y + (seat_offset(self.height) if self.seated and not contact.camp else 0)
        if self.sleeping and contact.camp and is_authored("doze"):
            label = "doze"
            body, point = travel(label, authored.load(label)["rest"], point, point, self.height)
        elif self.held_clip and not self.sleeping:
            label = self.held_clip
            clip = authored.load(label)
            body, point = travel(label, clip.get("rest", clip["duration"]), point, point, self.height,
                                 base=self.held_base)
        else:
            body = pose(label)
            if self.sleeping:
                body.update(eyes="sleep", fx_sleep=.82)
        if label == "camp_sit" and (self.stay.stage or (self.stay.unpack and self.breath_step >= 30)):
            body["_beat"] = "floor_sit", 1.5, {"variant": 1}
            label = "rug_sit"
        sample = ("mapped", .65, 0)
        if label == "seat":
            sample = ("sit", 1.84, seat_offset(self.height))
        elif label == "neutral":
            sample = ("idle", 0, 0)
        self.draw(body, point, contact.plane, contact.facing, (label, self.sleeping, id(self.held_base)), sample)

    def start(self, name, source, target, now, *, velocity_y=0, base=None, **options):
        from moves import desktop_travel, motion_length, pose, seat_offset, touchdown_time
        self.catch_up()
        self.board = 0
        self.camp.cancel()
        self.stay.interrupt()
        if self.animation and now < self.animation.began+self.animation.duration:
            self.cancel_events()
        if name == "phone":
            keys = tuple(phone_keys(self.stay.stage))
            entry = self.last_picture[0]
            if self.last_beat:
                entry = dict(entry, _beat=self.last_beat)
            self.animation = Motion(name, source, target, now, len(keys)/12, source.plane,
                                    entry=entry, clip=dict(keys=keys, sit=self.clips.sitting))
            self.action, self.deadline = "motion", now
            return
        if base is None and self.clips.start(self, Motion, name, source, target, now, velocity_y, options):
            return
        duration = motion_length(name, source.point, target.point, self.height)
        touchdown = touchdown_time(name)
        if name == "fall":
            fall_height = max(0, target.y-source.y)
            acceleration = 1400
            touchdown = max(.001, 2*fall_height/(velocity_y+math.sqrt(
                velocity_y**2+2*acceleration*fall_height))) if fall_height else .02
            duration = touchdown+.26
        # Keep the actor visible across the two layers until the landing frame.
        plane = "overlay" if name == "reach_ledge" or "overlay" in (source.plane, target.plane) else "top"
        if name in ("perch", "stand_up", "depart", "arrive", "open", "move", "camp_idle", "camp_return",
                    "camp_depart", "doze", "idle", "sack", *self.gestures()):
            plane = source.plane
        if base is not None:
            plane = source.plane    # an emote plays in place, on the surface he is already on
        entry = self.last_picture[0] if self.last_picture else pose("neutral")
        motion = Motion(name, source, target, now, duration, plane, entry=entry,
                        touchdown=touchdown, velocity_y=velocity_y, base=base)
        if name in {"close", "burn", "drop", "jump", "move"}:
            _, first = desktop_travel(name, 0, source.point, target.point, self.height)
            beginning = (source.x, source.y+seat_offset(self.height)) if name == "move" else source.point
            motion.correction = tuple(p-q for p, q in zip(beginning, first))
            motion.corrected_at = now
        self.animation = motion
        self.held_clip = None
        if base is None:
            self.held_base = None
        if name in {"close", "burn", "drop", "fall", "jump", "reach_ledge", "magic", "quiet_magic", "magic_exit", "camp_walk"}:
            self.contact = None
        self.action = "motion"
        self.deadline = now

    def emote(self, name, now, window=None):
        """Play an overlay emote (chuckle, nod, send_off, umbrella_open, ...) over the pose he holds, in place.

        window: a window id or box [x, y, w, h]; he turns toward its center first (send_off waves at it).
        Returns whether it started. He is never moved, rebuilt or put back in a rest pose by it: the clip
        blends in from, and out to, exactly the pose he holds."""
        from moves import RELEASES, held_base, is_overlay
        contact = self.contact
        if (not contact or self.animation or self.suppressed or self.sleeping or not self.last_picture
                or not is_overlay(name)):
            return False
        if self.held_clip and RELEASES.get(name) != self.held_clip:
            return False    # something is already held (the umbrella): only its own release plays over it
        box = window
        if isinstance(window, int):
            box = next((w["box"] for w in self.world.windows if w["id"] == window), None)
        end = contact
        if box:
            toward = 1 if box[0]+box[2]/2 > contact.x else -1
            end = replace(contact, facing=toward)
        base = self.held_base if self.held_clip else held_base(self.last_picture[0])
        self.start(name, contact, end, now, base=base)
        return True

    def act_room(self):
        """The same stationary stage for a requested act and one he announces himself."""
        c = self.contact
        return (c is not None and self.world is not None and not self.renderer.failed
                and not self.held_clip and not self.clips.ducked
                and (self.camp_room() or (c.plane == "bottom" and not self.world.windows and not c.gap)))

    def can_play(self, name, family=None, plan=None):
        """Whether this clip can start now, where he is. A speech row's Then must pass this or the row is skipped."""
        from moves import RELEASES, authored, is_overlay
        from figure.beats import ACTS
        contact = self.contact
        if (not contact or self.animation or self.suppressed or self.sleeping or not self.last_picture
                or not self.world or not self.events_allowed or self.turn or self.asked or self.peek or self.lean
                or self.menu[0] or self.waiting_for_camp or self.pending_world or contact.gap or contact.lean
                or self.action in {"pickup", "held", "release", "wake", "grip"}):
            return False
        if name == "climb_top":
            return isinstance(plan, climb.Plan) and climb.valid(self, plan)
        if name == "inspect":
            return isinstance(plan, climb.Inspection) and climb.valid(self, plan)
        if name in ACTS or name in SPOKEN_MOVES:
            if not self.can_act(name) or time.monotonic() < self.clips.busy_until:
                return False
            if family == "idle" and name == "stretch":
                # "Been sitting a while" is specific to the idle line. He
                # can still stretch on request or on waking from a nap.
                return self.sitting_since is not None and time.monotonic()-self.sitting_since >= SITTING_A_WHILE
            if name == "board_ride":
                return self.clips.lane_clear(self, 160*self.height/96)
            return True
        if not is_authored(name):
            return False
        if is_overlay(name):
            return not self.held_clip or RELEASES.get(name) == self.held_clip
        if self.quiet or self.held_clip or self.clips.ducked:
            return False    # the resting pose of a held clip is not something this slice can cut to
        clip = authored.load(name)
        # a clip that stays where he is: not a walk, and not a sit he is already doing
        return bool(contact.camp and "rest" in clip and not clip.get("steps") and name != "camp_sit")

    def can_act(self, name):
        return (self.on_ac and self.idle_enabled and not self.quiet and self.act_room()
                and (name != "phone_scroll" or self.camp_room() or self.clips.sitting)
                and (name != "look_up" or self.sky_clear())
                and (name != "magic_trick" or bool(self.look[6])))

    def sky_clear(self):
        c, world = self.contact, self.world
        seated = c.home in ("room", "column") or (not c.camp and c.plane == "bottom" and self.clips.sitting)
        return (seated and self.surface_visible and not self.board and not self.menu[0]
                and not self.stay.unpack and not self.stay.lounge and self.stay.stage < furnish.CHAIR
                and world.snapshot.get("speech_clear") is True and world.shell is not None
                and terrain.clear(c.point, world.canvas, world.bounds, world.shell))

    def play_then(self, name, now, plan=None):
        """Go into the emote a spoken line ends with. Reduced motion cuts to the resting pose: nothing to play."""
        from moves import is_overlay
        from figure.beats import ACTS
        if not self.can_play(name, plan=plan):
            return False
        if name in {"climb_top", "inspect"}:
            self.window_step(plan, name, now)
            return True
        if name in ACTS:
            if not self.perform(name, now):
                return False
        elif name == "look_up":
            self.start(name, self.contact, self.contact, now, sit=not self.contact.camp, tint=self.look[1])
        elif name == "phone_scroll":
            self.start(SPOKEN_MOVES[name], self.contact, self.contact, now)
        elif name in SPOKEN_MOVES:
            # Use the same get-up and floor clips as an unscripted hobby.
            if self.clips.sitting or self.contact.home in ("room", "column"):
                self.start("get_up", self.contact, self.contact, now)
            else:
                self.start(SPOKEN_MOVES[name], self.contact, self.contact, now)
        elif self.motion_mode == "reduced":
            return "cut"
        elif is_overlay(name):
            if not self.emote(name, now):
                return False
        else:
            self.start(name, self.contact, self.contact, now)
            self.animation.settle = SETTLE
            self.animation.duration += SETTLE
        if not self.animation:
            return False
        self.animation.then = name
        return True

    def window_step(self, plan, name, now):
        if self.seated:
            self.start("stand_up", self.contact, self.contact, now)
        elif name == "climb_top":
            self.start("reach_ledge", self.contact, plan.target, now)
        elif self.contact == plan.source:
            self.start("walk", self.contact, plan.target, now)
        else:
            self.start(SPOKEN_MOVES[name], plan.target, plan.target, now)
        self.animation.window_plan = plan
        self.animation.then = name

    @staticmethod
    def gestures():
        from moves import GESTURES
        return GESTURES

    def scene_motion(self, motion, now, *, entry=True):
        from moves import desktop_travel, ease, looks_back
        from actor import rig
        name = motion.name
        elapsed = min(motion.duration, max(0, now-motion.began))
        if motion.shelf_hop:
            from moves import shelf_hop
            return shelf_hop(motion, elapsed, self.height)
        if name == "edge_look":
            from moves import pose
            body = pose("neutral")
            body["_beat"] = name, elapsed, dict(reveal=elapsed/motion.duration, held=motion.entry["held"])
            return body, motion.start.point, motion.start.facing
        if motion.passage:
            return motion.passage.frame(motion, elapsed)
        if name == "phone":
            keys = motion.clip["keys"]
            key = keys[min(int(elapsed*12+1e-6), len(keys)-1)]
            return camp_pose(motion.entry, key), motion.start.point, motion.start.facing
        if motion.clip is not None:
            return self.clips.scene(self, motion, elapsed)
        if name == "fall":
            landing = motion.touchdown
            flight = min(elapsed, landing)
            ratio = flight/landing
            fall_distance = motion.end.y-motion.start.y
            curve = motion.velocity_y*flight + (fall_distance-motion.velocity_y*landing)*ratio*ratio
            body_time = .52*ratio + max(0, elapsed-landing)
            body, _ = desktop_travel(name, body_time, motion.start.point, motion.end.point, self.height)
            point = (motion.start.x+(motion.end.x-motion.start.x)*ratio, motion.start.y+curve)
        else:
            body, point = desktop_travel(name, elapsed, motion.start.point, motion.end.point, self.height,
                                         base=motion.base)
        if motion.settle and elapsed > motion.duration-motion.settle:
            # a resting clip ends on its own last frame, so ease from that into the camp sit he returns to
            from moves import pose
            weight = ease((elapsed-(motion.duration-motion.settle))/motion.settle)
            body = {k: v for k, v in body.items() if not k.startswith("_")}   # its plank and book leave here
            body = rig.blend(body, pose("camp_sit"), weight)
        if motion.corrected_at:
            remaining = motion.began + (motion.touchdown or motion.duration) - motion.corrected_at
            weight = 1-ease((now-motion.corrected_at)/max(.02, remaining))
            point = tuple(p + d*weight for p, d in zip(point, motion.correction))
        if motion.entry and entry and motion.base is None and name not in {"arrive", "perch", "stand_up", "camp_return", *self.gestures()}:
            opacity = body.get("opacity", 1)
            # The blend returns just rig channels. Keep the authored book,
            # plank, prop clock and dozing stance on the pose being drawn.
            body.update(rig.blend(motion.entry, body, ease(elapsed/.14)))
            body["opacity"] = opacity
        if name == "reach_ledge" and motion.start.window == motion.end.window:
            body["opacity"] = ease((elapsed-motion.touchdown)/.20)
        if name == "perch_look" and self.look_side > 0:
            body["gaze_x"] *= -1
        faced = motion.end.facing
        if name in {"board", "walk", "jump", "close", "burn", "fall", "magic", "camp_walk", "reach_ledge"} and motion.end.x != motion.start.x:
            faced = 1 if motion.end.x > motion.start.x else -1
        elif name == "open":
            faced = self.look_side
        elif name == "move":
            from moves import seat_offset
            point = motion.end.x, motion.end.y+seat_offset(self.height)
            faced = self.look_side
        if motion.base is not None and self.seated:
            # An overlay (a nod, a chuckle) plays where he sits, at his seat height.
            from moves import seat_offset
            point = point[0], point[1]+seat_offset(self.height)
        return body, point, -faced if looks_back(name, elapsed) else faced

    def show_motion(self, now):
        body, point, facing = self.scene_motion(self.animation, now)
        motion = self.animation
        name = motion.name
        t = min(motion.duration, max(0, now-motion.began))
        from figure import dismount
        if motion.left is None:
            joints = self.clips.joints
            holds = getattr(motion.passage, "holds", False)     # it goes with him, or he puts it away himself
            motion.left = (joints[:], self.last_picture[2], self.last_beat) if (
                motion.clip is None and not holds and self.last_picture and dismount.out(joints)) else ()
        if motion.left and t < dismount.WHISK and not self.quiet:
            held, way, beat = motion.left
            if "_drop" in body:
                # He sat on the line and now hangs his legs over it. Whatever he held starts out where it was.
                held = dismount.raised(held, body["_drop"]*96/self.height)
            if beat and beat[0] == "evening":
                from figure import evening
                body["_magic"] = evening.hide(held, t/dismount.WHISK, self.look[1], beat[1], way == facing)
            body["_whisk"] = held if way == facing else dismount.mirrored(held), t/dismount.WHISK
        sample = ("mapped", t, 0)
        if motion.shelf_hop:
            sample = ("mapped", t, body["_drop"])
        elif name == "wander":
            sample = ("mapped", t, 1+body.get("_drop",0))
        elif name in {"walk", "camp_walk"}:
            from moves import CAMP_WALK_LEAD
            if name == "walk" or CAMP_WALK_LEAD <= t <= motion.duration-.25:
                phase = abs(point[0]-motion.start.x)*96/(82*self.height)
                sample = ("walk", phase, 0)
        elif name in {"perch", "stand_up"}:
            u = t/motion.duration
            sample = ("sit", 1.84*(u if name == "perch" else 1-u), point[1]-motion.start.y)
        elif name in self.gestures() or (motion.base is not None and self.seated):
            from moves import seat_offset
            sample = ("sit", 1.84+t, seat_offset(self.height))
        elif name in {"idle", "board", "sack"}:
            sample = (name, t, 0)
        if motion.passage and "_beat" not in body:
            sample = ("walk", t, 0)
        self.draw(body, point, motion.plane, facing, sample=sample)
        if self.surface_visible and not self.suppressed and t > 0:
            if name == "look_up":
                # He must see it move, not just reach the seated pose.
                watched = motion.clip.get("dress", {}).get("watched")
                if watched and not self.renderer.failed:
                    x, yaw = motion.clip.setdefault("first_light", watched)
                    if abs(watched[0]-x) > 10 and abs(watched[1]-yaw) > .1:
                        motion.shown = True
            elif motion.then == "inspect" and name == "walk":
                distance = abs(point[0]-motion.start.x)
                if .2 < distance/abs(motion.end.x-motion.start.x) < .8:
                    motion.shown = True
            elif name == "window_study":
                if motion.clip.get("studying"):
                    motion.clip["seen"] = True
                if motion.clip.get("seen") and motion.clip.get("nodding") and not self.renderer.failed:
                    motion.shown = True
            elif name != "phone" or any(p["params"].get("_scroll") for p in body.get("_props", ())):
                motion.shown = True

    def retarget(self, end, now):
        """Keep the last displayed point when a moving landing shifts under him."""
        motion = self.animation
        if end == motion.end:
            return True
        _, before, _ = self.scene_motion(motion, now)
        candidate = replace(motion, end=end, correction=(0, 0), corrected_at=now)
        if motion.name != "reach_ledge" or now-motion.began < motion.touchdown:
            _, raw, _ = self.scene_motion(candidate, now, entry=False)
            candidate.correction = tuple(a-b for a, b in zip(before, raw))
        if motion.name not in {"magic", "quiet_magic", "magic_exit"} and not self.remaining_clear(candidate, now):
            return False
        self.animation = candidate
        return True

    def remaining_clear(self, motion, now):
        world = self.world
        if motion.shelf_hop:
            return world.shelf_path(motion.start, motion.end)
        if motion.name == "board":
            return world.route_ok("board", motion.start, motion.end, self.height)
        obstacles = world.obstacles(motion.start, motion.end)
        remaining = max(0, motion.began+motion.duration-now)
        return all(terrain.clear(self.scene_motion(motion, now+remaining*i/12, entry=False)[1],
                                 world.canvas, world.bounds, obstacles, clip=motion.plane == "overlay",
                                 shelf=motion.start.shelf or motion.end.shelf)
                   for i in range(13))

    def transfer(self, origin, target, now, *, hidden=False):
        """Stay visible where the app has a clear path or the display has a rim."""
        self.stay = furnish.Stay()
        self.board = 0
        self.cancel_events()
        self.after_stand = self.held_clip = self.held_base = None
        if not self.on_foot:
            self.start("quiet_magic" if target else "magic_exit", origin, target or origin, now)
            return
        if (target and not hidden and origin.window == target.window and origin.camp and target.camp and
                bool(target.ledge) != bool(origin.ledge)):
            if origin.ledge:
                self.clips.busy_until = now+5
            path = edges.Climb(origin, target, self.height)
            self.animation = Motion("climb", origin, target, now, path.duration, "overlay", passage=path)
            self.contact = self.action = None
            self.deadline = now
            return
        if target and not hidden and origin.camp and target.camp and target.walk_here and origin.window == target.window:
            if self.world.route_ok("camp_walk", origin, target, self.height):
                small = abs(target.x-origin.x) < self.height*.4
                step = "scoot" if self.clips.sitting else "sidestep"
                self.start(step if small else "camp_walk", origin, target, now)
                return
        bottom = self.world.bounds[1]+self.world.bounds[3]
        if (target and not hidden and origin.camp and target.camp and abs(origin.x-target.x) > self.height*6 and
                min(origin.y, target.y) > bottom-self.height*.55 and
                not any(terrain.intersects(rect, (min(origin.x, target.x), bottom-12, abs(origin.x-target.x), 12))
                        for rect in self.world.shell)):
            self.start("tuck", origin, target, now, via=((origin.x, bottom-4), (target.x, bottom-4)))
            return
        path = edges.Passage(origin, target, self.world, hidden=hidden)
        self.animation = Motion("passage", origin, target or origin, now, path.duration, "overlay", passage=path)
        self.contact = self.action = None
        self.deadline = now

    def recover(self, origin, now, *, continued_fall=False, velocity_y=0):
        """Find a reachable place after losing support; fold away only when necessary."""
        world = self.world
        # A newly covering window clips him before he sets off.
        same_app = origin.camp and any(p.camp and p.window == origin.window for p in world.rails)
        obstacles = world.obstacles(origin) if same_app else world.obstacles()
        if not terrain.clear(origin.point, world.canvas, world.bounds, obstacles, clip=origin.plane == "overlay",
                             shelf=origin.shelf):
            # A window over the floor or a ledge leaves no visible walk out.
            # Tuck directly onto the covering window, without a trip behind it.
            tile = terrain.box(origin.point, *world.canvas)
            cover = next((w for w in reversed(world.windows) if w["id"] != origin.window
                          and terrain.intersects(tile, w["box"])), None)
            rail = next((p for p in world.rails if cover and p.window == cover["id"]
                         and p.plane == "top" and not p.camp), None)
            if rail and not self.quiet and not origin.camp:
                self.start("tuck", origin, rail, now, via=(), quick=True, covered=True)
            elif self.on_foot:
                self.transfer(origin, world.rails[0] if world.rails else world.floor, now)
            else:
                self.cancel_events()
                self.unmount()
                self.enter(world, now, expand=not self.quiet)
            return
        closing = origin.window and not any(w["id"] == origin.window for w in world.windows)
        action = ("burn" if world.snapshot.get("burn") == origin.window else "close") if closing else "drop"
        floor = world.landing_floor(origin)
        rails = sorted(world.rails, key=lambda p: math.dist(p.point, origin.point))
        camp = next((point for point in rails if point.camp), None)
        if camp:
            self.transfer(origin, camp, now)
            return
        if not self.quiet:
            for target in [*rails, *([floor] if floor else [])]:
                if (is_authored("reach_ledge") and not continued_fall and
                        world.route_ok("reach_ledge", origin, target, self.height)):
                    self.start("reach_ledge", origin, target, now)
                    return
                move = "jump" if action == "drop" and target.y < origin.y else action
                falling = continued_fall and target.y > origin.y
                if target.y > origin.y:
                    target = world.beneath(target, origin.x)
                if world.route_ok("drop" if falling else move, origin, target, self.height):
                    if closing and self.on_foot and not continued_fall and target.y > origin.y:
                        self.start("plunge", origin, target, now, lost_support=True)
                    elif (self.on_foot and action != "burn" and target.y-origin.y > self.height and
                            abs(target.x-origin.x) < self.height/2):
                        self.start("plunge", origin, target, now, velocity_y=velocity_y)
                    else:
                        self.start("fall" if falling else move, origin, target, now, velocity_y=velocity_y)
                    return
        target = min([*rails, *([floor] if floor else [])],
                     default=None, key=lambda p: math.dist(p.point, origin.point))
        self.transfer(origin, target, now)

    def enter(self, world, now, *, expand=False):
        self.world = world
        self.ride_from = self.held_clip = self.held_base = None
        self.animation = self.last_picture = self.after_stand = self.pending_world = None
        self.seated, self.board = False, 0
        self.last_touchdown = 0
        self.contact = world.rails[0] if world.rails else world.floor
        if not self.quiet and self.idle_enabled and world.grip_room(self.contact) and is_authored("reach_ledge"):
            # Fold to the lip rather than crossing the page. Wait for the
            # opening to settle before taking hold.
            self.action, self.deadline = "grip", now+.85
        elif expand and self.contact:
            self.start("camp_return" if self.contact.camp else "arrive", self.contact, self.contact, now)
        else:
            self.prepare_rest(now, initial=True)

    def peek_frame(self, now):
        if self.peek.frame(self, now):
            return
        self.peek = None
        target = self.world.refresh(self.contact, self.world)
        if target:
            self.contact = target
            self.prepare_rest(now)
        else:
            _, point, facing = self.last_picture
            self.recover(terrain.Contact(0, *point, "overlay", facing), now)

    @staticmethod
    def ground(bounds, floor):
        if not floor:
            return None
        # The usual berth is flush right. Face into the room so the
        # board's swept lane is tested on the desktop, not past its edge.
        x = floor.x+floor.width/2
        return terrain.Contact(0, bounds[0]+x, bounds[1]+floor.y+floor.height-3, "bottom",
                               facing=-1 if x > bounds[2]/2 else 1)

    def follow(self, monitor, points, shell, bounds, snapshot, deck, cfg, level, floor=None, *,
               menu=((), None), on_ac=True):
        from actor import bounds as canvas_size
        now = time.monotonic()
        if self.turn:
            self.turn.follow((monitor, points, shell, bounds, snapshot, deck, cfg, level, floor),
                             dict(menu=menu, on_ac=on_ac), now)
            return
        if shell is None:
            self.stop()
            return
        was_idle = self.idle_enabled and not self.quiet
        power_changed = self.on_ac != on_ac
        self.on_ac = on_ac
        if power_changed:
            self.stay.interrupt()
            self.camp.cancel()
        self.deck, self.height, self.level = deck, int(cfg["height"]), level
        still = (not snapshot.get("animations", True) or (deck.get("_resolved") or {}).get("less_motion")
                 or (deck.get("animations") or {}).get("preset") == "calm")
        self.motion_mode = "reduced" if still else cfg["motion"]
        from figure import costume, stance
        from figure.heads import resolve
        bare = self.last_picture and not self.look[6]
        self.look = (cfg.get("body", "house"), resolve(cfg.get("head", "fire"), deck),
                     cfg.get("more_skater") == "on", cfg.get("build", 50), self.motion_mode == "reduced",
                     costume.resolve(cfg.get("costume", "match"), deck), costume.hat(cfg.get("hat"), deck),
                     stance.goofy(deck))   # he rides the way the pointer does. Nobody is told.
        if bare and self.look[6]:
            self.asked = "magic_trick", now+20      # someone gave him a top hat, or his Deck did, so he tries it out
        self.idle_enabled = cfg["idle_moments"] == "on"
        if self.sleeping and self.idle_enabled:
            self.sleeping = self.doze_pending = False
        amount = cfg.get("wandering","little")
        if amount != self.wandering or power_changed:
            self.next_trip = None
        self.wandering = amount
        self.inside_mode = cfg.get("interactivity", "edges")
        self.on_foot = cfg.get("getting_around") != "quick" and not self.quiet
        ground = self.ground(bounds, floor)
        if ground and points and points[0].gap:
            points = []
        if not points and not ground and not menu[0] and any(w.get("fullscreen") for w in snapshot.get("windows", [])):
            self.stop()
            return
        previous = self.world
        world = terrain.World(monitor, points, shell, bounds, snapshot, canvas_size(self.height), ground)
        world.observe(previous, now)
        self.menu = menu
        if self.animation and self.animation.window_plan:
            self.world = world
            plan = self.animation.window_plan
            if not climb.valid(self, plan, plan.source):
                self.cancel_window_move(now)
            return
        if isinstance(self.peek, holes.Visit):
            # He stands on nothing of an app's, so a new focus or a changed page is no reason to leave.
            if previous and previous.monitor["id"] == monitor["id"]:
                self.peek.see(world, now)
                if menu[0]:
                    self.peek.leave("now", now)
                self.world = world
                self.peek_frame(now)
                return
            self.peek = None
        target = points[0] if points else None
        active = self.animation.end if self.animation else self.contact
        if previous and active and active.camp and not active.gap and not menu[0]:
            # A new owner or a vanished contact revokes the old tile before
            # routing. Never draw the first half of a trip on lost support.
            if (not target or not target.camp or target.window != active.window
                    or previous.monitor["id"] != monitor["id"]
                    or (target.home != active.home and "column" in (active.home, target.home))
                    or (target.home == "column" and target.route == "hide" and target.point != active.point)):
                self.stop()
                previous = None
        if self.stay.started is not None:
            same_floor = (not target and ground and ground == self.contact and not world.windows
                          and previous and previous.monitor["id"] == monitor["id"])
            if self.quiet or not self.idle_enabled or not (same_floor or world.same_camp(self.contact, target, previous)):
                self.stay = furnish.Stay()
        if (self.lean or (self.contact and self.contact.gap) or
                (target and (target.lean or (target.gap and not menu[0])))):
            # Never cross an unmeasured part of the app on the way in or out.
            if not self.lean and not (self.contact and self.contact.gap):
                self.cancel_events()
                self.clips.reset()
            if target and target.lean:
                if not self.lean or previous.bounds != bounds or self.contact.window != target.window:
                    self.lean = edges.Lean(now)
                elif self.contact.lean != target.lean or self.contact.point != target.point:
                    self.idle_move = None  # give the pointer his full attention
            else:
                self.lean = None
            self.peek = None
            self.waiting_for_camp = False
            self.enter(world, now, expand=bool(points and points[0].camp and not self.quiet))
            return
        if previous and previous.snapshot.get("focus") == snapshot.get("focus") and previous.monitor["id"] == monitor["id"]:
            if menu[0] and self.last_picture and not self.peek:
                # Catch him at the point on screen, including an interrupted crossing.
                tile = terrain.box(self.last_picture[1], *world.canvas)
                cover = next((r for r in menu[0] if terrain.intersects(tile, r)), None)
                if cover:
                    self.cancel_events()
                    self.animation = self.after_stand = self.action = None
                    self.board = 0
                    self.peek = edges.Peek(cover, self.last_picture, now)
                elif self.contact and self.contact.camp:
                    return
            if self.peek:
                self.world = world
                self.peek_frame(now)
                return
        else:
            self.peek = None
        if target and target.home and not menu[0]:
            self.world = world
            self.waiting_for_camp = False
            active = self.animation.end if self.animation else self.contact
            if (active == target and self.animation and getattr(self.animation.passage, "name", "") == "evening"
                    and not snapshot.get("speech_clear", True)):
                # Somebody else can see this screen now.
                self.animation = Motion("wander", target, target, now, wander.Settle.duration, "overlay",
                                        passage=wander.Settle(self.height))
                self.deadline = now
            if (self.animation and self.animation.then and not self.quiet
                    and world.same_camp(active, target, previous)):
                # A fresh measurement of his seat is not a new trip. Keep
                # the act's clock even with Getting around set to Quick.
                self.contact = self.animation.start = self.animation.end = target
                return
            if active == target and self.animation and not self.quiet and self.on_foot and self.idle_enabled:
                if (target.home != "column" or self.animation.passage is None
                        or self.animation.passage.name != "float"
                        or world.column_route(self.animation.start, target)):
                    return
                # A shell layer cut across the route after departure.
                self.unmount()
                active = None
            self.cancel_events()
            self.animation = self.after_stand = self.pending_world = self.held_clip = self.action = None
            self.contact = target
            if (self.quiet or not self.on_foot or not self.idle_enabled
                    or world.same_camp(active, target, previous)):
                self.board = self.board if world.same_camp(active, target, previous) else 0
                self.prepare_rest(now)
                return
            if target.home == "column" and active and not world.column_route(active, target):
                active = None
            self.camp.cancel()
            board, self.board = self.board, 0
            move = wander.choose(active, target, self.height, self.last_trip, board)
            if move not in ("hide", "ride", "fold"):
                self.last_trip = move
            trip = wander.Trip(active, target, self.height, move, board if active else 0)
            self.animation = Motion("wander",active or target,target,now,trip.duration,"overlay",passage=trip)
            self.deadline = now
            return
        camp = next((point for point in points if point.camp), None)
        if self.waiting_for_camp and self.on_foot and self.last_picture and (points or ground):
            self.world = world
            self.waiting_for_camp = False
            _, point, facing = self.last_picture
            self.transfer(terrain.Contact(0, *point, "overlay", facing), points[0] if points else ground, now, hidden=True)
            return
        if self.waiting_for_camp and not camp and (points or ground):
            self.waiting_for_camp = False
        if self.waiting_for_camp:
            self.world = world
            if camp and now+1e-7 >= self.camp_ready_at:
                self.waiting_for_camp = False
                self.contact = camp
                self.start("camp_return", camp, camp, now)
            return
        if previous is None or previous.monitor["id"] != monitor["id"]:
            if previous and self.last_picture and not self.suppressed:
                if self.pending_world is None:
                    _, point, facing = self.last_picture
                    source = terrain.Contact(0, *point, self.key[-1], facing)
                    self.start("depart", source, source, now)
                self.pending_world = world
            else:
                self.enter(world, now)
            return
        self.world = world
        if self.pending_world:
            self.cancel_events()
            self.pending_world = self.animation = self.action = self.deadline = None
            self.prepare_rest(now)
            return
        existing = world.refresh(self.contact, previous)
        if (existing and (power_changed or was_idle != (self.idle_enabled and not self.quiet))
                and not self.animation and self.action not in {"pickup", "held", "release", "wake"}):
            self.contact = existing
            self.prepare_rest(now, initial=not self.clips.sitting)
            return
        if self.action == "grip" and existing:
            self.contact = existing
            if world.grip_room(existing) and not self.quiet and self.idle_enabled:
                self.deadline = world.still_since[existing.window]+.85
            else:
                self.prepare_rest(now)
            return
        if self.after_stand:
            action, destination = self.after_stand
            moved = world.refresh(destination, previous)
            self.after_stand = (action, moved) if moved else None
        source_support = self.contact
        continued_fall = now-self.last_touchdown < 2
        velocity_y = 0
        replan_point = None
        if self.animation:
            motion = self.animation
            source_support = motion.end if motion.landed else motion.start
            action = motion.name
            if action == "surf" and existing and not self.quiet:
                motion.passage.push(existing.x-self.contact.x, now)
                motion.start = motion.end = self.contact = existing
                return
            if motion.passage or action == "tuck":
                target = world.refresh(motion.end, previous)
                if action == "tuck" and motion.clip.get("covered") and target:
                    # Opening animations change the rectangle every frame. Keep
                    # the original fold clock while the upper corner moves.
                    motion.end = target
                    distance = math.dist(motion.start.point, target.point)
                    motion.clip.update(path=[(motion.start.point, target.point, distance)], distance=distance)
                    return
                withdrawing = motion.name == "passage" and not motion.passage.into
                if withdrawing:
                    if not (points or ground):
                        return
                elif target == motion.end and world.windows == previous.windows and world.shell == previous.shell:
                    return
                hidden = motion.name == "passage" and motion.passage.hidden(now-motion.began)
                if self.last_picture:
                    _, point, facing = self.last_picture
                    support = motion.end if action == "climb" and motion.end.ledge else motion.start
                    origin = replace(support, x=point[0], y=point[1], facing=facing)
                    self.transfer(origin, target or (points[0] if points else ground), now, hidden=hidden)
                    return
            stationary = {*self.clips.stationary, "edge_look", "perch", "stand_up", "arrive", "open", "move", "camp_idle", "camp_return",
                          "camp_depart", "doze", "idle", "sack", "phone", *self.gestures()}
            if motion.landed and existing:
                self.contact = motion.end = existing
                return
            if motion.landed and not existing:
                continued_fall = True
            elif action in stationary and existing and not motion.shelf_hop:
                dx, dy = existing.x-self.contact.x, existing.y-self.contact.y
                if action == "move" and (dx or dy):
                    # Hold the balance pose until the ledge stops moving.
                    motion.began = max(motion.began, now-.22)
                motion.start = replace(motion.start, x=motion.start.x+dx, y=motion.start.y+dy,
                                       inset=existing.inset, shelf=existing.shelf)
                motion.end = replace(motion.end, x=motion.end.x+dx, y=motion.end.y+dy,
                                     inset=existing.inset, shelf=existing.shelf)
                self.contact = existing
                if action == "doze" or not self.quiet:
                    return
            elif action not in stationary or motion.shelf_hop:
                end = world.refresh(motion.end, previous)
                if end and action in {"close", "burn", "drop", "fall"} and end.y > motion.start.y:
                    end = world.beneath(end, motion.start.x)
                if end and self.retarget(end, now) and (
                    action in {"magic", "quiet_magic", "magic_exit"} or self.remaining_clear(self.animation, now)):
                    self.contact = existing or self.contact
                    return
                if action in {"close", "burn", "drop", "fall", "plunge"}:
                    _, first, _ = self.scene_motion(motion, now-.01)
                    _, last, _ = self.scene_motion(motion, now)
                    continued_fall = True
                    velocity_y = max(0, (last[1]-first[1])/.01)
                    if velocity_y > 0:
                        replan_point = last
            # The route disappeared. Replan from the last point actually shown.
            self.cancel_events()
            self.animation = self.after_stand = self.deadline = self.action = None
            if existing and self.quiet:
                self.contact = existing
                self.rest()
                return
        elif existing:
            # A drag can arrive as dozens of tiny deltas. React once to the
            # distance covered in a short beat, never to stationary refreshes.
            if (not self.ride_from or now-self.ride_from[0] > .25 or
                    self.ride_from[1].window != existing.window):
                self.ride_from = now, self.contact
            start = self.ride_from[1]
            self.contact = existing
            if self.idle_enabled and not self.quiet and now-self.last_reaction > 6 and self.action not in {
                "pickup", "held", "release", "shoe",
            }:
                seen = {w["id"] for w in previous.windows}
                opened = next((w for w in world.windows if w["id"] not in seen), None)
                if self.seated and math.dist(existing.point, start.point) > 12:
                    self.look_side = 1 if existing.x >= start.x else -1
                    self.last_reaction = now
                    if self.on_foot and not existing.shelf and not self.renderer.failed and secrets.randbelow(2):
                        self.surf(existing, start, now)
                    else:
                        self.start("move", existing, existing, now)
                    return
                if opened and not (self.speech and self.speech.active):
                    x, _, w, _ = opened["box"]
                    self.look_side = 1 if x+w/2 > existing.x else -1
                    self.last_reaction = now
                    self.start("perch_look" if self.seated else "open", existing, existing, now)
                    return
            self.rest()
            return
        if self.last_picture:
            _, point, facing = self.last_picture
            point = replan_point or point
            support = source_support or terrain.Contact(0, *point, self.key[-1], facing)
            source = replace(support, x=point[0], y=point[1], facing=facing)
            self.seated = False
            self.recover(source, now, continued_fall=continued_fall, velocity_y=velocity_y)
        elif points or ground:
            self.contact = points[0] if points else ground
            self.prepare_rest(now, initial=True)
        else:
            self.stop()

    def prepare_rest(self, now, *, initial=False):
        self.animation = self.deadline = self.action = None
        if not self.contact:
            self.stop()
            return
        if self.lean or self.contact.gap or self.contact.home:
            self.rest()
            return
        if self.contact.ledge:
            self.rest()
            self.consider_edge(now)
            return
        if (initial and self.contact.plane == "bottom" and not self.world.windows
                and not self.quiet and self.idle_enabled):
            self.rest()
            if self.on_ac:
                self.action, self.deadline = "sit", now+14
            return
        if self.clips.prepare(self, now):
            if not self.animation and self.contact.camp:
                self.consider_edge(now)
            return
        if self.doze_pending:
            self.doze_pending = False
            if is_authored("doze") and self.contact.camp and self.motion_mode != "reduced" and self.level != "chill":
                self.start("doze", self.contact, self.contact, now)
                return
        self.rest()
        if self.quiet or not self.idle_enabled or not self.on_ac:
            return
        if self.held_clip == "reach_ledge":
            self.action, self.deadline = "perch_after_reach", now+1.3
            return
        if self.camp_room():
            # A solo window has no adjacent edge to inspect. The routine
            # already includes the old ponder on its ordinary breath clock.
            if self.on_foot and len(self.world.windows) > 1:
                self.consider_edge(now)
            return
        if self.contact.camp or (self.inside_mode != "edges" and self.contact.plane == "overlay"):
            self.action, self.deadline = "camp_idle", now+38+secrets.randbelow(36)
        elif self.contact.plane == "top" and not self.seated:
            self.start("perch", self.contact, self.contact, now)
        elif self.contact.plane == "overlay" and initial:
            self.action, self.deadline = "explore_edge", now+1.2
        elif self.seated:
            self.action, self.deadline = "gesture", now+11
        else:
            self.action, self.deadline = "visit", now+19

    def consider_edge(self, now):
        if self.idle_enabled and self.on_ac and not self.quiet and self.on_foot:
            when = now+45+secrets.randbelow(61)
            if self.deadline is None or when < self.deadline:
                self.action, self.deadline = "inspect", when

    def inspect_edge(self, now):
        contact = self.contact
        if not contact or not self.on_ac or self.quiet or not self.idle_enabled or not self.on_foot:
            return
        if self.menu[0] or self.peek or self.camp.current or (self.speech and self.speech.active):
            self.consider_edge(now)
            return
        route = None if contact.ledge else edges.beside(contact, self.world, self.height)
        if route:
            self.animation = Motion("edge_peek", contact, contact, now, route.duration, "overlay", passage=route)
        elif contact.ledge or contact.plane == "top":
            self.catch_up(now)
            self.animation = Motion("edge_look", contact, contact, now, 1.8, contact.plane, entry={"held": self.clips.joints})
        else:
            self.look_side = -contact.facing
            self.start("notice", contact, contact, now, size="small", side=-1)
            return
        self.action, self.deadline = "motion", now

    def hear_places(self, places, now):
        """peaceout keeps these places open. He makes up his mind about each of them once."""
        if isinstance(self.peek, holes.Visit):
            self.peek.told(places, now)
        if not places:
            self.hole = None
            self.holes_seen.clear()
        for place in places:
            if place["place"] not in self.holes_seen and not self.hole:
                self.holes_seen.add(place["place"])
                first, last = holes.LOOK
                self.hole = place, max(now, place["since"]+first+(last-first)*secrets.randbelow(100)/100), secrets.randbelow(holes.GOES[1])

    def look_into_hole(self, now):
        place, _, luck = self.hole
        self.hole = None
        if (not self.contact or not self.world or not self.last_picture or not self.clips.joints or self.quiet
                or self.suppressed or not self.surface_visible or not self.idle_enabled or not self.on_ac or not self.on_foot
                or self.renderer.failed or luck > holes.GOES[0] or not holes.waiting(place, self.world, now)):
            return
        if (self.animation or self.peek or self.lean or self.menu[0] or self.waiting_for_camp or self.pending_world
                or self.held_clip or self.camp.current or self.stay.unpack or self.stay.lounge or self.contact.gap
                or self.contact.ledge or (self.speech and self.speech.active)
                or self.action in {"pickup", "held", "release", "wake", "grip"}):
            if place["until"]-now > holes.ROOM:
                self.hole = place, now+1.3, luck  # he has something better to do
            return
        spot = holes.pick(place, self.world, self.height) if (
            luck < holes.GOES[0] and now >= self.next_hole and place["until"]-now > holes.ROOM) else None
        self.catch_up(now)
        if not spot:
            x, _, w, _ = place["box"]
            side = (1 if x+w/2 > self.contact.x else -1)*self.contact.facing
            self.start("notice", self.contact, self.contact, now, size="big", side=side)
            return
        self.next_hole = now+holes.REST
        self.cancel_events()
        self.camp.cancel()
        self.stay.interrupt()
        self.board = 0
        self.peek, self.action, self.deadline = holes.Visit(self, place, spot, now), None, now

    def request_move(self, action, now):
        """A direct invitation can replace an idle gesture, never a safety response."""
        from figure.beats import ACTS
        if action in ACTS:
            # He gets to these as soon as he is free, wherever he lives.
            self.asked = action, now+20
            if self.speech and self.speech.active:
                self.speech.clear("asked")
            return self.answer(now)
        if (not isinstance(action, str) or not self.contact or not self.last_picture
                or self.quiet or self.suppressed or self.peek or self.menu[0]
                or self.held_clip or self.contact.camp or self.contact.gap
                or self.action in {"pickup", "held", "release", "wake", "grip"}):
            return False
        key = action.lower().replace(" ", "").replace("-", "").replace("_", "")
        name = {"hackysack": "sack", "sack": "sack", "longboard": "board",
                "board": "board", "nod": "nod"}.get(key)
        if not name:
            return False
        motion = self.animation
        if motion and isinstance(motion.window_plan, climb.Inspection):
            self.cancel_window_move(now)
            if not self.contact or not self.last_picture:
                return False
            motion = self.animation
        if motion and motion.shelf_hop:
            return False
        if motion and motion.name not in {*self.gestures(), "move", "notice", "idle", "perch"}:
            # The bag has already rolled to a stop. A new trick can take over
            # during the look down, without another sit and stand in between.
            if motion.name != "sack" or now-motion.began < 4.5:
                return False
        if name == "nod":
            if motion:
                self.cancel_events()
                self.animation = None
            started = self.emote(name, now)
        elif self.renderer.failed or self.contact.plane != "top":
            return False
        else:
            started = self.rail_hobby(name, now, requested=True)
        if started and self.speech and self.speech.active:
            self.speech.clear("asked")
        return started

    def play_on_rail(self, now):
        """An occasional hobby on a clear window top, away from the active app interior."""
        if self.contact.plane != "top" or self.renderer.failed:
            return False
        name = ("idle", "board", "sack")[self.pastime % 3]
        self.pastime += 1
        return self.rail_hobby(name, now)

    def answer(self, now):
        """Do what he was asked, the moment he can."""
        name, until = self.asked
        if now >= until:
            self.asked = None
            return False
        motion = self.animation
        if (not self.contact or not self.last_picture or self.quiet or self.suppressed or self.peek or self.lean
                or self.menu[0] or self.waiting_for_camp or self.pending_world
                or self.action in {"pickup", "held", "release", "wake", "grip"}
                or (self.speech and self.speech.active)
                or (motion and motion.name not in {*self.gestures(), "look_up"}) or not self.perform(name, now)):
            return False
        self.asked = None
        return True

    def perform(self, name, now):
        """Stretches, yoga, push-ups and magic, where he is. A window top needs headroom."""
        c = self.contact
        if self.renderer.failed or self.held_clip or self.clips.ducked:
            return False
        if c.plane == "top":
            return self.rail_hobby(name, now, requested=True)
        if not self.act_room():
            return False
        if self.camp.current and self.camp.current[1] != "away" or self.stay.unpack or self.stay.lounge:
            # Asked in the middle of something. He puts it away first.
            self.stay.interrupt()
            self.camp.cancel()
            self.rest()
        self.start(name, c, c, now)
        return True

    def own_act(self, now):
        """Now and then between other things, with empty hands and only on power."""
        if self.board:
            return self.wind_down(now)
        if (not self.on_ac or self.lean or self.stay.unpack or self.stay.lounge or now < self.clips.busy_until
                or (self.camp.current and (self.camp.current[1] != "away" or self.camp.leave != "sit"))
                or not self.clips.repertoire.due(now, self.contact.point)):
            return False
        return self.perform(self.clips.repertoire.pick(self.look[6], now), now)

    def wind_down(self, now):
        """He has been sitting on his board for a while. Once each time he considers it, and nearly always he doesn't."""
        if now < self.evening_at:
            return False
        self.evening_at = math.inf
        today = int(time.time()//86400)
        if (not self.on_ac or not self.days or not self.alone or self.renderer.failed or (self.speech and self.speech.active)
                or not self.days.due(today) or not self.alone() or not self.days.had(today)):
            return False
        self.catch_up(now)
        passage = wander.Evening(self.board, self.look[1])
        self.animation = Motion("wander", self.contact, self.contact, now, passage.duration, "overlay", passage=passage)
        self.board = 0
        self.action, self.deadline = "motion", now
        return True

    def surf(self, contact, start, now):
        """Somebody is dragging the window he sits on."""
        from figure import dismount
        from moves import seat_offset
        self.catch_up(now)
        self.cancel_events()
        # He gets up from his seat, so everything he starts from is that much lower.
        held = dismount.raised(self.clips.joints, -seat_offset(self.height)*96/self.height) if self.clips.joints else None
        ride = wander.Surf(held, self.height, now)
        ride.push(contact.x-start.x, now)
        self.after_stand = None
        self.animation = Motion("surf", contact, contact, now, 3600., contact.plane, passage=ride)
        self.action, self.deadline = "motion", now

    def rail_hobby(self, name, now, *, requested=False):
        from figure.rail import LEDGE
        source = self.contact
        target = source
        length = 0
        if name == "board":
            if not requested and (not self.clips.can_play(self, now) or self.clips.next_ride is None
                                  or now < self.clips.next_ride):
                return False
            length = LEDGE*self.height/96
        if source.shelf and not source.inset:
            trip = self.world.shelf_trick(source, length, self.height)
            if not trip:
                return False
            source, target = trip
        elif name == "board":
            target = replace(source, x=source.x+source.facing*length)
            if not self.world.route_ok(name, source, target, self.height):
                return False
        if name == "board":
            self.clips.next_ride, self.clips.played = now+86400, now
        if source != self.contact or self.seated or (self.animation and self.animation.name == "perch"):
            self.after_stand = name, target
            self.start("stand_up", self.contact, source, now)
        else:
            self.start(name, source, target, now)
        return True

    def explore(self, now):
        if self.contact.plane == "overlay":
            corner = min(self.world.rails, key=lambda p: abs(p.x-self.contact.x), default=None)
            if corner and abs(corner.x-self.contact.x) > 4:
                dx = min(self.height, abs(corner.x-self.contact.x))
                step = replace(corner, x=self.contact.x+math.copysign(dx, corner.x-self.contact.x))
                if self.world.route_ok("walk", self.contact, step, self.height):
                    self.start("walk", self.contact, step, now)
                return
            return
        # Choosing to visit happens on his own timer, independent of focus and geometry updates.
        origin = self.contact
        distant_rail = None
        routes = ("reach_ledge", "jump") if is_authored("reach_ledge") else ("jump",)
        for target in sorted(self.world.rails, key=lambda rail: math.dist(origin.point, rail.point)):
            if target.window == self.contact.window or now-self.world.still_since.get(target.window, 0) < 1:
                continue
            if distant_rail is None and target.plane == "top" and target.y < origin.y-1.55*self.height:
                distant_rail = target
            for action in routes:
                if self.world.route_ok(action, origin, target, self.height):
                    if self.seated:
                        self.after_stand = action, target
                        self.start("stand_up", origin, origin, now)
                    else:
                        self.start(action, origin, target, now)
                    return
        if distant_rail:
            self.transfer(origin, distant_rail, now)

    def surface_event(self):
        line = self.child.stdout.readline().strip()
        if line == b"drawn" and self.arrival:
            started, loaded, placed = self.arrival
            self.arrival = None
            now = time.monotonic()
            if now-started >= 1 or os.getenv("HYPRBRO_BRUDDY_DEBUG") == "1":
                # No window or screen details. Renderer startup can overlap the imports.
                opened = self.renderer.opened
                gl = opened[1]-opened[0] if opened and opened[0] >= started else 0
                print(f"{DESKTOP_PET} first frame: start={started:.3f} loaded={loaded:.3f} "
                      f"placement={placed:.3f} graphics={gl:.3f}s hat={self.renderer.hat} "
                      f"drawn={now:.3f} total={now-started:.3f}s", file=sys.stderr)
        if line == b"sleep":
            self.idle_since = time.monotonic()
        elif line in (b"wake", b"hidden", b"visible"):
            self.idle_since = None
        if not line:
            self.stop()
        elif line == b"hidden":
            self.known_windows = None
            if self.speech:
                self.speech.clear("hidden")
            self.cancel_events()
            self.turn = None
            self.surface_visible = False
            self.breath_at = self.breath = None
            self.suppressed = True
            self.camp.cancel()
            self.stay = furnish.Stay()
            self.peek = None
            self.requested = self.action = self.deadline = self.animation = self.after_stand = None
        elif line == b"visible":
            self.surface_visible = True
            if self.suppressed:
                self.suppressed = False
                if self.contact:
                    self.prepare_rest(time.monotonic(), initial=not self.clips.sitting)
        elif line == b"sleep":
            if self.idle_enabled and self.speech and self.speech.desktop_guard:
                # Input idle is exactly when he talks on the desktop.
                # Lock and display power use the separate hidden event.
                return
            if self.speech:
                self.speech.clear("sleep")
            # The input idle notifier also fires while someone is watching
            # the desktop. Lock and DPMS have a separate hidden event.
            if self.idle_enabled:
                return
            self.cancel_events()
            self.sleeping = True
            self.after_stand = None
            self.doze_pending = bool(self.contact and self.contact.camp)
            if not self.animation and not self.peek:
                self.prepare_rest(time.monotonic())
        elif line == b"wake" and not self.suppressed and (self.sleeping or self.dozed_at is not None):
            if self.dozed_at is not None and self.speech:
                self.speech.doze_woke(time.monotonic())
            self.dozed_at = None
            self.sleeping = False
            self.doze_pending = False
            self.action, self.deadline = "wake", time.monotonic()+3

    def motion_events(self, motion, now):
        if not (self.events or self.foley):
            return
        elapsed = now-motion.began
        previous, motion.event_elapsed = motion.event_elapsed, elapsed
        if not self.events_allowed or self.suppressed or self.sleeping:
            return
        from foley import deliver
        from moves import event_cues
        cues = event_cues(motion.name, motion.start.point, motion.end.point, self.height, motion.touchdown)
        for cue in sorted(cues, key=lambda cue: cue.at):
            name = cue.name
            earliest = previous if name in STOP_CUES else max(previous, elapsed-MAX_AGE)
            if not earliest < cue.at <= min(elapsed, motion.duration):
                continue
            contact = motion.start if name in {"jump", "magic_move_start", "effect_reaction"} else motion.end
            surface = ("air" if contact.camp or name.startswith("magic_move_") else
                       "window" if contact.window else "bar" if contact.plane == "top" else "floor")
            if self.events:
                data = dict(cue.data)
                if name in {"land", "bounce"}:
                    impact = (min(1, (motion.velocity_y+1400*cue.at)/600)
                              if motion.name == "fall" else .45)
                    data.setdefault("impact", impact)
                when = motion.began+cue.at
                point = contact.point
                if name not in {"land", "catch", "mantle", "sit", "stand",
                                "magic_move_start", "magic_move_end"}:
                    _, point, _ = self.scene_motion(motion, when)
                ox, oy, _, _ = self.world.bounds
                self.events.emit(name, when, surface=surface, output=self.world.monitor["id"],
                                 window=contact.window or None, x=round(point[0]-ox, 2),
                                 y=round(point[1]-oy, 2), **data)
                self.events_active = True
            if self.foley:
                deliver(self.foley, name, surface, cue.data)

    def tile_key(self, step):
        if self.stay.lounge:
            return self.stay.lounge_frame(step)
        if self.stay.unpack:
            return furnish.frame(self.stay.stage+1, step or 36, self.stay.unpack, self.stay.home)
        if self.stay.stage == furnish.WINDOW and self.camp_room():
            return furnish.chair_frame(self.camp, step)
        if self.camp.current:
            if self.stay.stage >= furnish.CHAIR and self.camp.current[0] == "phone":
                return furnish.phone_frame(self.camp, step or 36)
            return self.camp.tile(step) or (0, None)
        # In a quiet camp breath he moves just a few pixels. Reuse each
        # drawing for three ticks. Keep full timing for gestures and travel.
        if not self.idle_move and self.camp_room():
            step = step//3*3
        return step, self.idle_move if step else None

    def camp_room(self):
        c = self.contact
        return (c and c.camp and c.home in ("", "room", "column") and not (c.ledge or c.gap or c.lean)
                and not self.held_clip and not self.renderer.failed)

    def choose_idle(self, now):
        # Only borrow an uninterrupted breath. No extra wakeups or travel.
        if self.next_idle is None:
            self.next_idle = now+8+secrets.randbelow(9)
        if (now < self.clips.busy_until or self.contact.gap or self.held_clip
                or (self.deadline and self.deadline < now+3.5)):
            return None
        if now < self.next_idle:
            if self.breath_cycle == 2 and not self.lean and not self.seated and not self.clips.sitting:
                return "shift"
            return None
        self.next_idle = now+8+secrets.randbelow(9)
        moves = ("lookout", "stretch", "nod")
        self.last_idle = secrets.choice([move for move in moves if move != self.last_idle])
        return self.last_idle

    def floor_hobby(self, now):
        # Stay on the clear desktop. Never play through a sampled app margin.
        if (not self.on_ac or (self.contact.home!="room" and (self.world.windows or self.contact.plane != "bottom"
                or not self.clips.sitting)) or self.renderer.failed or self.held_clip
                or now < self.clips.busy_until):
            return False
        if self.next_hobby is None:
            self.next_hobby = now+48+secrets.randbelow(48)
        if now < self.next_hobby:
            return False
        self.next_hobby = now+68+secrets.randbelow(54)
        self.next_idle = now+14+secrets.randbelow(5)
        name = ("sack", "idle")[self.pastime % 2]
        self.pastime += 1
        self.start("get_up", self.contact, self.contact, now, following=(name, self.contact))
        return True

    def tick(self):
        now = time.monotonic()
        # Count visible seated time, including hobbies he does sitting down.
        # The furniture clock alone would also count standing on the floor.
        if (not self.surface_visible or self.animation or self.peek or self.turn or self.stay.unpack
                or self.stay.started is None or not (self.camp_room() or self.clips.sitting)
                or (self.camp.current and self.camp.current[0] not in ("phone", "tune", "ponder", "stretch_out"))):
            self.sitting_since = None
        elif self.sitting_since is None or self.sitting_since < self.stay.started:
            self.sitting_since = now
        if self.turn:
            if self.deadline is not None and now+1e-7 >= self.deadline:
                self.turn.tick(now)
            return
        if self.hole and now >= self.hole[1]:
            self.look_into_hole(now)
        self.advance(now)
        if self.asked:
            self.answer(now)
        # Keep the gesture deadline independent. Never catch up missed frames.
        if self.camp.current and (not self.camp_room() or now < self.clips.busy_until):
            self.camp.cancel()
        if now < self.clips.busy_until:
            self.stay.interrupt()
        if self.breath:
            self.catch_up(now)
            breath = self.breath
            if now+1e-7 >= breath.end:
                self.breath = None
            elif not self.can_breathe() or breath.keys != tuple(
                    self.tile_key(breath.step+i) for i in range(len(breath.keys))):
                self.end_breath(now)
        if not self.can_breathe():
            if self.camp.current or self.stay.unpack or self.stay.lounge:
                self.stay.interrupt()
                self.camp.cancel()
                if self.speech and self.speech.active and not self.animation and not self.peek:
                    self.rest()
            self.breath_at = self.idle_move = None
            self.breath_step = 0
        elif self.breath_at is None:
            self.breath_at = now+BREATH_SECONDS[self.breath_cycle]/BREATH_FRAMES
        elif now >= self.breath_at:
            self.breath_step = (self.breath_step+1) % BREATH_FRAMES
            if self.breath_step == 1:
                if self.visit and self.contact.camp and self.wandering != "off" and self.on_foot and not self.lean:
                    if self.next_trip is None:
                        self.next_trip = now+wander.delay(self.wandering,self.on_ac)
                    # A quiet, long stay should reach the window and chair.
                    # Leave the more frequent Wandering choice independent.
                    unpacking = (self.contact.home == "column" and self.wandering == "little"
                                 and self.stay.started is not None and
                                 (self.stay.stage < len(furnish.TIMES) or now < self.stay.earliest+30))
                    if (now >= max(self.next_trip, self.clips.busy_until) and not unpacking
                            and not self.stay.unpack and not self.stay.lounge):
                        self.next_trip = now+wander.delay(self.wandering,self.on_ac)
                        self.visit()
                if self.own_act(now):
                    self.breath_at = None
                    self.breath_step = 0
                    return
                if self.stay.lounge:
                    self.idle_move = None
                elif (now >= self.clips.busy_until and not self.held_clip and not self.clips.ducked
                        and (self.camp_room() or self.contact.plane == "bottom")
                        and self.stay.begin(now, self.camp, self.contact.plane == "bottom"
                                            and not self.contact.camp and not self.clips.sitting)):
                    self.idle_move = None
                elif self.camp_room() and now >= self.clips.busy_until:
                    self.camp.next_breath(self.on_ac)
                    self.idle_move = None
                elif self.floor_hobby(now):
                    self.breath_at = None
                    self.breath_step = 0
                    return
                elif (self.stay.stage == furnish.WINDOW and now >= self.clips.busy_until
                      and not self.held_clip and not self.clips.ducked and self.contact.plane == "bottom"):
                    self.stay.sit_back("sit" if self.clips.sitting else "feet")
                    self.idle_move = None
                else:
                    self.idle_move = self.choose_idle(now)
            elif not self.breath_step:
                camped = self.camp_room()
                placing = self.stay.unpack or self.stay.lounge
                unpacked = self.stay.unpack
                pocketed = self.stay.phrases[:1] == ("pocket",)
                keep_seat = (self.contact.plane == "bottom" and not self.contact.camp
                             and (not self.on_ac or (self.next_hobby and now < self.next_hobby)))
                self.stay.finish(now, keep_seat, camped)
                if (unpacked or pocketed) and self.cached_frame:
                    # Setup is one-shot. Keep just the shared support poses.
                    frames = self.cached_frame[1]
                    spent = ("unpack", "settle_in")
                    if self.stay.stage == furnish.CHAIR:
                        spent += ("phone",)  # subsequent scrolls use the chair
                    if pocketed and not camped:
                        spent += ("chair_phone",)
                    for key in tuple(frames):
                        floor_rest = (self.stay.stage == furnish.WINDOW and camped
                                      and (key[0] == "sit" or isinstance(key[0], int)))
                        if key[0] in spent or floor_rest:
                            self.retired.append(frames.pop(key)[0])
                if self.speech and self.camp.current == ("ponder", "look"):
                    self.speech.completed("camp_idle", now)
                if (not placing and (self.idle_move or (self.camp.current and self.camp.current[1] == "away"))
                        and self.speech and self.speech.desktop_guard and self.idle_since is not None
                        and now-self.idle_since >= (30 if self.level == "chill" else 0) and self.speech.present()):
                    self.speech.offer("idle", {}, now)
                self.idle_move = None
                self.breath_cycle = (self.breath_cycle+1) % len(BREATH_SECONDS)
            self.breath_at = now+BREATH_SECONDS[self.breath_cycle]/BREATH_FRAMES
            # Bypass the rig and placement math while the current and next
            # frames are both ready. A fresh placement always goes via draw.
            if self.rest_xy and self.breath_step and not self.stay.unpack:
                if self.play_breath(now):
                    return
                frames = self.cached_frame[1]
                ready = frames.get(self.tile_key(self.breath_step))
                if ready and (self.breath_step == BREATH_FRAMES-1 or self.tile_key(self.breath_step+1) in frames):
                    name, self.clips.joints = ready
                    x, y = self.rest_xy
                    self.send_tile(name, x, y)
                    return
            self.rest()

    def cancel_window_move(self, now):
        # Stay on the original support. Never retarget another window.
        motion = self.animation
        plan = motion.window_plan
        seat = plan.source
        if isinstance(plan, climb.Inspection) and motion.name != "stand_up" and self.last_picture:
            seat = replace(seat, x=self.last_picture[1][0])
        self.cancel_events()
        if (self.world.monitor["id"] != plan.monitor or self.menu[0]
                or any(w["fullscreen"] for w in self.world.windows)
                or not climb.supported(self.world, seat)):
            self.stop()
            return
        self.contact = seat
        self.seated = True
        self.prepare_rest(now)

    def advance(self, now):
        if self.deadline is None or now+1e-7 < self.deadline:
            return
        if self.lean:
            self.lean.frame(self, now)
            return
        if self.peek:
            self.peek_frame(now)
            return
        if self.animation:
            if not self.animation.window_plan:
                self.clips.preflight(self, now)
            motion = self.animation
            from figure.beats import ACTS
            # Never report an unseen clip or its punchline, even when
            # one late wake-up skipped the entire motion.
            missed = not motion.shown and now >= motion.began+motion.duration
            plan = motion.window_plan
            if plan and (missed or not climb.allowed(self)
                         or (isinstance(plan, climb.Inspection) and not self.surface_visible)
                         or (now >= motion.began+motion.duration and not climb.valid(self, plan, plan.source))):
                self.cancel_window_move(now)
                return
            if ((missed and (motion.then or motion.name in ACTS))
                    or (motion.then and (self.motion_mode == "reduced" or not self.events_allowed))
                    or (not plan and (motion.then in ACTS or motion.then in SPOKEN_MOVES)
                        and not self.can_act(motion.then))):
                self.cancel_events()
                self.prepare_rest(now)
                return
            if motion.touchdown is not None and not motion.landed and now+1e-7 >= motion.began+motion.touchdown:
                motion.landed = True
                self.contact = motion.end
                self.last_touchdown = now
            self.motion_events(motion, now)
            if now < motion.began+motion.duration:
                self.show_motion(now)
                if motion.name == "passage" and motion.passage.hidden(now-motion.began):
                    self.deadline = motion.began+motion.passage.arrive
                    return
                fps = 12 if motion.name in {"idle", "camp_idle", "phone", *self.gestures()} else 24
                self.deadline = motion.began+(int((now-motion.began)*fps+1e-6)+1)/fps
                return
            if motion.name == "passage" and not motion.passage.into:
                self.show_motion(now)
                self.animation = self.action = self.deadline = None
                self.waiting_for_camp = True
                return
            if motion.name == "depart":
                self.enter(self.pending_world, now, expand=True)
                return
            if motion.name == "magic_exit":
                self.stop()
                return
            if motion.name == "camp_depart":
                self.yield_camp(.35)
                return
            self.contact = motion.end
            self.board = getattr(motion.passage, "board", 0)
            self.evening_at = now+45+secrets.randbelow(60) if self.board and motion.passage.name != "evening" else math.inf
            if plan and motion.name in {"stand_up", "walk"}:
                self.seated = False
                self.window_step(plan, motion.then, now)
                return
            if motion.then and motion.name == "get_up":
                # Standing up is preparation, not a completed trick. A
                # window may have taken the lane while he was getting up.
                self.animation = None
                self.clips.sitting = self.seated = False
                if self.can_play(motion.then):
                    self.start(SPOKEN_MOVES[motion.then], self.contact, self.contact, now)
                    self.animation.then = motion.then
                else:
                    self.prepare_rest(now)
                return
            if self.speech and motion.shown and (motion.then or motion.name == "floor_sit"):
                # Native acts finish inside DesktopClips, which separately
                # reports the particular trick or pose the audience saw.
                self.speech.completed(motion.then or motion.name, now)
            if (motion.name == "phone" and self.stay.stage == furnish.WINDOW
                    and self.contact.plane == "bottom" and not self.contact.camp):
                # He pocketed the phone in the chair. Skip the return from the floor.
                self.stay.sit_back("sit", seated=True)
            if self.clips.finished(self, motion, now):
                return
            if motion.base is not None:
                # an overlay leaves him where he was: still seated, and holding the clip's rest frame if it has one
                from moves import authored as clips
                self.held_clip = motion.name if "rest" in clips.load(motion.name) else None
                self.held_base = motion.base if self.held_clip else None
            else:
                self.held_clip = "reach_ledge" if motion.name == "reach_ledge" else None
                self.seated = motion.name in {"perch", "move", *self.gestures()}
            if motion.name == "doze" and not motion.then and motion.shown:
                self.dozed_at = now
            if self.speech and motion.shown:
                if not motion.then:
                    self.speech.completed(motion.name, now)
                did = wander.moment(motion.passage)
                if did:
                    self.speech.performed(did, now)
            following, self.after_stand = self.after_stand, None
            if following and self.world.route_ok(following[0], self.contact, following[1], self.height):
                self.start(following[0], self.contact, following[1], now)
                return
            # Voluntary trips end at the quiet spot. A resize or a move out
            # of a covering window still keeps its newly chosen support.
            if (not self.quiet and motion.start.shelf and not self.seated
                    and (self.contact.inset or motion.name in {"jump", "walk", "wander"})):
                seat = self.world.shelf_seat(self.contact)
                if seat and seat.point != self.contact.point:
                    self.start("perch", self.contact, seat, now)
                    return
            self.prepare_rest(now, initial=motion.start.plane != motion.end.plane)
            if motion.name == "walk" and self.contact.plane == "overlay" and not self.quiet and self.idle_enabled:
                self.action, self.deadline = "explore_edge", now+.15
            return
        if (self.speech and self.speech.active and self.action in
                {"sit", "camp_idle", "inspect", "floor_event", "gesture", "explore_edge", "visit", "perch_after_reach"}):
            self.deadline = now+1.5   # give the line its beat before any optional idle business
            return
        if self.clips.tick(self, now):
            return
        action = self.action
        self.action = self.deadline = None
        if action == "inspect":
            self.inspect_edge(now)
            return
        if action == "grip" and self.contact:
            from moves import touchdown_time
            # Enter the qualified clip at the catch. The launch never happened.
            if not is_authored("reach_ledge") or self.quiet:
                self.prepare_rest(now)
                return
            grip = touchdown_time("reach_ledge")
            self.start("reach_ledge", self.contact, self.contact, now-grip)
            self.animation.event_elapsed = grip-1e-6
            self.animation.entry = None
            return
        if action == "perch_after_reach" and self.contact:
            if not self.quiet and self.idle_enabled:
                self.start("perch", self.contact, self.contact, now)
            return
        if action == "camp_idle" and self.contact and self.on_ac and not self.quiet and self.idle_enabled:
            if self.on_foot and now >= self.inspect_after:
                self.inspect_after = now+45+secrets.randbelow(61)
                self.inspect_edge(now)
                return
            self.start("camp_idle", self.contact, self.contact, now)
            return
        if action in {"gesture", "explore_edge", "visit"} and self.contact and self.on_ac and not self.quiet and self.idle_enabled:
            if action == "gesture":
                options = self.gestures()
                name = options[self.gesture % len(options)]
                self.gesture += 1
                self.look_side = -1
                if name == "perch_look" and self.pointer:
                    pointer_x = self.pointer()
                    self.look_side = 1 if pointer_x is not None and pointer_x > self.contact.x else -1
                if self.gesture % len(options) == 3 and self.play_on_rail(now):
                    return
                if self.gesture % len(options) == 0:
                    self.explore(now)
                if not self.animation:
                    self.start(name, self.contact, self.contact, now)
            else:
                self.explore(now)
                if not self.animation and action == "visit":
                    self.action, self.deadline = "visit", now+19
            return
        if action == "pickup":
            self.show("held")
            self.action, self.deadline = "held", now+1.15
        elif action == "held":
            self.show("rising")
            self.action, self.deadline = "release", now+.14
        else:
            self.prepare_rest(now)
            if action == "release" and self.speech:
                self.speech.released(now)

def session_paths():
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    if os.getenv("HYPRBRO_NO_LIVE") == "1" and not runtime.resolve().is_relative_to(Path.home().parent.resolve()):
        raise ValueError(f"{DESKTOP_PET} needs a private runtime in a sandbox")
    signature = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if signature:
        if "/" in signature or signature in {".", ".."}:
            raise ValueError("invalid compositor instance")
        return runtime, signature, runtime / "hypr" / signature

    # The graphical target can start before Hyprland imports its environment.
    # An already-running worker cannot inherit that later import. Pair the IPC
    # socket and Wayland display from the same live compositor's lock instead.
    display = os.getenv("WAYLAND_DISPLAY")
    until = time.monotonic()+4
    while True:
        candidates = []
        for lock in (runtime / "hypr").glob("*/hyprland.lock"):
            try:
                pid, wayland = lock.read_text().splitlines()[:2]
            except (OSError, ValueError):
                continue
            if (not pid.isdecimal() or not Path("/proc", pid).is_dir() or
                    not wayland or "/" in wayland or (display and display != wayland)):
                continue
            if (lock.parent / ".socket.sock").is_socket() and (runtime / wayland).is_socket():
                candidates.append((lock.parent, wayland))
        if len(candidates) == 1:
            ipc, wayland = candidates[0]
            os.environ.update(HYPRLAND_INSTANCE_SIGNATURE=ipc.name, WAYLAND_DISPLAY=wayland)
            return runtime, ipc.name, ipc
        if time.monotonic() >= until:
            raise SystemExit(f"{DESKTOP_PET} needs a running Hyprland session")
        time.sleep(.1)


def geometry_camp(box, shell, bounds, canvas, pointer, retained=None):
    """Without a sampler only wallpaper outside the app is safe."""
    x, y, w, h = box
    if shell is None or w < 900 or h < 540:
        return None
    width, height = canvas
    for center, facing in ((x-width/2-EDGE, 1), (x+w+width/2+EDGE, -1)):
        berths = [("upper", (center, y+height+54)), ("lower", (center, y+h*.65))]
        if retained == "lower" or retained == berths[1][1]:
            berths.reverse()
        for gutter, point in berths:
            if pointer_near(point, canvas, pointer):
                continue
            if terrain.clear(point, canvas, bounds, [*shell, box]):
                # The bottom layer stays behind every other app even
                # during a retile between two geometry replies.
                return terrain.Contact(1, *point, "bottom", facing=facing, camp=True, gutter=gutter)
    return None


def pointer_near(point, canvas, pointer, guard=24):
    left, top, width, height = terrain.box(point, *canvas)
    return (pointer is not None and left-guard <= pointer[0] <= left+width+guard and
            top-guard <= pointer[1] <= top+height+guard)


def follow_geometry(session, monitor, box, shell, bounds, canvas, pointer, deck, cfg, level, now, *, on_ac=True):
    previous = session.animation.end if session.animation else session.contact
    retained = previous.gutter if previous else session.geometry_target
    camp = geometry_camp(box, shell, bounds, canvas, pointer, retained)
    if camp is None:
        if previous or session.child:
            session.stop()
        return None
    if previous and (camp.gutter != previous.gutter or camp.facing != previous.facing):
        session.stop()
        session.geometry_target = camp.gutter
        session.waiting_for_camp = True
        session.camp_ready_at = now+.35
    elif previous and not session.quiet and pointer_near(camp.point, canvas, pointer, 154):
        alternative = geometry_camp(box, shell, bounds, canvas, camp.point)
        if alternative and not pointer_near(alternative.point, canvas, pointer, 154):
            session.geometry_target = alternative.gutter
            if not session.animation or session.animation.name != "camp_depart":
                session.start("camp_depart", previous, previous, now)
    snapshot = {"monitor": monitor["id"], "focus": 1, "windows": [{"id": 1, "box": box, "fullscreen": True}]}
    session.follow(monitor, [camp], shell, bounds, snapshot, deck, {**cfg, "interactivity": "camp"}, level, on_ac=on_ac)
    return camp


def window_opens(clients, known, address, box, head):
    """Addresses of toplevels that appeared since `known`, that are mapped, shown and within a head-width of the
    selected window. It only reads where windows are, never what is in them. `known` is updated in place."""
    seen = {c.get("address") for c in clients if c.get("mapped") and not c.get("hidden")}
    fresh = [c for c in clients if c.get("address") in seen - known and c.get("address") != address]
    known.clear()
    known.update(seen)
    near = (box[0]-head, box[1]-head, box[2]+2*head, box[3]+2*head)
    return [c for c in fresh if len(c.get("at", ())) == 2 and len(c.get("size", ())) == 2
            and c["size"][0] > 8 and c["size"][1] > 8 and overlap((*c["at"], *c["size"]), near)]


class SpeechGuard:
    """Short-lived checks during reservation and display only. No background listener."""

    def __init__(self, runtime, ipc):
        self.runtime, self.ipc = runtime, ipc
        self.next_audio = 0
        self.audio_clear = False

    def bubble(self, canvas):
        try:
            rect = " ".join(str(round(n)) for n in (canvas or (0, 0, 0, 0)))
            return ask(self.ipc, "bruddyworld bubble " + rect).strip() == b"ok"
        except OSError:
            return False

    def quiet_time(self):
        # Same local shell protocol as Boombox. Unknown state stays quiet.
        display = (self.ipc / "hyprland.lock").read_text().splitlines()[1]
        if not display or Path(display).name != display:
            return True
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(.035)
            peer.connect(str(self.runtime / f"noctalia-{display}.sock"))
            peer.sendall(b"notification-dnd-status")
            peer.shutdown(socket.SHUT_WR)
            return peer.recv(64).strip() != b"off"

    def recording(self):
        # The short listing has stream IDs and formats, no media names or
        # audio. An open recording stream also covers browser calls.
        now = time.monotonic()
        if now >= self.next_audio:
            self.next_audio = now+.5
            self.audio_clear = False
            probe = subprocess.run(["pactl", "--server=unix:"+str(self.runtime/"pulse/native"),
                                    "list", "short", "source-outputs"], timeout=.15,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.audio_clear = probe.returncode == 0 and not probe.stdout.strip()
        return not self.audio_clear

    def __call__(self, monitor, focus):
        try:
            if self.quiet_time() or self.recording():
                return None
            state = json.loads(ask(self.ipc, f"bruddyspeech {monitor} {focus}"))
            for key, count in (("pointer", 2), ("caret", 4)):
                if key == "caret" and key not in state:
                    continue
                if len(state[key]) != count or not all(type(v) in (float, int) and math.isfinite(v)
                                                       for v in state[key]):
                    return None
            if "busy" in state and (len(state["busy"]) != 144 or set(state["busy"]) - {"0", "1"}):
                return None
            return state
        except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.TimeoutExpired):
            return None


def start_speech(session, directory):
    """The speech director for this visit, or None when the lines bank cannot be read. He is then just quiet."""
    import authored
    from figure import repertoire
    from speech import Bank, Speaker
    from talk import Talk
    try:
        bank = Bank.find()
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return None
    listed = authored.qualified_names()
    clips = frozenset(p.stem for p in authored.CLIPS.glob("*.json"))
    speaker = Speaker(bank, "quippy", (clips if listed is None else listed) | repertoire.NAMES | set(repertoire.VERSIONS)
                      | wander.SPOKEN | set(SPOKEN_MOVES) | {"climb_top"})
    return Talk(session, speaker, Path(directory)/"speech")


def camp_here():
    """A foreground, no-plugin visit to one T3 window, selected by focus."""
    from actor import bounds as canvas_size
    from authored import startup_check

    startup_check()
    config, state = paths()
    runtime, signature, ipc = session_paths()
    local = runtime / "hyprbro"
    local.mkdir(mode=0o700, exist_ok=True)
    born = time.monotonic()
    selected = None
    print(f"Focus T3 Code and leave wallpaper beside it for {DESKTOP_PET}. Press Ctrl+C to end the visit.", flush=True)
    with selectors.DefaultSelector() as selector, TemporaryDirectory(dir=local, prefix="bruddy-camp-") as directory:
        try:
            events = EventStream(selector, signature)
        except OSError as exc:
            raise SystemExit(f"Another {DESKTOP_PET} session already owns this compositor's event socket.") from exc
        session = Session(selector, Path(directory), events=events)
        session.homes = furnish.Homes(state / "little-bro-homes.json")
        session.speech = speech = start_speech(session, directory)
        poll_at = check_motion = born
        animations = False
        try:
            while True:
                now = time.monotonic()
                if now >= poll_at:
                    poll_at = now+.12
                    cfg = motion_settings(config)
                    power = read(state / "send-desktop.json")
                    game = power.get("game") is True
                    session.set_game(game)
                    # The plugin-free visit has no terrain feed. Read this
                    # alongside its existing window checks, at most once a second.
                    if now >= check_motion:
                        check_motion = now+1
                        animations = False
                        with suppress(OSError, ValueError, AttributeError):
                            option = request(ipc, "getoption animations:enabled")
                            animations = option.get("bool", option.get("int"))
                    if not animations:
                        cfg["motion"] = "reduced"
                    if speech:
                        speech.configure(cfg["talk"], cfg["speaker_name"], cfg["motion"], cfg["bubble_style"])
                    level = send_policy(state, cfg["games"], power)
                    try:
                        current = request(ipc, "activewindow") if level != "locked-in" and not game else {}
                        address = current.get("address")
                        app = current.get("class", "").casefold()
                        box = (*current.get("at", ()), *current.get("size", ()))
                        eligible = (app in T3_APPS and address and current.get("mapped") and not current.get("hidden")
                                    and len(box) == 4 and box[2] >= 900 and box[3] >= 540)
                        if not selected and eligible:
                            selected = address
                        if not selected and now-born >= 15:
                            raise SystemExit("No large T3 Code window was focused.")
                        if not eligible or selected != address:
                            session.stop()
                        else:
                            monitors = request(ipc, "monitors")
                            monitor = next((m for m in monitors if m["id"] == current["monitor"] and
                                            m.get("dpmsStatus", True) and not m.get("disabled")), None)
                            if not monitor:
                                session.stop()
                                continue
                            bounds = terrain.monitor_bounds(monitor)
                            layers = request(ipc, "layers").get(monitor["name"], {}).get("levels", {})
                            shell = terrain.shell_obstacles(layers)
                            cursor = request(ipc, "cursorpos")
                            canvas = canvas_size(int(cfg["height"]))
                            deck = read(Path(os.getenv("HYPRBRO_DECK", state / "deck.json")))
                            camp = follow_geometry(session, monitor, box, shell, bounds, canvas,
                                                   (cursor["x"], cursor["y"]), deck, cfg, level, now,
                                                   on_ac=power.get("on_ac") is not False)
                            session.update_awareness(cfg["screen_awareness"] == "on" and camp is not None,
                                                     1, monitor["id"], current, now)
                            if speech:
                                speech.watch(bounds, [*(shell or ()), box], bounds, (cursor["x"], cursor["y"]))
                                clients = request(ipc, "clients") if cfg["talk"] == "chatty" and camp else None
                                session.observe_windows(clients, now, address=address, box=box)
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        session.stop()
                session.tick()
                if speech:
                    speech.tick(time.monotonic())
                when = min(d for d in (poll_at, session.deadline, session.breath_at, speech.deadline if speech else None)
                           if d is not None)
                for key, _ in selector.select(max(0, when-time.monotonic())):
                    if key.data is events:
                        events.ready(key.fileobj)
                    elif key.data == "companion":
                        speech.event_surface()
                    elif session.child and key.fileobj is session.child.stdout:
                        try:
                            session.surface_event()
                        except (OSError, ValueError):
                            session.stop()
        except KeyboardInterrupt:
            pass
        finally:
            session.stop()
            if speech:
                speech.clear("end")
            events.close()


def main(started=STARTED):
    loaded = time.monotonic()
    arrival = (started or STARTED, loaded)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camp-here", action="store_true", help="visit the focused T3 Code window without a plugin")
    if parser.parse_args().camp_here:
        def terminate(_signum, _frame):
            raise SystemExit(0)
        signal.signal(signal.SIGTERM, terminate)
        camp_here()
        return
    runtime, signature, ipc = session_paths()
    config, state = paths()
    for path in (config, state):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    local = runtime / "hyprbro"
    local.mkdir(mode=0o700, exist_ok=True)
    action_path = local / f"bruddy-action.{signature}"
    places_path = local / f"kept-places.{signature}"
    places = read(places_path).get("open", [])
    deck_path = Path(os.getenv("HYPRBRO_DECK", state / "deck.json"))
    WATCHED.add(deck_path.name)
    selector = selectors.DefaultSelector()
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), f"{DESKTOP_PET} cannot watch settings")
    for path in {config, state, local, deck_path.parent, ipc}:
        if libc.inotify_add_watch(fd, os.fsencode(path), 0x3CC) < 0:
            raise OSError(ctypes.get_errno(), f"{DESKTOP_PET} cannot watch settings")

    def watch_motion():
        libc.inotify_add_watch(fd, os.fsencode(state / "welcome"), 0x3CC)

    watch_motion()
    selector.register(fd, selectors.EVENT_READ, "files")
    vision = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK)
    token = secrets.token_hex(16)
    vision.bind("\0bruddy-world-" + token)
    selector.register(vision, selectors.EVENT_READ, "vision")
    def terminate(_signum, _frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, terminate)
    hidden = watching = False
    watch_attempt = 0
    vision_mode, vision_cue = None, []
    cube_mode = None    # what the compositor module was last told about standing on the cube
    measured = None
    feed = ipc / "bruddy-terrain.json"
    shell_key, monitors, layers = None, [], {}
    active_output = pending_output = None
    next_context = None
    action_path.unlink(missing_ok=True)
    dirty = time.monotonic()
    with TemporaryDirectory(dir=local, prefix="bruddy-") as directory:
        def pointer_x():
            try:
                return request(ipc, "cursorpos").get("x")
            except (OSError, ValueError, TypeError, AttributeError):
                return None

        def visit():
            with suppress(OSError):
                ask(ipc, "bruddyworld visit")

        def cube(command):
            with suppress(OSError):
                return ask(ipc, "bruddyturn "+command).decode("ascii", "replace").strip()

        def hear(cue):
            """Every waiting word from the compositor. True when the page may look different now."""
            changed = False
            with suppress(BlockingIOError, UnicodeError):
                for _ in range(32):
                    message = vision.recv(1024).decode("ascii").split()
                    if message[:1] == ["turn"]:
                        session.turned(message[2:], cube)
                        changed |= "over" in message
                    else:
                        cue = session.terrain_event(message, cue)
                        changed = True
            return cue, changed

        events = None
        guard = SpeechGuard(runtime, ipc)
        session = Session(selector, Path(directory), pointer_x, visit)
        session.homes = furnish.Homes(state / "little-bro-homes.json")
        from figure import evening
        session.days = evening.Rare(state / "little-bro-days.json")
        session.days.arrived(int(time.time()//86400))

        def alone():
            """Nobody shares or records this screen, no call, no presentation, and nothing fills a display."""
            try:
                return (guard(session.world.monitor["id"], session.world.snapshot.get("focus")) is not None
                        and not any(int(c.get("fullscreen", 0)) & 2 for c in request(ipc, "clients")))
            except (OSError, ValueError, TypeError, AttributeError):
                return False
        session.alone = alone
        speech = flat = None
        try:
            while True:
                now = time.monotonic()
                if dirty is not None and now >= dirty:
                    dirty = None
                    vision_cue, _ = hear(vision_cue)    # a turning cube first, then the page it turns to
                    cfg = motion_settings(config)
                    power = read(state / "send-desktop.json")
                    level = send_policy(state, cfg["games"], power)
                    game = power.get("game") is True
                    session.set_game(game)
                    visible = not hidden and cfg["enabled"] == "on" and level != "locked-in"
                    if not visible:
                        arrival = session.arrival = None
                    elif arrival is None and not watching:
                        arrival = (now, now)
                    # On can reach us before the plugin registers its command.
                    # A reload can leave loader.json unchanged, so wait for the
                    # first publication, even when it lists no windows.
                    if watching and not feed.exists():
                        watching = False
                        vision_mode = None
                    if visible and cfg["talk"] != "off" and not speech:
                        session.speech = speech = start_speech(session, directory)
                    if speech:
                        speech.configure(cfg["talk"], cfg["speaker_name"], cfg["motion"], cfg["bubble_style"])
                    if visible != watching:
                        try:
                            reply = ask(ipc, "bruddywatch on" if visible else "bruddywatch off")
                            watching = visible and reply.strip() == b"ok" and feed.is_file()
                        except OSError:
                            watching = False
                    if visible and not watching:
                        if watch_attempt < 12:
                            dirty = time.monotonic()+min(.2*2**watch_attempt, 1.5)
                            watch_attempt += 1
                    else:
                        watch_attempt = 0
                    if not visible or not watching:
                        cube_mode = None
                        session.stop()
                        if events:
                            events.close()
                            events = None
                            session.attach_stream(None)
                        shell_key = None
                        vision_mode, vision_cue = None, []
                    else:
                        try:
                            if events is None:
                                with suppress(OSError):
                                    events = EventStream(selector, signature)
                                    session.attach_stream(events)
                            from actor import bounds as canvas_size
                            snapshot = read(feed)
                            monitor_id = snapshot.get("monitor")
                            active_output, pending_output = terrain.output_focus(active_output, pending_output, monitor_id, now)
                            if pending_output:
                                session.stop()
                                dirty = pending_output[1]
                                continue
                            cache = monitor_id, snapshot.get("layers")
                            if shell_key != cache:
                                monitors = request(ipc, "monitors")
                                layers = request(ipc, "layers")
                                shell_key = cache
                            if any(one.get("namespace") == "hyprbro-april" for screen in layers.values()
                                   for level_ in screen.get("levels", {}).values() for one in level_):
                                session.stop()  # He is up there himself, with a lanyard (rain/april/pet.py).
                                continue
                            monitor = next((m for m in monitors if m["id"] == monitor_id and
                                            not m.get("disabled") and m.get("dpmsStatus", True)), None)
                            if not monitor:
                                session.stop()
                                continue
                            height = int(cfg["height"])
                            mode = cfg["interactivity"] if not game else "edges"
                            wanted = mode, height
                            if vision_mode != wanted:
                                vision_cue = []
                                session.waiting_for_camp = False
                                if mode != "edges" or vision_mode is not None:
                                    with suppress(OSError):
                                        ask(ipc, "bruddyworld off" if mode == "edges" else f"bruddyworld {mode} {height} {token}")
                                vision_mode = wanted
                            clients = [{"at": w["box"][:2], "size": w["box"][2:], "monitor": monitor_id,
                                        "workspace": monitor["activeWorkspace"], "mapped": True,
                                        "fullscreen": 2 if w["fullscreen"] else 0, "address": w["id"]}
                                       for w in snapshot.get("windows", [])]
                            shell_layers = layers.get(monitor["name"], {}).get("levels", {})
                            points, shell, bounds = terrain.contacts(monitor, shell_layers, snapshot, canvas_size(height),
                                                                    edges_only=mode == "edges" and not game)
                            if shell is not None and mode != "edges":
                                # A previously accepted cue belongs to one exact
                                # focused rectangle, even if a resize leaves the
                                # old point inside the new window.
                                focused = next((w for w in snapshot["windows"] if w["id"] == snapshot["focus"]), None)
                                frame = (monitor_id, focused)
                                if measured and measured[0] is vision_cue and measured[1] != frame:
                                    vision_cue = []
                                points = world_choice(vision_cue, monitor, snapshot, points, canvas_size(height), shell)
                                measured = (vision_cue, frame) if points and points[0].camp else None
                            deck = read(deck_path)
                            if arrival or deck.get("name") != session.deck.get("name"):
                                session.arrival = (*(arrival or (now, now)), time.monotonic())
                                arrival = None
                            berth = choose([{**monitor, "focused": True}], clients, layers, snapshot.get("focus"), height)
                            session.follow(monitor, points, shell, bounds, snapshot, deck,
                                           {**cfg, "interactivity": mode}, level, berth, menu=edges.menu_cue(vision_cue, snapshot),
                                           on_ac=power.get("on_ac") is not False)
                            standing = f"{height} {int(session.quiet)}"
                            if cube_mode != standing:
                                cube_mode = standing
                                cube(f"on {token} {standing}")
                            if speech:
                                speech.desktop(guard)
                                session.observe_windows(clients, now)
                            if session.waiting_for_camp and any(point.camp for point in points):
                                dirty = session.camp_ready_at
                        except (OSError, TypeError, KeyError, ValueError, AttributeError) as exc:
                            if os.getenv("HYPRBRO_BRUDDY_DEBUG") == "1":
                                print(f"{DESKTOP_PET} placement unavailable: {type(exc).__name__}", file=sys.stderr)
                            session.stop()
                if places is not None:
                    try:
                        session.hear_places(places, now)
                    except (TypeError, KeyError, ValueError):
                        session.hole = None
                    places = None
                session.tick()
                flat = note_drawing(session.renderer, flat)
                camp = session.contact
                aware = (cfg["screen_awareness"] == "on" and events and events.peers and not game and
                         session.surface_visible and camp and camp.camp and session.world and
                         camp.window == session.world.snapshot.get("focus"))
                if not aware or next_context is None or now >= next_context:
                    metadata = {}
                    if aware:
                        with suppress(OSError, ValueError, TypeError):
                            metadata = json.loads(ask(ipc, f"bruddycontext {camp.window}"))
                    session.update_awareness(bool(aware), camp.window if camp else None,
                                             session.world.monitor["id"] if session.world else None, metadata, now)
                    next_context = now+REFRESH if aware else None
                if speech:
                    speech.tick(time.monotonic())
                when = [d for d in (dirty, session.deadline, session.breath_at, next_context,
                                    session.hole[1] if session.hole and not session.turn else None,
                                    speech.deadline if speech else None) if d is not None]
                timeout = max(0, min(when)-time.monotonic()) if when else None
                for key, _ in selector.select(timeout):
                    if key.data is events:
                        events.ready(key.fileobj)
                    elif key.data == "companion" and speech:
                        speech.event_surface()
                    elif key.data == "vision":
                        # A replacement and its preceding yield may be queued
                        # together. Apply every veto before the next actor tick.
                        vision_cue, changed = hear(vision_cue)
                        if changed:
                            dirty = time.monotonic()
                    elif key.data == "files":
                        changed = set(names(fd))
                        if "welcome" in changed:
                            watch_motion()
                        if changed & (WATCHED | {feed.name, "welcome", "state.json", "*"}):
                            dirty = time.monotonic()
                        if places_path.name in changed:
                            places = read(places_path).get("open", [])
                        if action_path.name in changed and action_path.exists():
                            action = read(action_path).get("action")
                            action_path.unlink(missing_ok=True)
                            if action == "hide":
                                hidden = True
                                session.stop()
                            elif action == "return":
                                hidden = False
                            elif action == "pick" and session.child and not (session.sleeping or session.suppressed or session.animation):
                                session.show("rising")
                                session.action, session.deadline = "pickup", time.monotonic()+.14
                            elif session.child and not hidden:
                                session.request_move(action, time.monotonic())
                            dirty = time.monotonic()
                    elif session.child and key.fileobj is session.child.stdout:
                        try:
                            session.surface_event()
                        except (OSError, ValueError):
                            session.stop()
        finally:
            session.stop()
            if events:
                events.close()
            selector.close()
            vision.close()
            if watching:
                try:
                    ask(ipc, "bruddywatch off")
                except OSError:
                    pass
            os.close(fd)


if __name__ == "__main__":
    main()
