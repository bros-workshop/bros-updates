"""How the clock on the bar is written. Somebody types an example, "12 WED DEC 26 12:34 PM", and this reads its shape.

The date in the example is never checked: only its shape counts, so a Wednesday that was not one is fine. What it
becomes is one line, kept in topshelf.json as `clock_form`:

    %d %^a %^b %y %-I:%M %p

These are the usual date codes with a few of our own: %^a WED, %-a wed, %~a Wed, %2a We, %o 12th (%^o 12TH),
%P pm, %.p P.M., %.P p.m., %1p P, %1P p. Everything else is text and stays as it was typed. A form can be given to
read() as it is, and so can "ddd DD MMM", so a Deck may hold any of the three.

The bar never sees a form. It gets tokens(): what to write, in order, with the names already in the person's
language and in their capitals (topshelf/plugin/lib/clocktext.luau, studio/ui/toggles/clockface.js and show() below
write them).

    python3 -ISB core/lib/clock_form.py EXAMPLE [PICKS [HINT [STYLE [ROOMS]]]]    what an example means, as JSON for Toggles
"""
import json
import locale
import re
import sys
import time
from datetime import datetime

LONGEST = 120                 # characters in a form
DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
ALSO = {"tues": (0, 2), "weds": (0, 3), "thur": (0, 4), "thurs": (0, 4), "sept": (1, 8)}
SUFFIX = ("th", "st", "nd", "rd")
KIND = {"d": "day", "o": "day", "a": "weekday", "A": "weekday", "b": "month", "B": "month", "m": "month", "y": "year",
        "Y": "year", "H": "hour", "I": "hour", "M": "minute", "S": "second", "p": "half", "P": "half", "V": "week",
        "j": "other", "u": "other", "z": "other", "Z": "other"}
TIME = ("hour", "minute", "second", "half")
CODE = re.compile(r"%([-^~.12]?)([" + "".join(KIND) + "])")
SPELLED = {"e": "%-d", "k": "%-H", "l": "%-I", "h": "%b", "R": "%H:%M", "T": "%H:%M:%S", "D": "%m/%d/%y",
           "F": "%Y-%m-%d", "r": "%I:%M:%S %p", "n": " ", "t": " "}


# ------------------------------------------------------------------------------------------------ names
def _named(*items):
    try:
        locale.setlocale(locale.LC_TIME, "")
        return [locale.nl_langinfo(getattr(locale, item)).rstrip(".") for item in items]
    except (locale.Error, AttributeError, ValueError):
        return []


class Names:
    """The names of the days and months in the person's language, and which way round it writes a date."""
    def __init__(self):
        self.full = (_named(*(f"DAY_{n}" for n in range(1, 8))) or list(DAYS),
                     _named(*(f"MON_{n}" for n in range(1, 13))) or list(MONTHS))
        self.short = (_named(*(f"ABDAY_{n}" for n in range(1, 8))) or [d[:3] for d in DAYS],
                      _named(*(f"ABMON_{n}" for n in range(1, 13))) or [m[:3] for m in MONTHS])
        order = "".join(re.findall(r"[mdyYDFe]", (_named("D_FMT") or ["%m/%d/%Y"])[0]))
        self.month_first = order[:1] in ("m", "D") or not order
        self.known = {}
        for which, english in ((0, DAYS), (1, MONTHS)):
            for full, short in ((self.full[which], self.short[which]), (english, [n[:3] for n in english])):
                for n, name in enumerate(short):
                    self.known.setdefault(name.casefold(), []).append((which, "short", n))
                for n, name in enumerate(full):
                    self.known.setdefault(name.casefold(), []).append((which, "full", n))
        for name, (which, n) in ALSO.items():
            self.known.setdefault(name, []).append((which, "short", n))


_names = None


def names():
    global _names
    _names = _names or Names()
    return _names


def cased(word, mark):
    return (word.upper() if mark == "^" else word.lower() if mark == "-" else word[:1].upper() + word[1:]
            if mark in ("~", "2") else word)


