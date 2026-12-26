"""What a person said about reminders, and what BrOS says back.

    plan = hear("move the Oz reminder to 7")    # None when the words are about something else; changes nothing
    plan.text, plan.choices                     # what it understood, or the question and its answers
    answer = do(plan)                           # makes it so: answer.text is what happened

The terminal, the search bar, the calendar and Big Bro all come through here, so they understand the same words and
say the same times. A plan with choices is a question: do() keeps nothing until a person picks one of them.
"""
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
import json
import re

import book
import due
import when

NOUN = r"(?:reminders?|alarms?(?: clocks?)?|timers?|countdowns?|wake[- ]?up calls?)"
THE = r"(?:the |my |that |this |an? |any )?"
ALL = r"(?:(?:all|every|each)(?: of)?(?: the| my| those| single)*|both(?: of)?(?: the| my| those)?)"
SHOW = re.compile(rf"(?:(?:show|list|see|view|check|open|read|give)(?: me)?|what are|what're|what's on|whats on|see all) ?(?:{ALL} |{THE})?(?:upcoming |next |set )?{NOUN}(?P<rest>.*)|"
                  rf"(?:my |{ALL} |upcoming )?(?P<bare>reminders|alarms|timers)(?P<rest2>(?: (?:for |on )?(?:today|tomorrow|this week|{when.DAY}))?)|"
                  rf"(?:what|which|how many) (?P<kind>{NOUN}) (?:do i have|have i got|are there|did i (?:set|make)|are set|are on|are running|are waiting)(?P<rest3>.*)|"
                  rf"(?:do i have|have i got|are there|is there|did i set|are|is) (?:any |an? )(?P<kind2>{NOUN})(?: set| on| running| waiting)?(?P<rest4>.*)|"
                  rf"(?:what|when) (?:did i ask you to|are you going to|will you|should you|do you) remind me.*|"
                  rf"(?:when is|when's|whens|what's|whats|what is|what time is) {THE}(?:next )?(?P<kind3>reminder|alarm|wake[- ]?up call)(?: set)?(?: for| going off| due)?|"
                  rf"(?:is|are) {THE}(?P<kind4>{NOUN}) (?:set|on|running)", re.I)
LEFT = re.compile(r"how (?:long|much (?:time|longer))(?: is| do i have| has| does| have i got|'s)?(?: the| my)?(?: timer)?(?: have)?(?: left| remaining| to go)?(?: (?:on|in|until|till|before) (?:the |my )?(?P<which>[\w' ]*?)(?:timer|alarm|countdown)(?: ends| goes off| is done| rings| is up)?)?|"
                  r"(?:how's|hows|how is|check(?: on)?|show(?: me)?|where's|what's left on|time left on) (?:the |my )?(?P<which2>[\w' ]*?)(?:timer|countdown)(?: doing| at| going)?|"
                  r"(?:how much )?time (?:is )?(?:left|remaining)(?: on (?:the |my )?(?P<which3>[\w' ]*?)timer)?|when (?:does|will|is) (?:the |my )?(?P<which4>[\w' ]*?)timer (?:end|go off|done|up|finish|be done|be up)", re.I)
LONGER = re.compile(rf"(?:add|put|give)(?: me| it| the timer)? (?:another )?(?P<a>{when.LENGTH})(?: more)?(?: (?:to|on) (?:the |my )?(?P<w>[\w' ]*?)(?:timer|countdown))?|"
                    rf"(?:give me |i need )?(?P<b>{when.NUM}) more (?P<bu>{when.UNIT})(?: on (?:the |my )?(?P<w2>[\w' ]*?)timer)?|"
                    rf"(?:extend|lengthen|push) (?:the |my )?(?P<w3>[\w' ]*?)timer (?:by |for )?(?:another )?(?P<c>{when.LENGTH})|"
                    rf"(?P<less>take|knock|cut|shave|shorten)(?: (?:the |my )?(?P<w4>[\w' ]*?)timer by)? (?P<d>{when.LENGTH})(?: off (?:of )?(?:the |my )?(?P<w5>[\w' ]*?)timer)?", re.I)
