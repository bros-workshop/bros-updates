"""What Bruddy may say, and when: the lines bank and its rules. Standard library only.

At runtime this module reads only the generated data file bruddy/speech/lines.json, which tools/speech-bank.py
builds from the design document bruddy/SPEECH-LINES.md. The document itself is never read while he runs. This
module never writes, rewords or adds a line. Lines belong to the Fable writer lane. It applies the rules of SPEECH-CONTROLS.md (talk levels, caps, family gaps), the bank's own
"Reading the bank" section (After and Then as truth conditions, per-bubble limits, repeat keys, the rare row
rule) and the pair holds of SPEECH-PRISM.md. It knows nothing about drawing or windows: the caller says what
happened, whether a Then emote can play where he is and whether a bubble fits, and gets back at most one choice.

Bro jokes (the `B` rows, flagged opt_in in the data) are opt-in and are never offered by this subset. Rows that need a `mem:` fact are
never offered, because nothing is remembered yet. The Steam pick is not a supported family.
"""
from dataclasses import dataclass, field
import datetime
import math
from pathlib import Path
import random
import re
import unicodedata

HERE = Path(__file__).resolve().parent
HEADER = "| ID | Lvl | Weight | When | After | Line | Delivery | Then | Owner |"

# The families this subset can truthfully trigger, and the talk levels that give each one a chance.
LEVELS = {"off": 0, "stoic": 1, "quippy": 2, "chatty": 3}
FAMILIES = {"kindness": (1, 3), "idle": (2, 3), "window_open": (3, 3), "daypart": (2, 3), "doze_wake": (2, 3)}
RANK = {"kindness": 3, "window_open": 4, "daypart": 6, "idle": 6, "doze_wake": 6}
LIFETIME = 3.0                                   # seconds a candidate may wait (queue, clearance and all)
ROW_LEVEL = {"S": 1, "Q": 2, "C": 3}
WEIGHT = {"usual": 12, "occasional": 4, "rare": 1}
LIMITS = {1: (5, 30), 2: (10, 64), 3: (18, 110)}  # words, graphemes, per bubble
CAPS = {1: (30*60, 1), 2: (12*60, 3), 3: (4*60, 6)}  # one every N seconds, at most N in a rolling hour
FAMILY_GAP = {"kindness": 30*60, "idle": 45*60, "window_open": 30*60, "doze_wake": 90*60}
DEFAULT_DELIVERY = {1: "last", 2: "beats", 3: "taps"}
DELIVERIES = frozenset({"taps", "beats", "last", "hold-open", "gap-then"})
SETTLE = 15.0                                    # no automatic speech in the first seconds of a session
AFTER_WINDOW = 10.0                              # "just finished": a completion this recent is still in view
REPEAT_FAMILY = (3, 90*60)                       # skip the last 3 distinct utterances of a family in 90 minutes
REPEAT_GLOBAL = (12, 4*3600)                     # identical words among the last 12 deliveries in 4 hours
RARE_CREDIT = 6                                  # deliveries owed between rare rows; a session starts with them
PAIR_BUDGET = 14.0                               # an ordinary pair longer than this shows page 1 only
ALIASES = {"camp_idle": ("camp_ponder",)}        # the engine's name for a motion, and the clip it plays
WHEN_PARTS = frozenset({"morning", "midday", "evening", "night"})


@dataclass(frozen=True)
class Row:
    family: str
    id: str
    lvl: str
    weight: str
    when: tuple
    after: tuple
    bubbles: tuple
    delivery: str
    then: str
    owner: str
    opt_in: str = ""            # "bro_jokes" for the opt-in set; never eligible in this subset
    titles: tuple = ()          # ((app id, written name), ...) for a `title:` row; the pair must match the install
    tier: str = ""              # a template row's place in its family's try order
    template: bool = False
    families: tuple = ()        # every family a template row joins; `family` is the first

    @property
    def key(self):
        """Rows with identical words share one repeat key, wherever they sit."""
        return " / ".join(" ".join(b.replace("’", "'").casefold().split()) for b in self.bubbles)

    @property
    def name(self):
        return f"{self.family}/{self.id}"


@dataclass(frozen=True)
class Choice:
    row: Row
    bubbles: tuple
    then: str
    delivery: str               # the arrival that applies: the row's own, else the default for the talk level
    gap_then: bool


