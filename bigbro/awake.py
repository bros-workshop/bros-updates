"""A bounded screen hold. Zone owns the clock, including after the glass closes."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time

from actions import Cards
from controls import ROOT
from notices import quiet
from playback import duration, ends
import words as w


MAX_MINUTES = 24 * 60
SCREEN = r"(?:(?:the|my|this) )?(?:screen|display|monitor)"
MACHINE = r"(?:(?:the|my|this) )?(?:computer|laptop|pc)"
KEEP = rf"(?:stay awake|keep (?:it|{MACHINE}|{SCREEN}) awake|(?:keep|leave) {SCREEN} on|keep {MACHINE} from sleeping)"


def intent(text):
    plain = text.removeprefix("bro ")
    if plain in {"stay awake status", "stay-awake timer", "when does the stay awake timer end",
                 "is the screen being kept awake", "is the screen set to stay on", "how long will the screen stay on",
                 "is a stay awake timer running", "is stay awake on", "how long will you keep it awake",
                 "how much time is left on the stay awake timer", "how long will my screen stay on"}:
        return "awake.status", {}
    if plain in {"let it sleep", "you can sleep again", "sleep normally", "allow sleep", "stop keeping it awake",
                 "end the screen timer", "end the stay awake timer", "end the stay-awake timer",
                 "stop keeping the screen on", "let the computer sleep", "let my laptop sleep"}:
        return "awake.resume", {}
    if (plain in {"i am presenting", "i am giving a presentation", "presentation mode", "keep the screen from going dark",
                  "my screen keeps going dark during presentations", "the screen keeps going dark while i present"}
            or re.fullmatch(rf"(?:how (?:can|do) i |i (?:can not|cannot) ){KEEP}", plain)):
        return "awake.choices", {}
    match = re.fullmatch(rf"{KEEP}(?: (?:for (?:the next )?)?(.+))?", plain)
    if not match:
        return None
    length = match[1]
    if not length or re.fullmatch(r"(?:a (?:little )?(?:bit|while)|(?:(?:this|my|the) )?(?:presentation|meeting|talk)|"
                                  r"while i (?:present|am presenting|give (?:a|my) presentation))", length):
        return "awake.choices", {}
    if re.search(r"\b(?:download|finish\w*|export\w*|overnight|away|copying|gone)\b", length):
        return None  # The finish-while-away brief also checks power and the lid.
    return "awake.hold", {"minutes": length_in_minutes(length)}


def length_in_minutes(length):
    # Lingo's bare numbers default to minutes. Here they could be an
    # ordinal or a time of day, so a duration always needs its unit.
    minutes = quiet.minutes(length.split()) if not length.isdecimal() else 0
    return minutes if 1 <= minutes <= MAX_MINUTES else 0


def call(*args, lock=False):
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL if lock else subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, timeout=10 if lock else 2)
        if result.returncode == 0:
            return (result.stdout or "").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    return None


def zone(*args):
    return call(ROOT / "zone/bin/bro-zone", *args)


def bouncer():
    # bro-lock can fall back to a different locker even for --status. Use only
    # Bouncer's own checked interface and never start a locker to probe for it.
    lib = Path(os.environ.get("HYPRBRO_LIB") or Path.home() / ".local/lib/hyprbro")
    for binary in (lib / "bouncer/bouncer", ROOT / "bouncer/build/bouncer"):
        if binary.is_file() and os.access(binary, os.X_OK):
            return binary
    return None


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def end(at):
    return ends(at).replace(" AM", "\u00a0AM").replace(" PM", "\u00a0PM")


@dataclass(frozen=True)
class Timer:
    revision: int
    ticket: int
    ready: bool
    seconds: int = field(compare=False)
    observed: float = field(default_factory=clock, compare=False)

    def left(self):
        return max(0, self.seconds - (clock() - self.observed))

    def deadline(self):
        return int(time.time() + self.left())


def read():
    try:
        data = json.loads(zone("status", "--json") or "")
        info = data["inhibit"]
        seconds = info["user_s"]
        revision, ticket = info.get("revision", 0), info.get("ticket", 0)
        if (any(type(value) is not int for value in (seconds, revision, ticket)) or not -1 <= seconds <= 2**34
                or not 0 <= revision < 2**64 or not 0 <= ticket < 2**64
                or ticket and not (revision and 0 < seconds <= MAX_MINUTES * 60)):
            return None
        ready = data.get("locked") is False and data.get("screens_off") is False and data.get("saver_pid") == 0
        return Timer(revision, ticket, ready, seconds)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


@dataclass(frozen=True)
class Change:
    before: Timer
    minutes: int  # Zero ends this exact hold.

    @property
    def ability(self):
        return "awake.hold" if self.minutes else "awake.resume"

    def command(self):
        return w.AWAKE_COMMAND.format(length=duration(self.minutes * 60)) if self.minutes else w.AWAKE_STOP


@dataclass(frozen=True)
class Lock:
    ability = "awake.lock"
    before: Timer


class Awake(Cards):
    label = w.AWAKE
    intent = staticmethod(intent)
    shortcuts = {"awake-status": ("awake.status", {})}

    def active(self):
        if self.undo and not self.undo.before.left():
            self.undo = None
        return self.undo

    def recover(self):
        # Only on an explicit request. A plain Zone timer has no ticket.
        state = read()
        if state and state.ticket:
            self.undo = Change(state, 0)
        return self.undo

    def retry(self, title, body=""):
        return dict(title=title, body=body, eyebrow=w.AWAKE, phase="failed",
                    choices=[self.button(w.RETRY, None, "restore")])

    def length_reply(self, text):
        # Accept a different length only while our duration buttons are
        # visible. Keep the snapshot that was shown with those buttons.
        if not self.options or not all(isinstance(c, Change) and c.minutes for c in self.options.values()):
            return None
        if minutes := length_in_minutes(text.removeprefix("for ")):
            return self.preview(Change(next(iter(self.options.values())).before, minutes))
        return None

    def running(self, state):
        deadline = state.deadline()
        view = dict(eyebrow=w.AWAKE, command=self.command("zone"), body=w.AWAKE_ELSEWHERE)
        if state.seconds < 0:
            return dict(view, title=w.AWAKE_MANUAL)
        view.update(title=w.AWAKE_UNTIL.format(end=end(deadline)), deadline=deadline, deadlineAction="awake-status")
        if state.ticket:
            self.undo = Change(state, 0)
            choices = [self.button(w.PUT_BACK, self.undo, "undo")]
            if state.ready and bouncer():
                choices.append(self.button(w.AWAKE_LOCK, Lock(state), "lock"))
            view.update(body=w.AWAKE_ACTIVE, choices=choices)
        return view

    def plan(self, name, minutes=0):
        state = read()
        if not state:
            return self.retry(w.AWAKE_MISSING)
        self.undo = Change(state, 0) if state.ticket else None
        if self.undo and name == "awake.resume":
            return self.preview(self.undo)
        if self.undo and name == "awake.lock":
            return self.preview(Lock(state))
        if state.seconds:
            return self.running(state)
        valid = 1 <= minutes <= MAX_MINUTES
        if not state.revision:
            code = Change(state, minutes if valid else 60).command()
            return dict(eyebrow=w.AWAKE, title=w.AWAKE_OLDER.format(command=code), body=w.AWAKE_SCOPE, command=code)
        if not state.ready:
            return self.retry(w.AWAKE_NOT_READY)
        if name == "awake.hold" and valid:
            return self.preview(Change(state, minutes))
        choosing = name in ("awake.choices", "awake.hold")
        body = w.AWAKE_LENGTH if name == "awake.hold" else w.AWAKE_SCOPE
        return dict(eyebrow=w.AWAKE, title=w.AWAKE_ASK if choosing else w.AWAKE_OFF,
                    body=body if choosing else w.AWAKE_AGAIN, command="" if choosing else self.command("zone"),
                    choices=[self.button(duration(n * 60), Change(state, n)) for n in (30, 60, 120)])

    def sample(self, item):
        if isinstance(item, Lock):
            return dict(eyebrow=w.PREVIEW, title=w.AWAKE_LOCK_ASK, command=self.command("lock"),
                        body=w.AWAKE_LOCK_SCOPE.format(end=end(item.before.deadline())))
        title = w.AWAKE_FOR.format(length=duration(item.minutes * 60)) if item.minutes else w.AWAKE_END
        return dict(eyebrow=w.PREVIEW, title=title, command=item.command(),
                    body=w.AWAKE_REVIEW if item.minutes else w.AWAKE_RESUME)

    def preview(self, item):
        if item is None:
            return self.plan("awake.status")
        if item.before != read():
            return self.retry(w.AWAKE_STALE)
        view = self.sample(item)
        if isinstance(item, Lock):
            if not item.before.ready or not bouncer():
                return self.retry(w.AWAKE_LOCK_CHECK)
            return self.offer(item, **view, confirm=w.AWAKE_LOCK)
        deadline = time.time() + item.minutes * 60 if item.minutes else item.before.deadline()
        target = w.AWAKE_TARGET.format(end=end(deadline))
        return self.offer(item, **view, source=w.AWAKE_NORMAL if item.minutes else target,
                          target=target if item.minutes else w.AWAKE_NORMAL,
                          confirm=w.AWAKE_START if item.minutes else w.PUT_BACK)

    def commit(self, change, *, until=None):
        before = change.before
        if before != read():
            return self.retry(w.AWAKE_STALE)
        if isinstance(change, Lock):
            binary = bouncer()
            if binary and before.ready and before.ticket:
                call(binary, "lock", "-d", lock=True)
                if call(binary, "lock", "--status") == "locked":
                    return dict(kind="result", title=w.AWAKE_LOCKED, handoff=True)
            return self.retry(w.SETTING_FAILED, w.AWAKE_LOCK_CHECK)

        seconds = change.minutes * 60
        if until is not None and seconds:
            seconds = min(seconds, until - int(time.time()))
            if seconds <= 0:
                return self.retry(w.AWAKE_STALE)
        ticket = (secrets.randbits(48) or 1) if seconds else before.ticket
        start = clock()
        zone("inhibit", f"hold:{before.revision}:{ticket}:{seconds}")
        state = read()
        revision = before.revision + 1
        if not seconds:
            if state and state.revision == revision and not state.ticket and not state.seconds:
                self.undo = None
                return dict(kind="result", eyebrow=w.VERIFIED, title=w.AWAKE_RESTORED, command=change.command())
            return self.retry(w.SETTING_FAILED)
        if state and state.revision == revision and state.ticket == ticket:
            if seconds - (clock() - start) - 1 <= state.seconds <= seconds:
                return dict(self.running(state), kind="result", eyebrow=w.VERIFIED, command=change.command())
        if not state or state.ticket == ticket:
            # A lost reply is not proof of failure. Only this ticket can be
            # rolled back, even if someone changed the switch in the meantime.
            zone("inhibit", f"hold:{revision}:{ticket}:0")
            actual = read()
            if actual and actual.revision == revision + 1 and not actual.ticket and not actual.seconds:
                return self.retry(w.SETTING_FAILED, w.AWAKE_RESTORED)
        return self.retry(w.SETTING_FAILED)