DONE = re.compile(rf"(?:mark (?:{THE})(?P<a>.*?) ?(?:reminder )?(?:as )?done|(?:i'm |i am )?done with (?:the |my |that )?(?P<b>.*?) ?reminder|dismiss (?:{THE})?(?P<c>.*?) ?{NOUN}|"
                  r"(?:i )?(?:did|done|finished) (?:it|that)|(?:it's|that's|it is) done|done)", re.I)
HUSH = re.compile(rf"(?:stop|silence|shut off|shut up|turn off|switch off|kill|end|quit|hush|mute) {THE}(?P<a>[\w' ]*?) ?(?P<kind>alarm|timer|reminder)|(?:i'm |i am )(?:up|awake)", re.I)
SNOOZE = re.compile(rf"(?:snooze(?: it| that| {THE}[\w' ]*?{NOUN})?|remind me (?:about (?:it|that|this) )?again|(?:ask|tell|bug) me again|not now,? remind me)(?: ?(?P<rest>.*))?", re.I)
SEVERAL = re.compile(rf"{NOUN}(?:(?:,| and| or|, and) (?:my |the |all )*{NOUN})+", re.I)
WHOLE = re.compile(r"(?:(?:everything|every one|all(?: of it)?) (?:on|in|from) )?(?:my |the )?(?:whole |entire )?reminders? list|everything (?:on|in|from) my reminders", re.I)
FORGET = re.compile(rf"(?:forget|delete|remove|cancel|clear|wipe|empty|drop|scrap|scratch|erase|trash|lose|stop|turn off|switch off|kill|end|get rid of|take off|call off|never ?mind)(?: about)? "
                    rf"(?:(?P<all>{ALL})(?P<w0> [\w' ]*?)? ?(?P<k0>{NOUN})(?P<rest0>.*)|{THE}(?P<w>.*?) ?\b(?P<k>{NOUN})(?P<rest>.*))|"
                    r"(?:don't|do not|dont|stop|no need to|you don't (?:have|need) to|quit) remind(?:ing)? me (?:to |about |of )?(?P<x>.+)", re.I)
MOVE = re.compile(rf"(?:move|change|push|reschedule|shift|delay|postpone|switch|bump|put off|set|make) (?:(?P<it>it|that|that one|this one)|{THE}(?P<w>.*?) ?\b(?P<k>{NOUN})(?P<rest>.*?)) "
                  r"(?P<how>back(?: by)?|forward(?: by)?|by|up(?: by)?|to|until|till|for|from .+? to|at|earlier by|later by) (?P<when>.+?)(?: instead)?", re.I)
MAKE = re.compile(r"(?:make|move|change|push|set) (?P<it>it|that|that one) (?P<when>.+?)(?: instead)?", re.I)
OTHERS = re.compile(r"\b(?:awake|screen|sleep|power|quiet|disturb|dnd|updates?|lock|afterglow|pomodoro)\b", re.I)    # their own timers
UNDO = re.compile(rf"(?:undo|put back|bring back|restore) {THE}(?:last |deleted )?{NOUN}|(?:undo|put (?:it|that) back)", re.I)


@dataclass
class Plan:
    verb: str                   # add, move, again, forget, done, list, left, longer, undo, say
    text: str = ""
    ask: when.Ask | None = None
    ids: list = field(default_factory=list)
    seconds: int = 0
    kind: str = ""
    day: str = ""               # list: one day, as 2026-12-26
    choices: list = field(default_factory=list)     # (what the button says, Plan)
    also: tuple | None = None   # the other half of the day: (what the button says, Plan)
    miss: bool = False          # nothing to act on
    which: bool = False         # the choices are ones on the list

    def json(self):
        ask = self.ask and {**{k: v for k, v in asdict(self.ask).items() if k not in ("choices", "other")},
                            "at": self.ask.at and book.stamp(self.ask.at)}
        return {"verb": self.verb, "ask": ask, "ids": self.ids, "seconds": self.seconds, "kind": self.kind, "day": self.day}


