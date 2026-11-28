"""Bound the first-login reveal and consume the welcome cue before trying audio."""

import os
import shutil
import subprocess
import time

from settings import STATE, WELCOME_MARKER, WELCOME_TICKET

ARRIVAL_SECONDS = 10
AUDIO_SECONDS = 3


def eligible():
    if WELCOME_MARKER.exists() or not WELCOME_TICKET.is_file() or not (STATE / "installed/welcome").is_file():
        return False
    try:
        return "adopt=0" in (STATE / "installed/boombox").read_text().splitlines()
    except OSError:
        return False


def consume():
    """Durable at-most-once claim, including a mute or missing-sink outcome."""
    WELCOME_MARKER.parent.mkdir(parents=True, exist_ok=True)
    try:
        with WELCOME_MARKER.open("x") as file:
            file.write("first welcome opportunity consumed\n")
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        return False
    for directory in (WELCOME_MARKER.parent, WELCOME_MARKER.parent.parent):
        fd = os.open(directory, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return True


def sink_ready():
    """True for an audible default sink, False for muted, None while unavailable."""
    if shutil.which("wpctl") is None:
        return False
    try:
        result = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], check=True,
                                capture_output=True, timeout=.20)
        if result.stdout.startswith(b"Volume:"):
            return b"[MUTED]" not in result.stdout and float(result.stdout.split()[1]) > 0
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return None


class Arrival:
    def __init__(self, now=None):
        self.started = time.monotonic() if now is None else now
        self.deadline = self.started + ARRIVAL_SECONDS
        self.audio_deadline = None
        self.surface_since = None
        self.presented = False

    def step(self, layers, ready_sink, *, clock=time.monotonic, claim=consume):
        """Return wait, play or skip. A successfully mapped Welcome consumes the ticket."""
        now = clock()
        if self.audio_deadline is None:
            if now >= self.deadline:
                # Welcome failed to arrive during this login. Do not turn a later login into a delayed cue.
                claim()
                return "skip"
            if not self.presented:
                if layers is None or "bro-welcome" not in layers or "hyprbro-entrance" in layers:
                    self.surface_since = None
                    return "wait"
                if self.surface_since is None:
                    self.surface_since = now
                if now - self.surface_since < .15 or now - self.started < .55:
                    return "wait"
            if not claim():
                return "skip"
            self.audio_deadline = now + AUDIO_SECONDS
        if now >= self.audio_deadline:
            return "skip"
        ready = ready_sink()
        if clock() >= self.audio_deadline or ready is False:
            return "skip"
        return "play" if ready else "wait"