# ------------------------------------------------------------------------------------------------ the form itself
def parts(form):
    """A form as [(code, text)]. Plain text has no code."""
    out = []

    def text(words):
        if words and out and not out[-1][0]:
            out[-1] = ("", out[-1][1] + words)
        elif words:
            out.append(("", words))
    form = re.sub(r"%[_0#]?([" + "".join(SPELLED) + "])", lambda m: SPELLED[m[1]], form)
    form = re.sub(r"%[_0#]([A-Za-z])", lambda m: ("%-" if m[0][1] == "_" and m[1] in "dmHI" else "%") + m[1], form)
    at = 0
    while at < len(form):
        if form.startswith("%%", at):
            text("%")
            at += 2
        elif match := CODE.match(form, at):
            out.append((match[1] + match[2], ""))
            at = match.end()
        else:
            text(form[at])
            at += 1
    return out


def written(some):
    return "".join("%" + code if code else text.replace("%", "%%") for code, text in some)


def kind(code):
    return KIND[code[-1]] if code else ""


def twelve(some):
    """True for a 12-hour clock, False for 24, None when it shows no hour."""
    hours = [code[-1] == "I" for code, _ in some if kind(code) == "hour"]
    return hours[0] if hours else None


def seconds(some):
    return any(kind(code) == "second" for code, _ in some)


# ------------------------------------------------------------------------------------------------ a pattern, typed
WORD = {"dddd": "~A", "ddd": "~a", "dd": "d", "d": "-d", "Do": "o", "EEEE": "~A", "EEE": "~a", "MMMM": "~B", "MMM": "~b",
        "MM": "m", "M": "-m", "yyyy": "Y", "yy": "y", "HH": "H", "H": "-H", "hh": "I", "h": "-I", "ss": "S", "s": "S",
        "AP": "p", "A": "p", "TT": "p", "ap": "P", "a": "P", "tt": "P"}
SPELLING = re.compile("Do|" + "|".join(rf"{c}{{1,{n}}}" for c, n in
                                       (("D", 4), ("d", 4), ("M", 4), ("m", 4), ("Y", 4), ("y", 4), ("H", 2), ("h", 2),
                                        ("S", 2), ("s", 2), ("E", 4))) + "|AP|ap|TT|tt|A|a")


def pattern(text):
    """"ddd DD MMM" as a form, or None when it is not one."""
    if CODE.search(text) or re.search(r"%[" + "".join(SPELLED) + "]", text):
        braces = re.fullmatch(r"\{:(.*)\}", text)
        return written(parts(braces[1] if braces else text))
    words = re.findall(r"'[^']*'|[^\W\d_]+", text)
    plain = [w for w in words if not w.startswith("'") and w != "T"]
    if re.search(r"\d", text) or not any(re.search(r"([DdMmYyHhSsE])\1", w) for w in plain):
        return None
    if not all(re.fullmatch(f"(?:{SPELLING.pattern})+", w) for w in plain):
        return None
    out, hour = [], False
    for bit in re.findall(r"'[^']*'|[^\W\d_]+|[\W\d_]", text):
        if bit.startswith("'") and len(bit) > 1:
            out.append(("", bit[1:-1] or "'"))
        elif not bit[0].isalpha() or bit == "T":
            out.append(("", bit))
        else:
            for word in SPELLING.findall(bit):
                letter = word[0]
                if letter in "mM" and len(word) < 3 and hour and not any(kind(c) == "minute" for c, _ in out):
                    code = "M"
                elif letter in "mM":
                    code = WORD["M" * len(word)]
                elif letter in "yY":
                    code = "Y" if len(word) > 2 else "y"
                elif letter in "SD" and word != "Do":
                    code = WORD[word.lower()]
                else:
                    code = WORD[word]
                hour = kind(code) == "hour" or hour and kind(code) != "minute"
                out.append((code, ""))
    if not any(kind(c) == "half" for c, _ in out):      # "hh:mm" with no AM or PM counts to 24
        out = [(c.replace("I", "H"), t) for c, t in out]
    return written(parts(written(out)))


# ------------------------------------------------------------------------------------------------ an example, typed
TOKEN = re.compile(r"(?P<dotted>[AaPp]\.\s?[Mm]\b\.?)|(?P<number>\d+)|(?P<word>[^\W\d_]+)|(?P<text>(?:[\W_])+)")
CASES = {"day": 31, "month": 12, "hour": 24, "minute": 59, "second": 60}


