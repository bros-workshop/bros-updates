"""Big Bro's briefs: read them, and find the one that fits what somebody typed.

A brief is advice for the reasoning layer. Nothing here runs a command, changes a setting or
grants permission. The format is described in briefs/README.md and held to by test/t_briefs.py.

Finder asks a small local model to choose, through a llama.cpp server that somebody else started on
this computer. Without one it matches words.
"""
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
import hashlib
import http.client
import json
import math
from pathlib import Path
import re
import socket
import threading
import tomllib
from urllib.parse import urlsplit

FOLDER = Path(__file__).resolve().parent / "briefs"
KINDS = ("goal", "troubleshooting", "knowledge", "judgment")
SECTIONS = ("What they're after", "Look first", "Think", "Do", "Say")
NOTHING = "none"  # The owner of a near miss that no brief should answer.
# How a step is put back, when no ability or sentence does it.
BACK = {"itself": "it ends by itself", "nothing": "it changed nothing", "never": "it can't be put back"}


class Malformed(ValueError):
    """A brief that code cannot read. The message names the file and the trouble."""


@dataclass(frozen=True)
class Step:
    """One thing to do. Steps that share a card are offered together."""
    card: str
    use: str          # an ability, a missing ability, a bro sentence, a shortcut, "click LABEL" or "by hand: ..."
    back: str         # what puts it back: any of those, or a key of BACK
    when: str = ""    # only in this case
    until: str = ""   # what to do while the ability in `use` is still missing


@dataclass(frozen=True)
class Brief:
    id: str
    title: str
    kind: str
    topic: str        # the one word the model answers with
    checked: str      # the BrOS version and commit its claims were read against
    say: list         # ways people say it
    near: dict        # sounds like this one, belongs to that one (or to "none")
    abilities: list   # in abilities.REGISTRY today
    settings: list    # changeable through controls.lookup today
    shortcuts: list   # on the current shortcut map
    missing: list     # abilities nobody has built, described once in missing.toml
    labels: dict      # words on the screen -> the file that puts them there
    facts: dict       # words in the text -> [file, key, value] or [file, exact text]
    commands: dict    # the sentence a person types -> the command it has to mean
    do: list          # the Steps
    sections: dict    # heading -> text

    @property
    def body(self):
        return "\n\n".join(self.sections.values())


_TYPES = dict(id=str, kind=str, topic=str, checked=str, say=list, near=dict, abilities=list, settings=list,
              shortcuts=list, missing=list, labels=dict, facts=dict, commands=dict, do=list)
_OPTIONAL = {"near", "abilities", "settings", "shortcuts", "missing", "labels", "facts", "commands"}


def parse(text, name):
    parts = text.split("+++\n", 2)
    if len(parts) != 3 or parts[0]:
        raise Malformed(f"{name}: the header sits between two +++ lines at the top")
    try:
        head = tomllib.loads(parts[1])
    except tomllib.TOMLDecodeError as error:
        raise Malformed(f"{name}: {error}") from error
    for key, kind in _TYPES.items():
        if key not in head and key in _OPTIONAL:
            head[key] = kind()
        if type(head.get(key)) is not kind:
            raise Malformed(f"{name}: {key} has to be a {kind.__name__}")
    if extra := head.keys() - _TYPES.keys():
        raise Malformed(f"{name}: unknown header field {', '.join(sorted(extra))}")
    try:
        head["do"] = [Step(**step) for step in head["do"]]
    except TypeError as error:
        raise Malformed(f"{name}: a step in do: {error}") from error
    title, *chunks = re.split(r"^## ", parts[2].strip(), flags=re.M)
    if not re.fullmatch(r"# [^\n]+", title.strip()):
        raise Malformed(f"{name}: one # title, then the sections")
    sections = {}
    for chunk in chunks:
        heading, _, words = chunk.partition("\n")
        sections[heading.strip()] = words.strip()
    return Brief(title=title.strip()[2:], sections=sections, **head)