def from_json(data):
    ask = data.get("ask")
    if ask:
        ask = when.Ask(**{**ask, "at": book.parse(ask["at"]) if ask.get("at") else None})
    return Plan(data["verb"], ask=ask, ids=list(data.get("ids") or []), seconds=int(data.get("seconds") or 0),
                kind=data.get("kind") or "", day=data.get("day") or "")


@dataclass
class Answer:
    text: str
    items: list = field(default_factory=list)
    choices: list = field(default_factory=list)
    also: tuple | None = None
    undo: bool = False
    ok: bool = True
    ask: when.Ask | None = None     # as it was set


# --------------------------------------------------------------------------------------------- words

def big(text):
    return text[:1].upper() + text[1:]


def name(item):
    return item.what or {"alarm": "alarm", "timer": "timer"}.get(item.kind, "reminder")


ON = {"back": "when you get back", "power": "when you're plugged in"}


def about(item, now):
    """When it comes: tomorrow at 9 AM. Its own words when nothing sets a time."""
    if item.due:
        return "due " + when.exact(book.parse(item.due), now)
    if item.on:
        return ON[item.on]
    if item.kind == "timer":
        return f"{left(item, now)} left, until {when.clock(item.next())}"
    if item.every:
        return repeating(item.every, item.next())
    return when.exact(item.next(), now)


