"""Only a final microphone transcript may request an action. Card text is output only."""
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path
import re

import voice_setting

# Only the speech path uses these spellings. Never apply them to a message body,
# confirmation or arbitrary typed text.
HEARD_BRO = r"h(?:ey|ay|a)[bp]ro|hay bro"  # how the speech models write "Hey Bro" when they miss it
LEAD = re.compile(r"^(?:(?:hey[, ]+bro|" + HEARD_BRO + r"|um+|uh+|okay|ok|well|please|so|er)\b[,.! ?]*)+", re.I)
SPELLINGS = (
    (r"discs?", "disk"), (r"fillin['’]?", "filling"), (r"whats", "what's"),
    (r"can[ ]?t", "can't"), (r"dont", "don't"), (r"wont", "won't"),
    (r"isnt", "isn't"), (r"didnt", "didn't"), (r"doesnt", "doesn't"),
    (r"(?:t|tee|tea)[ -]?(?:three|3)", "T3"), (r"wi[ -]?fi|why fi", "Wi-Fi"),
    (r"blue tooth", "Bluetooth"), (r"back pack", "Backpack"), (r"dis cord", "Discord"),
    (r"br[ .-]?o[ .-]?s|bro os", "BrOS"), (r"top shelf", "Top Shelf"),
    (r"c[ .]?p[ .]?u", "CPU"), (r"g[ .]?p[ .]?u", "GPU"), (r"u[ .]?s[ .]?b", "USB"),
    (r"full screen", "fullscreen"), (r"screen shot", "screenshot"),
    (r"touch pad", "touchpad"), (r"work space", "workspace"), (r"wall paper", "wallpaper"),
    (r"player 1", "player one"), (r"these 2 apps", "these two apps"),
    (r"bross", "BrOS"), (r"120 hertz", "120 Hz"),
    (HEARD_BRO, "Hey Bro"), (r"vapou?r[ -]wave", "Vaporwave"), (r"per[ -]cent", "percent"),
    (r"one hundred (?:and )?twenty hertz", "120 Hz"), (r"(?:two|2)[ -]hour", "two-hour"),
)
UNITS = re.compile(r"\b([a-z]+)(?:[ -]([a-z]+))? (?=minutes?\b|hours?\b|percent\b|pixels?\b|seconds?\b)", re.I)
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
NUMBERS = {word: i for i, word in enumerate(ONES)}
for i, word in enumerate(TENS, 2):
    NUMBERS[word] = i * 10
    NUMBERS.update({word + " " + unit: i * 10 + j for j, unit in enumerate(ONES[1:10], 1)})


def normalize(text):
    text = re.sub(r"\s*,?\s*\b(?:um+|uh+)\b,?\s*", " ", text, flags=re.I).strip()
    text = re.sub(r",? please$", "", text, flags=re.I)
    text = re.sub(r"\b(desk|desktop|work|temporary|my|this) set up\b", r"\1 setup", text, flags=re.I)
    for pattern, replacement in SPELLINGS:
        text = re.sub(r"\b(?:" + pattern + r")\b", replacement, text, flags=re.I)

    if re.search(r"\bT3\b", text, re.I):
        text = re.sub(r"\b(?:out[ -]?loud|allowed)\b", "aloud", text, flags=re.I)
    text = re.sub(r"\bfiling (my|the) disk\b", r"filling \1 disk", text, flags=re.I)
    text = re.sub(r"\bbatteri\b", "battery", text, flags=re.I)

    def number(match):
        words = match[0].lower().strip().replace("-", " ")
        if words in NUMBERS:
            return str(NUMBERS[words]) + " "
        if match[2] and match[2].lower() in NUMBERS:
            return match[1] + " " + str(NUMBERS[match[2].lower()]) + " "
        return match[0]

    text = UNITS.sub(number, text)
    return re.sub(r"(?<= to | at )([a-z]+(?:[ -][a-z]+)?)$",  # "set the volume to fifteen"
                  lambda match: str(NUMBERS.get(match[1].lower().replace("-", " "), match[1])), text, flags=re.I)


def key(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.lower().replace("’", "").replace("'", "")))


@cache
def examples():
    # Journey numbers and prose never grant capabilities. The normal parser
    # still has to resolve the reconstructed sentence, including Idea rows.
    source = Path(__file__).with_name("journeys") / "README.md"
    try:
        rows = source.read_text().splitlines()
    except OSError:
        return {}
    phrases = [row.split("|")[3].strip().rstrip(".!?") for row in rows
               if re.match(r"^\| BB\d+ \|", row) and row.count("|") >= 4]
    return {key(normalize(phrase)): phrase for phrase in phrases}


# Never guess through a change of polarity, qualification, amount or unit.
GUARD = re.compile(r"\b(?:\d+|on|off|no|not|never|dont|cant|wont|isnt|didnt|doesnt|without|except|"
                   r"unless|if|when|after|before|instead|and|or|but|then|only|just|one|two|three|minutes?|hours?|seconds?|percent)\b")


