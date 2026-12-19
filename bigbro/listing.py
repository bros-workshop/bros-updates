"""A clocked list of choices. No UI, owner calls, permissions or timers here."""
from dataclasses import dataclass
import re

# The only timing adjustment for a listener reacting across an item boundary.
REACTION_SECONDS = 0.8
GROUP_SIZE = 3


@dataclass(frozen=True)
class Item:
    value: object
    label: str
    detail: str
    picture: dict

    @property
    def milliseconds(self):
        # Allow a breath between choices. The display stays up at least long
        # enough to read the name even if the owner supplied no description.
        words = len(self.label.split()) + len(self.detail.split())
        return min(8500, max(3400, words * 360 + 950))


class ListState:
    """Indices are zero-based. The player can report a start, interrupt, or step.

    The start of typing freezes the reaction, before the words are available.
    A generation distinguishes a button on an old picture from the current one.
    """

    def __init__(self, items, clock):
        if not items:
            raise ValueError("empty list")
        self.items = tuple(items)
        self.clock = clock
        self.starts = [None] * len(items)
        self.index = self.previous = None
        self.reaction = None
        self.phase = "ready"
        self.speed = 1
        self.generation = 0
        self.item_started(0)

    @property
    def item(self):
        return self.items[self.index]

    @property
    def playing(self):
        return self.phase == "playing"

    @property
    def saving(self):
        return self.phase == "saving"

    @property
    def finished(self):
        return self.phase == "finished"

    def item_started(self, index):
        if self.saving or not 0 <= index < len(self.items):
            return False
        self.previous = self.index if index != self.index else None
        self.index = index
        self.phase = "playing"
        self.reaction = None
        self.generation += 1
        self.starts[index] = self.clock()
        return True

    def presented(self, generation):
        """Date this item from actual presentation, after the view arrived."""
        if self.playing and generation == self.generation:
            self.starts[self.index] = self.clock()

    def interrupt(self):
        if self.saving:
            return False
        if self.playing:
            started = self.starts[self.index]
            just_changed = self.previous is not None and self.clock() < started + REACTION_SECONDS
            self.reaction = self.previous if just_changed else self.index
            self.phase = "interrupted"
        return True

    def advance(self, *, automatic=False):
        if self.saving or automatic and not self.playing:
            return False
        if self.index + 1 == len(self.items):
            self.phase = "finished"
            self.reaction = self.index
            self.generation += 1
            return True
        if automatic and len(self.items) > 5 and (self.index + 1) % GROUP_SIZE == 0:
            self.phase = "more"
            self.reaction = self.index
            self.generation += 1
            return True
        return self.item_started(self.index + 1)

    def navigate(self, action):
        if not self.interrupt():
            return False
        if action == "back":
            return self.item_started(self.index - 1)
        if action == "slower":
            self.speed = min(self.speed * 1.5, 3)
            return self.item_started(self.index)
        if action == "again" or action == "resume" and self.finished:
            return self.item_started(0)
        if action in ("resume", "skip"):
            return self.advance()
        return action == "stop"

    def stay_on(self, index):
        if self.saving or not 0 <= index < len(self.items):
            return False
        self.index = self.reaction = index
        self.phase = "interrupted"
        self.generation += 1
        return True

    def begin_save(self, index):
        if not self.stay_on(index):
            return False
        self.phase = "saving"
        return True

    def end_save(self):
        if self.saving:
            self.phase = "interrupted"

    def respond(self, text):
        """Return a single intent, never authority to change a setting."""
        if not self.interrupt():
            return None
        if text in {"no", "nope", "not that one", "not this one", "skip", "skip it", "next", "next one"}:
            return "skip", None
        if text in {"go back", "back", "go back one", "previous"}:
            return "back", None
        if text in {"keep going", "go on", "continue", "resume", "more", "show me more"}:
            return "resume", None
        if text in {"slower", "slow down", "a little slower", "more slowly"}:
            return "slower", None
        if text in {"stop", "stop there", "stop listing", "pause", "hold on", "wait"}:
            return "stop", None
        if text in {"start again", "start over", "from the beginning"}:
            return "again", None
        if re.fullmatch(r"(?:o+h+ )?(?:yes|yeah|that one|that|this one|use that one|pick that one|yes that one)", text):
            return "pick", self.reaction
        if text in {"the last one", "last one", "the previous one", "the one before", "the one before that"}:
            last = self.finished and "last" in text
            return "pick", self.index if last else self.index - 1
        ordinal = re.fullmatch(r"(?:the )?(\w+)(?: one)?", text)
        if ordinal:
            word = ordinal[1]
            rank = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
            if word in rank:
                return "pick", rank.index(word)
            if re.fullmatch(r"\d{1,3}", word):
                return "pick", int(word) - 1
        name = name_key(text)
        if len(name) < 2 or name in {"er", "uh", "um", "oh", "it", "the", "this", "that"}:
            return None
        names = [(name_key(item.label), name_key(str(item.value))) for item in self.items]
        hits = [i for i, pair in enumerate(names) if name in pair]
        if not hits:
            hits = [i for i, pair in enumerate(names) if any(
                name in s if len(name) >= 3 else any(word.startswith(name) for word in s.split()) for s in pair)]
        if len(hits) == 1:
            return "pick", hits[0]
        if hits:
            return "clarify", hits
        return None


def name_key(text):
    return " ".join(re.sub(r"[-_.]+", " ", text.casefold()).split())