def graphemes(text):
    """Extended grapheme clusters, close enough for the bank: marks, joiners and variation selectors attach."""
    count, joined = 0, False
    for ch in unicodedata.normalize("NFC", text):
        attach = joined or unicodedata.category(ch) in ("Mn", "Me", "Mc") or ch in "‍︎️"
        joined = ch == "‍"
        if attach and count:
            continue
        count += 1
    return count


def words(text):
    return len(text.split())


def _titles(cell):
    """(app id, written name) pairs from a When cell such as `title:504230` Celeste; `title:370` A; `title:371` B."""
    pairs = []
    for part in cell.split(";"):
        found = re.search(r"`title:([^`]+)`\s*(.*)$", part.strip())
        if found:
            pairs.append((found.group(1), found.group(2).strip()))
    return tuple(pairs)


def _ticks(cell):
    found = re.findall(r"`([^`]+)`", cell)
    return tuple(found) if found else tuple(t.strip() for t in cell.split(",") if t.strip())


class Bank:
    """The rows of SPEECH-LINES.md that belong to a trigger family. Anything else in the file is skipped."""

    def __init__(self, rows, problems=()):
        self.tag_groups = {}
        self.rows = tuple(rows)
        self.problems = tuple(problems)

    @classmethod
    def find(cls):
        """The generated lines file: HYPRBRO_BRUDDY_BANK, else speech/lines.json beside src/, else beside this file."""
        import os
        for candidate in (os.getenv("HYPRBRO_BRUDDY_BANK"), HERE.parent / "speech" / "lines.json",
                          HERE / "lines.json"):
            if candidate and Path(candidate).is_file():
                return cls.load(candidate)
        raise FileNotFoundError("speech/lines.json")

    @classmethod
    def load(cls, path):
        import json
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("version") != 1:
            raise ValueError("unknown lines data version")
        rows = []
        for r in data["rows"]:
            families = tuple(r["family"]) if isinstance(r["family"], list) else ()
            rows.append(Row(families[0] if families else r["family"], r["id"], r["lvl"], r["weight"],
                            tuple(r["when"]), tuple(r["after"]), tuple(r["bubbles"]), r["delivery"], r["then"],
                            r["owner"], r.get("opt_in", ""),
                            tuple((t["appid"], t["name"]) for t in r.get("titles", ())),
                            r.get("tier", ""), bool(r.get("template")), families))
        bank = cls(rows)
        bank.tag_groups = {k: tuple(v) for k, v in data.get("tag_groups", {}).items()}
        return bank

    @staticmethod
    def to_data(rows, tag_groups=None):
        """The shipped form of rows, in a stable order, for tools/speech-bank.py."""
        out = []
        for r in rows:
            item = {"id": r.id, "family": list(r.families) if r.template else r.family, "lvl": r.lvl, "weight": r.weight, "when": list(r.when),
                    "after": list(r.after), "bubbles": list(r.bubbles), "delivery": r.delivery, "then": r.then,
                    "owner": r.owner}
            if r.opt_in:
                item["opt_in"] = r.opt_in
            if r.titles:
                item["titles"] = [{"appid": a, "name": n} for a, n in r.titles]
            if r.template:
                item["template"] = True
                item["tier"] = r.tier
            out.append(item)
        data = {"version": 1, "rows": out}
        if tag_groups:
            data["tag_groups"] = {k: list(v) for k, v in tag_groups.items()}
        return data

    @classmethod
    def parse_markdown(cls, path):
        """Design-time only. Every row of the document that has a table of its own: the family tables, the Steam
        template tables (flagged template, with family and tier), and the opt-in bro set (flagged opt_in). Rows the
        owner marked cut are left out. The unjudged-game table is a review aid and is never read.
        `tag_groups` holds the template selectors' group definitions."""
        text = Path(path).read_text(encoding="utf-8")
        bank = cls.parse(text)
        rows = list(bank.rows)
        headers = {
            "| ID | Lvl | Weight | Family | When | After | Line | Delivery | Then | Owner |": "bro",
            "| ID | Family | Tier | Lvl | Weight | When | After | Line | Delivery | Then | Owner |": "template",
            "| Selector | Members |": "groups",
        }
        kind, groups = None, {}
        for line in text.splitlines():
            if line.strip() in headers:
                kind = headers[line.strip()]
                continue
            if not (kind and line.startswith("|")):
                kind = None
                continue
            if set(line.replace("|", "").strip()) <= set("- "):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if kind == "groups":
                groups["".join(_ticks(cells[0]))] = tuple(m.strip() for m in cells[1].split(", "))
            elif kind == "bro":
                ident, lvl, weight, family, when, after, said, delivery, then, owner = cells
                rows.append(Row("".join(_ticks(family)), ident, lvl, weight, _ticks(when), _ticks(after),
                                tuple(p.strip() for p in said.split(" / ")), "".join(_ticks(delivery)),
                                "".join(_ticks(then)), owner, "bro_jokes", _titles(when)))
            else:
                ident, family, tier, lvl, weight, when, after, said, delivery, then, owner = cells
                families = _ticks(family)
                rows.append(Row(families[0], ident, lvl, weight, _ticks(when), _ticks(after),
                                tuple(p.strip() for p in said.split(" / ")), "".join(_ticks(delivery)),
                                "".join(_ticks(then)), owner, "", _titles(when), tier, True, families))
        result = cls([r for r in rows if r.owner.strip().casefold() != "cut"], bank.problems)
        result.tag_groups = groups
        return result

    @classmethod
    def parse(cls, text):
        rows, problems = [], []
        family, table = None, False
        for number, line in enumerate(text.splitlines(), 1):
            heading = re.match(r"^## (\w+)\s*$", line)
            if heading:
                family, table = heading.group(1), False
                continue
            if line.startswith("## "):
                family, table = None, False
                continue
            if line.strip() == HEADER:
                table = family is not None
                continue
            if not (table and line.startswith("|")):
                if not line.startswith("|"):
                    table = table and line.strip() == ""
                continue
            if set(line.replace("|", "").strip()) <= set("- "):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 9:
                problems.append((number, "expected nine columns"))
                continue
            ident, lvl, weight, when, after, said, delivery, then, owner = cells
            if lvl not in ROW_LEVEL or weight not in WEIGHT or not said:
                problems.append((number, f"{family}/{ident}: bad level, weight or line"))
                continue
            bubbles = tuple(part.strip() for part in said.split(" / "))
            rows.append(Row(family, ident, lvl, weight, _ticks(when), _ticks(after), bubbles,
                            "".join(_ticks(delivery)), "".join(_ticks(then)), owner, titles=_titles(when)))
        return cls(rows, problems)

    def family(self, name):
        return [row for row in self.rows if row.family == name]