def load(folder=FOLDER):
    briefs = {}
    for path in sorted(Path(folder).glob("*.md")):
        if path.name == "README.md":
            continue
        brief = parse(path.read_text(encoding="utf-8"), path.name)
        if brief.id != path.stem:
            raise Malformed(f"{path.name}: its ID is {brief.id}")
        briefs[brief.id] = brief
    return briefs


def missing(folder=FOLDER):
    """The abilities briefs wish for: ID -> {does, today}."""
    return tomllib.loads((Path(folder) / "missing.toml").read_text(encoding="utf-8"))


# Words that say nothing about which brief is meant.
_QUIET = set("""a an and are as at be been but by can could did do does for from get got had has have
he her him his how i if in is it its just me my of off on or our out please she should so some
that the them then there these they this those to too up us was we were will with would you your
am im ive id ill hey bro big now really very""".split())


def words(text):
    text = re.sub(r"['’]", "", text.lower())
    return [stem(word) for word in re.findall(r"[a-z]+|\d+", text) if word not in _QUIET]


def stem(word):
    for end in ("ings", "ing", "ies", "ied", "ed", "es", "s", "ly"):
        if word.endswith(end) and len(word) - len(end) >= 3 and not word.endswith("ss"):
            word = word[:-len(end)] + ("y" if end in ("ies", "ied") else "")
            break
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "ls":
        word = word[:-1]
    return word[:-1] if len(word) > 3 and word[-1] == "e" else word


# A shared question word alone is no evidence for a topic.
_QUESTION = set(words("who what where which when why"))


class WordFinder:
    """Weigh the words a request shares with each brief's own phrases. Rare words count for more."""
    ENOUGH = 0.34      # below this, say nothing
    CLOSE = 0.8        # a second brief has to come this near the first
    ASIDE = 0.3        # a word only the brief's text uses, next to one from its phrases

    def __init__(self, briefs):
        self.briefs = briefs
        self.phrases = []
        self.text = {brief.id: set(words(" ".join(brief.sections.get(name, "") for name in SECTIONS[:3])))
                     for brief in briefs.values()}
        for brief in briefs.values():
            for phrase in (brief.title, *brief.say):
                self.phrases.append((brief.id, set(words(phrase))))
            for phrase, owner in brief.near.items():
                self.phrases.append((owner, set(words(phrase))))

    @cached_property
    def weight(self):
        seen = Counter()
        for owner in {owner for owner, _ in self.phrases}:
            seen.update(set().union(*(bag for name, bag in self.phrases if name == owner)))
        most = len(self.briefs) + 1
        return {word: math.log(1 + most / count) for word, count in seen.items()}

    def scores(self, text):
        asked = set(words(text))
        if not asked.intersection(self.weight) - _QUESTION:
            return {}
        unknown = math.log(2 + len(self.briefs))
        size = lambda bag: math.sqrt(sum(self.weight.get(word, unknown) ** 2 for word in bag))
        best, known = {}, {}
        for owner, bag in self.phrases:
            known.setdefault(owner, set()).update(bag)
            shared = size(asked & bag) ** 2
            if shared:
                best[owner] = max(best.get(owner, 0), shared / (size(asked) * size(bag)))
        # Half from the nearest single phrase, half from how much of the request the brief knows.
        for owner, value in best.items():
            aside = (asked & self.text.get(owner, set())) - known[owner]
            covered = size(asked & known[owner]) ** 2 + self.ASIDE * size(aside) ** 2
            best[owner] = (value + covered / size(asked) ** 2) / 2
        return best

    def find(self, text):
        """The best brief, sometimes a close second, or an empty list."""
        ranked = sorted(self.scores(text).items(), key=lambda item: (-item[1], item[0]))
        if not ranked or ranked[0][0] == NOTHING or ranked[0][1] < self.ENOUGH:
            return []
        return [self.briefs[owner] for owner, value in ranked[:2]
                if owner != NOTHING and value >= max(self.ENOUGH, ranked[0][1] * self.CLOSE)]


