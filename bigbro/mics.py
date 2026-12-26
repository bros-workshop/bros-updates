"""The microphone he and every app hear, and back again. Mixer owns the write."""
from dataclasses import dataclass
import re

from actions import Cards
import microphone
import mixer
from playback import Changed, require, readable
import words as w


MIC = r"(?:mic|microphone)"
NAME = r"(?:my |the )?(?!(?:my|the|a|an|your|this|that|which|what) )(.+?)"
ASKS = (rf"(?:use|(?:switch|change|go) (?:over |back )?to|(?:listen|hear me) (?:through|with|on|to|from)) {NAME} {MIC}(?: instead)?",
        rf"(?:use|listen through) (?:my |the )?{MIC} (?:on|in|of) {NAME}",
        rf"make {NAME} (?:my |the )?default {MIC}")
WHICH = (rf"(?:which|what) {MIC} (?:(?:are you|do you|is bro|are we) (?:using|use|on|hear me (?:through|with|on)|"
         rf"listening (?:to|through|on|with))|is (?:in use|being used|the default))|(?:what|which) {MIC}s? do i have|"
         rf"are you using (?:my |the ){MIC}")
HEADSET = rf"(?:my |the )?headset (?:has|does have|comes with) (?:a |its own )?{MIC}|(?:this|it) is a headset(?: with a {MIC})?"
HEADPHONES = rf"(?:these|those|they|it) (?:are|is) (?:just |only )headphones|(?:my |the )?headphones (?:have no|do not have a) {MIC}"
BACK = {"put my mic back", "put my microphone back", "put the mic back", "put the microphone back"}


def intent(text):
    """Only complete phrases. The name still has to match a microphone that is there."""
    text = text.removeprefix("bro ")
    if re.fullmatch(WHICH, text):
        return "mics.which", {}
    if re.fullmatch(HEADSET, text):
        return "mics.use", {"target": "headset"}  # choosing its microphone is also the answer the jack was waiting for
    if re.fullmatch(HEADPHONES, text):
        return "mics.headphones", {}
    for ask in ASKS:
        if (match := re.fullmatch(ask, text)) and match[1] not in {"my", "the", "a", "your"}:
            return "mics.use", {"target": match[1]}


@dataclass(frozen=True)
class Mic:
    key: str
    label: str
    muted: bool


@dataclass(frozen=True)
class Switch:
    before: Mic
    after: Mic
    undo: bool = False

    @property
    def ability(self):
        return "mics.back" if self.undo else "mics.use"

    @property
    def guard(self):
        return "microphone" if self.before.muted and not self.after.muted else ""


def mic(dev):
    require(dev and readable(dev["label"]))
    return Mic(mixer.mic_key(dev), dev["label"], dev["mute"])


def current(st):
    return mic(mixer.current_microphone(st))


class Mics(Cards):
    label = w.MIC_SWITCH
    shortcuts = {}

    def intent(self, text):
        return ("mics.back", {}) if self.undo and text in BACK else intent(text)

    def active(self):
        return self.undo

    def plan(self, name, *, target=""):
        if name == "mics.back":
            return self.preview(self.undo) if self.undo else dict(title=w.MIC_NO_BACK)
        try:
            st = mixer.read_state()
            if not mixer.current_microphone(st):
                return dict(title=w.LEVEL_MISSING["input"], body=w.LEVEL_CONNECT)
            now = current(st)
            if name == "mics.which":
                return self.which(st, now)
            if name == "mics.headphones":
                return self.headphones(st, now)
            try:
                found = mic(mixer.find_microphone(st, target.casefold()))
            except Changed:
                raise
            except mixer.MixerError as err:
                if "more than one" not in err.message:
                    return dict(self.which(st, now), title=w.MIC_MISSING, body=w.MIC_CONNECT.format(label=now.label))
                return dict(self.which(st, now), title=w.LEVEL_PICK, body="")
            if found.key == now.key:
                return self.which(st, now)
            return self.preview(Switch(now, found))
        except Changed:
            return dict(title=w.CHANGED, body=w.LEVEL_CHECK, command=self.command("mixer state"))
        except (OSError, mixer.MixerError):
            return dict(title=w.NO_AUDIO, body=w.AUDIO_SERVICE)

    def headphones(self, st, now):
        """No microphone in the jack after all: note it, and go back to the built-in one if the jack's was in use."""
        jacks = [j for j in mixer.microphones(st["_graph"]).get("jacks", []) if j["plugged"]]
        if not jacks:
            return dict(title=w.MIC_JACK_EMPTY, body=w.MIC_JACK_PLUG)
        if all(j["key"] != now.key for j in jacks):
            mixer.op_jack("headphones")
            st = mixer.read_state()
            return self.which(st, current(st))
        return self.preview(Switch(now, mic(mixer.find_microphone(st, "built-in"))))

    def which(self, st, now):
        others = [mic(d) for d in st["devices"] + st["other_mics"]
                  if d["kind"] == "input" and not d.get("hidden") and mixer.mic_key(d) != now.key and readable(d["label"])]
        unsure = any(j["ask"] for j in mixer.microphones(st["_graph"]).get("jacks", []))
        return dict(title=(w.MIC_USING_MUTED if now.muted else w.MIC_USING).format(label=now.label),
                    body=w.MIC_UNSURE if unsure else w.MIC_EVERYONE, command=self.command("mixer microphone"),
                    choices=[self.button(w.MIC_USE.format(label=other.label), Switch(now, other), "microphone") for other in others]
                    + ([] if now.muted else [microphone.status()]))

    def sample(self, change):
        return dict(title=w.MIC_USE_ASK.format(label=change.after.label), source=change.before.label, target=change.after.label,
                    body=w.MIC_OPENS if change.guard else "", command=self.command("mixer default input", change.after.label))

    def preview(self, change):
        return self.offer(change, **self.sample(change), confirm=w.PUT_BACK if change.undo else w.LEVEL_CONFIRM)

    def commit(self, change):
        def check(st, device):
            # A choice made since, or one that has gone, isn't ours to change.
            require(current(st) == change.before and mic(device) == change.after)

        try:
            mixer.op_default("input", change.after.key, review=check)
            now = current(mixer.read_state())
            require(now.key == change.after.key)
        except Changed:
            if self.undo == change:
                self.undo = None
            return dict(title=w.CHANGED, body=w.LEVEL_CHECK)
        except (OSError, mixer.MixerError):
            return dict(title=w.SETTING_FAILED, body=w.LEVEL_CHECK, phase="failed")
        self.undo = None if change.undo else Switch(now, change.before, True)
        return dict(kind="result", eyebrow=w.VERIFIED, title=(w.MIC_USING_MUTED if now.muted else w.MIC_USING).format(label=now.label),
                    body=w.MIC_EVERYONE, command=self.command("mixer default input", now.label),
                    choices=[self.button(w.PUT_BACK, self.undo, "undo")] if self.undo else [])
