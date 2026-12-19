#!/usr/bin/env python3
"""bro afterglow: the one command behind every Afterglow sentence.

Each subcommand sends one `noctalia msg afterglow-...` verb to the shell (DESIGN section 6), then prints the
`text` sentence of the status JSON the shell returns, plus one next step where it helps. The shell does the
work; nothing here touches the screen. A place for sunset times is written only to the shell's own
[nightlight] place/latitude/longitude keys, never to [location] (that would arm the weather service).
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
PLACES = os.path.join(HERE, "..", "data", "places.tsv")
SUBCOMMANDS = ["on", "off", "always", "pause", "resume", "warmth", "softness", "every", "schedule", "times", "place",
               "status", "why"]
USAGE = 64      # a sentence we could not read
UNAVAILABLE = 69  # the shell did not answer
SOFTNESS_STEP = 20


class Stop(Exception):
    """Print the message to stderr and exit with `code`."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


# ----------------------------------------------------------------------------------------------- talking to the shell
def noctalia_bin():
    """HYPRBRO_NOCTALIA wins. A sandbox (HYPRBRO_NO_LIVE=1) never reaches a real shell by accident."""
    exe = os.environ.get("HYPRBRO_NOCTALIA")
    if exe:
        return exe
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return None
    return shutil.which("noctalia")


def msg(*args, timeout=6.0):
    """Run `noctalia msg ARGS`. Returns (ok, stdout, stderr)."""
    exe = noctalia_bin()
    if not exe:
        return False, "", "no shell"
    try:
        r = subprocess.run([exe, "msg", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, "", str(e)
    return r.returncode == 0, r.stdout, r.stderr


def no_answer(stderr):
    low = stderr.lower()
    if any(w in low for w in ("unknown", "unrecognized", "no such", "invalid command", "not a command")):
        return Stop("This session can’t use Afterglow. Save your work, sign out and sign back in.",
                    UNAVAILABLE)
    return Stop("The desktop shell is not answering, so Afterglow cannot change the screen. Log out and back in, "
                "then try again.", UNAVAILABLE)


def verb(name, *args):
    """Send the action once. A new display may still be answering the shell."""
    st = request(name, *args)
    for delay in (0.02, 0.05, 0.1, 0.2):
        if not st.get("pending"):
            return st
        time.sleep(delay)
        st = request("afterglow-status")
    if st.get("pending"):
        raise Stop("The display hasn't answered yet. Try bro afterglow status in a moment.", UNAVAILABLE)
    return st


def request(name, *args):
    ok, out, err = msg(name, *args)
    if not ok:
        raise no_answer(err or out)
    try:
        st = json.loads(out)
    except ValueError:
        st = None
    if not isinstance(st, dict) or "state" not in st:
        raise no_answer(out + err)
    if st.get("error"):
        raise Stop(st["error"], USAGE)
    return st


# ----------------------------------------------------------------------------------------------- words and numbers
def sentence(text):
    text = (text or "").strip()
    return text if not text or text[-1] in ".!?" else text + "."


def percent(words):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:%|percent)?", " ".join(words).strip().lower())
    if not m or float(m.group(1)) > 100:
        raise Stop("Say a number from 0 to 100, like: bro set afterglow to 40 percent.", USAGE)
    return str(round(float(m.group(1))))


def minutes(words):
    """30, 30m, 90s, 1h, 1.5h, an hour -> whole minutes (at least 1)."""
    t = " ".join(words).strip().lower()
    t = re.sub(r"^(for\s+)?(an?|one)\s+", "1 ", t)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hours?|m|min|mins|minutes?|s|secs?|seconds?)?", t)
    if not m:
        raise Stop("Say how long, like: bro pause afterglow for an hour.", USAGE)
    n, unit = float(m.group(1)), (m.group(2) or "m")[0]
    return str(max(1, round(n * {"h": 60, "m": 1, "s": 1 / 60}[unit])))


