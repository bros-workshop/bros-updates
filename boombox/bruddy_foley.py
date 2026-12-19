"""Boombox's desktop pet sound bank and continuous wheel texture."""

from array import array
import json
import math
from pathlib import Path
import random
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core/lib"))
from product_names import DESKTOP_PET

BANK = Path(__file__).absolute().parent / "packs/bruddy"
# Shares of Boombox's master volume. Clear plays the bank at the master, the
# level every cue was auditioned at. Gentle is 2 dB under it, Hushed 5 dB.
LEVELS = {"off": 0, "hushed": .5623, "gentle": .7943, "clear": 1.}
# Names from before the third review. A saved setting or a spoken one still works.
LEGACY = {"very soft": "hushed", "soft": "hushed"}
SHIPPING_LEVEL = "gentle"
# Owner audition gate. Flip this for the release that first enables the pack.
APPROVED = False
DEFAULTS = {"bruddy-level": SHIPPING_LEVEL if APPROVED else "off",
            "bruddy-moves": True, "bruddy-props": True, "bruddy-magic": True}

PREVIEWS = {"bruddy-level": "land-edge", "bruddy-moves": "step-ledge",
            "bruddy-props": "sack-catch", "bruddy-magic": "fold-out"}

# Only the currently shared engine vocabulary is accepted over IPC.
EVENTS = {"jump_takeoff": "jump", "perch_sit": "sit", "perch_stand": "stand",
          "ledge_grab": "ledge-catch", "fold_out": "fold-out", "fold_in": "fold-in",
          "mantle": "mantle", "phone_key": "phone-type", "bounce": "bounce",
          "wall_step": "wall-walk", "float_start": "float", "float_continue": "float-bed",
          "float_hover": "float-bed", "board_push": "board-push", "sack_kick": "sack-kick",
          "sack_catch": "sack-catch", "sack_drop": "sack-drop", "petal_catch": "petal-catch",
          "warm_hands": "warm-hands"}
# The take the owner named best in his latest review of each cue.
PREFERRED = {"step-floor":2, "jump":3, "ledge-catch":1, "mantle":1, "step-ledge":3, "sit":2,
             "phone-out":2, "phone-type":3, "phone-away":2, "stand":3, "land-soft":1,
             "petal-catch":2, "board-push":3, "board-roll":1, "board-stop":2, "board-away":2,
             "pocket-out":3, "sack-kick":3, "sack-catch":2, "sack-drop":1, "bounce":1,
             "land-edge":2, "fold-in":3, "wall-walk":1, "float":3}
CONTACT_COOLDOWN = {"phone-type":.085,"step-floor":.15,"step-ledge":.15,
                    "wall-walk":.15,"mantle":.17}
# Boombox has one player for the pet. Between these authored contacts the gap is
# small, so the later cue takes the player. Any other cue waits for silence.
HANDOFFS = {("land-edge", "mantle"), ("mantle", "step-ledge"), ("float", "float-bed")}
# The float bed plays until a float_stop, or this long after its last float event.
DRIFT_LEASE = 4.0
DRIFT_EVENTS = {"float_continue": "cruise", "float_hover": "hover", "float_swell": "swell",
                "float_stop": "stop"}
RATE = 24000
# The most audio a live stream may queue ahead of the ear: one page, about 85 ms.
PIPE_BYTES = 4096


def event_cue(event, surface):
    if event in {"step", "land"}:
        if surface not in {"floor", "bar", "window"}:
            return None
        if event == "step":
            return "step-floor" if surface == "floor" else "step-ledge"
        return "land-soft" if surface == "floor" else "land-edge"
    return EVENTS.get(event)


def group(cue):
    if cue.startswith(("fold-", "wall-", "float", "warm-", "petal-")):
        return "bruddy-magic"
    if cue.startswith(("board-", "sack-", "ladder-", "umbrella-", "pocket-", "phone-")):
        return "bruddy-props"
    return "bruddy-moves"


def gain(data, cue):
    if data["pack"] == "off" or not data[group(cue)]:
        return 0
    return data["volume"] * LEVELS[data["bruddy-level"]]


def level_name(value):
    value = value.lower().replace("-", " ")
    return LEGACY.get(value, value)


def preview_gain(data, level):
    level = level_name(level)
    if level not in LEVELS:
        raise ValueError(f"Choose Off, Hushed, Gentle or Clear for {DESKTOP_PET} sounds.")
    return data["volume"] * LEVELS[level]