class Bit:
    def __init__(self, what, text):
        self.what, self.text, self.code, self.can, self.glued = what, text, None, [], False

    @property
    def value(self):
        return int(self.text)


def _case(word):
    return "^" if len(word) > 1 and word.isupper() else "-" if word.islower() else "~"


def _cut(bits):
    """Numbers written without a gap: 1037, 23122026, 231226."""
    out = []
    dated = any(b.code and kind(b.code) == "month" for b in bits)
    clock = any(b.text.startswith(":") for b in bits)
    for bit in bits:
        if bit.what != "number" or len(bit.text) not in (4, 6, 8):
            out.append(bit)
            continue
        t, first = bit.text, names().month_first
        def fits(*spans):
            return all(1 <= int(t[a:b]) <= most for (a, b), most in spans)
        cut = None
        if len(t) == 8:
            if t[:2] in ("19", "20") and fits(((4, 6), 12), ((6, 8), 31)):
                cut = ((0, 4, "Y"), (4, 6, "m"), (6, 8, "d"))
            elif t[4:6] in ("19", "20"):
                dmy, mdy = fits(((0, 2), 31), ((2, 4), 12)), fits(((0, 2), 12), ((2, 4), 31))
                if dmy or mdy:
                    cut = ((0, 2, "m"), (2, 4, "d"), (4, 8, "Y")) if mdy and (first or not dmy) else (
                        (0, 2, "d"), (2, 4, "m"), (4, 8, "Y"))
        elif len(t) == 6:
            dmy, mdy = fits(((0, 2), 31), ((2, 4), 12)), fits(((0, 2), 12), ((2, 4), 31))
            if dmy or mdy:
                cut = ((0, 2, "m"), (2, 4, "d"), (4, 6, "y")) if mdy and (first or not dmy) else (
                    (0, 2, "d"), (2, 4, "m"), (4, 6, "y"))
            elif fits(((2, 4), 12), ((4, 6), 31)):
                cut = ((0, 2, "y"), (2, 4, "m"), (4, 6, "d"))
        elif not clock and int(t[:2]) < 24 and int(t[2:]) < 60 and (t[:2] not in ("19", "20") or dated and any(
                b is not bit and b.what == "number" and len(b.text) == 4 for b in bits)):
            cut = ((0, 2, "H"), (2, 4, "M"))
        for a, b, code in cut or ((0, len(t), None),):
            piece = Bit("number", t[a:b])
            piece.code, piece.glued = code, cut is not None
            out.append(piece)
    return out


def _clock(bits):
    """Mark the hours, minutes and seconds. What stays is part of the date, or nothing."""
    month = any(b.code and kind(b.code) == "month" for b in bits)

    def number(i, most, two=False):
        return (0 <= i < len(bits) and bits[i].what == "number" and bits[i].code is None and bits[i].value <= most
                and len(bits[i].text) <= 2 and (not two or len(bits[i].text) == 2))

    def between(i, *marks):
        return 0 <= i < len(bits) and bits[i].what != "number" and bits[i].text.strip().lower() in marks

    def half(i):
        """An AM or PM right behind the number."""
        if i < len(bits) and bits[i].what == "text" and not bits[i].text.strip():
            i += 1
        return i < len(bits) and (bits[i].what == "dotted" or bits[i].what == "word" and (
            bits[i].text.lower() in ("am", "pm") or bits[i].text.lower() in ("a", "p") and bits[i - 1].what == "number"))
    for i, bit in enumerate(bits):
        if not number(i, 24):
            continue
        pair = number(i + 2, 59, True)
        colon = pair and (between(i + 1, ":", "h", "∶") or between(i + 1, "") and bits[i + 2].value > 24 and half(i + 3))
        dot = pair and between(i + 1, ".") and not (between(i + 3, ".") and i + 4 < len(bits) and bits[i + 4].what == "number") \
            and not (i > 1 and between(i - 1, ".") and bits[i - 2].what == "number") and (
                half(i + 3) or month or not (1 <= bit.value <= 31 and 1 <= bits[i + 2].value <= 12))
        if colon or dot:
            bit.code, bits[i + 2].code = "H", "M"
            if number(i + 4, 60, True) and between(i + 3, ":", ".", "∶"):
                bits[i + 4].code = "S"
        elif half(i + 1) or bit.value < 24 and i + 1 < len(bits) and bits[i + 1].text in ("h", "Uhr"):
            bit.code = "H"
    for i, bit in enumerate(bits):
        if any(b.code == "H" for b in bits) and half(i + 1) is False and bit.what == "dotted" or (
                bit.what in ("dotted", "word") and any(b.code == "H" for b in bits)):
            low = bit.text.lower()
            if bit.what == "dotted":
                bit.code = ".p" if bit.text[0].isupper() else ".P"
            elif low in ("am", "pm") and bit.code is None:
                bit.code = "p" if bit.text[0].isupper() else "P"
            elif low in ("a", "p") and i and bits[i - 1].code in ("H", "M", "S"):
                bit.code = "1p" if bit.text.isupper() else "1P"