def parse_time(text, slot="evening"):
    """'9pm', '9 pm', '9:30pm', '21:00', '9', '7am', 'noon', 'midnight' -> 'HH:MM'.
    A bare hour below 12 in the evening slot means the evening (9 is 21:00); in the morning slot it is as said."""
    t = text.strip().lower().replace(".", "")
    if t in ("noon", "midday"):
        return "12:00"
    if t == "midnight":
        return "00:00"
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?\s*(am|pm|a|p)?", t)
    if not m:
        raise Stop(f"I could not read \"{text}\" as a time. Try something like 9pm or 7:30am.", USAGE)
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if mi > 59 or h > 24 or (ap and not 1 <= h <= 12):
        raise Stop(f"\"{text}\" is not a time of day. Try something like 9pm or 7:30am.", USAGE)
    if ap:
        h = h % 12 + (12 if ap[0] == "p" else 0)
    elif slot == "evening" and 1 <= h <= 11:
        h += 12
    return f"{h % 24:02d}:{mi:02d}"


def split_times(words):
    """['from','9pm','to','7am'] / ['9pm','7am'] / ['9pm to 7am'] -> two time words."""
    toks = [w for w in " ".join(words).replace(",", " ").split() if w.lower() not in ("from", "to", "and", "until", "till", "at")]
    # "9 pm 7 am": glue a lone am/pm back onto its number
    out = []
    for w in toks:
        if out and w.lower() in ("am", "pm") and out[-1].isdigit():
            out[-1] += w
        else:
            out.append(w)
    # the sentence layer turns 21:00 into "21 00": put the colon back when each time came in two pieces
    if len(out) == 4 and all(re.fullmatch(r"\d{2}(am|pm)?", out[i], re.I) for i in (1, 3)) and out[0].isdigit() \
            and out[2].isdigit():
        out = [f"{out[0]}:{out[1]}", f"{out[2]}:{out[3]}"]
    if len(out) != 2:
        raise Stop("Say both times, like: bro afterglow from 9pm to 7am.", USAGE)
    return out


# ----------------------------------------------------------------------------------------------- places
ALIASES = {"usa": "united states", "us": "united states", "america": "united states", "uk": "united kingdom",
           "england": "united kingdom", "scotland": "united kingdom", "wales": "united kingdom"}


