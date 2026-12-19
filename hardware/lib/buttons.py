"""Per-device BrOS shortcuts for Hardware, Toggles and Big Bro.

The compositor or a supported device adapter supplies only the named controls
below. This module has no raw input source, key stream, timer or command parser.
The same service handles a press with the settings window closed.
"""
from dataclasses import dataclass
from enum import Enum
from functools import cache
from pathlib import Path
import re
import secrets
import sqlite3
import time
from typing import Callable

from .inventory import _display
from .preference_db import open_settings


class Control(Enum):
    BACK = "Back button"
    FORWARD = "Forward button"
    TOP = "Top button"
    EXTRA = "Extra button"
    PLAY = "Play or pause key"
    MEDIA = "Media key"
    SPECIAL = "Special key"
    CAPS = "Caps Lock"


class Action(Enum):
    # Named BrOS operations or a native Caps setting. Never inject a keystroke.
    MUTE = "audio.mute"
    LOUDER = "audio.volume_up"
    QUIETER = "audio.volume_down"
    STUDIO = "studio.open"
    NEXT = "workspace.next"
    PREVIOUS = "workspace.previous"
    ESCAPE = "keyboard.escape"
    OFF = "off"
    DEFAULT = "default"


LABELS = {
    Action.MUTE: "Mute or unmute sound", Action.LOUDER: "Volume up", Action.QUIETER: "Volume down",
    Action.STUDIO: "Open Studio", Action.NEXT: "Next workspace", Action.PREVIOUS: "Previous workspace",
    Action.ESCAPE: "Use as Escape", Action.OFF: "Turn it off", Action.DEFAULT: "Restore default",
}
MOUSE = (Control.BACK, Control.FORWARD, Control.TOP, Control.EXTRA)
KEYBOARD = (Control.PLAY, Control.MEDIA, Control.SPECIAL, Control.CAPS)


class Unavailable(Exception):
    """An expired or ambiguous input must be reviewed again."""


@dataclass(frozen=True)
class Button:
    # Only advertise controls the adapter can safely isolate and restore.
    control: Control
    original: str


@dataclass(frozen=True)
class Endpoint:
    # Private, stable opaque profile and a fresh token for this one attachment.
    # Neither a display name nor an inventory handle is a persistent identity.
    profile: str
    connection: str
    kind: str
    name: str
    buttons: tuple[Button, ...]


@dataclass(frozen=True)
class Seat:
    # Change generation across lock, protected input, sign-out or adapter restart.
    generation: str
    active: bool
    devices: tuple[Endpoint, ...]
    actions: tuple[Action, ...]
    caps_supported: bool = False


@dataclass(frozen=True)
class Listening:
    token: str
    name: str
    controls: tuple[Control, ...]
    deadline: float


@dataclass(frozen=True)
class Selection:
    token: str
    device: str
    control: str
    original: str
    current: str
    actions: tuple[Action, ...]


@dataclass(frozen=True)
class Review:
    token: str
    selection: Selection
    proposed: str
    changed: bool
    location: str = "BrOS"


@dataclass(frozen=True)
class Result:
    consumed: bool = False
    action: Action | None = None
    selection: Selection | None = None


@dataclass(frozen=True)
class _Target:
    generation: str
    devices: tuple[Endpoint, ...]
    control: Control
    original: str

    @property
    def key(self):
        if self.control == Control.CAPS:
            return ("all-keyboards", self.control.name)
        return (self.devices[0].profile, self.control.name)


@dataclass(frozen=True, repr=False)
class CapsPolicy:
    """The trusted keyboard adapter's view of one preference on this seat."""

    action: Action
    revision: int
    _owner: str
    _target: _Target


@dataclass(frozen=True, repr=False)
class Route:
    """A local compositor binding for one attachment. Never serialize to the UI."""

    connection: str
    control: Control
    deadline: float | None
    _owner: str
    _target: _Target
    _revision: int
    _request: str | None
    _action: Action