def _dates(bits, picks, order):
    """The likeliest day, month and year among the numbers that are left."""
    left = [b for b in bits if b.what == "number" and b.code is None][:6]       # a date has three; every way is tried
    named = any(b.code and kind(b.code) == "month" for b in bits)
    taken = {kind(b.code) for b in bits if b.code}
    clock = "hour" in taken
    for bit in left:
        n, size = bit.value, len(bit.text)
        bit.can = [k for k, ok in (("day", 1 <= n <= 31 and size < 3), ("month", 1 <= n <= 12 and size < 3 and not named),
                                   ("year", size == 2 or size == 4 and 1900 <= n < 2200)) if ok and (k == "day" or k not in taken)]
        if not clock and size < 3:
            bit.can += [k for k, ok in (("hour", n < 24), ("minute", n < 60 and size == 2)) if ok]
        at = bits.index(bit)
        if at and size == 2 and bits[at - 1].text[-1:] in ("'", "’") and "year" not in taken:
            bit.can = list(dict.fromkeys(["year", *bit.can]))
        if at and re.search(r"(?i)\b(w|kw|week|wk)\W*$", "".join(b.text for b in bits[max(0, at - 2):at])) \
                and 1 <= n <= 53 and size < 3:
            bit.can = ["week"]
    joints = {bits[i].text.strip() for i in range(1, len(bits) - 1)
              if bits[i - 1] in left and bits[i + 1] in left and bits[i].what == "text"}
    american = names().month_first and "." not in joints
    likely = (["day", "year"] if named else ["month", "day", "year"] if american else ["day", "month", "year"])
    best, choice = None, []

    def score(plan):
        got = [k for k in plan if k]
        value = 10 * len([k for k in got if k in likely]) + 4 * len([k for k in got if k not in likely])
        if "year" in got and len(got) == 1 and len(left[plan.index("year")].text) == 2:
            value -= 5
        if "month" in got and "day" not in got:
            value -= 6
        if "year" in got and "month" in likely and "month" not in got and "day" in got:
            value -= 5                                  # "WED 12/11" is a month and a day before it is a day and a year
        if ("hour" in got) != ("minute" in got):
            value -= 8
        if "hour" in got and "minute" in got and plan.index("minute") != plan.index("hour") + 1:
            value -= 20
        dated = [k for k in got if k in likely]
        if dated == [k for k in likely if k in dated]:
            value += 2
        if dated[:1] == ["year"] and len(dated) == 3:
            four = len(left[plan.index("year")].text) == 4
            value += (9 if four else 1) if dated == ["year", "month", "day"] else 0
        if dated in (["day", "month", "year"], ["month", "day", "year"]):
            value += 1.5
        value -= 6 * plan.count("")
        if order and dated == [k for k in order if k in dated] and len(dated) > 1:
            value += 5
        for bit, k in zip(left, plan):
            if k == "year" and (len(bit.text) == 4 or bits[bits.index(bit) - 1].text[-1:] in ("'", "’")):
                value += 9
        return value

    def walk(plan):
        nonlocal best, choice
        if len(plan) == len(left):
            value = score(plan)
            if best is None or value > best:
                best, choice = value, list(plan)
            return
        bit = left[len(plan)]
        want = picks.get(bits.index(bit), ())
        for k in [k for k in want if k in KIND.values()] or ([""] if "text" in want else bit.can + [""]):
            if not k or k not in plan:
                walk(plan + [k])
    walk([])
    for bit, k in zip(left, choice):
        bit.code = {"day": "d", "month": "m", "year": "Y" if len(bit.text) == 4 else "y", "hour": "H", "minute": "M",
                    "second": "S", "week": "V", "": ""}[k]