def setting(key, value):
    if value == "default":
        return DEFAULTS[key]
    if key == "bruddy-level":
        value = level_name(value)
        if value not in LEVELS:
            raise ValueError(f"Choose Off, Hushed, Gentle or Clear for {DESKTOP_PET} sounds.")
        return value
    if value not in ("true", "false", "on", "off"):
        raise ValueError(f"Choose on or off for this {DESKTOP_PET} sound group.")
    return value in ("true", "on")


class Takes:
    def __init__(self, seed=None):
        self.last = {}
        self.random = random.Random(seed)

    def sample(self, cue):
        previous = self.last.get(cue)
        options = [i for i in (1, 2, 3) if i != previous]
        # A repeated contact rotates evenly. Leaning on one take tires the ear.
        preferred = None if cue in CONTACT_COOLDOWN else PREFERRED.get(cue)
        if preferred in options:
            index = self.random.choices(options, weights=[3 if i==preferred else 1 for i in options])[0]
        else:
            index = self.random.choice(options)
        self.last[cue] = index
        return BANK / f"{cue}-{index}.wav", self.random.uniform(.92, 1.08)


def texture(path):
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            raise ValueError(f"Invalid {DESKTOP_PET} loop texture")
        road = array("h", wav.readframes(wav.getnframes()))
    if sys.byteorder == "big":
        road.byteswap()
    if len(road) < 2:
        raise ValueError(f"Empty {DESKTOP_PET} loop texture")
    return road


class Wheel:
    """Interpolate a periodic recording at changing speed and filter the contact."""
    done = False

    def __init__(self, path, speed):
        self.road = texture(path)
        self.pos = self.filter = self.speed = self.fade = 0.0
        self.target = speed

    def render(self, count):
        size = len(self.road)
        samples = array("h")
        for _ in range(count):
            self.speed += (self.target-self.speed) * .0015
            i = int(self.pos)
            fraction = self.pos - i
            raw = self.road[i] * (1-fraction) + self.road[(i+1) % size] * fraction
            alpha = .17 + .27*self.speed
            self.filter += alpha * (raw-self.filter)
            self.fade = min(1., self.fade + 1/(RATE*.030))
            motion = min(1., self.speed/.12)  # silence at rest
            samples.append(round(self.filter * self.fade * motion * (.66 + .34*self.speed)))
            self.pos = (self.pos + .59 + .83*self.speed) % size
        if sys.byteorder == "big":
            samples.byteswap()
        return samples.tobytes()


class Drift:
    """Loop the air bed under a float. It follows the clip's named beats."""
    LEVELS = {"cruise": .50, "hover": .38, "stop": 0.}

    def __init__(self, path, beat="cruise"):
        self.road = texture(path)
        self.pos = 0
        self.bump = self.filter = self.fade = 0.0
        # The lift before it has just let go, so the bed arrives at its level.
        self.level = self.target = self.LEVELS[beat]
        self.done = False

    def mark(self, beat):
        """Cruise or hover sets the resting level, a swell lifts it, stop lets it go."""
        if beat == "swell":
            self.bump = 1.
        else:
            self.target = self.LEVELS[beat]

    def render(self, count):
        size = len(self.road)
        samples = array("h")
        for _ in range(count):
            # A swell is about 6 dB. It crests a little under a tenth of a second
            # after its beat and is back at the resting level before the next
            # one. Rise, fall and release never step.
            self.bump *= .99988
            goal = self.target * (1 + 1.15*self.bump)
            self.level += (goal-self.level) * (.00090 if goal > self.level else
                                               .00030 if self.target else .00060)
            self.filter += (.34 + .40*self.level) * (self.road[self.pos]-self.filter)
            self.fade = min(1., self.fade + 1/(RATE*.025))
            samples.append(round(self.filter * self.level * self.fade))
            self.pos = (self.pos + 1) % size
        if not self.target and self.level < .003:
            self.done = True
        if sys.byteorder == "big":
            samples.byteswap()
        return samples.tobytes()


def speed_value(value):
    try:
        speed = float(value)
    except (ValueError, TypeError):
        return None
    return speed if math.isfinite(speed) and 0 <= speed <= 1 else None


def game_active(state):
    try:
        return json.loads((state / "send-desktop.json").read_text()).get("game") is True
    except (OSError, ValueError, AttributeError):
        return False
