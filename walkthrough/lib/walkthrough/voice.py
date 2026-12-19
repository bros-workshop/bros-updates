"""The guide out loud in Show Me Around: which recording goes with this moment, and how long he'll be talking.

The overlay plays the clip (ui/Voice.qml), so the sound stops whenever the tour does and nothing extra runs. Here is only
the choice and the clock: the script and the recordings are in voice/ (house.toml says how a line is chosen). With sound
muted, missing or broken there is no clip, and the tour keeps the times it has without a voice."""
from __future__ import annotations

import subprocess
import time
import tomllib
from pathlib import Path

from . import env

CLIPS = env.COMP / "voice"
BREATH = 0.58           # plus the recording’s 160 ms release and the next 60 ms lead
CUT = 0.25              # includes the overlay’s 50 ms fade
SLACK = 1.5             # how late the overlay may be to say a clip ended


def seconds(path: Path) -> float:
    """An Ogg Opus file's length, from its first and last page. 0 when it isn't one."""
    try:
        data = path.read_bytes()
    except OSError:
        return 0.0
    head, last = data.find(b"OpusHead"), data.rfind(b"OggS")
    if head < 0 or last < 0 or len(data) < last + 14:
        return 0.0
    skip = int.from_bytes(data[head + 10:head + 12], "little")
    return max(0.0, (int.from_bytes(data[last + 6:last + 14], "little") - skip) / 48000)


def audible() -> bool:
    """There is somewhere for sound to go, and it isn't muted."""
    try:
        r = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True, timeout=1)
        return r.returncode == 0 and "MUTED" not in r.stdout and float(r.stdout.split()[1]) > 0
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return False


class Voice:
    def __init__(self, send, on: bool, keys: dict, shipped: dict, facts: dict):
        """`keys` and `shipped`: the tour's shortcuts by name (house.ACTIONS), this person's and the ones BrOS ships."""
        self.send, self.on, self.facts = send, on, facts
        try:
            with open(CLIPS / "house.toml", "rb") as fh:
                self.lines = tomllib.load(fh)["line"]
        except (OSError, KeyError, tomllib.TOMLDecodeError):
            self.lines = []
        self.usual = {n for n in keys if keys[n] and keys[n].lower() == shipped.get(n, "").lower()}
        self.works = True
        self.line = None            # what he is saying, or would be
        self.serial = self.helped = 0
        self.until = 0.0            # when he'll be done; while paused, `kept` holds what was left
        self.kept = None
        self.playing = False
        self.ready = 0.0        # earliest start after a cut or a natural ending

    def pick(self, beat: str, part: str, enter_only: bool = False) -> dict | None:
        fits = [x for x in self.lines if x["part"] == part and x.get("beat", "") in ("", beat)
                and set(x.get("usual", [])) <= (set() if enter_only and part == "turn" else self.usual)
                and not self.facts.get(x.get("nofact", ""))]
        if part == "help" and fits:
            self.helped += 1        # a different one each time
            return fits[(self.helped - 1) % len(fits)]
        return fits[0] if fits else None

    def say(self, beat: str, part: str, enter_only: bool = False) -> float:
        """Start the line for this moment, in place of any other. Returns its length, 0 if there's nothing to hear."""
        self.line = self.pick(beat, part, enter_only)
        return self.start()

    def start(self) -> float:
        if self.playing:
            self.hush()
        path = CLIPS / f"{self.line['id']}.opus" if self.line else None
        long = seconds(path) if path and self.on and self.works else 0.0
        if not long or not audible():
            self.hush()
            return 0.0
        self.serial += 1
        self.kept = None
        now = time.monotonic()
        delay = max(0.0, self.ready - now)
        long += delay
        self.playing = True
        self.until = now + long + SLACK
        self.send(ev="say", file=str(path), id=self.serial, delay=round(delay * 1000))
        return long

    def hush(self) -> None:
        if self.until:
            if self.playing:
                self.ready = time.monotonic() + CUT
                self.playing = False
            self.until, self.kept = 0.0, None
            self.send(ev="hush")

    def pause(self, on: bool) -> None:          # the overlay pauses the clip itself, with everything else
        if on and self.until and self.kept is None:
            self.kept = self.until - time.monotonic()
        elif not on and self.kept is not None:
            self.until, self.kept = time.monotonic() + self.kept, None

    def said(self, m: dict) -> None:
        """The overlay: that clip ended, or could not be played."""
        if m.get("id") != self.serial or not self.playing:
            return
        self.playing = False
        if not m.get("ok"):
            self.works, self.until = False, 0.0
        else:
            self.ready = self.until = time.monotonic() + BREATH

    def talking(self) -> bool:
        return self.kept is not None or time.monotonic() < self.until

    def left(self) -> float:
        return max(0.0, self.kept if self.kept is not None else self.until - time.monotonic())

    def switch(self, paused: bool = False) -> None:
        """The Voice button: off stops him mid-word, on says the line for this moment from its start (after a pause,
        once the tour goes on)."""
        self.on = not self.on
        self.works = self.works or self.on
        self.send(ev="voice", on=self.on)
        if self.on:
            self.start()
            self.pause(paused)
        else:
            self.hush()