def _zeros(bits, picks):
    """12 does not say whether 5 should be 05. Anything else in the example that does, decides; else the custom."""
    for some in (("d", "m"), ("H", "I")):
        mine = [b for b in bits if b.what == "number" and b.code in some]
        if not mine:
            continue
        if any(b.glued or b.text.startswith("0") for b in mine):
            zero = True
        elif any(len(b.text) == 1 for b in mine):
            zero = False
        elif some[0] == "H":
            zero = mine[0].code == "H"                  # 09:05, but 9:05 PM
        else:
            at = [bits.index(b) for b in mine]
            joints = "".join(bits[i].text for i in range(at[0], at[-1]) if bits[i].what == "text").strip()
            zero = "m" in [b.code for b in mine] and joints[:1] in ("-", ".")   # 2026-12-05 and 05.12., but 12/5
        for b in mine:
            wanted = picks.get(bits.index(b), ())
            b.code = ("" if zero or b.code in ("Y", "y") else "-") + b.code
            if "zero" in wanted:
                b.code = b.code.lstrip("-")
            elif "bare" in wanted:
                b.code = "-" + b.code.lstrip("-")


def example(text, picks=None, hint=""):
    """[Bit] for an example. `picks` is what somebody chose for a part, by its place: {0: ["month", "zero"]}.
    `hint` is the form it was before."""
    picks = {int(k): v for k, v in (picks or {}).items()}
    bits = [Bit(m.lastgroup, m[0]) for m in TOKEN.finditer(text)]
    was = parts(hint)
    named = [False, False]
    for i, bit in enumerate(bits):
        if bit.what != "word":
            continue
        low = bit.text.casefold()
        found = names().known.get(low, [])
        if len({w for w, *_ in found}) > 1:             # "mar" is a month here and a Tuesday there
            found = [f for f in found if not named[f[0]]] or found
        if found:
            which, size, n = found[0]
            both = {s for w, s, _ in found if w == which} == {"short", "full"}
            if both:                                    # May: as long as the other name, or as the year
                other = next((b.code for b in bits if b.code and b.code[-1:] in ("A", "B", "a", "b")), "")
                later = [f for b in bits[i + 1:] if b.what == "word" for f in names().known.get(b.text.casefold(), [])]
                size = "full" if other[-1:] in ("A", "B") or not other and (
                    any(f[1] == "full" and not f[0] for f in later) or not later and re.search(r"\d{4}", text)) else "short"
            named[which] = True
            letter = ("a", "b")[which]
            bit.code = _case(bit.text) + (letter.upper() if size == "full" else letter)
        elif low in SUFFIX and i and bits[i - 1].what == "number" and bits[i - 1].value <= 31:
            bits[i - 1].text += bit.text
            bits[i - 1].what, bits[i - 1].code = "word", ("^" if bit.text.isupper() else "") + "o"
            bit.text, bit.what, bit.code = "", "text", ""
    if not named[0] and any(b.what == "number" for b in bits):
        for bit in bits:                                # Mo Tu We
            if bit.what == "word" and bit.code is None and len(bit.text) == 2 and bit.text[0].isupper() \
                    and bit.text.casefold() in {d[:2].casefold() for d in (*DAYS, *names().short[0])}:
                bit.code = "^2a" if bit.text.isupper() else "2a"
                break
    bits = _cut(bits)
    _clock(bits)
    _dates(bits, picks, [kind(c) for c, _ in was if kind(c) in ("day", "month", "year")])
    hours = [b for b in bits if b.code == "H"]
    half = any(b.code and kind(b.code) == "half" for b in bits)
    for bit in hours:
        i = bits.index(bit)
        clear = bit.value > 12 or bit.value == 0 or bit.text.startswith("0")
        want = picks.get(i, ())
        if "12" in want or "24" not in want and bit.value <= 12 and (half or not clear and twelve(was)):
            bit.code = "I"
    _zeros(bits, picks)
    for i, bit in enumerate(bits):
        want = picks.get(i, ())
        if "text" in want:
            bit.code = ""
        elif bit.what == "word" and bit.code and bit.code[-1] in "aAbB":
            letter = "a" if "weekday" in want else "b" if "month" in want else bit.code[-1]
            if "short" in want or "full" in want:
                bit.code = bit.code[:-1].replace("2", "~") + (letter.upper() if "full" in want else letter.lower())
            else:
                bit.code = bit.code[:-1] + letter
        if bit.code in ("p", "P", ".p", ".P", "1p", "1P") and not any(kind(b.code) == "hour" for b in bits if b.code):
            bit.code = ""
    return bits