def fold(s):
    """Lower case, no accents, punctuation as spaces: 'São  Paulo' -> 'sao paulo'."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold().replace("ß", "ss")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def load_places(path=PLACES):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) == 5:
                rows.append({"name": p[0], "country": p[1], "region": p[2], "lat": float(p[3]), "lon": float(p[4])})
    return rows


def label(r, with_region=True):
    return ", ".join(x for x in (r["name"], r["region"] if with_region else "", r["country"]) if x)


def lookup(query, rows):
    """-> ('ok', row) | ('ambiguous', [rows]) | ('none', []). 'portland oregon', 'cordoba, spain', 'Sao Paulo'."""
    words = fold(query).split()
    for k in range(len(words), 0, -1):
        name, qual = " ".join(words[:k]), " ".join(words[k:])
        qual = ALIASES.get(qual, qual)
        hits = []
        for r in rows:
            n = fold(r["name"])
            if name not in (n, n.removesuffix(" city")):
                continue
            if not qual or qual in (fold(r["region"]), fold(r["country"])):
                hits.append(r)
        if len(hits) == 1:
            return "ok", hits[0]
        if hits:
            return "ambiguous", hits
    return "none", []


def pick_place(words):
    """Words after `place` -> (label, lat, lon)."""
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", " ".join(words))
    if len(nums) == 2 and re.fullmatch(r"[\s\d.,+\-nsewNSEW°]+", " ".join(words)):
        lat, lon = float(nums[0]), float(nums[1])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise Stop("Latitude runs from -90 to 90 and longitude from -180 to 180.", USAGE)
        return "", lat, lon
    query = " ".join(words).strip()
    if not query:
        raise Stop("Say a city, like: bro afterglow at sunset in lisbon.", USAGE)
    try:
        rows = load_places()
    except OSError:
        raise Stop("The list of cities is missing from this install. Say the latitude and longitude instead, like: "
                   "bro afterglow at sunset at 38.7 -9.1.")
    kind, found = lookup(query, rows)
    if kind == "ok":
        return label(found), found["lat"], found["lon"]
    if kind == "ambiguous":
        shown = "; ".join(label(r) for r in found[:8])
        more = f" and {len(found) - 8} more" if len(found) > 8 else ""
        first = found[0]
        raise Stop(f"More than one place is called {query}: {shown}{more}. Add the country, like: bro afterglow at "
                   f"sunset in {fold(first['name'])} {fold(first['country'])}.")
    raise Stop(f"I do not have a city called \"{query}\" in the offline list. Try a bigger city nearby, or say the "
               "latitude and longitude, like: bro afterglow at sunset at 38.7 -9.1.")


# ----------------------------------------------------------------------------------------------- what to say
def clock(epoch):
    t = datetime.datetime.fromtimestamp(epoch)
    h = t.hour % 12 or 12
    return f"{h}{t.strftime(':%M') if t.minute else ''} {'am' if t.hour < 12 else 'pm'}"


def hhmm(text):
    """'21:00' -> '9 pm', '07:30' -> '7:30 am'."""
    try:
        h, m = (int(x) for x in text.split(":"))
    except ValueError:
        return text
    return f"{h % 12 or 12}{f':{m:02d}' if m else ''} {'am' if h < 12 else 'pm'}"


def next_step(name, st):
    state = st.get("state")
    cooler = "Say bro less afterglow to make it cooler."
    if state == "no_place":
        return "Say your city, like: bro afterglow at sunset in lisbon."
    if state == "refused":
        return "If another app changes screen colors, close it. Afterglow retries once a minute."
    if state == "unsupported":
        return "Log out and back in to the BrOS desktop, then say bro afterglow on."
    if state == "warming" and name in ("on", "always", "warmth", "softness", "resume"):
        return cooler
    if name == "off":
        return "Say bro afterglow on to bring it back."
    if name == "pause":
        return "Say bro afterglow on to end the pause early."
    if state in ("waiting", "off", "paused") and name in ("warmth", "softness", "times", "every", "schedule"):
        return "Say bro afterglow on to see it now."
    if name == "on" and state == "held":
        return "Ride another deck to get it back."
    return ""


def place_label(st):
    place = st.get("place")
    if isinstance(place, dict):
        if place.get("source") == "network":
            return "your network location"
        if place.get("source") == "saved":
            return "your saved location"
        if place.get("source") == "settings" and not place.get("name"):
            return "the coordinates you chose"
        return place.get("name") or ""
    return place if isinstance(place, str) else ""


def settings_line(st):
    bits = []
    if isinstance(st.get("warmth"), (int, float)):
        k = f" ({round(st['kelvin'])} K)" if isinstance(st.get("kelvin"), (int, float)) else ""
        bits.append(f"warmth {round(st['warmth'])} percent{k}")
    if "softness_matched" in st:
        s = "follows warmth" if st["softness_matched"] else f"{round(st.get('softness', 0))} percent"
        bits.append(f"softness {s}")
    if st.get("every_evening"):
        if st.get("schedule") == "sun":
            where = place_label(st)
            bits.append("every evening from sunset" + (f" in {where}" if where else ""))
        elif st.get("evening") and st.get("morning"):
            bits.append(f"every evening {hhmm(st['evening'])} to {hhmm(st['morning'])}")
    else:
        bits.append("not scheduled")
    return "Settings: " + ", ".join(bits) + "." if bits else ""


def why_text(st):
    text = sentence(st.get("text"))
    if st.get("state") == "warming":
        w = st.get("warmth")
        how = f"on at {round(w)} percent" if isinstance(w, (int, float)) else "on"
        nxt = st.get("next_change") or 0
        until = f" until {clock(nxt)}" if nxt > datetime.datetime.now().timestamp() else " until you turn it off"
        return f"Your screen is warm because Afterglow is {how}{until}. Say bro afterglow off to turn it off now."
    out = f"Afterglow is not what is coloring your screen. {text}"
    if st.get("state") in ("off", "waiting", "paused"):
        out += " If it still looks tinted, another program or your display's own night mode is doing it."
    return out


# ----------------------------------------------------------------------------------------------- the subcommands
def run(argv):
    """Returns (lines to print, exit code)."""
    if not argv:
        argv = ["status"]
    name, args = argv[0].lower(), argv[1:]
    low = [a.lower() for a in args]
    pre = []  # lines printed before the shell's sentence

    if name in ("-h", "--help", "help"):
        return ["bro afterglow on|off|pause|resume|status|why   bro more afterglow, bro less afterglow   "
                "bro set afterglow to 40 percent   bro afterglow at sunset in lisbon   bro afterglow from 9pm to 7am"], 0
    if name == "on":
        st = verb("afterglow-on", *([minutes(args)] if args else []))
    elif name == "off":
        st = verb("afterglow-off")
    elif name == "always":
        if low not in ([], ["on"]):
            raise Stop("Say bro afterglow always on.", USAGE)
        st = verb("afterglow-always-on")
    elif name == "pause":
        st = verb("afterglow-pause", minutes(args) if args else "60")
    elif name == "resume":
        st = verb("afterglow-resume")
    elif name == "warmth":
        phrase = " ".join(low)
        if phrase in ("more", "warmer"):
            value = "+10"
        elif phrase in ("less", "cooler"):
            value = "-10"
        elif phrase in ("max", "all the way", "all", "full"):
            value = "100"
        else:
            value = percent(args)
        st = verb("afterglow-warmth", value)
    elif name == "softness":
        phrase = " ".join(low)
        if phrase in ("matched", "match", "auto", "follow warmth"):
            st = verb("afterglow-softness", "matched")
        elif phrase in ("softer", "more", "less soft", "lessoft", "harder", "less"):
            now = verb("afterglow-status")
            base = round(now.get("softness", 50))
            step = SOFTNESS_STEP if phrase in ("softer", "more") else -SOFTNESS_STEP
            st = verb("afterglow-softness", str(max(0, min(100, base + step))))
        else:
            st = verb("afterglow-softness", percent(args))
    elif name == "every":
        rest = [a for a in low if a != "evening"]
        if rest not in ([], ["on"], ["off"]):
            raise Stop("Say bro afterglow every evening, or bro afterglow every evening off.", USAGE)
        st = verb("afterglow-every-evening", rest[0] if rest else "on")
    elif name == "schedule":
        if low not in (["evening"], ["sun"]):
            raise Stop("Say bro afterglow at sunset, or set times like: bro afterglow from 9pm to 7am.", USAGE)
        st = verb("afterglow-schedule", low[0])
    elif name == "times":
        first, second = split_times(args)
        evening, morning = parse_time(first, "evening"), parse_time(second, "morning")
        st = verb("afterglow-times", evening, morning)
        pre.append(f"Afterglow now uses {hhmm(evening)} to {hhmm(morning)} for evening hours.")
    elif name == "place":
        if not args:
            now = verb("afterglow-status")
            where = place_label(now)
            return ([f"Afterglow uses sunset times for {where}." if where else
                     "Choose a city for Afterglow. Try bro afterglow place Lisbon."], 0)
        where, lat, lon = pick_place(args)
        place = {"name": where, "latitude": round(lat, 4), "longitude": round(lon, 4)}
        st = verb("afterglow-place", json.dumps(place, ensure_ascii=False, separators=(",", ":")))
        pre.append(f"Afterglow now uses sunset times for {where or 'the coordinates you chose'}.")
    elif name == "status":
        st = verb("afterglow-status")
        lines = [sentence(st.get("text"))]
        if settings_line(st):
            lines.append(settings_line(st))
        return lines, 0
    elif name == "why":
        return [why_text(verb("afterglow-status"))], 0
    else:
        raise Stop(f"I do not know bro afterglow {name}. Try: bro afterglow on, off, pause, status, or why.", USAGE)

    if name in ("place", "times") and st.get("state") == "off" and not st.get("every_evening"):
        return pre + ["Say bro afterglow every evening to turn on the schedule."], 0
    lines = pre + [sentence(st.get("text"))]
    step = next_step(name, st)
    if step:
        lines.append(step)
    state = st.get("state")
    bad = state in ("unsupported", "refused") and name not in ("off", "pause", "resume")
    bad = bad or (state == "held" and name in ("on", "always"))
    return lines, 1 if bad else 0


def main(argv):
    try:
        lines, code = run(argv)
    except Stop as e:
        print(str(e), file=sys.stderr)
        return e.code
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
