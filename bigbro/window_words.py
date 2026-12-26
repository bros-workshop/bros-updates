"""Copy the words in the window somebody points at. Word Grab reads it once, when told. Big Bro never sees the words."""
from dataclasses import dataclass
import re
import subprocess

from actions import Cards
from controls import ROOT

ASK = re.compile(r"(?:bro )?(?:copy|grab|get)(?: me)?(?: all)?(?: of)?(?: the)? (?:text|words|writing) (?:in|from|of|on) (?:this|that|the|my) window|"
                 r"(?:bro )?(?:copy|grab|get) (?:this|that) window's (?:text|words)")
LABEL = "Word Grab"
QUESTION = "Copy every word in that window?"
CONFIRM = "Copy them"
READING = "Word Grab’s reading it."
FAILED = "Word Grab couldn’t read that window."


@dataclass(frozen=True)
class Grab:
    ability = "words.window"


def intent(text):
    return ("words.window", {}) if ASK.fullmatch(text.replace("’", "'")) else None


def grab():
    """Word Grab says itself what it copied, or why it couldn't."""
    try:
        return subprocess.run([ROOT / "wordgrab/bin/bro-wordgrab", "window"], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=8)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


class WindowWords(Cards):
    label = LABEL
    intent = staticmethod(intent)
    shortcuts = {}

    def active(self):
        return None

    def plan(self, name):
        return self.preview(Grab())

    def preview(self, change):
        return self.offer(change, **self.sample(change), confirm=CONFIRM)

    def sample(self, change):
        return dict(title=QUESTION, command="bro copy the text in this window")

    def commit(self, change):
        done = grab()
        if done and done.returncode == 0:
            return dict(title=READING, handoff=True)
        said = done.stderr.strip().splitlines()[-1:] if done else []
        return dict(title=FAILED, body=said[0].removeprefix("bro: ") if said else "", phase="failed")
