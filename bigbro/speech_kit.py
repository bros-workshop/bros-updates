"""Big Bro's offer of the full speech kit: its size, one button, how far it is. speakeasy/kit.py does the downloading."""
from pathlib import Path
import re
import sys

from actions import Cards
import voice_setting
import words as w

ID = "speech-kit"       # his button, and the download's line in the job strip
BUSY = ("getting", "waiting", "checking")


def kit():
    """Loaded only on a PC without it. The downloader brings the web client along."""
    folder = str(Path(__file__).resolve().parents[1] / "speakeasy")
    if folder not in sys.path:
        sys.path.append(folder)
    import kit
    return kit


def needed(name, inputs):
    """Hey Bro can't listen without the kit, so turning it on is asking for the kit first."""
    return (name == "settings.change" and inputs.get("setting") == "bigbro.hey-bro" and inputs.get("value") in (True, "on", "true")
            and not voice_setting.wake_available() and bool(kit().missing("full")))


class SpeechKit(Cards):
    label = w.KIT
    shortcuts = {ID: ("kit.offer", {})}

    def intent(self, text):
        if re.fullmatch(r"(?:get|download|install|continue|finish) (?:the |my |your )?(?:full )?(?:speech|voice) kit|"
                        r"(?:is|how far is|do i have) the (?:full )?(?:speech|voice) kit(?: here| done| ready)?", text):
            return "kit.offer", {}
        return None

    def active(self):
        return None

    def plan(self, name, **_):
        now = kit().status("full")
        amount = w.KIT_PART.format(done=kit().size(now["done"]), total=kit().size(now["total"]))
        if now["state"] == "ready":
            return dict(title=w.KIT_READY, body=w.KIT_READY_BODY)
        if now["state"] in BUSY:
            return dict(title=w.KIT_GETTING, body=now["say"] or amount, fraction=now["done"] / now["total"], jobId=ID)
        title, body, press = {"none": (w.NO_EARS, w.KIT_NONE.format(size=kit().size(now["total"])), w.KIT_GET),
                              "paused": (w.KIT_PAUSED, amount, w.KIT_GO_ON),
                              "failed": (w.KIT_STOPPED, now["say"], w.KIT_AGAIN)}[now["state"]]
        return dict(title=title, body=body, choices=[self.button(press, "get", "down")])

    def preview(self, _):
        kit().get("full")
        return self.plan("kit.offer")

    def strip(self):
        """The download as a line in the job strip, which already has the Stop button."""
        if voice_setting.kit() or (now := kit().status("full"))["state"] not in BUSY:
            return []
        return [dict(id=ID, label=w.KIT, step=now["say"], fraction=now["done"] / now["total"], stopping=False,
                     left=w.KIT_PART.format(done=kit().size(now["done"]), total=kit().size(now["total"])))]

    def stop(self):
        kit().stop()
