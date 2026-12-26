"""The last change, kept for a while after Big Bro closes, so “put it back” still means something from the couch.

One private file in the session's own memory, gone at sign-out. It holds the owner's typed proposal and never a command.
The owner compares it with what is there now before anything moves, so a stale one can only be refused.
"""
from dataclasses import fields, is_dataclass
import os
from pathlib import Path
import time

from controls import INHERIT, Control, Observed, lookup
from notices import quiet
from send import choice
import awake
import backlight
import bar_clock
import doing
import mics
import playback
import players
import plans
import plugged
import power
import preferences
import private_json
import quiet_time
import screen
import sound
import speakers
import timer_cards

KEEP = 15 * 60
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError)
KNOWN = {f"{kind.__module__}.{kind.__name__}": kind for kind in (
    Observed, awake.Change, awake.Timer, backlight.Change, backlight.Panel, bar_clock.Change, bar_clock.Clock,
    choice.Choice, doing.Do, players.Player, playback.Move, playback.Output, playback.Route, plans.Plan, plans.Power, plans.Step,
    plugged.Radio, mics.Mic, mics.Switch,
    power.Change, power.Reading, preferences.Change, quiet.Status, quiet_time.Change, quiet_time.Restore,
    screen.Reading, screen.Timed, sound.Change, sound.Level, speakers.Switch, timer_cards.Change)}


def path():
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if not os.path.isabs(runtime):
        raise ValueError("no session folder")
    return Path(runtime) / "bros-bigbro-put-back.json"


def pack(value):
    if value is INHERIT:
        return ["inherit"]
    if isinstance(value, Control):
        return ["control", value.area, value.key]
    name = f"{type(value).__module__}.{type(value).__name__}"
    if name in KNOWN:
        return [name, *map(pack, (getattr(value, f.name) for f in fields(value)) if is_dataclass(value) else value)]
    if type(value) is tuple:
        return ["tuple", *map(pack, value)]
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise TypeError(name)


def unpack(value):
    if not isinstance(value, list):
        return value
    name, *parts = value
    if name == "inherit":
        return INHERIT
    if name == "control":
        control = lookup(*parts)
        if not control:
            raise ValueError("no such setting now")
        return control
    parts = map(unpack, parts)
    return tuple(parts) if name == "tuple" else KNOWN[name](*parts)


def keep(owner, change):
    """Remember this owner's return, or forget the last one when there is nothing to put back."""
    try:
        if change is None:
            path().unlink(missing_ok=True)
        else:
            private_json.write(path(), dict(at=int(time.time()), owner=owner, change=pack(change)))
    except ERRORS:
        # Closing the glass is then the end of this one. It never becomes somebody else's change.
        try:
            path().unlink(missing_ok=True)
        except ERRORS:
            pass


def kept():
    record = private_json.read(path())
    if not 0 <= time.time() - record["at"] <= KEEP:
        raise ValueError("too long ago")
    return record["owner"], unpack(record["change"])
