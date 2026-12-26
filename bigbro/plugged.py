"""Wi-Fi, airplane mode and taking a drive out, by asking. topshelf/bin/bro-wifi and hardware/lib/drives.py do the work."""
from dataclasses import dataclass
import json
import re
import subprocess
import sys

from actions import Cards
from lingo import grammar
from lingo.env import ROOT
import words as w

ABOUT = re.compile(r"\b(?:wi[ _-]?fi|airplane|flight|eject|unmount|safely)\b")
PATIENCE = 6  # A slow stick can take minutes for its last writes. After this a notice says when it's done.
NONE = dict(stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)


@dataclass(frozen=True)
class Radio:
    kind: str           # wifi or airplane
    on: bool
    wifi: bool = True   # Wi-Fi before airplane mode, so going back doesn't turn on what was off
    undo: bool = False

    @property
    def ability(self):
        return "plugged.wifi" if self.kind == "wifi" else "plugged.airplane"


@dataclass(frozen=True)
class Eject:
    path: str
    name: str
    undo = False
    ability = "plugged.eject"


def bro_wifi(*argv):
    done = subprocess.run([str(ROOT / "topshelf/bin/bro-wifi"), *argv], stdout=subprocess.PIPE, timeout=8, **NONE)
    return done.returncode == 0, done.stdout.partition("\n")[0].strip()


def wifi_on():
    row = subprocess.run(["nmcli", "-t", "-f", "WIFI", "radio"], stdout=subprocess.PIPE, timeout=3, **NONE)
    return row.stdout.strip() == "enabled"


def drive_worker(*argv):
    """UDisks needs GLib, which this worker leaves out to start fast. It also outlives him: a drive is never half let go."""
    return subprocess.Popen([sys.executable, "-IB", str(ROOT / "bigbro/eject_drive.py"), *argv], stdout=subprocess.PIPE,
                            start_new_session=True, **NONE)


def spoken(text):
    """The owner's own sentences, without the ones for a terminal."""
    title, *rest = [s for s in re.split(r"(?<=\.) ", text) if ": bro " not in s] or [w.SETTING_FAILED]
    return dict(title=title, body=" ".join(rest), spoken=" ".join((title, *rest)))


class Plugged(Cards):
    label = w.PLUGGED
    shortcuts = {}

    def __init__(self, command, sentences):
        super().__init__(command)
        self.sentences = sentences

    def intent(self, text):
        if not ABOUT.search(text):
            return None
        found, status = grammar.resolve(text, cat=self.sentences(), fuzzy=False)
        if status != "ok" or found[0].guessed:
            return None
        match found[0].argv:
            case ["wifi", "on" | "off" as way]:
                return "plugged.wifi", {"on": way == "on"}
            case ["wifi", "airplane", "on" | "off" as way]:
                return "plugged.airplane", {"on": way == "on"}
            case ["eject", *name]:
                return "plugged.eject", {"drive": " ".join(name)}

    def active(self):
        return self.undo

    def plan(self, name, on=False, drive=""):
        try:
            if name == "plugged.eject":
                return self.which(drive)
            return self.preview(Radio(name.removeprefix("plugged."), on, wifi_on()))
        except (OSError, ValueError, subprocess.SubprocessError):
            return dict(title=w.SETTING_FAILED, phase="failed")

    def which(self, wanted):
        exact, rows = json.loads(drive_worker("find", wanted).communicate(timeout=PATIENCE)[0])
        if rows is None:
            return dict(title=w.EJECT_NO_SERVICE, phase="failed")
        if not rows:
            return dict(title=w.EJECT_NONE)
        if exact:
            return self.preview(Eject(*rows[0]))
        return dict(title=w.EJECT_WHICH, choices=[self.button(name, Eject(path, name), "usb") for path, name in rows[:3]])

    def preview(self, change):
        if isinstance(change, Eject):
            return self.offer(change, title=w.EJECT_ASK.format(name=change.name), confirm=w.EJECT)
        key = change.kind + ("-on" if change.on else "-off")
        return self.offer(change, title=w.WIFI_ASK[key], body=w.WIFI_BODY.get(key, ""),
                          confirm=w.PUT_BACK if change.undo else w.WIFI_CONFIRM[change.on])

    def commit(self, change):
        self.undo = None
        try:
            return self.eject(change) if isinstance(change, Eject) else self.radio(change)
        except (OSError, ValueError, subprocess.SubprocessError):
            return dict(title=w.SETTING_FAILED, phase="failed")

    def radio(self, change):
        way = "on" if change.on else "off"
        done, said = bro_wifi(*["airplane"] * (change.kind == "airplane"), way)
        if done and change.undo and change.kind == "airplane" and not change.on and not change.wifi:
            done, said = bro_wifi("off")
        if not done:
            return dict(spoken(said), phase="failed")
        self.undo = Radio(change.kind, not change.on, change.wifi, not change.undo)
        key = f"{change.kind}-{way}"
        return dict(kind="result", eyebrow=w.VERIFIED, title=w.WIFI_DONE[key], body=w.WIFI_BODY.get(key, ""),
                    spoken=w.WIFI_SAY[key], choices=[self.button(w.PUT_BACK, self.undo, "undo")])

    def eject(self, change):
        worker = drive_worker("eject", change.path, str(PATIENCE))
        try:
            done, said = json.loads(worker.communicate(timeout=PATIENCE)[0])
        except subprocess.TimeoutExpired:
            return dict(title=w.EJECT_WRITING.format(name=change.name), body=w.EJECT_NOTICE)
        return dict(spoken(said), kind="result", eyebrow=w.VERIFIED) if done else dict(spoken(said), phase="failed")