def left(item, now):
    """In whole minutes, until the last one."""
    secs = max(0, book.epoch(item.next()) - book.epoch(now))
    return when.span(secs if secs < 60 else -(-secs // 60) * 60)


def repeating(every, at):
    text = when.often(every)
    return text if re.search(r"minute|hour", every) else f"{text} at {when.clock(at)}"


def told(ask, now):
    """The real day and time, and what it is about."""
    what = f": {ask.what}." if ask.what else "."
    if ask.on:
        return big(ON[ask.on]) + (what if ask.what else ", I'll remind you.")
    away = book.epoch(ask.at) - book.epoch(now)
    if ask.kind == "timer":
        return f"{big(ask.what) or 'Timer'}: {when.span(away)}, until {when.clock(ask.at)}."
    if ask.every:
        line = big(repeating(ask.every, ask.at))
        return f"{line}{what} First: {when.exact(ask.at, now)}."
    if ask.at.tzinfo and away < 86400:
        line = f"In {when.span(away)}, at {when.clock(ask.at)}"
    else:
        line = big(when.exact(ask.at, now))
    return f"Alarm: {lower(line)}{what}" if ask.kind == "alarm" else line + what


DAYNAMES = tuple(d.title() for d in when.DAYS)
QUESTIONS = {"when": "When?", "two": "Which one?", "past": "That time has passed. When instead?", "length": "For how long?",
             "event": "I can't tell when that happens. What time?", "far": "That's more than five years away. Pick a closer day.",
             "several": "One at a time, please. What's the first one, and when?"}


def coming(ask, now):
    """When it comes, as it reads inside a sentence. A timer has its length."""
    if ask.on:
        return ON[ask.on]
    if ask.kind == "timer":
        return when.span(book.epoch(ask.at) - book.epoch(now))
    return repeating(ask.every, ask.at) if ask.every else when.exact(ask.at, now)


def label(ask, now):
    return big(coming(ask, now))


def adding(ask, now):
    if ask.kind == "timer" and ask.at and book.epoch(ask.at) - book.epoch(now) > 7 * 86400:
        return Plan("say", "A timer runs for up to seven days. Ask me to remind you instead.", miss=True)
    if ask.why:
        text = QUESTIONS[ask.why]
        if ask.why == "two" and len(ask.choices) == 2 and {when.clock(c.at)[-2:] for c in ask.choices} == {"AM", "PM"} \
                and len({when.clock(c.at)[:-2] for c in ask.choices}) == 1:
            text = "Morning or evening?" if when.local(ask.choices[1].at).hour > 16 else "Morning or afternoon?"
        return Plan("add", text, ask=ask, choices=[(label(c, now), adding(replace(c, why="", choices=()), now)) for c in ask.choices])
    other = ask.other and replace(ask, at=ask.other, other=None)
    length = round(book.epoch(ask.at) - book.epoch(now)) if ask.kind == "timer" else 0
    return Plan("add", told(ask, now), ask=ask, seconds=length, also=other and (label(other, now), other))


# ------------------------------------------------------------------------------------------- which one

def kind_of(noun):
    noun = (noun or "").lower()
    return "alarm" if re.match("alarm|wake", noun) else "timer" if re.match("timer|count", noun) else ""


def which(words, items, kind, now):
    """The ones these words could mean. No words means every one of that kind."""
    if kind:
        items = [i for i in items if i.kind == kind]
    words = re.sub(r"\b(?:the|my|a|an|about|to|for|of|at|on|that|this|says|saying|called|named|one|i|set|have|reminds?|me|o'?clock|please|with)\b", " ", words.lower().replace("-", " "))
    words = re.sub(r"\b(\d+(?::\d\d)?) ?([ap])\.?m\b\.?", r"\1 \2m", words)
    tokens = re.findall(r"[\w:']+", words)
    if not tokens:
        return items
    if tokens == ["next"] and items:
        return sorted(items, key=book.order)[:1]
    out = []
    for item in items:
        near = " ".join((item.what, about(item, now), item.next() and when.exact(item.next(), now) or "",
                         when.span(item.length) if item.length else "", item.kind)).lower().replace("-", " ")
        has = re.findall(r"[\w:']+", near)
        if all(any(h == t or len(t) > 2 and (h.startswith(t) or t.startswith(h) and len(h) > 3) for h in has) for t in tokens):
            out.append(item)
    return out


def one(found, now, make, question="Which one?"):
    """A plan for the one that was meant, or the question."""
    if len(found) == 1:
        return make(found)
    found = sorted(found, key=book.order)
    return Plan("say", question, which=True, choices=[(f"{big(name(i))}, {about(i, now)}", make([i])) for i in found[:6]])


def missing(words, items, kind, now):
    noun = kind or "reminder"
    words = re.sub(r"^\s*(?:about|to|for|that says|called|named)\b\s*", "", words.strip(" .?!"), flags=re.I)
    if not items:
        return Plan("say", "No reminders are set." if noun == "reminder" else f"No {noun} is set.", kind=kind, miss=True)
    return Plan("say", f"No {noun} matches “{words}”." if words else f"No {noun} is set.", kind=kind, miss=True)


# --------------------------------------------------------------------------------------------- hearing

def clean(text):
    text = re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'")).strip()
    while (m := when.MANNERS.match(text)) and m.end():
        text = text[m.end():]
    while when.THANKS.search(text) and not re.search(r"\b[ap]\.\s?m\.\s*$", text, re.I):
        text = when.THANKS.sub("", text)
    return text


def length_of(words):
    """The seconds in words that are only a length; 0 when they aren't."""
    words = (words or "").strip()
    if not re.fullmatch(rf"{when.LENGTH}|{when.NUM} ?(?:{when.UNIT}|{when.SHORT})", words, re.I):
        return 0
    months, days, secs = when.seconds(words)
    return 0 if months else days * 86400 + secs


def hear(text, now=None):
    now = (now or datetime.now()).replace(microsecond=0)
    said = clean(text)
    if not said:
        return None
    items = book.read()
    if OTHERS.search(said) and re.search(NOUN, said, re.I) and not when.REMIND.match(said) and not any(which(w, items, "", now) for w in OTHERS.findall(said)):
        return None
    for hearing in (snoozing, showing, leaving, longer, ending, forgetting, moving):
        if plan := hearing(said, items, now):
            return plan
    if UNDO.fullmatch(said) and re.search(NOUN, said, re.I):
        return Plan("undo", "Put back the way it was.")
    try:
        return adding(when.read(text, now), now)
    except when.NotThis:
        return None


def showing(said, items, now):
    m = SHOW.fullmatch(said)
    if not m:
        return None
    g = m.groupdict()
    rest = next((g[k] for k in ("rest", "rest2", "rest3", "rest4") if g[k]), "").strip()
    noun = re.search(NOUN, said, re.I)
    kind = kind_of(noun and noun.group())
    day = ""
    if rest:
        found, end = when.scan(rest, 0)
        if found and not rest[end:].strip(" ?") and found[0][0] in ("day", "weekday", "tonight", "date", "part"):
            try:
                ask = when.read(f"remind me {rest} at 11:59 pm to x", now)
            except when.NotThis:
                return None
            ask = ask.choices[0] if ask.choices else ask
            day = ask.at and ask.at.strftime("%Y-%m-%d") or ""
        elif not re.fullmatch(r"(?:for |on )?(?:this week|set|i have|i've got|do i have|are there|left|coming up|please|again)", rest, re.I):
            words = re.sub(r"^(?:about|to|for|on)\b\s*", "", rest)
            found = which(words, items, kind, now)
            return Plan("list", listing(found, now), ids=[i.id for i in found], kind=kind) if found else missing(words, items, kind, now)
    return Plan("list", listing(chosen(items, kind, day), now, kind, day), kind=kind, day=day)


def chosen(items, kind="", day=""):
    return [i for i in items if (not kind or i.kind == kind)
            and (not day or i.next() and (when.local(i.next()).strftime("%Y-%m-%d") == day))]


def lower(text):
    """For the middle of a sentence: Tomorrow becomes tomorrow, Sunday stays."""
    return text if text.startswith(DAYNAMES) else text[:1].lower() + text[1:]


def listing(items, now, kind="", day=""):
    """One line each, the next one first."""
    if not items:
        word = {"alarm": "No alarm is set", "timer": "No timer is running"}.get(kind, "No reminders")
        return word + (f" for {when.day(datetime.fromisoformat(day), now).rstrip(',')}." if day else "." if kind else ". Try: bro remind me at 6 to call Mom")
    rows = [(big(about(i, now)), big(name(i)), i.kind) for i in sorted(items, key=book.order)]
    wide = max(len(r[0]) for r in rows)
    return "\n".join(f"{at:<{wide}}   {what}{'  (alarm)' if k == 'alarm' and what != 'Alarm' else ''}"
                     for at, what, k in rows)


def running(items):
    return [i for i in items if i.kind == "timer" and not i.due]


def leaving(said, items, now):
    m = LEFT.fullmatch(said)
    if not m:
        return None
    words = next((v for v in m.groupdict().values() if v), "")
    timers = running(items)
    if not timers:
        return Plan("left", "No timer is running.", kind="timer", miss=True) if "timer" in said.lower() else None
    if words.strip():
        timers = which(words, timers, "", now) or timers
    return Plan("left", "\n".join(f"{big(name(i))}: {about(i, now)}." for i in timers), ids=[i.id for i in timers])


def longer(said, items, now):
    m = LONGER.fullmatch(said)
    if not m:
        return None
    g = m.groupdict()
    secs = length_of(g["a"] or g["c"] or g["d"] or f"{g['b']} {g['bu']}")
    named = "timer" in said.lower() or "countdown" in said.lower()
    ringing = [i for i in items if i.due and not i.held]
    timers = running(items)
    if not secs or not named and not timers and not ringing:
        return None
    if g["less"]:
        secs = -secs
    elif ringing and not (named and timers):
        return one(ringing, now, lambda found: snooze(found, when.moment(now, secs), now))
    if not timers:
        return Plan("say", "No timer is running.", kind="timer", miss=True)
    words = next((g[k] for k in ("w", "w2", "w3", "w4", "w5") if g[k]), "")
    found = which(words, timers, "", now) if words.strip() else timers

    def make(found):
        end = book.epoch(found[0].next()) + secs
        if end <= book.epoch(now):
            return Plan("say", "That's more than it has left.", miss=True)
        ends = when.moment(now, end - book.epoch(now))
        return Plan("longer", f"{big(name(found[0]))}: {when.span(end - book.epoch(now))} left, until {when.clock(ends)}.",
                    ids=[found[0].id], seconds=secs)
    return one(found, now, make, "Which timer?") if found else missing(words, timers, "timer", now)


def ending(said, items, now):
    """Answers to something that is ringing. With nothing ringing, "turn off my alarm" means forget it."""
    ringing = [i for i in items if i.due]
    if m := DONE.fullmatch(said):
        words = next((v for v in m.groupdict().values() if v), "").strip()
        found = which(words, ringing, "", now) if words else ringing
        if not found:
            return missing(words, ringing, "", now) if re.search(NOUN, said, re.I) else None
        return one(found, now, lambda some: finished(some, now))
    if (m := HUSH.fullmatch(said)) and ringing:
        kind = kind_of(m["kind"])
        found = which(m["a"] or "", ringing, kind, now) if m["kind"] else [i for i in ringing if i.kind == "alarm"]
        if found:
            return finished(found, now)
    return None


def finished(found, now):
    nexts = [i for i in found if i.every]
    text = f"Done. Next: {when.exact(nexts[0].next(), now)}." if nexts else f"Done: {name(found[0])}." if found[0].what else "Done."
    return Plan("done", text, ids=[i.id for i in found])


def snoozing(said, items, now):
    m = SNOOZE.fullmatch(said)
    if not m:
        return None
    ringing = [i for i in items if i.due]
    if not ringing:
        return Plan("say", "Nothing is waiting for an answer.", miss=True)
    rest = (m["rest"] or "").strip()
    if not rest:
        return one(ringing, now, lambda found: snooze(found, when.moment(now, 600), now))
    if re.fullmatch(r"tomorrow", rest, re.I):
        return one(ringing, now, lambda found: snooze(found, due.tomorrow(found[0], now), now))
    if length := length_of(re.sub(r"^(?:for|in) (?:another )?", "", rest)):
        return one(ringing, now, lambda found: snooze(found, when.moment(now, length), now))
    ask = timed(rest, now)
    if not ask:
        return None
    if ask.why:
        return Plan("say", adding(ask, now).text, choices=[(label(c, now), snooze(ringing[:1], c.at, now)) for c in ask.choices])
    return one(ringing, now, lambda found: snooze(found, ask.at, now))


def snooze(found, at, now):
    ask = when.Ask(kind=found[0].kind, what=found[0].what, at=at)
    return Plan("again", told(replace(ask, kind="reminder"), now) if found[0].what else f"Again {plain_in(at, now)}.", ask=ask, ids=[i.id for i in found])


def plain_in(at, now):
    return f"in {when.span(book.epoch(at) - book.epoch(now))}" if at.tzinfo else when.exact(at, now)


def timed(words, now, kind="reminder"):
    """Words that are only a time."""
    words = re.sub(r"^(?:to|for|until|till|at)\s+", "", words.strip(), flags=re.I)
    lead = "" if re.match(r"(?:in|on|every|each|when|tomorrow|tonight|today|this|next|at)\b", words, re.I) or not re.match(rf"{when.HOUR}\b", words, re.I) else "at "
    try:
        ask = when.read(f"remind me {lead}{words}", now)
    except when.NotThis:
        return None
    return None if ask.what or ask.why in ("when", "event", "several", "far") else replace(ask, kind=kind)


def forgetting(said, items, now):
    kinds = {kind_of(noun) or "reminder" for noun in re.findall(NOUN, said, re.I)}
    if WHOLE.search(said):
        said, kinds = WHOLE.sub("all my reminders", said), {"reminder", "alarm", "timer"}
    m = FORGET.fullmatch(SEVERAL.sub("reminders", said))
    if not m:
        return None
    g = m.groupdict()
    if g["x"]:
        if re.fullmatch(r"(?:any ?more|again|now|at all)", g["x"].strip(), re.I):
            return one(items, now, lambda some: forgetful(some, now)) if items else missing("", items, "", now)
        words, kind = re.sub(r"\s+any ?more$", "", g["x"]), ""
    elif g["all"]:
        # "All my reminders" leaves the morning alarm alone.
        words, kind = (g["w0"] or "") + " " + (g["rest0"] or ""), kind_of(g["k0"])
        found = which(words, [i for i in items if i.kind in kinds], "", now)
        return forgetful(found, now, all_of=True) if found else missing(words, items, kind, now)
    else:
        words, kind = f"{g['w']} {g['rest']}", kind_of(g["k"])
        if g["k"].lower().endswith("s") and not words.strip():
            found = [i for i in items if i.kind in kinds]
            return forgetful(found, now, all_of=True) if found else missing("", items, kind, now)
    found = which(words, items, kind, now)
    if not found:
        return missing(words, items, kind, now)
    return one(found, now, lambda some: forgetful(some, now))


def forgetful(found, now, all_of=False):
    if len(found) == 1:
        item = found[0]
        text = f"{big(item.what + ' timer') if item.what else 'Timer'} canceled." if item.kind == "timer" else f"Gone: {name(item)}, {about(item, now)}."
    else:
        text = f"{'Both' if len(found) == 2 else f'All {len(found)}'} are gone."
    return Plan("forget", text, ids=[i.id for i in found])


def moving(said, items, now):
    m = MOVE.fullmatch(said) or MAKE.fullmatch(said)
    if not m:
        return None
    g = {"w": "", "k": "", "rest": "", "how": "", **m.groupdict()}
    kind = kind_of(g["k"])
    if g["it"]:
        ids = book.last()
        found = [i for i in items if i.id in ids] or items
        if not items or len(found) != 1 and not ids:
            return None
    else:
        words = f"{g['w'] or ''} {g['rest'] or ''}"
        if re.match(r"(?:set|make)\b", said, re.I) and (not words.strip() or re.match(r"(?:set|make) (?:an?|another) ", said, re.I)):
            return None             # "set a reminder for 6" is a new one
        found = which(words, items, kind, now)
        if not found:
            return missing(words, items, kind, now)
    return one(found, now, lambda some: moved(some[0], g["when"], g["how"] or "to", now))


def moved(item, words, how, now):
    old = item.rang() or item.next()
    length = length_of(re.sub(r"^(?:by )?(?:another )?", "", re.sub(r" (?:later|earlier|sooner)$", "", words, flags=re.I)))
    if length and old and how not in ("to", "until", "till", "at"):
        back = re.search(r"earlier|sooner", f"{how} {words}", re.I) or how.startswith("up")
        shift = timedelta(seconds=-length if back else length)
        ask = when.Ask(kind=item.kind, what=item.what, at=when.real(old + shift), every=item.every, loud=item.loud)
        if book.epoch(ask.at) <= book.epoch(now):
            return Plan("say", "That time has passed.", miss=True)
        return moving_to(item, ask, now)
    if item.kind == "timer":
        if not length:
            return Plan("say", "How long should it run from now?", miss=True)
        return moving_to(item, when.Ask(kind="timer", what=item.what, at=when.moment(now, length)), now)
    bare = re.sub(r"^(?:to|for|until|till|at)\s+", "", words.strip(), flags=re.I)
    lead = "at " if re.match(rf"{when.HOUR}\b", bare, re.I) else ""
    found, end = when.scan(lead + bare, 0)
    if not found or (lead + bare)[end:].strip(" .?!"):
        return Plan("say", f"I can't read “{words}” as a time.", miss=True)
    kinds = {k for k, _ in found}
    text = lead + bare
    if old and kinds == {"clock"}:
        # A new hour on the day it already has, on the half of the day nearest to the old hour.
        clock = found[0][1]
        at = when.read(f"remind me tomorrow {text}", now)
        hours = [c.at for c in at.choices] or [at.at] + ([at.other] if at.other else [])
        was = when.local(old)
        hours = [was.replace(hour=h.hour, minute=h.minute, second=0) for h in hours]
        if clock["ap"] or clock["word"]:
            hours = hours[:1]
        at = min(hours, key=lambda h: abs(h - was))
        if at > now:
            other = next((h for h in hours if h != at and h > now), None)
            return moving_to(item, when.Ask(kind=item.kind, what=item.what, at=when.real(at), every=item.every, loud=item.loud, other=other), now)
    if old and not kinds & {"clock", "length", "part", "tonight", "back", "power"}:
        text += f" at {when.clock(old)}"
    if item.every and "every" not in kinds and kinds & {"day", "weekday", "date", "tonight", "next"} and not kinds & {"back", "power"}:
        ask = timed(text, now)
        if ask and ask.at:
            once = Plan("again", told(when.Ask(what=item.what, at=ask.at), now), ask=when.Ask(kind=item.kind, what=item.what, at=ask.at), ids=[item.id])
            days = [m.group("weekday") for k, m in found if k == "weekday"]
            if not days or not when.named(item.every):
                return once
            every = replace(ask, kind=item.kind, what=item.what, every=when.DAYS[when.weekday(days[0])].title(), loud=item.loud)
            return Plan("say", "Every time, or only this once?", choices=[(label(every, now), moving_to(item, every, now)), ("Only this once", once)])
    ask = timed(text, now, item.kind)
    if not ask:
        return Plan("say", f"I can't read “{words}” as a time.", miss=True)
    ask = replace(ask, what=item.what, loud=item.loud)
    if ask.why:
        plan = adding(ask, now)
        return Plan("say", plan.text, choices=[(said, moving_to(item, p.ask, now)) for said, p in plan.choices])
    return moving_to(item, ask, now)


def moving_to(item, ask, now):
    other = ask.other and replace(ask, at=ask.other, other=None)
    return Plan("move", "Moved. " + told(replace(ask, other=None), now), ask=ask, ids=[item.id],
                also=other and (label(other, now), other))


# ---------------------------------------------------------------------------------------------- doing

def do(plan, now=None):
    """Make it so. NotSet comes through when systemd would not take the time."""
    now = (now or datetime.now()).replace(microsecond=0)
    if plan.choices or plan.verb == "say" or plan.miss:
        return Answer(plan.text, choices=plan.choices, ok=False)
    if plan.verb == "add":
        if not plan.ask or plan.ask.why:
            return Answer(plan.text, ok=False)
        # A timer agreed to a moment later still runs its whole length.
        ask = replace(plan.ask, at=when.moment(now, plan.seconds)) if plan.ask.kind == "timer" and plan.seconds else plan.ask
        made = due.add([ask], now)
        book.remember([], made)
        also = plan.also and (plan.also[0], Plan("move", ask=plan.also[1], ids=[made[0].id]))
        return Answer(plan.text, made, undo=True, also=also, ask=ask)
    if plan.verb == "undo":
        kept, made = book.recall()
        if kept is None:
            return Answer("There's nothing to put back.", ok=False)
        gone = due.forget(made) if made else []
        due.put(kept)
        book.remember(gone, kept)      # so it can be put back again
        return Answer("Put back the way it was." if kept else "Gone again.", kept)
    items = {item.id: item for item in book.read()}
    if plan.verb in ("list", "left"):
        return Answer(plan.text, [items[i] for i in plan.ids if i in items] if plan.ids else chosen(items.values(), plan.kind, plan.day))
    kept = [replace(items[i]) for i in plan.ids if i in items]
    if not kept:
        return Answer("That one is already gone.", ok=False)
    if plan.verb == "forget":
        made = []
        due.forget(plan.ids)
    elif plan.verb == "done":
        made = []
        due.done(plan.ids)
    elif plan.verb == "again":
        made = due.again(plan.ids, plan.ask.at)
    elif plan.verb == "longer":
        made = due.change(plan.ids, lambda i: replace(i, at=book.stamp(i.next() + timedelta(seconds=plan.seconds)), length=max(1, i.length + plan.seconds)))
    elif plan.verb == "move":
        fresh = book.new(plan.ask, now)
        made = due.change(plan.ids, lambda i: replace(fresh, id=i.id))
    else:
        raise ValueError(plan.verb)
    book.remember(kept, made)
    also = plan.also and made and (plan.also[0], Plan("move", ask=plan.also[1], ids=[made[0].id]))
    text = plan.text or ("Moved. " + told(plan.ask, now) if plan.verb == "move" else "Done.")
    return Answer(text, made or kept, undo=True, also=also)


def note(answer):
    """For the calendar and the card: plain data, with each choice ready to hand back to @do."""
    pair = lambda choice: choice and {"label": choice[0], "do": json.dumps(choice[1].json(), ensure_ascii=False)}  # noqa: E731
    return {"text": answer.text, "ok": answer.ok, "undo": answer.undo, "choices": [pair(c) for c in answer.choices], "also": pair(answer.also)}
