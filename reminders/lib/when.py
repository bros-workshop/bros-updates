"""What somebody asked to be reminded of, and when. English in, one exact plan out.

read("remind me at 6 to call Oz", now) gives an Ask. An Ask with `choices` is a question: the words fit two times, or
none, and a person picks. Nothing here guesses past that. Times are plain wall time ("at 6"), except a length of time
from now ("in 20 minutes"), which is a moment and carries its zone.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import calendar
import re

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")
FEASTS = {"christmas eve": (12, 24), "christmas day": (12, 25), "christmas": (12, 25), "new year's eve": (12, 31),
          "new years eve": (12, 31), "new year's day": (1, 1), "new years day": (1, 1), "new year's": (1, 1),
          "halloween": (10, 31), "valentine's day": (2, 14), "valentines day": (2, 14)}
SMALL = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90}
MORNING, NOON, AFTERNOON, EVENING, TONIGHT, FIRST_THING, END_OF_DAY = 9, 12, 14, 18, 20, 8, 17
PARTS = {"morning": MORNING, "afternoon": AFTERNOON, "evening": EVENING, "night": TONIGHT, "tonight": TONIGHT}
LONGEST = timedelta(days=366 * 5)

_TEEN = "|".join(sorted((w for w in SMALL if w != "zero"), key=len, reverse=True))
_TENS = "|".join(TENS)
WORD = rf"(?:(?:{_TENS})(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?|{_TEEN})"
NUM = rf"(?:\d+(?:\.\d+)?|{WORD})"
HOUR = r"(?:[01]?\d|2[0-4]|" + "|".join(list(SMALL)[12:0:-1]) + ")"
UNIT = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?)"
SHORT = r"(?:s|m|h|d|w)"
DAY = r"(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday|s)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
         r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
MERIDIEM = r"(?:[ap]\.?\s?m\b\.?)"
TOMORROW = r"(?:tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr|tmw)"
LENGTH = (rf"(?:half an hour|half hour|(?:a )?quarter of an hour|three[- ]quarters of an hour|"
          rf"(?:an?|one) (?:hour|minute|day|week|month) and a half|{NUM} and a half {UNIT}|"
          rf"(?:a couple(?: of)?|{NUM}|an?) ?{UNIT}(?:,? (?:and )?{NUM} ?{UNIT})?|\d+ ?h(?:rs?)? ?\d+ ?m?(?:ins?)?|\d+(?:\.\d+)? ?{SHORT})")

# Each piece of a time, longest first. `scan` reads as many as follow one another.
PIECES = [(kind, re.compile(rf"(?:{pattern})(?![\w:])", re.I)) for kind, pattern in (
    ("back", r"(?:the )?(?:(?:as soon as|when|once|next time) (?:i|i'm|i am|i'll be|we)(?: next)? ?(?:get|got|come|am|are|be)? ?back(?: (?:at|to|on|in) (?:my |the )?(?:desk|"
             r"computer|pc|laptop|keyboard|here))?|(?:as soon as|when|once|next time) i(?:'m| am)? ?(?:next )?(?:unlock(?: (?:the |my )?(?:screen|pc|computer|"
             r"laptop|it|this))?|return|sit back down|sign (?:back )?in|log (?:back )?in|at (?:my|the) (?:desk|computer|pc|laptop)(?: again)?))"),
    ("power", r"(?:the )?(?:as soon as|when|once|next time)(?: next)? (?:i(?:'m| am| get| have)?|it(?:'s| is| gets)?|(?:the |my |this )?(?:laptop|pc|computer)(?:'s| is| gets)?|we(?:'re| are)?) ?"
              r"(?:next )?(?:plug(?:ged)?(?: (?:it|this|the laptop|my laptop|the charger))?(?: back)? in(?: again)?|charging|on (?:the |a )?(?:charger|power|wall power|ac)|back on (?:the )?(?:charger|power))"),
    ("event", r"(?:when(?:ever)?|once|as soon as|next time|after|before) (?:i|i'm|he|she|they|it|it's|we|you|my|the|[a-z]+)\b.*?(?= to\b|,|$)"),
    ("every", rf"(?:every|each) (?:other |second )?{DAY}s?(?:(?:,? and |, ?| )(?:every )?{DAY}s?\b)*|(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)days"
              rf"(?:(?:,? and |, ?)(?:mon|tues|wednes|thurs|fri|satur|sun)days)*"),
    ("every", rf"(?:every|each) (?:other |second |single )?(?:{NUM} )?(?:minutes?|mins?|hours?|weekdays?|work ?days?|weekends?|days?|mornings?|afternoons?|evenings?|"
              rf"nights?|weeks?|months?|years?)(?: on (?:the )?{DAY}\b)?|daily|weekly|monthly|yearly|annually|hourly|on (?:weekdays|weekends)"),
    ("monthly", r"(?:every month )?on the (\d{1,2})(?:st|nd|rd|th)? of (?:every|each|the) month|(?:on )?the first of (?:every|each) month|every (\d{1,2})(?:st|nd|rd|th)(?: of the month)?"),
    ("length", rf"(?:in|after|within)(?: about| around| another| the next)? {LENGTH}(?: or so| time)?|{LENGTH} from now"),
    ("length", rf"in (?P<bare>[1-9]?[05]|five|ten|fifteen|twenty|thirty|forty(?:[- ]five)?)(?=\s*(?:$|[,.:]|to\b|that\b))"),
    ("vague", r"(?:in )?(?:a (?:bit|while|little(?: bit| while)?|sec|second|moment|few (?:minutes|mins|hours|days))|later(?: on)?(?: today)?|soon|some ?time)"),
    ("day", rf"(?:the )?day after {TOMORROW}|{TOMORROW}|today"),
    ("tonight", r"tonight|tonite"),
    ("part", r"first thing(?: in the morning)?"),
    ("part", r"(?:by |at )?(?:the )?end of (?:the )?day|eod"),
    ("part", r"(?:in the|this|at|by|during the)? ?(?:morning|afternoon|evening|night|lunch ?time|lunch|dinner ?time)"),
    ("date", rf"(?:on )?(?:the )?(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m1>{MONTH})(?:,? (?P<y1>20\d\d))?|"
             rf"(?:on )?(?P<m2>{MONTH}) (?:the )?(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?:,? (?P<y2>20\d\d))?|"
             r"(?:on )?(?P<y3>20\d\d)-(?P<m3>\d\d)-(?P<d3>\d\d)|(?:on )?(?P<m4>\d{1,2})/(?P<d4>\d{1,2})(?:/(?P<y4>(?:20)?\d\d))?|"
             r"(?:on )?the (?P<d5>\d{1,2})(?:st|nd|rd|th)"),
    ("feast", r"(?:on |at )?(?P<feast>" + "|".join(sorted(map(re.escape, FEASTS), key=len, reverse=True)) + ")"),
    ("weekday", rf"(?:on |this coming |this |coming |next |by )?(?P<weekday>{DAY})(?: next week)?"),
    ("next", r"next (?:week|month|year)|(?:this|on the|next|at the) weekend"),
    ("clock", rf"(?:at |by |@ ?|around |about |at around |at about |for |until |till )?(?:(?P<half>half|quarter|{NUM})(?: minutes?)? ?(?P<side>past|after|to|till|before|of) (?P<hh>{HOUR})|"
              rf"(?P<h>{HOUR})(?:(?:[:.]|(?<=\d\d)(?=\d\d(?!\d)))(?P<m>[0-5]\d)| (?P<mw>(?:oh |o' ?)?(?:five)|(?:ten|fifteen|twenty|thirty|forty|fifty)(?:[- ]five)?|[0-5]\d(?=\s*[ap]\.?m)))?)"
              rf"(?: ?(?:o'? ?clock))?(?:ish)?(?: ?(?P<ap>{MERIDIEM}))?(?: (?:on the dot|sharp|exactly))?|"
              r"(?:at |by |around )?(?P<word>noon|midday|midnight)"),
)]
LOUD = re.compile(r",?\s*\b(?:(?:and )?(?:even (?:if|when|though) (?:it's|it is|i'm|i am|my (?:notifications|notices) are|everything is|the pc is)? ?(?:on |in )?"
                  r"(?:quiet(?: time)?|silent|muted|dnd|do not disturb|busy|gaming|playing)|even (?:during|in|on|with) (?:quiet time|do not disturb|dnd|a game)|"
                  r"no matter what|(?:and )?(?:break|come) through (?:quiet time|do not disturb|dnd)|whatever happens))", re.I)
MANNERS = re.compile(r"^(?:(?:hey|ok|okay|yo|so|and)?,?\s*(?:big )?bro\b[,.!]?\s*|(?:hey|ok|okay|yo|please|um|uh)\b,?\s+|(?:can|could|would|will) you (?:please )?|"
                     r"i (?:want|need|would like|'d like) you to |i'd like you to )", re.I)
THANKS = re.compile(r"[\s,]*(?:\b(?:please|thanks|thank you|thx|bro|dude|okay\?|ok\?)|[.!?])\s*$", re.I)
# These words ask about a timer that is already there.
ABOUT = (r"(?:set|start|stop|cancel|end|kill|turn|how|what|whats|what's|is|are|when|show|list|check|see|open|pause|resume|unpause|delete|remove|clear|forget|"
         r"change|move|left|on|off|quiet|sleep|power|screen|brightness|awake|why|where|which|reset|extend|shorten|hide|any)")
REMIND = re.compile(r"(?:remind(?: ?me)?(?: again)?|re-?mind me|(?:(?:set|make|add|create|give me|leave me|put in)(?: me| up)? (?:a |an |another )?)?(?:new )?reminder|"
                    r"(?:do not|don't|dont|never) let me forget|help me remember|(?:nudge|ping|poke|bug|nag|tell|notify|alert) me|let me know|give me a (?:nudge|heads up|shout))"
                    r"\b[:,]?\s*(?:for\s+(?!\d))?", re.I)
WAKE = re.compile(r"(?:(?:wake|get) me(?: up)?|(?:(?:set|make|add|create|give me)(?: me| up)? (?:a |an |the |my |another )?)?(?:(?P<name>[\w' ]{2,30}?) )?alarm(?: clock)?|wake[- ]?up call)\b[:,]?\s*", re.I)
TIMER = re.compile(rf"(?:(?:set|start|run|put on|make|add|create|give me|begin)(?: me| up)? )?(?:a |an |the |my )?(?:another |new |second |third |other )?(?:(?P<len>{LENGTH}|{NUM}[- ](?:second|minute|min|hour)) )?"
                   rf"(?:(?P<name>(?!(?:a|an|the)\b)(?!(?:[\w']+ )*?{ABOUT}\b)[\w' ]{{2,30}}?) )?(?:countdown |egg )?timer\b[:,]?\s*", re.I)
COUNT = re.compile(rf"(?:time|count(?: ?down)?(?: from)?) (?P<len>{LENGTH})$", re.I)
BIT = re.compile(r"(?:[\s,]|\band\b|\bbut\b|-(?=\s))*", re.I)


@dataclass(frozen=True)
class Ask:
    kind: str = "reminder"          # reminder, timer, alarm
    what: str = ""
    at: datetime | None = None      # wall time; with a zone when it is a moment
    every: str = ""                 # day, weekday, weekend, Tuesday Friday, month 31, year, 2 weeks, 30 minutes
    on: str = ""                    # back, power
    loud: bool = False              # comes through quiet time
    choices: tuple = ()             # the times it could be: a person picks one
    why: str = ""                   # when, two, past, length, event, far, several
    other: datetime | None = None   # the time it was not taken for, 12 hours away


class NotThis(ValueError):
    """These words ask for something else."""


def number(text):
    text = text.lower().replace("-", " ")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text) if "." in text else int(text)
    return sum(TENS.get(w, SMALL.get(w, 0)) for w in text.split())


def seconds(text):
    """How long that is, as (whole days and months, seconds)."""
    text = text.lower().strip()
    fixed = {"half an hour": 1800, "half hour": 1800, "three quarters of an hour": 2700}
    if (found := fixed.get(text.replace("-", " "))) or re.fullmatch(r"(?:a )?quarter of an hour", text) and (found := 900):
        return 0, 0, found
    if m := re.fullmatch(r"(\d+) ?h(?:rs?)? ?(\d+) ?m?(?:ins?)?", text):
        return 0, 0, int(m[1]) * 3600 + int(m[2]) * 60
    months = days = secs = 0
    half = " and a half" in text
    text = text.replace(" and a half", "")
    for amount, unit in re.findall(rf"(a couple(?: of)?|{NUM}|an?) ?({UNIT}|{SHORT})\b", text):
        n = 2 if amount.startswith("a couple") else 1 if amount in ("a", "an") else number(amount)
        n += .5 if half else 0
        size = {"s": 1, "mi": 60, "m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "mo": 0, "y": 0}
        key = unit[:2] if unit[:2] in ("mi", "mo") else unit[0]
        if key in ("mo", "y"):
            months += int(n * (12 if key == "y" else 1))
        elif key in ("d", "w") and n == int(n):
            days += int(n) * (7 if key == "w" else 1)
        else:
            secs += round(n * size[key])
    return months, days, secs


def month_on(when, months, day=None):
    index = when.month - 1 + months
    year, month = when.year + index // 12, index % 12 + 1
    return when.replace(year=year, month=month, day=min(day or when.day, calendar.monthrange(year, month)[1]))


def after(now, text):
    """The moment that far from now. Whole days keep the hour on the wall."""
    months, days, secs = seconds(text)
    if not months + days + secs:
        return None
    if months or days:
        return (month_on(now, months) + timedelta(days=days, seconds=secs)).replace(second=0, microsecond=0)
    return moment(now, secs)


def moment(now, secs):
    return (now.astimezone() + timedelta(seconds=secs)).replace(microsecond=0)


def weekday(text):
    return next(i for i, name in enumerate(DAYS) if name.startswith(text.lower()[:3]))


def scan(text, start):
    """The pieces of a time that follow one another from here, and where they end."""
    found, end = [], start
    while True:
        at = BIT.match(text, end).end() if found else end
        for kind, pattern in PIECES:
            m = pattern.match(text, at)
            if not m or not m.group().strip():
                continue
            if kind == "clock":
                g = m.groupdict()
                loose = not (g["ap"] or g["m"] or g["word"] or g["side"] or re.match(r"at|by|@|around|about", m.group(), re.I) or "clock" in m.group().lower())
                if loose and not (found and found[-1][0] in ("day", "weekday", "tonight", "part", "every") or re.match(r"for|until|till", m.group(), re.I)):
                    continue
            if kind == "date" and re.search(r"\b(?:the \d+(?:st|nd|rd|th))$", m.group(), re.I) and re.match(r"\s+[a-z]", text[m.end():], re.I) \
                    and not BIT.match(text, m.end()).end() == len(text) and not scan_more(text, m.end()):
                continue            # "the 2nd draft"
            found.append((kind, m))
            end = m.end()
            break
        else:
            return found, end


def says_day(text):
    """Whether the words name a day or a wait of their own."""
    return any(kind not in ("clock", "part", "event") and re.search(rf"(?<!\w)(?:{piece.pattern})", text, re.I) for kind, piece in PIECES)


def scan_more(text, end):
    rest = text[BIT.match(text, end).end():]
    return any(p.match(rest) and p.match(rest).group().strip() for k, p in PIECES if k not in ("event",)) or re.match(r"(?:to|that|about)\b", rest, re.I)


def halves(text):
    """Split a request into its time and what it is about."""
    bare = text.strip()
    found, end = scan(bare, 0)
    if found and not (end < len(bare) and bare[end - 1].isalnum() and bare[end].isalnum()):
        rest = bare[end:]
        lead = re.match(r"\s*(?:[:,-]\s*)?(?:(?:to|that|about)\b\s*)?", rest, re.I)
        what = rest[lead.end():]
        kinds = {k for k, _ in found}
        if not kinds & {"clock", "length", "back", "power", "event", "vague"} and what:
            # "tomorrow to call Oz at 6": the day is in front and the hour behind.
            tail = suffix(what)
            if tail and {k for k, _ in tail[0]} <= {"clock", "part"}:
                return found + tail[0], what[:tail[1]]
        return found, what
    if tail := suffix(bare):
        return tail[0], bare[:tail[1]]
    middles = []
    at = 0
    while at < len(bare):
        found, end = scan(bare, at)
        found = [f for f in found if f[0] not in ("event", "part", "date", "vague")]
        if found and (at == 0 or not bare[at - 1].isalnum()) and not re.search(r"\b(?:for|from|the|until|of|by)\s+$", bare[:at], re.I):
            middles.append((found, at, end))
            at = end
        else:
            at += 1
    if len(middles) == 1 and not re.match(r"['’]s\b|-", bare[middles[0][2]:]):
        found, at, end = middles[0]
        return found, (bare[:at].rstrip(" ,") + " " + bare[end:].lstrip(" ,")).strip()
    return [], bare


def suffix(text):
    for m in re.finditer(r"(?<![\w'’])\w|@", text):
        found, end = scan(text, m.start())
        if found and not text[end:].strip(" ,."):
            if re.search(r"\b(?:for|from|until|since)\s+$", text[:m.start()], re.I) and found[0][0] != "clock":
                return None         # "book a table for tomorrow" says when the table is
            if re.match(r"for|until|till", found[0][1].group(), re.I) and found[0][0] == "clock":
                return None
            return found, m.start()
    return None


def tidy(what):
    what = re.sub(r"^(?:\s|[:,-])*(?:(?:to|that|about|of)\b\s*)?", "", what, flags=re.I)
    while THANKS.search(what) and not what.rstrip().endswith("..."):
        what = THANKS.sub("", what)
    return re.sub(r"\s+", " ", re.sub(r"\s+(?:at|by|and|,)$", "", what)).strip(" ,;:")


def real(when):
    """A time the clocks skip in spring moves to the one they show in its place."""
    if when.tzinfo:
        return when
    return datetime.fromtimestamp(when.timestamp())


def hour_of(m, part, kind):
    """(hour, minute, sure): sure is False while the morning or the evening is still open."""
    g = m.groupdict()
    if g["word"]:
        return (0 if g["word"].lower() == "midnight" else 12), 0, True
    if g["side"]:
        hour, back = number(g["hh"]), g["side"].lower() in ("to", "till", "before", "of")
        minutes = {"half": 30, "quarter": 15}.get(g["half"].lower())
        minutes = number(g["half"]) if minutes is None else minutes
        if not 0 < minutes < 60:
            return None
        hour, minute = ((hour - 1) % 24 or 12, 60 - minutes) if back else (hour, minutes)
    else:
        hour = number(g["h"])
        minute = int(g["m"]) if g["m"] else number(re.sub(r"^(?:oh|o') ?", "", g["mw"].lower())) if g["mw"] else 0
    if g["ap"]:
        if not 1 <= hour <= 12:
            return None
        return hour % 12 + (12 if g["ap"].lower().startswith("p") else 0), minute, True
    if hour > 12 or hour == 0 or g["h"] and re.fullmatch(r"0\d", g["h"]):
        return (hour % 24, minute, True) if minute < 60 else None
    if part in ("morning", "first"):
        return hour % 12, minute, True
    if part in ("afternoon", "evening", "night", "tonight"):
        late = part in ("night", "tonight") and (hour == 12 or hour < 5)
        return (hour % 12 if late else hour % 12 + 12), minute, True
    return hour, minute, False


def part_of(text):
    text = text.lower()
    if "first thing" in text:
        return "first", FIRST_THING
    if "end of" in text or text == "eod":
        return "end", END_OF_DAY
    if "lunch" in text:
        return "noon", NOON
    if "dinner" in text:
        return "evening", EVENING
    name = next(p for p in PARTS if p in text)
    return name, PARTS[name]


def repeats(text):
    """The plain word for how often, and the part of the day it names."""
    text = re.sub(r"^(?:every|each)\s+(?:single )?", "", text.lower())
    other = bool(re.match(r"(?:other|second) ", text))
    text = re.sub(r"^(?:other|second) ", "", text)
    text = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year", "annually": "year", "hourly": "hour",
            "on weekdays": "weekday", "on weekends": "weekend"}.get(text, text)
    text = re.sub(r"^on ", "", text)
    on = re.search(rf"(?:^|week on (?:the )?)({DAY}s?(?:(?:,? and |, ?| )(?:every )?{DAY}s?)*)$", text)
    if on:
        days = sorted({weekday(d) for d in re.findall(DAY, on[1])})
        return " ".join(("2 weeks" if other else "", *(DAYS[d].title() for d in days))).strip(), ""
    m = re.fullmatch(rf"(?:({NUM}) )?(\w+?)s?(?: on .*)?", text)
    n = number(m[1]) if m and m[1] else 2 if other else 1
    unit = {"min": "minute", "work day": "weekday", "workday": "weekday"}.get(m[2] if m else text, m[2] if m else text)
    if unit in PARTS:
        return "day", unit
    if text.startswith("work"):
        unit = "weekday"
    return unit if n == 1 else f"{int(n)} {unit}s", ""


def named(every):
    return [weekday(w) for w in every.split() if w.lower() in DAYS]


def fits(every, day):
    if every == "weekday":
        return day.weekday() < 5
    if every == "weekend":
        return day.weekday() > 4
    return not named(every) or day.weekday() in named(every)


def following(every, at):
    """The next time after this one, on the wall or from the moment."""
    if m := re.fullmatch(r"(?:(\d+) )?(minute|hour)s?", every):
        return at + timedelta(seconds=int(m[1] or 1) * (60 if m[2] == "minute" else 3600))
    if m := re.fullmatch(r"month (\d+)|(?:(\d+) )?months?", every):
        return real(month_on(at, int(m[2] or 1), int(m[1]) if m[1] else None))
    if m := re.fullmatch(r"(?:(\d+) )?years?(?: (\d+))?", every):
        return real(month_on(at, 12 * int(m[1] or 1), int(m[2]) if m[2] else None))
    if m := re.match(r"(\d+) weeks?", every):
        days = named(every)
        later = [d for d in days if d > at.weekday()]
        if later:
            return real(at + timedelta(days=later[0] - at.weekday()))
        return real(at + timedelta(days=7 * int(m[1]) + (days[0] - at.weekday() if days else 0)))
    if every == "week":
        return real(at + timedelta(days=7))
    if m := re.fullmatch(r"(\d+) days", every):
        return real(at + timedelta(days=int(m[1])))
    day = at + timedelta(days=1)
    while not fits(every, day):
        day += timedelta(days=1)
    return real(day)


def both(day, hour, minute):
    base = day.replace(minute=minute, second=0, microsecond=0)
    return base.replace(hour=hour % 12), base.replace(hour=hour % 12 + 12)


def resolve(found, now, ask):
    """One Ask from the pieces of a time."""
    out = settle(found, now, ask)
    word = next((m.group().lower() for k, m in found if k == "day"), "")
    if now.hour >= 5 or out.every or out.why not in ("", "two") or word == "today" or "after" in word or not word:
        return out
    # Past midnight "tomorrow" is often the day that has already begun.
    times = [c.at for c in out.choices] or [out.at]
    sooner = [t for t in (real(local(t) - timedelta(days=1)) for t in times) if t > now.replace(tzinfo=None)]
    return replace(ask, why="two", choices=tuple(replace(ask, at=t) for t in (sooner + times)[:4])) if sooner else out


def settle(found, now, ask):
    now = now.replace(tzinfo=None)
    kinds = [k for k, _ in found]
    get = lambda name: next((m for k, m in found if k == name), None)  # noqa: E731
    question = lambda why, *times: replace(ask, why=why, choices=tuple(  # noqa: E731
        t if isinstance(t, Ask) else replace(ask, at=real(t)) for t in times))
    tomorrow = now + timedelta(days=1)
    clean = dict(minute=0, second=0, microsecond=0)
    if any(kinds.count(k) > 1 for k in ("clock", "length", "day", "weekday", "date", "every")):
        return question("two")
    if get("back") or get("power"):
        return replace(ask, on="back" if get("back") else "power")
    if get("event"):
        return question("event", moment(now, 3600), tomorrow.replace(hour=MORNING, **clean))
    if get("vague") and not get("clock") and not get("day") or get("vague") and kinds == ["vague"]:
        return question("when", moment(now, 600), moment(now, 3600), tomorrow.replace(hour=MORNING, **clean))

    part, part_hour = part_of(get("part").group()) if get("part") else (("tonight", TONIGHT) if get("tonight") else ("", None))
    every = ""
    if m := get("every"):
        every, named_part = repeats(m.group())
        if named_part:
            part, part_hour = named_part, PARTS[named_part]
    clock = get("clock")
    hour = hour_of(clock, part, ask.kind) if clock else None
    if clock and hour is None:
        return question("when")

    if m := get("length"):
        at = moment(now, 60 * number(m["bare"])) if m.groupdict().get("bare") else after(now, re.sub(r"^(?:in|after|within)(?: about| around| another| the next)? | from now$| or so$| time$", "", m.group(), flags=re.I))
        if at is None:
            return question("when")
        if not clock and not part:
            return replace(ask, at=at, every=every)
        day = at.replace(tzinfo=None)
    else:
        day = None

    # The day.
    swap = None                     # a second day it could mean
    if m := get("day"):
        text = m.group().lower()
        day = now + timedelta(days=0 if text == "today" else 2 if "after" in text else 1)
    elif get("tonight"):
        day = now
    elif m := get("weekday"):
        gap = (weekday(m["weekday"]) - now.weekday()) % 7
        text = m.group().lower()
        day = now + timedelta(days=gap or 7)
        if "next week" in text:
            day = now + timedelta(days=7 - now.weekday() + weekday(m["weekday"]))
        elif text.startswith("next ") and gap == 1:
            day += timedelta(days=7)            # somebody who meant tomorrow would say so
        elif text.startswith("next ") and gap:
            swap = day + timedelta(days=7)
        elif not gap and not text.startswith("next "):
            swap, day = day, now
    elif m := get("date"):
        g = m.groupdict()
        n = next(i for i in "12345" if g["d" + i])
        d = int(g["d" + n])
        month = g.get("m" + n)
        month = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(month.lower()[:3])) if month and n in "12" else int(month) if month else None
        if n == "4" and month > 12 >= d:
            month, d = d, month
        year = g.get("y" + n)
        day = dated(now, month, d, int(year) % 100 + 2000 if year else None)
        if day is None:
            return question("when")
        if day.date() < now.date():
            return question("past")
    elif m := get("feast"):
        day = dated(now, *FEASTS[m["feast"].lower()], None)
    elif m := get("next"):
        text = m.group().lower()
        if "weekend" in text:
            day = now + timedelta(days=(5 - now.weekday()) % 7 + (7 if text.startswith("next") and now.weekday() < 5 else 0))
        elif "week" in text:
            day = now + timedelta(days=7 - now.weekday())
        else:
            day = month_on(now, 1 if "month" in text else 12, 1)
            if "year" in text:
                day = day.replace(month=1)
    if m := get("monthly"):
        d = int(next((x for x in m.groups() if x), 1))
        if not 1 <= d <= 31:
            return question("when")
        every, day = f"month {d}", dated(now, None, d, None)

    # The hour on that day.
    if every and not clock and re.fullmatch(r"(?:\d+ )?(?:minute|hour)s?", every):
        return replace(ask, every=every, at=following(every, now.astimezone().replace(microsecond=0)))
    if every and day is None:
        day = first_day(every, now)
    if hour:
        h, minute, sure = hour
        if part in ("night", "tonight") and h < 5 and sure and not every:
            day = (day or now) + timedelta(days=1)
        if sure:
            when = (day or now).replace(hour=h, minute=minute, second=0, microsecond=0)
            if when <= now and day is None:
                when += timedelta(days=1)
            options = [when]
        else:
            morning, evening = both(day or now, h, minute)
            if day is None and ask.kind == "alarm" and morning <= now and 5 <= h <= 11:
                # An alarm for 7 set in the afternoon is for the morning, unless it could be a nap.
                options = [morning + timedelta(days=1)]
                if now < evening < now + timedelta(hours=2):
                    options.insert(0, evening)
            elif day is None or day.date() == now.date() and not every:
                options = [t for t in (morning, evening) if t > now]
                if options:
                    # At midnight "at 6" could be either one. At four it is the one two hours away.
                    either = len(options) > 1 and now.hour < 5 and ask.kind != "alarm" and morning - now > timedelta(hours=3)
                    options = options if either else options[:1]
                elif day is None:
                    options = [t + timedelta(days=1) for t in (morning, evening)]
                    if ask.kind == "alarm":
                        options = options[:1]
                else:
                    options = [evening]
            elif ask.kind == "alarm":
                options = [morning]
            elif h in (6, 7):
                options = [morning, evening]
            else:
                options = [evening, morning][: 2] if h in (12, 1, 2, 3, 4, 5) else [morning, evening]
                return finish(ask, options[0], every, now, question, swap, None if h == 12 else options[1])
    elif part_hour is not None:
        when = (day or now).replace(hour=part_hour, **clean)
        if when <= now and day is None and part in ("morning", "first", "noon", "afternoon", "evening", "end", "night") and not re.match(r"this", (get("part") or get("every")).group(), re.I):
            when += timedelta(days=1)
        options = [when]
    elif get("every") and re.search(r"\b(?:day|week|month|year)", every) and day.date() == now.date() and not named(every):
        options = [day.replace(hour=MORNING, **clean)]
    elif day is not None:
        options = [day.replace(hour=MORNING, **clean)]
        if day.date() == now.date() and not every:
            return question("when", *(t for t in (now.replace(hour=h, **clean) for h in (MORNING, AFTERNOON, EVENING, TONIGHT))
                                      if t > now + timedelta(minutes=20)), *([swap.replace(hour=MORNING, **clean)] if swap else []))
    elif ask.kind == "alarm":
        return question("when", *(both(now if now.hour < 6 else tomorrow, h, 0)[0] for h in (7, 8, 9)))
    else:
        return question("when", moment(now, 3600), tomorrow.replace(hour=MORNING, **clean))
    if len(options) > 1:
        return question("two", *(replace(ask, at=real(start(every, t, now)), every=anchored(every, t)) for t in options))
    return finish(ask, options[0], every, now, question, swap)


def dated(now, month, day, year):
    """The next such date from today, or None when there is none."""
    for step in range(0, 49):
        base = month_on(now.replace(day=1), step)
        if month and base.month != month or year and base.year != year or day > calendar.monthrange(base.year, base.month)[1]:
            continue
        found = base.replace(day=day)
        if year or found.date() >= now.date():
            return found
    return None


def first_day(every, now):
    day = now
    while not fits(every, day):
        day += timedelta(days=1)
    return day


def start(every, when, now):
    while every and when <= now:
        when = following(every, when)
    return when


def anchored(every, when):
    if every in ("month", "year"):
        return f"{every} {when.day}" if when.day > 28 else every
    return every


def finish(ask, when, every, now, question, swap=None, other=None):
    if every:
        every = anchored(every, when)
        return replace(ask, at=real(start(every, when, now)), every=every, other=other and start(every, other, now))
    if swap:
        again = when.replace(year=swap.year, month=swap.month, day=swap.day)
        return question("two", *(t for t in (when, again) if t > now)) if when > now else replace(ask, at=real(again))
    if when <= now:
        return question("past", *([moment(now, 3600)] if when.date() == now.date() else []), when + timedelta(days=1))
    if when - now > LONGEST:
        return question("far")
    return replace(ask, at=real(when), other=other)


def read(text, now=None):
    """The Ask in these words. NotThis when they ask for something else."""
    now = (now or datetime.now()).replace(microsecond=0)
    text = re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'")).strip()
    while (m := MANNERS.match(text)) and m.end():
        text = text[m.end():]
    while THANKS.search(text) and not re.search(r"\b[ap]\.\s?m\.\s*$", text, re.I):
        text = THANKS.sub("", text)
    loud = bool(LOUD.search(text))
    text = LOUD.sub("", text).strip(" ,")
    base = Ask(loud=loud)

    if m := COUNT.fullmatch(text):
        return replace(base, kind="timer", at=after(now, m["len"]))
    if (m := TIMER.match(text)) and (m["len"] or m.group().strip().lower() != text.lower() or m["name"] or re.search(r"\btimer$", text, re.I)):
        return timed(replace(base, kind="timer", what=tidy(m["name"] or "")), m["len"], text[m.end():], now)
    if (m := WAKE.match(text)) and not re.match(r"(?:a |an )?(?:clock|sound)", text[m.end():], re.I):
        name = m["name"] if m["name"] and not re.fullmatch(r"(?:set|a|an|the|my|make|new)(?: (?:a|an|the|my))?", m["name"], re.I) else ""
        rest = re.sub(r"^(?:for|at)\s+(?=\D)", "", text[m.end():])
        found, what = halves(rest)
        what = re.sub(r"^(?:for|called|named|up)\b\s*", "", tidy(what))
        return resolve(found, now, replace(base, kind="alarm", what=what or tidy(name), loud=True))
    if m := REMIND.match(text):
        verb = m.group().split()[0].lower()
        found, what = halves(text[m.end():])
        if verb in ("tell", "notify", "alert", "bug", "let") and not found:
            raise NotThis(text)
        if verb in ("tell", "notify", "alert") and not re.match(r"\s*(?:[:,-]\s*)?(?:to|that)\b", what) and not re.search(r"\b(?:to|that)\b", text[m.end():][:60]):
            raise NotThis(text)
        if re.search(rf"\bremind me\b|\bat (?:{HOUR})(?::\d\d)?(?: ?{MERIDIEM})?,? and\b", what, re.I) and found:
            return replace(base, what=tidy(what), why="several")
        return resolve(found, now, replace(base, what=tidy(what)))
    if (m := re.match(r"(.+?),? (?:please )?remind me(?= (?:to|that|about)\b)", text, re.I)) and not suffix(text[m.end():]):
        found, end = scan(m[1], 0)
        if found and not m[1][end:].strip(" ,"):
            return read(f"remind me {m[1]}{text[m.end():]}" + (" even if it's quiet" if loud else ""), now)
    if m := re.search(r"[,;.]?\s*(?:and |so |please )*remind me(?: of (?:it|that)| about (?:it|that))?(?P<rest>.*)$", text, re.I):
        # "Oz's birthday is Friday, remind me" and "call Oz at 6, remind me"
        rest = m["rest"].strip()
        found, what = halves(rest) if rest else halves(text[:m.start()])
        if rest and tidy(what):
            raise NotThis(text)
        return resolve(found, now, replace(base, what=tidy(text[:m.start()] if rest else what)))
    found, end = scan(text, 0)
    if found and found[0][0] in ("every", "monthly"):
        found, what = halves(text)
        if tidy(what):
            return resolve(found, now, replace(base, what=tidy(what)))
    raise NotThis(text)


def timed(ask, length, rest, now):
    """A timer: its length is in front of the word, or behind it."""
    rest = rest.strip()
    if not length:
        if m := re.match(rf"(?:(?:for|of|to|at|in) )?(?P<len>{LENGTH})\b(?! ?\w*o'?clock)", rest, re.I):
            length, rest = m["len"], rest[m.end():]
        elif m := re.search(rf"(?:for|of|in) (?P<len>{LENGTH})$", rest, re.I):
            length, rest = m["len"], rest[:m.start()]
        elif m := re.fullmatch(r"(?:for )?(\d+):(\d\d)", rest):
            return replace(ask, at=moment(now, int(m[1]) * 60 + int(m[2])))
        elif m := re.fullmatch(rf"(?:for )?({NUM})", rest, re.I):
            length, rest = f"{m[1]} minutes", ""
    what = re.sub(r"^(?:for|to|called|named|on|about|and)\b\s*(?:the |my )?", "", tidy(rest))
    ask = replace(ask, what=what or ask.what)
    if not length:
        found, what = halves(re.sub(r"^(?:for|at) (?=\d|noon|mid)", "at ", rest, flags=re.I))
        if found and any(k in ("clock", "length") for k, _ in found):
            return resolve(found, now, replace(ask, what=re.sub(r"^(?:for|called)\b\s*", "", tidy(what))))
        return replace(ask, why="length", choices=tuple(replace(ask, at=moment(now, n * 60)) for n in (5, 10, 25)))
    length = re.sub(r"^(.*[\d a-z])[- ](second|minute|min|hour)$", r"\1 \2", length, flags=re.I)
    at = after(now, length)
    if at and scan(rest.strip(" ,"), 0)[0]:         # "a timer for ten minutes tomorrow"
        return replace(ask, what="", why="length", choices=(replace(ask, what="", at=at),))
    return replace(ask, at=at) if at else replace(ask, why="length", choices=())


# ---------------------------------------------------------------------------------------------- said back

def clock(when):
    when = local(when)
    if (when.hour, when.minute) in ((0, 0), (12, 0)):
        return "noon" if when.hour else "midnight"
    return when.strftime("%-I:%M %p") if when.minute else when.strftime("%-I %p")


def local(when):
    return when.astimezone().replace(tzinfo=None) if when.tzinfo else when


def day(when, now):
    """Saturday. Today and tomorrow say so, and a day more than a week away has its date. In the small hours tomorrow
    is two different days to people, so it has its name too."""
    when, now = local(when), now.replace(tzinfo=None)
    gap = (when.date() - now.date()).days
    if gap in (0, 1):
        return ("today", "tomorrow" + (when.strftime(", %A,") if now.hour < 5 else ""))[gap]
    if gap == -1:
        return "yesterday"
    if 1 < gap < 7 or -7 < gap < -1:
        return when.strftime("%A")
    return when.strftime("%A, %B %-d") + (f", {when.year}" if when.year != now.year and abs(gap) > 300 else "")


def exact(when, now):
    """tomorrow at 9 AM"""
    return f"{day(when, now)} at {clock(when)}"


def often(every):
    days = [DAYS[d].title() for d in named(every)]
    listed = days[0] if len(days) == 1 else ", ".join(days[:-1]) + " and " + days[-1] if days else ""
    if every.startswith("2 weeks"):
        return "every other " + (listed or "week")
    if days:
        return "every " + listed
    if m := re.fullmatch(r"month (\d+)", every):
        return f"every month on the {ordinal(int(m[1]))}"
    return "every " + re.sub(r" \d+$", "", every)


def ordinal(n):
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def span(secs):
    """1 hour 20 minutes"""
    secs = max(0, round(secs))
    if secs < 60:
        return f"{secs} second" + "s" * (secs != 1)
    hours, minutes = divmod(round(secs / 60) if secs >= 3600 else secs // 60, 60)
    left = secs % 60 if secs < 3600 else 0
    out = [f"{n} {unit}{'s' * (n != 1)}" for n, unit in ((hours, "hour"), (minutes, "minute"), (left, "second")) if n]
    return " ".join(out)
