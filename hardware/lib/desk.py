"""Live, local owners for a saved desk. Never request clients, capture streams or display modes."""
from dataclasses import dataclass
import hashlib
import json
import os
import re

from core.lib.places import Display, Placement, displays, placements
from .desk_events import connection
from .docks import ReviewRequired, Snapshot


@dataclass(frozen=True)
class Output:
    name: str
    label: str
    key: str


def outputs(state):
    """Keep a stable sink identity, never a transient PipeWire object number."""
    items = [d for d in state["devices"] if d["kind"] == "output"]
    result = []
    for d in items:
        name, label = d["name"], d["label"]
        if (d["type"] not in ("speakers", "headphones", "headset", "display")
                or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:+-]{0,255}", name)
                or not label.strip() or not label.isprintable()
                or sum(other["name"] == name or other["label"] == label for other in items) != 1):
            continue
        result.append(Output(name, label, "sink:" + hashlib.sha256(name.encode()).hexdigest()[:32]))
    return tuple(result)


def selected(state):
    default = state["default"]["output"]
    if default["chosen"] == default["effective"]:
        return next((o for o in outputs(state) if o.name == default["chosen"]), None)
    return None


@dataclass(frozen=True)
class Desk:
    connection: str
    screens: tuple[Display, ...]
    places: tuple[Placement, ...]
    speaker: Output | None
    automatic: bool
    available: tuple[Output, ...]

    @property
    def key(self):
        external = sorted(s.key for s in self.screens if not s.internal)
        if external:
            return "desk:" + hashlib.sha256("\n".join(external).encode()).hexdigest()[:32]
        return None

    def snapshot(self):
        return Snapshot(self.key, self.connection, tuple(s.key for s in self.screens),
                        tuple(o.key for o in self.available), tuple(p.workspace for p in self.places),
                        None, self.speaker.key if self.speaker else None, self.places)


class Desktop:
    """The editor can read this view. Only a real arrival gets a Visit with write methods."""
    def __init__(self, request, connection, mixer=None):
        self.request = request
        self.connection = connection
        self.mixer = mixer

    def _rows(self, name):
        try:
            data = json.loads(self.request("j/" + name))
            if type(data) is list and len(data) <= 1024:
                return data
        except (ValueError, RecursionError) as exc:
            raise ReviewRequired() from exc
        raise ReviewRequired()

    def read(self, *, audio=True):
        token = self.connection()
        if not token:
            raise ReviewRequired()
        try:
            screens = displays(self._rows("monitors"))
            places = placements(screens, self._rows("workspaces"))
        except ValueError as exc:
            raise ReviewRequired() from exc
        speaker, automatic, available = None, False, ()
        if audio and self.mixer and any(not s.internal for s in screens):
            try:
                state = self.mixer.read_state()
                speaker = selected(state)
                automatic = not state["default"]["output"]["chosen_set"]
                available = outputs(state)
            except (self.mixer.MixerError, OSError):
                pass  # A stopped sound service doesn't take the workspace choices with it.
        if self.connection() != token:
            raise ReviewRequired()
        return Desk(token, screens, places, speaker, automatic, available)

    def attached(self):
        view = self.read()
        return (view.snapshot(),) if view.key else ()


def local(mixer):
    """Address only this editor's inherited desktop, never the newest instance on the machine."""
    from send import detect, env
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", sig):
        raise ReviewRequired()

    def current():
        if env.live_allowed() and not env.bailed():
            return connection(detect.hypr_dir() / sig)

    return Desktop(lambda command: detect.request(sig, command), current, mixer)


class Visit(Desktop):
    """One arrival. Keep only the moves we made, in memory, through the matching departure."""
    def __init__(self, request, connection, touched, mixer=None):
        super().__init__(request, connection, mixer)
        self.touched = touched
        self.tracking = set()
        self.echo = {}
        self.moved = {}
        self.sound = None
        self.ports = set()

    def observe(self, number, port):
        if number not in self.tracking:
            return
        if self.echo.pop(number, None) != port or not port:
            self.touched.add(number)

    def _move(self, view, place):
        # Both selectors come from the live, validated map. No free text or active-workspace default.
        port = next((s.port for s in view.screens if s.key == place.display), None)
        if not port or self.connection() != view.connection or place.workspace in self.touched:
            raise ReviewRequired()
        command = '/dispatch hl.dsp.workspace.move({ workspace = %d, monitor = "%s" })' % (place.workspace, port)
        self.echo[place.workspace] = port
        self.request(command)
        if place not in self.read(audio=False).places:
            raise ReviewRequired()

    def move_workspaces(self, expected, screen):
        if len(screen.workspaces) != 1:
            raise ReviewRequired()
        goal = Placement(screen.workspaces[0], screen.monitor)
        view = self.read(audio=False)
        before = next((p for p in view.places if p.workspace == goal.workspace), None)
        if (view.connection != expected.connection or view.key != expected.dock
                or before is None or before not in expected.places or before == goal):
            raise ReviewRequired()
        self._move(view, goal)
        self.moved[goal.workspace] = (before, goal)

    def select_output(self, expected, speaker):
        view = self.read()
        target = next((o for o in view.available if o.key == speaker), None)
        if not self.mixer or not view.speaker or not target or view.snapshot() != expected:
            raise ReviewRequired()

        def review(state, device):
            if (self.connection() != expected.connection or device["name"] != target.name
                    or target not in outputs(state) or selected(state) != view.speaker
                    or state["default"]["output"]["chosen_set"] == view.automatic):
                raise ReviewRequired()

        try:
            self.mixer.op_default("output", target.name, review=review)
            self.sound = (None if view.automatic else view.speaker, target)
        except self.mixer.MixerError as exc:
            raise ReviewRequired() from exc

    def _return_output(self):
        previous, target = self.sound

        def review(state, device=None):
            default = state["default"]["output"]
            # When the dock disappears the effective sink may already have fallen back.
            # Only our exact configured choice entitles us to restore the old policy.
            if (not self.connection() or not default["chosen_set"] or default["chosen"] != target.name
                    or previous and (previous not in outputs(state) or device["name"] != previous.name)):
                raise ReviewRequired()
        try:
            if previous:
                self.mixer.op_default("output", previous.name, review=review)
            else:
                self.mixer.restore_automatic_output(review=review)
        except self.mixer.MixerError as exc:
            raise ReviewRequired() from exc

    def unplug(self):
        for before, goal in self.moved.values():
            try:
                view = self.read(audio=False)
                if goal in view.places:  # Already back, gone, or moved by hand? Leave it there.
                    self._move(view, before)
            except (OSError, ReviewRequired):
                continue
        if self.sound:
            try:
                self._return_output()
            except (OSError, ReviewRequired):
                pass
