"""Named animation events sent to the local Boombox watcher."""

import math
import os
from pathlib import Path
import socket
import time
from motion_events import from_marker

SURFACES = {"bar", "window", "floor", "air"}


class Foley:
    def __init__(self):
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        self.control = runtime / "hyprbro-boombox/control"
        self.active = False

    def _post(self, event, parameter=""):
        if os.environ.get("HYPRBRO_NO_LIVE") == "1":
            return False
        packet = f"bruddy {time.monotonic():.6f} {event} {parameter}"
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
                sock.setblocking(False)
                sock.sendto(packet.encode("ascii"), str(self.control))
        except (OSError, UnicodeError):
            return False
        return True

    def emit(self, name, *, surface=None, speed=None):
        if name in ("roll_start", "roll_update"):
            if speed is None or not math.isfinite(speed) or not 0 <= speed <= 1:
                return
            parameter = f"{speed:.3f}"
        else:
            parameter = surface if surface in SURFACES else ""
        self.active |= self._post(name, parameter)

    def stop(self):
        if self.active:
            self.active = False
            self._post("stop")


def markers(clip, previous_elapsed, elapsed, *, play_until=None):
    """Yield (absolute clip time, event) once per crossing, only while current.

    Start with previous_elapsed < 0 to include t=0. A walk can end mid-cycle:
    pass its travel duration as play_until to keep the settling pose silent.
    """
    length = clip["duration"]
    then = max(previous_elapsed, elapsed - .10)
    end = elapsed if play_until is None else min(elapsed, play_until)
    loops = clip.get("loop") or clip.get("cycle")
    first = max(0, int(then // length)) if loops else 0
    last = max(0, int(end // length)) if loops else 0
    crossed = []
    for cycle in range(first, last + 1):
        for marker in clip.get("foley", ()):
            t = marker["t"]
            if 0 <= t <= length and (not loops or t < length):
                absolute = cycle * length + t
                if then < absolute <= end:
                    crossed.append((absolute, marker["event"]))
    yield from sorted(crossed)


WIRE_NAMES = {
    "footstep": "step", "land": "land", "jump": "jump_takeoff", "catch": "ledge_grab",
    "sit": "perch_sit", "stand": "perch_stand", "magic_move_start": "fold_out",
    "magic_move_end": "fold_in", "board_stop": "roll_stop",
    "mantle": "mantle", "bounce": "bounce", "phone_key": "phone_key",
    "wall_step": "wall_step", "float_start": "float_start", "float_continue": "float_continue",
}


def deliver(sender, name, surface, data):
    """Bridge shared motion events to the current Boombox protocol."""
    if name == "board_roll":
        sender.emit("roll_" + data["phase"], speed=data["speed"])
    elif name in WIRE_NAMES:
        sender.emit(WIRE_NAMES[name], surface=surface)


def authored_events(clip_name, contacts):
    """Compatibility wrapper for callers that already hold raw contact pairs."""
    cues = (from_marker(clip_name, at, name) for at, name in contacts)
    return [(cue.at, WIRE_NAMES[cue.name]) for cue in cues if cue and cue.name in WIRE_NAMES]
