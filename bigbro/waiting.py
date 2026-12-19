"""Session-local waiting lines. The caller supplies a fresh snapshot at each tick."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import time

BANK = Path(__file__).with_name("voice")
LINES = json.loads((BANK / "lines.json").read_text())["lines"]
CLIPS = {c["id"]: c for c in json.loads((BANK / "clips.json").read_text())}
GAP = .8  # seconds between the end of one line and the start of the next
# The speaker receives raw text before any card or shell reading exists.
# A hint is enough to stay silent, even inside a longer request.
QUIET = re.compile(
    r"\b(?:funeral|church|library|meeting|(?:in|at) (?:[\w']+ ){0,3}wake|"
    r"baby(?:'s)? (?:[\w']+ ){0,3}(?:asleep|sleeping)|sleeping baby|"
    r"quiet|silence|mute|do not disturb|dnd|sh+h*)\b")
DISTRESS = re.compile(
    r"\b(worr\w*|panic\w*|afraid|scared|nervous|concern\w*|anxious|help|urgent|danger\w*|"
    r"broken|broke|fail\w*|crash\w*|freez\w*|froze\w*|stuck|lost|gone|missing|disappear\w*|"
    r"burn\w*|smok\w*|overheat\w*|hot|slow\w*|lag\w*|bad|wrong|problem\w*|issue\w*|error\w*|"
    r"hate|annoy\w*|frustrat\w*|awful|terrible|again|still|keeps?|stop\w*|dead|died|dying|"
    r"complain\w*|upset|angry|mad|sick|ridiculous|useless|sucks?|damn|hell|scary|weird|strange|"
    r"hangs?|hung|flicker\w*|stutter\w*|glitch\w*|dropp?\w*|drain\w*|sluggish|blank|black|"
    r"no|never|not|cannot|\w+n't|cant|wont|doesnt|dont|isnt|nothing|unsafe|hacked|stolen|"
    r"ruined|deleted|accidentally|malware|virus|risk\w*|damage\w*|trouble|fix|repair)\b")
COMMAND = re.compile(r"(?:(?:would|could|can|will) you )?(?:please )?"
                     r"(?:set|change|open|close|check|show|tell|find|look|turn|make|move|connect|"
                     r"disconnect|mute|unmute|switch|start|enable|disable|reset|play|pause|run)\b")
QUESTION = re.compile(r"(?:who|what|where|when|why|which|how|is|are|do|does|did|have|has|"
                      r"can i|could i|should|will it|would it)\b")


def intent(words):
    text = " ".join(re.findall(r"[a-z0-9']+", words.lower().replace("’", "'")))
    if QUIET.search(text):
        return "quiet"
    if DISTRESS.search(text):
        return "worried"
    if COMMAND.match(text):
        return "command"
    return "question" if QUESTION.match(text) else "neutral"


@dataclass(frozen=True)
class Cue:
    id: str
    start: float
    reason: str


class Chooser:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.history = {}
        self.active = False
        self.quiet = 0

    def begin(self, words):
        if self.clock() < self.quiet - GAP:
            self.quiet = 0  # The person cut that line off, so it needs no gap.
        self.tone = intent(words)
        self.active = self.tone != "quiet"
        self.start = self.end = self.clock()
        self.next_work = self.start + 8
        self.used = set()
        self.asked = False

    def cancel(self):
        self.active = False

    def pick(self, kind, facts, when=None):
        candidates = [l for l in LINES if l["kind"] == kind and (not when or l["when"] == when)
                      and facts.issuperset(l["needs"]) and not self.used.intersection(l["needs"])
                      and not (self.asked and "can-reply" in l["needs"])
                      and not (self.tone in ("neutral", "worried") and l["mood"] == "dry")]
        preferred = "calm" if self.tone == "worried" else "dry" if kind == "waking" else "plain"

        def rank(line):
            key = line["id"]
            return (self.history.get(key, -1), -len(line["needs"]),
                    line["mood"] != preferred,
                    CLIPS[key]["seconds"] if kind == "heard" else 0)
        # Unused first, then least recently played. Eligibility may change mid-cycle.
        return min(candidates, key=rank, default=None)

    def due(self, facts):
        now = self.clock()
        elapsed = now - self.start
        if any(f.startswith("failed:") for f in facts):
            return self.pick("stuck", facts)
        if .35 <= elapsed < 1 and "heard" not in self.used:
            return self.pick("heard", facts, self.tone)
        if now < self.end + 2.25:
            return None
        if check := self.pick("checking", facts):
            return check
        if "loading" in facts and "waking" not in self.used:
            return self.pick("waking", facts)
        if now >= self.next_work and elapsed >= 8 and "thinking" in facts:
            stage = max(s for s in (8, 20, 40, 70) if s <= elapsed)
            # Leave room for the next stage instead of repeating a generic
            # reassurance a second or two before a more useful line is due.
            if "working" in self.used and any(0 < s - elapsed < 2.5 for s in (20, 40, 70)):
                return None
            return self.pick("working", facts, f"{stage}s")

    def tick(self, facts, play=lambda cue: True, *, busy=False):
        """Offer only due clips. A rejected start never spends a line."""
        if "problem" in facts and self.active:
            self.tone = "worried"
        if "answer" in facts or any(f.startswith("done:") for f in facts):
            self.cancel()
        if not self.active or busy or "turn-over" not in facts or self.clock() < max(self.end, self.quiet):
            return None
        line = self.due(facts)
        if not line:
            return None
        key, kind = line["id"], line["kind"]
        cue = Cue(key, self.clock(), f"{kind} {line['when']} ({', '.join(line['needs'])})")
        if not play(cue):
            return None
        self.history[key] = max(self.history.values(), default=0) + 1
        self.used.add(kind)
        self.used.update(f for f in line["needs"] if f.startswith(("check:", "found:")))
        self.end = cue.start + CLIPS[key]["seconds"]
        self.quiet = self.end + GAP
        if kind == "stuck":
            self.cancel()
        if "can-reply" in line["needs"]:
            self.asked = True
            self.end += 6
        if kind == "working":
            self.next_work = self.end + 8
            for stage in (20, 40, 70):
                if self.end + 4 <= self.start + stage < self.next_work:
                    self.next_work = self.start + stage
        elif kind != "heard":
            self.next_work = max(self.start + 8, self.end + 2.25)
        return cue