class Chooser:
    """Ask a llama.cpp server on this computer to pick one brief from the list. Never starts one.

    The model answers with one word, the brief's topic. Only the first piece of that word is asked for,
    with its odds, so a request costs one step. Shared words then settle what the model finds close."""
    PHRASES = 8        # ways of saying it, per brief, that the model gets to read
    WORDS = 2          # how much a shared word counts beside the model's odds
    SECONDS = 8        # somebody is waiting; after this, match words
    READING = 600      # the first read of the whole list, on a slow day. Nobody waits for it
    AGAIN = 200        # more new tokens than this means the saved list was an old one

    def __init__(self, briefs, server, words, slot=0):
        self.slot, self.words = slot, words
        if isinstance(server, Path):
            self.place = server
        else:
            place = urlsplit(server)
            if place.scheme != "http" or place.hostname not in ("127.0.0.1", "::1", "localhost"):
                raise ValueError("requests stay on this computer: the server has to be http://127.0.0.1:PORT")
            self.place = (place.hostname, place.port or 80)
        self.topics = {brief.topic: brief.id for brief in briefs.values()} | {NOTHING: NOTHING}
        self.pieces = {}    # the first token of each topic -> the brief it means
        self.ready = None   # the list as the model wants it, split where the request goes
        self.reader = None  # the thread reading it, if one had to be started here
        self.restore_only = False  # An interactive reader must never build the list.
        self.damaged = False  # the saved list was no good, and the server needs a restart
        lines = [f"{brief.topic}: {brief.title}. People say: {'; '.join(brief.say[:self.PHRASES])}"
                 for brief in briefs.values() if brief.id != "something-off"]
        if "something-off" in briefs:
            lines.append(f"{briefs['something-off'].topic}: they say something is wrong but give no clue what. "
                         "Use only when no other topic fits.")
        lines.append("none: any other request. A plain command to change, open, play, set, lock, write, "
                     "translate or look something up is none.")
        self.talk = [dict(role="system", content=(
            "You sort requests made to a computer's assistant. Pick the one topic that would help with what the "
            "person said. Words need not match; think about what they mean.\n" + "\n".join(lines)
            + "\nAnswer with the topic word only."))]
        # The near misses are the hard cases, already answered. Mixed, so no topic comes in a run.
        near = [(phrase, owner) for brief in briefs.values() for phrase, owner in brief.near.items()]
        for phrase, owner in sorted(near, key=lambda pair: hashlib.sha256(pair[0].encode()).digest()):
            self.talk += [dict(role="user", content=phrase),
                          dict(role="assistant", content=NOTHING if owner == NOTHING else briefs[owner].topic)]

    def ask(self, path, data, seconds):
        # http.client goes straight to the address. urllib would follow a proxy setting off this computer.
        local = isinstance(self.place, Path)
        line = http.client.HTTPConnection("localhost", timeout=seconds) if local else http.client.HTTPConnection(
            *self.place, timeout=seconds)
        try:
            if local:
                line.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                line.sock.settimeout(seconds)
                line.sock.connect(str(self.place))
            line.request("GET" if data is None else "POST", path, None if data is None else json.dumps(data),
                         {"Content-Type": "application/json"})
            answer = line.getresponse()
            text = answer.read()
            if answer.status != 200:
                raise OSError(f"{path}: {answer.status}")
            return json.loads(text)
        finally:
            line.close()

    def complete(self, prompt, seconds, **more):
        return self.ask("/completion", dict(dict(prompt=prompt, temperature=0, cache_prompt=True,
                                                 id_slot=self.slot), **more), seconds)

    def odds(self, prompt, pieces, seconds):
        """Each topic's odds as the next word. Empty when the server's numbers are no good."""
        answer = self.complete(prompt, seconds, n_predict=1, n_probs=100)
        return {pieces[row["id"]]: row["logprob"]
                for row in answer["completion_probabilities"][0]["top_logprobs"]
                if row["id"] in pieces and isinstance(row["logprob"], (int, float))}

    def save(self, saved):
        try:
            self.ask(f"/slots/{self.slot}?action=save", saved, self.READING)
            return True
        except (OSError, ValueError, http.client.HTTPException):
            return False   # The list still sits in memory.

    def warm(self):
        """Have the server read the list, from its saved copy if it has one. Returns "saved", "read",
        "damaged", "unsaved" or None.

        Call this off the drawing thread when the server comes up, or the first request starts it. A server
        started with --slot-save-path keeps the list it has read, so the next start skips the wait. There is
        one saved file per model, and a changed list replaces it.

        Now and then a saved list comes back damaged and every answer is empty. That server can't read the
        list properly again, so a small file takes the bad one's place and this returns "damaged". Restart
        the server and call this again. Words answer until then."""
        try:
            gap = "REQUEST GOES HERE"
            chat = self.ask("/apply-template", dict(chat_template_kwargs=dict(enable_thinking=False), messages=[
                *self.talk, dict(role="user", content=gap)]), self.SECONDS)
            before, after = chat["prompt"].split(gap)
            pieces = {self.ask("/tokenize", dict(content=topic), self.SECONDS)["tokens"][0]: name
                      for topic, name in self.topics.items()}
            if len(pieces) != len(self.topics):
                raise ValueError("two topics start alike for this model")
            props = self.ask("/props", None, self.SECONDS)
            mark = json.dumps([props.get("model_path"), props.get("build_info")])
            saved = dict(filename=f"briefs-{hashlib.sha256(mark.encode()).hexdigest()[:16]}.slot")
            if isinstance(self.place, Path):
                saved = dict(filename="briefs.slot")
            try:
                self.ask(f"/slots/{self.slot}?action=restore", saved, self.SECONDS)
            except (OSError, ValueError, http.client.HTTPException):
                if self.restore_only:
                    return "damaged"
            how = "saved"
            if not self.restore_only:
                done = self.complete(before, self.READING, n_predict=0)
                if done["timings"]["prompt_n"] > self.AGAIN:
                    how = "read"
                    if not self.save(saved) and isinstance(self.place, Path):
                        return "unsaved"
            seconds = self.SECONDS if self.restore_only else self.READING
            self.damaged = not self.odds(before + "hello" + after, pieces, seconds)
            if self.damaged:
                if not self.restore_only:
                    self.complete("hello", self.READING, n_predict=0, cache_prompt=False)
                    self.save(saved)
                self.ready = None
                return "damaged"
            self.pieces, self.ready = pieces, (before, after)
            return how
        except (OSError, ValueError, KeyError, IndexError, TypeError, http.client.HTTPException):
            self.ready = None
            return None

    def pick(self, text):
        """A brief's ID, "none", or None when there is no answer to be had right now."""
        ready = self.ready
        if not ready:
            # Nobody waits while the list is read. Words answer this one, the model the next.
            if not self.restore_only and not self.damaged and not (self.reader and self.reader.is_alive()):
                self.reader = threading.Thread(target=self.warm, daemon=True)
                self.reader.start()
            return None
        before, after = ready
        asked = re.sub(r"<\|.*?\|>|\s+", " ", text).strip()[:500]
        try:
            odds = self.odds(before + asked + after, self.pieces, self.SECONDS)
        except (OSError, ValueError, KeyError, IndexError, TypeError, http.client.HTTPException):
            self.ready = None
            return None
        shared = self.words.scores(text)
        return max(odds, key=lambda name: odds[name] + self.WORDS * shared.get(name, 0)) if odds else None


class Finder:
    """The best brief or two for what somebody typed, or an empty list.

    With a server address the model chooses. Without one, or when it doesn't answer, words are matched.
    `by` says which of the two answered last."""

    def __init__(self, briefs, server=None):
        self.briefs = briefs
        self.words = WordFinder(briefs)
        self.model = Chooser(briefs, server, self.words) if server else None
        self.by = None

    def warm(self):
        return self.model.warm() if self.model else None

    def find(self, text):
        name = self.model.pick(text) if self.model and text.strip() else None
        self.by = "words" if name is None else "model"
        if name is None:
            return self.words.find(text)
        return [] if name == NOTHING else [self.briefs[name]]