def read(text, hint=""):
    """The form somebody means, from an example, a pattern or a form."""
    text = re.sub(r"\s", " ", str(text)).strip()
    if not text:
        raise ValueError("Type the clock the way you want to see it.")
    form = pattern(text)
    if form is None:
        form = written(parts(written([(b.code or "", "" if b.code else b.text) for b in example(text, hint=hint)])))
    if len(form) > LONGEST:
        raise ValueError("That’s too long for the bar.")
    if not any(code for code, _ in parts(form)):
        raise ValueError("Give it a time or a date, like WED DEC 12 3:45 PM.")
    return form


# ------------------------------------------------------------------------------------------------ written out
def tokens(some):
    """What the bar writes, in order. 'text  |  a|Sun|Mon…  |  b|Jan|Feb…  |  p|AM|PM  |  o|th|st|nd|rd  |  a code."""
    out = []
    for code, text in some:
        mark, letter = code[:-1], code[-1:]
        if not code:
            out.append("'" + text)
        elif letter in "aA" or letter in "bB":
            which = 0 if letter in "aA" else 1
            table = (names().full if letter in "AB" else names().short)[which]
            if "2" in mark:
                table = [cased(name[:2], "~") for name in table]
                mark = mark.replace("2", "")
            out.append("|".join([letter.lower(), *(cased(name, mark) for name in table)]))
        elif letter in "pP":
            am, pm = {"": ("AM", "PM"), ".": ("A.M.", "P.M."), "1": ("A", "P"), "^": ("AM", "PM")}.get(mark, ("AM", "PM"))
            out.append("|".join(["p", am, pm] if letter == "p" else ["p", am.lower(), pm.lower()]))
        elif letter == "o":
            out.append("|".join(["o", *(s.upper() if mark == "^" else s for s in SUFFIX)]))
        else:
            out.append(mark + letter)
    return out


