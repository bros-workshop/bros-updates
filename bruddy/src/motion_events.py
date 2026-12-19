"""Shared motion cues and the local, read-only desktop pet event stream."""
from dataclasses import dataclass, field
import hashlib
import json
import os
import selectors
import socket
import struct


NAMES = frozenset({
    "footstep", "bounce", "land", "slide_start", "slide_stop", "jump", "catch",
    "mantle", "sit", "stand", "prop_out", "prop_away", "board_push", "board_roll",
    "board_stop", "sack_kick", "sack_catch", "magic_move_start", "magic_move_end",
    "effect_reaction", "phone_key", "wall_step", "float_start", "float_continue",
})
PROPS = frozenset({
    "phone", "book", "popcorn", "hacky_sack", "longboard", "campfire", "tent",
    "umbrella", "plank", "ladder", "petal", "paper_airplane", "letter", "portal",
})
EFFECTS = frozenset({"hellfire", "dry_ice", "zalgo", "sakura", "window_burn", "code_rain"})
MAX_AGE = .10
STOP_CUES = frozenset({"board_stop", "slide_stop"})


@dataclass(frozen=True)
class Cue:
    at: float
    name: str
    data: dict = field(default_factory=dict)


def unit(value):
    return type(value) in (int, float) and 0 <= value <= 1


def authored_cue(at, name, data=None):
    """Validate public cue data at clip load. Surface and position come from the controller."""
    if not isinstance(name, str) or name not in NAMES:
        raise ValueError(f"unknown desktop pet event {name!r}")
    if data is not None and not isinstance(data, dict):
        raise ValueError(f"{name} data must be an object")
    data = {} if data is None else data.copy()
    fields = set()
    if name in {"land", "bounce"}:
        fields = {"impact"}
        if "impact" in data and not unit(data["impact"]):
            raise ValueError(f"{name} impact must be between zero and one")
    elif name in {"prop_out", "prop_away"}:
        fields = {"prop"}
        prop = data.get("prop")
        if not isinstance(prop, str) or prop not in PROPS:
            raise ValueError(f"{name} needs a known prop")
    elif name == "effect_reaction":
        fields = {"effect"}
        effect = data.get("effect")
        if not isinstance(effect, str) or effect not in EFFECTS:
            raise ValueError(f"{name} needs a known effect")
    elif name == "board_roll":
        fields = {"phase", "speed"}
        if data.get("phase") not in ("start", "update") or not unit(data.get("speed")):
            raise ValueError("board_roll needs a phase and speed between zero and one")
    if set(data)-fields:
        raise ValueError(f"unknown data for desktop pet event {name}")
    return Cue(at, name, data)


# Older clips already have contact markers. These aliases are the migration
# path for those markers, and the compatibility adapter uses the same mapping.
MARKERS = {
    "walk": {"heel_n": "footstep", "heel_f": "footstep"},
    "reach_ledge": {"toe_off": "jump", "catch_hands": "catch", "knee_hook_f": "mantle",
                    "foot_plant_f": "land", "leg_swing_n": "mantle", "foot_plant_n": "footstep"},
    "wall_walk": {"wall_plant_n": "wall_step", "wall_plant_f": "wall_step",
                  "foot_plant_f": "footstep", "foot_plant_n": "footstep"},
    "float_drift": {"drift_start": "float_start", "drift_cruise": "float_continue",
                    "drift_swell": "float_continue"},
    "wall_kick": {"kick_off": "jump", "land_feet": "land"},
    "camp_sit": {"hips_land": "sit"},
    "plank_read": {"plank_appear": ("prop_out", {"prop": "plank"}), "sit_on_plank": "sit",
                   "book_appear": ("prop_out", {"prop": "book"})},
    "fx_drip_leave": {"notice": ("effect_reaction", {"effect": "window_burn"}),
                      "book_close": ("prop_away", {"prop": "book"}),
                      "plank_away": ("prop_away", {"prop": "plank"})},
    "fx_dryice_toe": {"toe_touch_f": ("effect_reaction", {"effect": "dry_ice"})},
    "fx_hellfire_flare": {"recoil": ("effect_reaction", {"effect": "hellfire"})},
    "fx_hellfire_warm": {"notice": ("effect_reaction", {"effect": "hellfire"})},
    "fx_sakura_catch": {"notice": ("effect_reaction", {"effect": "sakura"}),
                        "catch_n": ("prop_out", {"prop": "petal"}),
                        "release_n": ("prop_away", {"prop": "petal"})},
    "fx_zalgo_sidestep": {"notice": ("effect_reaction", {"effect": "zalgo"})},
}


def from_marker(clip, at, marker):
    event = MARKERS.get(clip, {}).get(marker)
    if isinstance(event, tuple):
        return Cue(at, event[0], event[1])
    if event:
        return Cue(at, event)
    return None


def address(signature, uid=None):
    """Linux abstract socket scoped to the compositor instance."""
    scope = hashlib.sha256(signature.encode()).hexdigest()[:32]
    return f"\0bruddy-events.v1.{os.getuid() if uid is None else uid}.{scope}"


class EventStream:
    """Best effort fan-out. A blocked reader cannot stall animation."""

    def __init__(self, selector, signature):
        self.selector = selector
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_NONBLOCK)
        self.peers = set()
        self.sequence = 0
        try:
            self.listener.bind(address(signature))
            self.listener.listen(8)
            self.selector.register(self.listener, selectors.EVENT_READ, self)
        except BaseException:
            self.listener.close()
            raise

    def ready(self, sock):
        if sock is not self.listener:
            # A subscriber may only read. Readability means traffic or EOF.
            self.drop(sock)
            return
        try:
            peer, _ = sock.accept()
        except (BlockingIOError, ConnectionAbortedError):
            return
        try:
            cred = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            _, uid, _ = struct.unpack("3i", cred)
            if uid != os.getuid() or len(self.peers) >= 8:
                peer.close()
                return
            peer.setblocking(False)
            self.selector.register(peer, selectors.EVENT_READ, self)
            self.peers.add(peer)
        except OSError:
            peer.close()

    def emit(self, name, when, **data):
        self.sequence += 1
        if not self.peers:
            return
        packet = json.dumps({"v": 1, "seq": self.sequence, "t": when, "name": name, **data},
                            separators=(",", ":"), allow_nan=False).encode("utf-8")
        for peer in tuple(self.peers):
            try:
                peer.send(packet)
            except OSError:
                self.drop(peer)

    def drop(self, peer):
        self.peers.remove(peer)
        self.selector.unregister(peer)
        peer.close()

    def close(self):
        for peer in tuple(self.peers):
            self.drop(peer)
        self.selector.unregister(self.listener)
        self.listener.close()
