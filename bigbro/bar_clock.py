"""The clock on the bar, written the way somebody says it. core/lib/clock_form.py reads the example, Top Shelf keeps it."""
from dataclasses import dataclass
import json
import re
import shlex
import subprocess

from actions import Cards
from controls import ROOT
import clock_form
import words as w

ASK = re.compile(r"(?:(?:bro|please|can you|could you) )*(?:(?:show|write) the (?:bar )?(?:clock|time)(?: (?:on|in) the bar)? as|"
                 r"make the (?:bar )?clock (?:say|read|look like)|(?:clock set|set clock) bar) (.+)", re.I | re.S)


def intent(text):
    match = ASK.fullmatch(re.sub(r"[ !?]+$|(?<!\.m)\.$", "", text.strip()))
    return ("barclock.write", {"text": match[1]}) if match else None


def spelled(text):
    """What somebody said, without capitals or a colon, the way they would write it."""
    text = re.sub(r"\b(\d{1,2}) (\d\d)(?= ?(?:[ap]m\b|$))", r"\1:\2", text)
    return " ".join(word.upper() if word in ("am", "pm") else word.title() if word in clock_form.names().known else word
                    for word in text.split())


def shelf(*words):
    try:
        done = subprocess.run([ROOT / "topshelf/bin/bro-shelf", *words], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=20)
        return done.stdout if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


@dataclass(frozen=True)
class Clock:
    form: str
    own: bool       # somebody's own, not the Deck's


def read():
    try:
        now = json.loads(shelf("clock") or "")
        return Clock(now["form"], now["own"])
    except (ValueError, KeyError, TypeError):
        return None


def shown(clock):
    return clock_form.show(clock_form.parts(clock.form))


@dataclass(frozen=True)
class Change:
    ability = "barclock.write"
    before: Clock
    after: Clock


class BarClock(Cards):
    label = w.BAR_CLOCK
    intent = staticmethod(intent)
    shortcuts = {}
    dictated = False

    def active(self):
        return self.undo

    def code(self, change):
        return shlex.join(["bro", "clock", "set", "bar", shown(change.after) if change.after.own else "deck"])

    def plan(self, name, text=""):
        if name == "barclock.restore":
            return self.preview(self.undo) if self.undo else dict(title=w.EXPIRED)
        if self.dictated:
            text = spelled(text)
        before = read()
        if not before:
            return dict(title=w.SETTING_UNAVAILABLE)
        try:
            return self.preview(Change(before, Clock(clock_form.read(text, before.form), True)))
        except ValueError:
            return dict(title=w.BAR_CLOCK_ASK)

    def sample(self, change):
        return dict(eyebrow=w.PREVIEW, title=shown(change.after), body=w.BAR_CLOCK_NOW, spoken=w.BAR_CLOCK_NOW,
                    command=self.code(change))

    def preview(self, change):
        if change.before != read():
            return dict(title=w.BAR_CLOCK_STALE)
        return self.offer(change, **{**self.sample(change), "source": shown(change.before), "target": shown(change.after)},
                          confirm=w.PUT_BACK if change is self.undo else w.BAR_CLOCK_PUT)

    def commit(self, change):
        if change.before != read():
            return dict(title=w.BAR_CLOCK_STALE)
        shelf(*(("set", "clock_form", change.after.form) if change.after.own else ("unset", "clock_form")))
        if read() != change.after:
            return dict(title=w.SETTING_FAILED, phase="failed")
        self.undo = None if change is self.undo else Change(change.after, change.before)
        return dict(kind="result", eyebrow=w.VERIFIED, title=w.BAR_CLOCK_DONE, body=shown(change.after),
                    command=self.code(change), choices=[self.button(w.PUT_BACK, self.undo, "undo")] if self.undo else [])
