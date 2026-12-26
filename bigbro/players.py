"""Only the local player that offered a pause. No media titles, paths or URLs in receipts."""
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
import re
import subprocess
import time

BUS = "org.freedesktop.DBus"
MPRIS = "org.mpris.MediaPlayer2"
PLAYER = MPRIS + ".Player"
PATH = "/org/mpris/MediaPlayer2"
UNIQUE = re.compile(r":[0-9]{1,12}\.[0-9]{1,12}")


class Unavailable(Exception):
    pass


def call(*args):
    if not os.getenv("DBUS_SESSION_BUS_ADDRESS", "").startswith("unix:"):
        raise Unavailable
    try:
        reply = subprocess.run(["/usr/bin/busctl", "--user", "--no-pager", "--auto-start=no",
                                "--timeout=400ms", "--json=short", "call", *args], check=True,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=1)
        if reply.stdout:
            return json.loads(reply.stdout)["data"][0]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError) as error:
        raise Unavailable from error


@dataclass(frozen=True)
class Player:
    owner: str
    app: str
    track: str
    playing: bool
    position: int = field(compare=False)
    remaining: int = field(compare=False)


def inspect(owner):
    if not isinstance(owner, str) or not UNIQUE.fullmatch(owner):
        raise Unavailable
    try:
        data = call(owner, PATH, BUS + ".Properties", "GetAll", "s", PLAYER)
        status = data["PlaybackStatus"]["data"]
        if status not in ("Playing", "Paused") or not all(data[k]["data"] is True for k in ("CanPlay", "CanPause", "CanControl")):
            raise Unavailable
        name = call(owner, PATH, BUS + ".Properties", "Get", "ss", MPRIS, "Identity")["data"]
        if not re.fullmatch(r"[\w][\w .()+-]{0,47}", name) or " ".join(name.split()) != name:
            raise Unavailable
        meta = data["Metadata"]["data"]
        track = meta["mpris:trackid"]["data"]
        if not track.startswith("/") or track in ("/", "/org/mpris/MediaPlayer2/TrackList/NoTrack"):
            raise Unavailable
        position = data["Position"]["data"]
        length = meta.get("mpris:length", {}).get("data", 0)
        if type(position) is not int or type(length) is not int or min(position, length) < 0:
            raise Unavailable
        key = hashlib.sha256(f"{track}\0{length}".encode()).hexdigest()
        minutes = math.ceil((length - position) / 60_000_000) if position < length <= 86_400_000_000 else 0
        return Player(owner, name, key, status == "Playing", position, minutes)
    except (TypeError, KeyError, ValueError, AttributeError) as error:
        raise Unavailable from error


def playing():
    return find(True)


def paused():
    return find(False)


def find(running):
    try:
        names = call(BUS, "/org/freedesktop/DBus", BUS, "ListNames")
        if not isinstance(names, list):
            return []
    except Unavailable:
        return []
    result = {}
    stop = time.monotonic() + 1
    for name in names:
        if time.monotonic() >= stop or len(result) >= 8:
            break
        if not isinstance(name, str) or not name.startswith(MPRIS + "."):
            continue
        try:
            owner = call(BUS, "/org/freedesktop/DBus", BUS, "GetNameOwner", "s", name)
            item = inspect(owner)
            if item.playing is running:
                result[item.owner] = item
        except Unavailable:
            continue
    return list(result.values())


def apply(before):
    """Use Pause / Play, never a toggle. A sought, replaced or resumed track belongs to the person."""
    now = inspect(before.owner)
    if now != before or not now.playing and abs(now.position - before.position) > 250_000:
        return None
    try:
        call(before.owner, PATH, PLAYER, "Pause" if now.playing else "Play")
    except Unavailable:
        pass
    for delay in (0, .08, .2):
        if delay:
            time.sleep(delay)
        try:
            after = inspect(before.owner)
        except Unavailable:
            continue
        if after.track != before.track or after.app != before.app:
            return None
        if after.playing != before.playing:
            return after
    raise Unavailable