def part_of_day(wall):
    hour = wall.hour
    return ("morning" if 5 <= hour < 11 else "midday" if 11 <= hour < 17 else
            "evening" if 17 <= hour < 23 else "night")


def day_key(wall):
    """The civil day a daypart counts against: 00:00 to 05:00 belongs to the evening date that began the night."""
    return (wall - datetime.timedelta(hours=5)).date()


def hold(word_count):
    """Seconds a complete page stays: min(9 s, max(3.5 s, 1.5 s + words / 2.5)) from SPEECH-PLACEMENT."""
    return min(9.0, max(3.5, 1.5 + word_count/2.5))


@dataclass
class Delivery:
    at: float
    wall: datetime.datetime
    family: str
    key: str
    rare: bool


class Speaker:
    """Chooses what he says. Time comes in as a monotonic number and a wall-clock datetime, never read here."""

    def __init__(self, bank, level="quippy", qualified=frozenset(), *, rng=None):
        self.bank = bank
        self.level = LEVELS[level] if isinstance(level, str) else level
        self.qualified = frozenset(qualified)
        self.rng = rng or random.Random()
        self.started = None          # when the session settled in
        self.deliveries = []
        self.since_rare = RARE_CREDIT
        self.completions = {}
        self.days = {}               # family -> the day key of its last opportunity (daypart)
        self.facts = frozenset()     # mem: facts. Nothing is remembered yet, so none are ever true.

    # -- session ----------------------------------------------------------------------------------------

    def begin(self, now):
        """A (re)start of the visible session: no automatic speech for the first SETTLE seconds."""
        self.started = now

    def set_level(self, level):
        self.level = LEVELS[level] if isinstance(level, str) else level

    def completed(self, name, now):
        """He has just finished a clip. Only clips that may play are recorded, so an After that names an
        unqualified clip can never be true."""
        for clip in (name, *ALIASES.get(name, ())):
            if clip in self.qualified:
                self.completions[clip] = now

    def forget_completions(self):
        self.completions.clear()

    # -- gates ------------------------------------------------------------------------------------------

    def settled(self, now):
        return self.started is not None and now-self.started >= SETTLE

    def blocked(self, family, now, wall):
        """Why this family has no chance right now, or None. A missed chance is never owed."""
        if family not in FAMILIES or self.level == 0:
            return "off"
        low, high = FAMILIES[family]
        if not low <= self.level <= high:
            return "level"
        if not self.settled(now):
            return "settling"
        gap, per_hour = CAPS[self.level]
        if self.deliveries and now-self.deliveries[-1].at < gap:
            return "gap"
        recent = [d for d in self.deliveries if now-d.at < 3600]
        if len(recent) >= per_hour:
            return "hour"
        mine = [d for d in self.deliveries if d.family == family]
        if family == "daypart" and mine and day_key(mine[-1].wall) == day_key(wall):
            return "day"
        if family in FAMILY_GAP and mine and now-mine[-1].at < FAMILY_GAP[family]:
            return "family gap"
        return None

    def daypart_due(self, now, wall):
        """The one chance each civil day gets, once the session has settled. Taking it uses it up."""
        if not self.settled(now) or self.blocked("daypart", now, wall) in ("off", "level"):
            return False
        key = day_key(wall)
        if self.days.get("daypart") == key:
            return False
        self.days["daypart"] = key
        return True

    # -- eligibility ------------------------------------------------------------------------------------

    def when_ok(self, token, ctx, wall):
        if token == "night":
            return wall.hour >= 23 or wall.hour < 5
        if token in WHEN_PARTS:
            return ctx.get("part") == token
        if token in ("short", "opens_right"):
            return ctx.get(token) is True
        if token.startswith("deck:"):
            return token[5:] == ctx.get("deck")     # the Deck that is on, while its own pictures are up
        return False        # a selector no producer supplies: he cannot know it, so the row is not eligible

    @staticmethod
    def title_ok(row, token, ctx):
        """His own line for one game plays only when the installed app ID matches and the cleaned manifest title
        equals the name written beside the ID, ignoring case. `title:unverified` waits for an ID and never plays."""
        appid = token[len("title:"):]
        game = ctx.get("game") or {}
        if appid == "unverified" or str(game.get("appid")) != appid:
            return False
        installed = str(game.get("title", "")).casefold()
        return any(a == appid and n.casefold() == installed and n for a, n in row.titles)

    def after_ok(self, token, now):
        if token.startswith("mem:"):
            return token in self.facts
        stamp = self.completions.get(token)
        return stamp is not None and 0 <= now-stamp <= AFTER_WINDOW

    def rejects(self, row, now, wall, ctx, playable=None, fits=None):
        """Why a row is not eligible, or None. Cheap tests come first."""
        if row.opt_in or row.id.startswith("B"):
            return "bro joke"
        level = self.level
        if ROW_LEVEL[row.lvl] > level:
            return "level"
        if len(row.bubbles) > 1 and level < 2:
            return "pair at Stoic"
        for bubble in row.bubbles:
            for cap in {ROW_LEVEL[row.lvl], level}:
                limit_words, limit_graphemes = LIMITS[cap]
                if words(bubble) > limit_words or graphemes(bubble) > limit_graphemes:
                    return "bubble limit"
        if row.delivery and row.delivery not in DELIVERIES:
            return "delivery"
        names = [t for t in row.when if t.startswith("title:")]
        if names and not any(self.title_ok(row, t, ctx) for t in names):
            return "title"
        if not all(self.when_ok(token, ctx, wall) for token in row.when if not token.startswith("title:")):
            return "when"
        if not all(self.after_ok(token, now) for token in row.after):
            return "after"
        if row.then and (row.then not in self.qualified or (playable is not None and not playable(row.then))):
            return "then"
        if row.delivery == "gap-then" and not row.then:
            return "gap-then without then"
        mine = [d for d in self.deliveries if d.family == row.family and now-d.at < REPEAT_FAMILY[1]]
        seen = []
        for d in reversed(mine):
            if d.key not in seen:
                seen.append(d.key)
        if row.key in seen[:REPEAT_FAMILY[0]]:
            return "repeat in family"
        last = [d for d in self.deliveries[-REPEAT_GLOBAL[0]:] if now-d.at < REPEAT_GLOBAL[1]]
        if any(d.key == row.key for d in last):
            return "repeat words"
        if row.weight == "rare" and self.since_rare < RARE_CREDIT:
            return "rare"
        if fits is not None and not fits(row.bubbles):
            return "no berth"
        return None

    def eligible(self, family, now, wall, ctx=None, playable=None, fits=None):
        ctx = ctx or {}
        return [row for row in self.bank.family(family)
                if self.rejects(row, now, wall, ctx, playable, fits) is None]

    def choose(self, family, now, wall, ctx=None, playable=None, fits=None):
        """The row he says, or None. First the rows that match the most exact conditions, then weight."""
        if self.blocked(family, now, wall):
            return None
        ctx = ctx or {}
        rows = self.eligible(family, now, wall, ctx, playable, fits)
        if not rows:
            return None
        best = max(len(r.when)+len(r.after) for r in rows)
        rows = [r for r in rows if len(r.when)+len(r.after) == best]
        row = self.rng.choices(rows, [WEIGHT[r.weight] for r in rows])[0]
        pair = len(row.bubbles) > 1
        return Choice(row, row.bubbles, row.then, row.delivery or DEFAULT_DELIVERY[self.level],
                      pair and row.delivery == "gap-then")

    def commit(self, choice, now, wall):
        """His first safe frame is on screen: it counts toward every limit now."""
        rare = choice.row.weight == "rare"
        self.deliveries.append(Delivery(now, wall, choice.row.family, choice.row.key, rare))
        del self.deliveries[:-64]
        self.since_rare = 0 if rare else self.since_rare+1
        self.completions.clear()


