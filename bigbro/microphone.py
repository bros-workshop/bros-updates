"""A visible meter on one chosen input. Only its outcome crosses back from the glass."""
from dataclasses import dataclass
import re
import secrets

from actions import Cards
import mixer
from playback import readable
import words as w

SECONDS = 10


def intent(text):
    if re.fullmatch(r"(?:test (?:my |the )?(?:mic|microphone)(?: level)?|"
                    r"(?:(?:run|start|do) (?:a |the )?)?(?:mic|microphone) test|start (?:the )?(?:mic|microphone) meter)", text):
        return "microphone.test", {}
    if re.fullmatch(r"(?:is (?:my |the )?(?:mic|microphone) working|does (?:my |the )?(?:mic|microphone) work|"
                    r"(?:my |the )?(?:mic|microphone) (?:is not working|does not work)|"
                    r"(?:nobody|no one) can hear me(?: on (?:the |a )?call)?)", text):
        return "sound.levels", {"target": "microphone"}


@dataclass(frozen=True)
class Probe:
    ability = "microphone.test"
    name: str
    label: str
    node: int
    serial: int


def current():
    st = mixer.read_state()
    key = st["default"]["input"]["effective"]
    rows = [d for d in st["devices"] if d["kind"] == "input" and key and d["name"] == key]
    if len(rows) != 1:
        return None, False
    item = rows[0]
    if not readable(item["label"]) or type(item["serial"]) is not int or type(item["id"]) is not int:
        return None, False
    return Probe(key, item["label"], item["id"], item["serial"]), item["mute"]


def status():
    return dict(id="mic-reading", text=w.MIC_LEVEL, icon="wave-sine")


class Meter(Cards):
    intent = staticmethod(intent)
    shortcuts = {"mic-reading": ("sound.levels", dict(target="microphone"))}
    ticket = None

    def active(self):
        return None  # No stored change to undo.

    def clear(self):
        self.ticket = None
        super().clear()

    def plan(self, name):
        try:
            probe, muted = current()
        except (mixer.MixerError, OSError):
            return dict(title=w.NO_AUDIO, body=w.AUDIO_SERVICE)
        if not probe:
            return dict(title=w.LEVEL_MISSING["input"], body=w.LEVEL_CONNECT)
        if muted:
            return dict(title=w.MIC_MUTED.format(label=probe.label), choices=[status()])
        return self.preview(probe)

    def launch_button(self, probe):
        return self.button(w.MIC_START, probe, "wave-sine")

    def sample(self, probe):
        return dict(title=w.MIC_ASK.format(label=probe.label), body=w.MIC_SCOPE.format(seconds=SECONDS),
                    choices=[self.launch_button(probe)])

    def preview(self, probe):
        if probe == "stop":
            return self.finished("stopped")
        return self.offer(probe, title=w.MIC_ASK.format(label=probe.label), body=w.MIC_SCOPE.format(seconds=SECONDS),
                          confirm=w.MIC_START)

    def commit(self, probe):
        try:
            if current() != (probe, False):
                return dict(title=w.MIC_CHANGED, choices=[status()])
        except (mixer.MixerError, OSError):
            return dict(title=w.NO_AUDIO, body=w.AUDIO_SERVICE)
        self.ticket = secrets.token_hex(16), probe
        return dict(title=w.MIC_SPEAK, eyebrow=probe.label, body=w.MIC_TIMER.format(seconds=SECONDS),
                    meter=dict(token=self.ticket[0], node=probe.node, serial=probe.serial,
                               name=probe.name, seconds=SECONDS),
                    choices=[self.button(w.MIC_STOP, "stop", "close")])

    def finished(self, result):
        ticket, self.ticket = self.ticket, None
        if not ticket:
            return dict(title=w.MIC_STOPPED)
        _, probe = ticket
        if not isinstance(result, str) or result not in w.MIC_RESULTS:
            result = "unavailable"
        title, body = w.MIC_RESULTS[result]
        choices = [] if result == "changed" else [self.launch_button(probe)]
        return dict(eyebrow=probe.label, title=title, body=body, choices=[*choices, status()])