def candidates(text, known=None):
    heard = key(text)
    if known is None:
        known = examples()
    if heard in known:
        return [known[heard]]
    if len(heard) < 10:
        return []
    words = heard.split()
    guard = GUARD.findall(heard)
    scores = []
    for phrase, original in known.items():
        if abs(len(phrase) - len(heard)) > 4 or GUARD.findall(phrase) != guard:
            continue
        # One damaged word. A missing clause or extra instruction isn't a typo.
        expected = phrase.split()
        if len(words) != len(expected):
            continue
        changes = [(a, b) for a, b in zip(words, expected) if a != b]
        if len(changes) != 1:
            continue
        a, b = changes[0]
        score = SequenceMatcher(None, a, b).ratio()
        if score >= .57 and SequenceMatcher(None, heard, phrase).ratio() >= .86:
            scores.append((score, original))
    scores.sort(reverse=True)
    return [phrase for score, phrase in scores[:2] if score >= scores[0][0] - .12]


def lead(text):
    """Drop fillers and the wake phrase from the start of a transcript."""
    wake = r"[, ]+".join(re.escape(word) for word in voice_setting.phrase().split())
    text = re.sub(LEAD.pattern.replace("(?:hey", f"(?:{wake}|hey", 1), "", text.strip(), flags=re.I)
    # "Could you start a timer" sometimes arrives without its first word.
    return re.sub(r"^you (?=(?:start|set|turn|open|play|pause|switch|show|close|put|make)\b)", "", text, flags=re.I)


def only_wake(text):
    """Nothing but the wake phrase, however the model spelled it."""
    return key(normalize(text)) == key(normalize(voice_setting.phrase()))


def request(text, draft=None, exact=None):
    command = text.strip().rstrip(".!?").casefold()
    if command in ("scratch that", "never mind", "nevermind", "cancel"):
        return dict(type="home")
    if command == "send it":
        return dict(type="approve", review=draft) if draft else None
    if not command or command in ("stop", "hang on"):
        return None
    if len(text) > 240 or re.search(r"[;&|$<>\n]", text):
        return dict(type="ask", text=text)
    text = lead(text)
    command = text.casefold()
    if re.match(r"^(?:bro )?(?:tell|reply)\b", command):
        # Never interpret words in the message as consent. Cancel a correction conservatively.
        if re.search(r"\b(?:scratch that|never ?mind)[.!?]*$", command):
            return dict(type="home")
        return dict(type="ask", text=text.strip())
    cleaned = normalize(text.rstrip(".!?"))
    if not cleaned:
        return None
    matches = candidates(cleaned)
    if matches and key(cleaned) not in examples():
        # A journey is an example, never evidence that the user picked it.
        if exact and exact(cleaned):
            return dict(type="ask", text=cleaned)
        return dict(type="clarify", options=matches if len(matches) > 1 else [matches[0], "Cancel"])
    return dict(type="ask", text=matches[0] if matches else cleaned)


def plain(text, limit=180):
    # Keep an intact prefix. Removing a code span mid-sentence can reverse its meaning.
    line = text.strip().partition("\n")[0]
    line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
    safe = []
    for sentence in re.split(r"(?<=[.!?])\s+", line):
        if (re.match(r"^(?:[$>#]|\w+@\S+|(?:sudo|git|python3?|def|import|const|function|export|"
                     r"select|echo|rm|chmod|curl|bash|npm|pip|cd)\s)", sentence, re.I)
                or re.search(r"[`/\\_=<>|{}$();\[\]]|--\w|\w+\.[a-zA-Z]\w*\b", sentence)):
            break
        safe.append(sentence)
    line = " ".join(safe).strip("* -")
    return line if len(line) <= limit else line[:limit].rsplit(" ", 1)[0] + "…"


NO_VOICE_YES = "I can’t take a yes by voice. Press Enter."


def answer(view, *, held=True):
    title = plain(view.get("title", ""), 72)
    if view.get("t3Draft"):
        message = plain(view["purpose"])
        if title and message and message == view["purpose"].strip():
            # “Send it” counts only on a held key. Never offer it after a wake phrase or a tap.
            return f"To {title}. {message} " + ("Say send it, or scratch that." if held else NO_VOICE_YES)
        return f"To {title}. Review the draft on screen." if title else "Review the draft on screen."
    if view.get("t3Follow"):
        return view["t3Follow"]
    if view.get("t3Reply"):
        quote = plain(view["purpose"]) or "See the reply on screen."
        return f"{title}. {quote}" if title else quote
    return plain(view.get("spoken", "")) or title or "See the details on screen."


def sentences(text):
    """Only intact plain sentences. Never read fenced examples or link labels."""
    fence = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            if fence is None:
                fence = stripped[:3]
            elif stripped.startswith(fence):
                fence = None
            continue
        if fence or line.startswith(("    ", "\t")) or "|" in line or stripped.startswith(("#", ">")):
            continue
        for part in re.split(r"(?<=[.!?])\s+", stripped):
            if (part and part.isprintable() and plain(part) == part
                    and not re.search(r"[@~*\[\]`]|(?:https?|file):|^\w+://|^\w+\s*:\s*\{", part, re.I)):
                yield part


def alternative(text, choice):
    topics = (
        ("sound", "sound speakers headphones music volume audio microphone mic headset"),
        ("memory", "ram memory swap"),
        ("folders", "files file disk storage space trash folders downloads"),
        ("heat", "temperature heat fan hot cooling"),
        ("load", "processor cpu process processes usage"),
        ("slow", "performance slow speed lag"),
    )
    words = set(key(text).split())
    best = max(topics, key=lambda row: len(words.intersection(row[1].split())))
    name = best[0] if words.intersection(best[1].split()) else "load"
    suggestion = choice(name)
    line = f"I can’t do that. Try asking, “{suggestion['text']}”"
    return dict(title="I can’t do that.", spoken=line, choices=[suggestion])