def arrival(text, delivery, reduced=False):
    """(seconds, visible characters) on a fixed layout. The marker lands at settle."""
    if reduced:
        return [(0., len(text))]
    # Keep the text behind the forming pane. Long taps advance by word.
    stops = {}
    if delivery == "beats" or delivery == "gap-then":
        ends = [m.start() for m in re.finditer(r"(?<=[.!?,]) +", text)] + [len(text)]
        for i, end in enumerate(ends):
            stops[.26+i*min(.38, .94/max(1, len(ends)-1))] = end
    elif delivery.endswith("hold-open"):
        stops = {.26: len(text)-len(text.lstrip(".…")), .68: len(text)}
    else:
        last = delivery == "last"
        stem = text.rpartition(" ")[0] if last else text
        # The current bank is ASCII. Keep future joining and combining runs whole.
        ends = ([m.end() for m in re.finditer(r"\S+", stem)] if len(stem) > 17 or not stem.isascii()
                else [i+1 for i, ch in enumerate(stem) if not ch.isspace()])
        t = 0.
        for end in ends:
            stops[t] = end
            t += .19 if text[end-1] in ".!?," else .058 if len(stem) <= 17 else .13
        scale = min(1., (.58 if last else .94)/max(.001, max(stops, default=0.)))
        stops = {.26+t*scale: end for t, end in stops.items()}
        if last:
            stops[max(stops, default=.26)+.35] = len(text)
    # Finish the rim before ink. The last ink step begins the reading hold.
    stops.update(dict.fromkeys((0., .05, .10, .15), 0))
    return sorted((round(t, 4), count) for t, count in stops.items())


def pages(choice, then_seconds=0.0, reduced=False):
    """The pages of one utterance with the seconds each is held, per SPEECH-PRISM "A thought in two bubbles".

    Returns (list of (text, hold), pair_shown). A pair whose ordinary timeline would pass 14 seconds shows
    page 1 only, and a gap-then pair counts the Then emote between its pages."""
    held = [(text, hold(words(text))) for text in choice.bubbles]
    if len(held) < 2:
        return held[:1], False
    fade = 0.0 if reduced else 0.15
    total = sum(h+fade+arrival(text, choice.delivery, reduced)[-1][0] for text, h in held)+0.12+(then_seconds if choice.gap_then else 0)
    return (held, True) if total <= PAIR_BUDGET else (held[:1], False)