def _id(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{32}", value))


def _one(seat, connection):
    if seat.active is not True or not _id(seat.generation) or not _id(connection):
        raise Unavailable("Choose a connected device on this desktop.")
    items = [device for device in seat.devices if device.connection == connection]
    if len(items) != 1 or not _id(items[0].profile) or sum(
            device.profile == items[0].profile for device in seat.devices) != 1:
        raise Unavailable("I can’t tell these devices apart.")
    return items[0]


def _original(device, control):
    allowed = {"mouse": MOUSE, "keyboard": KEYBOARD}.get(device.kind, ())
    choices = [button.original for button in device.buttons if button.control is control]
    if control not in allowed or len(choices) != 1 or not (original := _display(choices[0], "")):
        raise Unavailable("This button can’t be assigned on this device.")
    return original


def _target(seat, connection, control):
    device = _one(seat, connection)
    original = _original(device, control)
    if control is Control.CAPS:
        keyboards = tuple(sorted((d for d in seat.devices if d.kind == "keyboard"),
                                 key=lambda d: d.connection))
        if seat.caps_supported is not True or any(
                _original(_one(seat, d.connection), control) != original for d in keyboards):
            raise Unavailable("Caps Lock needs support on every keyboard.")
        return _Target(seat.generation, keyboards, control, original)
    return _Target(seat.generation, (device,), control, original)


def _options(seat, control):
    named = tuple(a for a in Action if a in seat.actions and a not in (Action.OFF, Action.DEFAULT)
                  and (a is not Action.ESCAPE or control is Control.CAPS))
    return (Action.DEFAULT,) + ((Action.OFF,) if control is Control.CAPS else ()) + named


class Bindings:
    """One seat service. The UI sees selections, never raw profile IDs or device paths."""

    def __init__(self, folder: Path, seat: Callable[[], Seat], *, clock=time.monotonic):
        self._db = open_settings(folder, "buttons.sqlite")
        self._db.execute("""CREATE TABLE IF NOT EXISTS bindings(
            profile TEXT, control TEXT, action TEXT NOT NULL, revision INTEGER NOT NULL,
            PRIMARY KEY(profile,control))""")
        self._seat = seat
        self._clock = clock
        self._held = set()
        self._owner = secrets.token_hex(16)
        self._undo = None
        self.cancel()

    def close(self):
        self.cancel()
        self._held.clear()
        self._db.close()

    def cancel(self):
        """Escape, Cancel and leaving the editor use the same path."""
        self._capture = self._selection = self._draft = None

    def changed(self):
        """The trusted seat calls this on detach, lock and focus protection changes."""
        self.cancel()
        self._undo = None
        self._owner = secrets.token_hex(16)
        self._held.clear()

    def _stored(self, key):
        row = self._db.execute("SELECT action,revision FROM bindings WHERE profile=? AND control=?", key).fetchone()
        if row is None:
            return Action.DEFAULT, 0
        if type(row[1]) is not int or not 0 < row[1] < 2**63 - 1:
            raise Unavailable("This shortcut needs review.")
        try:
            return Action(row[0]), row[1]
        except ValueError as error:
            raise Unavailable("This shortcut needs review.") from error

    def listen(self, connection):
        self.cancel()
        seat = self._seat()
        device = _one(seat, connection)
        allowed = []
        for control in Control:
            try:
                _target(seat, connection, control)
            except Unavailable:
                continue
            allowed.append(control)
        if not allowed:
            raise Unavailable("This device has no buttons I can assign.")
        request = Listening(secrets.token_hex(16), _display(device.name, device.kind),
                            tuple(allowed), self._clock() + 8)
        self._capture = (request, seat.generation, device)
        return request

    def select(self, connection, control):
        self.cancel()
        seat = self._seat()
        target = _target(seat, connection, control)
        return self._selection_for(seat, target, *self._stored(target.key))

    def _selection_for(self, seat, target, current, revision):
        control = target.control
        name = (f"All keyboards ({len(target.devices)})" if control is Control.CAPS
                else _display(target.devices[0].name, target.devices[0].kind))
        view = Selection(secrets.token_hex(16), name, control.value, target.original,
                         target.original if current is Action.DEFAULT else LABELS[current], _options(seat, control))
        self._selection = (view, target, current, revision, self._clock() + 60)
        return view

    def _verify(self, target, action, current, revision):
        seat = self._seat()
        if (_target(seat, target.devices[0].connection, target.control) != target
                or action not in _options(seat, target.control)
                or self._stored(target.key) != (current, revision)):
            raise Unavailable("The device or shortcut changed. Review it again.")

    def preview(self, token, action):
        self._draft = None
        if not self._selection or token != self._selection[0].token:
            raise Unavailable("Choose a button first.")
        view, target, current, revision, deadline = self._selection
        if self._clock() >= deadline or action not in view.actions:
            raise Unavailable("Choose an available shortcut.")
        self._verify(target, action, current, revision)
        proposed = target.original if action is Action.DEFAULT else LABELS[action]
        review = Review(secrets.token_hex(16), view, proposed, current is not action)
        if current is not action:
            self._draft = (review.token, target, current, action, revision, deadline)
        return review

    def _change(self, request, token):
        if not request or token != request[0] or self._clock() >= request[-1]:
            raise Unavailable("Review the change first.")
        _, target, current, action, revision, deadline = request
        self._db.execute("BEGIN IMMEDIATE")
        try:
            self._verify(target, action, current, revision)
            # Waiting for the writer lock or rechecking the seat can consume
            # the rest of the review window. This applies to Undo as well.
            if self._clock() >= deadline:
                raise Unavailable("Review the change first.")
            self._db.execute("""INSERT INTO bindings VALUES(?,?,?,?)
                ON CONFLICT(profile,control) DO UPDATE SET action=excluded.action, revision=excluded.revision""",
                             (*target.key, action.value, revision + 1))
            self._verify(target, action, action, revision + 1)
            if self._clock() >= deadline:
                raise Unavailable("Review the change first.")
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise
        return secrets.token_hex(16), target, action, current, revision + 1, self._clock() + 60

    def apply(self, token):
        request = self._draft
        self.cancel()
        self._undo = self._change(request, token)
        return self._undo[0]

    def undo(self, token):
        request, self._undo = self._undo, None
        self.cancel()
        self._change(request, token)

    def caps_policy(self):
        """Read without disturbing a review or listening session.

        This is saved intent. Only the keyboard adapter can say what is active.
        It must withdraw its own mapping on an unavailable or stale policy.
        """
        seat = self._seat()
        first = next((d for d in seat.devices if d.kind == "keyboard"), None)
        if first is None:
            raise Unavailable("Connect a keyboard to use Caps Lock.")
        target = _target(seat, first.connection, Control.CAPS)
        action, revision = self._stored(target.key)
        if action not in _options(seat, Control.CAPS):
            raise Unavailable("This Caps Lock choice is unavailable.")
        return CapsPolicy(action, revision, self._owner, target)

    def caps_current(self, policy):
        """Recheck a worker's policy across an asynchronous keymap change."""
        try:
            return type(policy) is CapsPolicy and policy == self.caps_policy()
        except (Unavailable, sqlite3.Error):
            return False

    def _listening(self, seat):
        if self._capture:
            request, generation, device = self._capture
            if (self._clock() >= request.deadline or generation != seat.generation
                    or not seat.active or device not in seat.devices):
                self.cancel()
            else:
                return request, device
        return None, None

    def _route(self, seat, connection, control, read):
        request, device = self._listening(seat)
        target = _target(seat, connection, control)
        action, revision = read(target.key)
        if request and connection == device.connection and control in request.controls:
            return Route(connection, control, request.deadline, self._owner, target, revision, request.token, action)
        # XKB translates Caps to Escape for the real application. Registering
        # an action here would swallow the press or deliver Escape twice.
        if action in (Action.DEFAULT, Action.ESCAPE) or action not in _options(seat, control):
            return None
        return Route(connection, control, None, self._owner, target, revision, None, action)

    def routes(self):
        """Only assigned or explicitly requested controls need a binding.

        Refresh on changes and on the earliest capture deadline. The compositor
        must also enforce that deadline locally, even if this worker is busy.
        """
        seat = self._seat()
        self._listening(seat)
        # Every attachment governed by the all-keyboard rule needs the same
        # revision, even if a separate editor commits mid-refresh.
        read = cache(self._stored)
        routes = []
        for device in seat.devices:
            for button in device.buttons:
                try:
                    route = self._route(seat, device.connection, button.control, read)
                except Unavailable:
                    continue
                except sqlite3.Error:
                    return ()
                if route is not None:
                    routes.append(route)
        return tuple(routes)

    def _fire(self, seat, route):
        if route.deadline is not None:
            # Reading the settings store may itself have taken us past the deadline.
            if self._clock() >= route.deadline:
                self.cancel()
                return Result()
            self.cancel()
            selected = self._selection_for(seat, route._target, route._action, route._revision)
            return Result(True, selection=selected)
        return Result(True, None if route._action is Action.OFF else route._action)

    def trigger(self, route):
        """One compositor press, already paired and debounced by its input owner.

        Never reinterpret a queued press as a new assignment or a later capture.
        Controllers that supply both edges instead use press and release.
        """
        if not isinstance(route, Route) or route._owner != self._owner:
            return Result()
        try:
            seat = self._seat()
            current = self._route(seat, route.connection, route.control, self._stored)
            if current == route:
                return self._fire(seat, current)
        except (Unavailable, sqlite3.Error):
            pass
        return Result()

    def press(self, connection, control, *, repeat=False):
        """Only trusted, named non-text controls enter. A normal press falls through."""
        if not isinstance(control, Control) or not _id(connection):
            return Result()
        key = (connection, control)
        if repeat or key in self._held:
            return Result(consumed=key in self._held)
        try:
            seat = self._seat()
            route = self._route(seat, connection, control, self._stored)
            if route is None:
                return Result()
            result = self._fire(seat, route)
        except (Unavailable, sqlite3.Error):
            return Result()
        if result.consumed:
            self._held.add(key)
        return result

    def release(self, connection, control):
        if not _id(connection) or not isinstance(control, Control) or (connection, control) not in self._held:
            return False
        self._held.remove((connection, control))
        return True

