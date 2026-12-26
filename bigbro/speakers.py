"""All sound on one output, and back again. Mixer owns the write."""
from dataclasses import dataclass
import re

from actions import Cards
import mixer
from playback import Changed, Output, output, require
import words as w


KIND = r"headphones|headset|earbuds|earphones|speakers"
SOUND = r"(?:all )?(?:my |the )?(?:sound|audio)"
NAME = r"(?:my |the )?(?!(?:half|full|mute|off|on|\d+)\b)(.+?)"
TO = r"(?:through|onto|on|over to|over|to)"
ASKS = (rf"(?:use|(?:switch|change|go) (?:over |back )?to) (?:my |the )?({KIND})",
        rf"use {NAME} for (?:{SOUND}|everything)",
        rf"(?:play|put|send|switch|move) {SOUND} {TO} {NAME}",
        # “Everything” can also mean files, so it only counts with a kind of output.
        rf"(?:play|put|send|switch|move) everything {TO} (?:my |the )?({KIND}|tv)",
        rf"make {NAME} (?:my |the )?default (?:sound )?output")
SAME = {"earbuds": "headphones", "earphones": "headphones"}
BACK = {"put my sound back", "put the sound back", "put sound back"}


def intent(text):
    """Only complete phrases. The name still has to match an output that is connected."""
    text = text.removeprefix("bro ")
    for ask in ASKS:
        if match := re.fullmatch(ask, text):
            return "speakers.use", {"target": SAME.get(match[1], match[1])}


@dataclass(frozen=True)
class Switch:
    before: Output
    after: Output
    automatic: bool  # Nobody had chosen the output before the first switch.
    undo: bool = False

    @property
    def ability(self):
        return "speakers.back" if self.undo else "speakers.use"


def find(st, words):
    devices = [d for d in st["devices"] if d["kind"] == "output"]
    exact = [d for d in devices if words in (d["name"].casefold(), d["label"].casefold())]
    found = []
    for device in exact or devices:
        try:
            found.append(output(st, mixer.find_device([device], words, "output")["name"]))
        except Changed:
            raise
        except mixer.MixerError:
            continue
    return found


def current(st):
    return output(st, st["default"]["output"]["effective"])


def notes(st, now):
    """What the person could still miss: a silent output, or an app that keeps its own."""
    level = next(d for d in st["devices"] if d["name"] == now.name)
    body = w.OUTPUT_MUTED.format(label=now.label) if level["mute"] else w.OUTPUT_ZERO.format(label=now.label) if not level["volume"] else ""
    own = {a["app"]: mixer.label_for(st, a["chosen"]) for a in st["apps"]
           if a["kind"] == mixer.PLAYBACK and a["streams"] and a["chosen"] not in (None, now.name)}
    return dict(body=" ".join(filter(None, (body, w.OUTPUT_OWN if own else ""))),
                detail="\n".join(w.APP_OUTPUT.format(app=app, output=label) for app, label in own.items()))


class Speakers(Cards):
    label = w.OUTPUT_ALL
    shortcuts = {}

    def intent(self, text):
        return ("speakers.back", {}) if self.undo and text in BACK else intent(text)

    def active(self):
        return self.undo

    def plan(self, name, *, target=""):
        if name == "speakers.back":
            return self.preview(self.undo) if self.undo else dict(title=w.LEVEL_NONE)
        try:
            st = mixer.read_state()
            if not st["default"]["output"]["effective"]:
                return dict(title=w.LEVEL_MISSING["output"], body=w.LEVEL_CONNECT)
            now, automatic = current(st), not st["default"]["output"]["chosen_set"]
            found = find(st, target.casefold())
            if not found:
                return dict(title=w.OUTPUT_MISSING, body=w.OUTPUT_CONNECT.format(label=now.label))
            if len(found) > 1:
                return dict(title=w.LEVEL_PICK, choices=[
                    self.button(item.label, Switch(now, item, automatic), "wave-sine") for item in found])
            if found[0] == now:
                return dict(notes(st, now), title=w.OUTPUT_ALREADY.format(label=now.label))
            return self.preview(Switch(now, found[0], automatic))
        except Changed:
            return dict(title=w.CHANGED, body=w.LEVEL_CHECK, command=self.command("mixer state"))
        except (OSError, mixer.MixerError):
            return dict(title=w.NO_AUDIO, body=w.AUDIO_SERVICE)

    def sample(self, change):
        return dict(title=w.OUTPUT_ASK.format(label=change.after.label), source=change.before.label,
                    target=change.after.label, body="" if change.undo else w.OUTPUT_SCOPE,
                    command=self.command("mixer default output", change.after.label))

    def preview(self, change):
        return self.offer(change, **self.sample(change), confirm=w.PUT_BACK if change.undo else w.LEVEL_CONFIRM)

    def commit(self, change):
        def check(st, device=None):
            default = st["default"]["output"]
            if change.undo:
                # The output may already be unplugged. Our own choice is what entitles us to end it.
                require(default["chosen_set"] and default["chosen"] == change.before.name)
            else:
                require(current(st) == change.before and default["chosen_set"] != change.automatic)
            require(device is None or output(st, device["name"]) == change.after)

        try:
            if change.undo and change.automatic:
                mixer.restore_automatic_output(review=check)
            else:
                mixer.op_default("output", change.after.name, review=check)
            st = mixer.read_state()
            now = current(st)
            require(now == change.after or change.undo and change.automatic)
        except Changed:
            if self.undo == change:
                self.undo = None
            return dict(title=w.CHANGED, body=w.LEVEL_CHECK)
        except (OSError, mixer.MixerError):
            return dict(title=w.SETTING_FAILED, body=w.LEVEL_CHECK, phase="failed")
        self.undo = None if change.undo else Switch(change.after, change.before, change.automatic, True)
        return dict(notes(st, now), kind="result", eyebrow=w.VERIFIED, title=w.OUTPUT_DONE.format(label=now.label),
                    command=self.command("mixer default output", now.label),
                    choices=[self.button(w.PUT_BACK, self.undo, "undo")] if self.undo else [])