def show(some, at=None):
    """The same words the bar shows at that moment."""
    at = at or datetime.now()
    out = []
    for token in tokens(some):
        what, *words = token.split("|") if token[0] != "'" else ("'", token[1:])
        if what == "'":
            out.append(words[0])
        elif what == "a":
            out.append(words[at.isoweekday() % 7])
        elif what == "b":
            out.append(words[at.month - 1])
        elif what == "p":
            out.append(words[at.hour >= 12])
        elif what == "o":
            out.append(str(at.day) + words[at.day % 10 if at.day % 10 < 4 and at.day // 10 != 1 else 0])
        else:
            words = time.strftime("%" + what[-1], at.timetuple())
            out.append(words.lstrip("0") or "0" if what[0] == "-" else words)
    return "".join(out)


# ------------------------------------------------------------------------------------------------ small changes to one
def with_hours(some, twelve_hour):
    """The same clock, counting 12 or 24 hours."""
    out = []
    for code, text in some:
        if kind(code) == "hour":
            code = "-I" if twelve_hour else "H"
        out.append((code, text))
    if not twelve_hour:
        return tidy([("" if kind(c) == "half" else c, t) for c, t in out])
    if any(kind(c) == "half" for c, _ in out):
        return out
    last = max((i for i, (c, _) in enumerate(out) if kind(c) in TIME), default=None)
    return out if last is None else out[:last + 1] + [("", " "), ("p", "")] + out[last + 1:]


def tidy(some):
    """Close the gaps where something was taken out: no doubled separators, none at the ends."""
    out = []
    for code, text in some:
        if not code and not text:
            continue
        if not code and out and not out[-1][0]:
            left, right = out[-1][1], text
            blank = not left.strip() or not right.strip()
            keep = left + right if any(c.isalnum() for c in left + right) else (
                (right if right.strip() or left.strip() == ":" else left) if blank else right)
            out[-1] = ("", re.sub(r"\s{3,}", "  ", keep))
        else:
            out.append((code, text))
    while out and not out[0][0] and not any(c.isalnum() for c in out[0][1]):
        out.pop(0)
    while out and not out[-1][0] and not any(c.isalnum() for c in out[-1][1]):
        out.pop()
    if out and not out[0][0]:
        out[0] = ("", out[0][1].lstrip(" ,/-·|"))
    if out and not out[-1][0]:
        out[-1] = ("", out[-1][1].rstrip(" ,/-·|"))
    return out


def without(some, *kinds):
    """The clock without some of its parts, and without the marks that held them."""
    return tidy([("", "") if kind(c) in kinds else (c, t) for c, t in some])


def with_date(some, show):
    """The same clock with a date, or only the time."""
    if not show:
        return without(some, "weekday", "day", "month", "year", "week", "other") or some
    if any(kind(code) in ("weekday", "day", "month") for code, _ in some):
        return some
    return parts("%~a %-d %~b  ") + some


def weekday_first(some):
    """The same clock with the weekday in front. One that had none gets it."""
    day = next((p for p in some if kind(p[0]) == "weekday"), ("~a", ""))
    return [day, ("", " ")] + without(some, "weekday")


def split(some):
    """(time, AM or PM, the rest) for the clock on two lines."""
    top = [i for i, (c, _) in enumerate(some) if kind(c) in ("hour", "minute", "second")]
    if not top:
        return [], [], tidy(some)
    clock = some[top[0]:top[-1] + 1]
    half = [p for p in some if kind(p[0]) == "half"][:1]
    rest = [("", "") if kind(c) in TIME or top[0] < i < top[-1] else (c, t) for i, (c, t) in enumerate(some)]
    return [p for p in clock if kind(p[0]) != "half"], half, tidy(rest)


# ------------------------------------------------------------------------------------------------ room on the bar
def wide(text, mono=False):
    """About how wide some text is, in font sizes. A little generous, so a guess never ends up cut off."""
    if mono:
        return .61 * len(text)
    return sum(.6 if c.isdigit() else .95 if c in "MWmw@%" else .3 if c in " .,:;'·|/-ijlI()" else 1. if ord(c) > 0x2e00
               else .7 if c.isupper() else .57 for c in text)


def width(some, mono=False):
    """How wide the clock gets at its widest: the longest day, the longest month."""
    total = 0
    for token in tokens(some):
        what, *words = token.split("|") if token[0] != "'" else ("'", token[1:])
        total += max((wide(w, mono) for w in words), default=wide("0000" if what == "Y" else "00", mono))
        total += wide("00", mono) if what == "o" else 0
    return total


def fit(some, room, least=1., mono=False):
    """(the clock, its size) for a place `room` font sizes wide. Names are written short first, then the letters get
    smaller, down to `least`. What still can't fit leaves one by one, and the time never does."""
    def size():
        return min(1., room / max(width(some, mono), .1))
    dated = {kind(c) for c, _ in some}
    for old, new in (("A", "a"), ("B", "b"), ("o", "-d"), ("Y", "y")):
        if size() >= 1:
            break
        if new != "y" or any(c[-1:] == "m" for c, _ in some):       # 23.12.26 reads as a date, "Dec 23, 26" doesn't
            some = [(new if c[-1:] == "o" == old else c[:-1] + new if c[-1:] == old else c, t) for c, t in some]
    for gone in ("year", "", "other", "weekday", "second", ("month", "day")):
        if size() >= least or not dated & set(TIME) and len({kind(c) for c, _ in some if c}) < 2:
            break
        some = (without(some, *([gone] if type(gone) is str else gone)) if gone else       # the words, and the week they name
                without([(c, t) if c or not any(ch.isalpha() for ch in t) else ("", " ") for c, t in some], "week")) or some
    return some, max(least, round(size(), 2))


# ------------------------------------------------------------------------------------------------ for Toggles
MEANS = {"day": "Day", "month": "Month", "year": "Year", "hour": "Hour", "minute": "Minutes", "second": "Seconds",
         "week": "Week", "weekday": "Weekday"}


READY = ("%H:%M", "%-I:%M %p", "%^a %^b %-d %-I:%M %p", "%~a %-d %~b  %H:%M", "%~A, %~B %o", "%Y-%m-%d %H:%M:%S")


def lines(some, style, known=()):
    """The clock as the page draws it: [the time, AM or PM, the rest] on two lines, or all of it on one. `known` holds
    each part with what else it could mean, in the order it was typed."""
    left = [dict(part) for part in known if part["part"]]

    def drawn(part):
        if not part[0]:
            return {"token": tokens([part])[0], "part": "", "options": []}
        for i, was in enumerate(left):
            if was["token"] == tokens([part])[0]:
                return left.pop(i)
        return {"token": tokens([part])[0], "part": kind(part[0]), "options": []}
    return [[drawn(p) for p in line] for line in (split(some) if style == "two-lines" else (some, [], []))]


def shortened(some, style, rooms):
    """What the smaller screens show instead, as [screen, tokens]. `rooms` comes from gen-noctalia.py --clock."""
    out = []
    for screen, room, least, mono in rooms:
        top, half, rest = split(some) if style == "two-lines" else ([], [], some)
        less = fit(rest, room, least, mono)[0]
        if less != rest:
            out.append([screen, tokens(top + [("", " ")] * bool(top) + half + [("", " ")] * bool(half) + less)])
    return out


def explain(text, picks=None, hint="", style="", rooms=()):
    """Everything the page needs while somebody types: the form, and each part with what else it could mean."""
    text = re.sub(r"\s", " ", text).strip()
    form = pattern(text)
    if form is not None:
        return {"form": read(form), "lines": lines(parts(form), style), "less": shortened(parts(form), style, rooms)}
    bits = example(text, picks, hint)
    form = written([(b.code or "", "" if b.code else b.text) for b in bits])
    read(form)
    half = any(kind(b.code or "") == "half" for b in bits)
    out = []
    for i, bit in enumerate(bits):
        code = bit.code or ""
        options = []

        def offer(pick, label, now):
            options.append({"pick": pick, "label": label, "token": tokens([(now, "" if now else bit.text)])[0],
                            "on": now == code})
        if bit.what == "number":
            here = kind(code)
            for k in bit.can:
                mine = code if k == here else {"day": "-d", "month": "-m", "year": "Y" if len(bit.text) == 4 else "y",
                                               "hour": "-H", "minute": "M", "week": "V"}[k]
                offer(k, MEANS[k], mine)
            if here == "hour" and 1 <= bit.value <= 12 and not half:
                offer("12", "12-hour", code if code[-1] == "I" else "-I")
                offer("24", "24-hour", code if code[-1] == "H" else "H")
            if here in ("day", "month", "hour") and code:
                bare = code.startswith("-")
                offer("zero" if bare else "bare", "Leading zero" if bare else "No leading zero", code.lstrip("-") if bare else "-" + code)
            if bit.can:
                offer("text", "Just “" + bit.text + "”", "")
        elif bit.what == "word" and code[-1:] in tuple("aAbB") and code:
            found = {w for w, *_ in names().known.get(bit.text.casefold(), [])}
            if len(found) > 1:
                mark, size = code[:-1], code[-1].isupper()
                for which, k, letter in ((0, "weekday", "a"), (1, "month", "b")):
                    offer(k, MEANS[k], mark + (letter.upper() if size else letter))
            else:
                mark, letter = code[:-1].replace("2", "~"), code[-1]
                offer("short", "Short", code if letter in "ab" else mark + letter.lower())
                offer("full", "Full", mark + letter.upper())
        if bit.text or code:
            out.append({"token": tokens([(code, "" if code else bit.text)])[0], "part": kind(code), "at": i,
                        "options": options if len(options) > 1 else []})
    return {"form": form, "lines": lines(parts(form), style, out) if style == "two-lines" else [out, [], []],
            "less": shortened(parts(form), style, rooms)}


def main(args):
    try:
        reply = explain(args[0], json.loads(args[1]) if len(args) > 1 else None, *args[2:4],
                        *([json.loads(args[4])] if len(args) > 4 else []))
    except ValueError as error:
        print(json.dumps({"error": str(error)}))
        return 0
    print(json.dumps(reply, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
