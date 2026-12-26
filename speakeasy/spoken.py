"""What was heard, as a person would type it. Three spoken commands and no more: new line, new paragraph, scratch that."""
import re

# A place that ends a line on its own terms. Everywhere else a spoken line break is a space, and Enter is never pressed.
BREAKS = ("box",)
NOT_BEFORE = (r"a|an|the|this|that|these|those|my|your|our|his|her|its|their|one|each|every|another|any|some|no|first|last|"
              r"second|next|whole|entire|brand|add|adds|added|insert|inserts|inserted|create|creates|launch|launches|launching|"
              r"start|starts|starting|with|of|for|in|to|per|need|needs|want|wants")
NOT_AFTER = r"of|for|in|on|at|to|from|with|item|items|feed|character|characters|break|breaks|is|was|has|will|that|which|height|spacing|should|would|can"
BREAK = re.compile(rf"(?:(?P<before>[\w’']+)(?P<gap>[^\w\s]*\s+)|(?P<edge>^|\s)[^\w\s]*)(?P<what>new ?line|new paragraph)\b"
                   rf"(?P<after>[.,;:!?]*)(?=\s+(?P<next>[\w’']+)|\s*$)", re.I)
SCRATCH = re.compile(r"(?:^|(?<=[.!?,;:\n]))\s*(?:no,? )?scratch that(?=[.!?,;:]|\s*$)[.!?,;:]*", re.I)
FILLER = re.compile(r"(?:(?<=\s)|^)(?:um+|uh+|erm)\b[,.]?\s*", re.I)
# Words that never start with a capital in the middle of a sentence. A name is left the way the model wrote it.
SMALL = set("a an and are as at be because been but by can could did do does for from had has have he her here his how if in is it "
            "it's it’s its just maybe my no not of on or our she so some than that that's that’s the their them then there there's "
            "there’s these they this those to was we we're we’re were what when where which while who why will with would yes you "
            "you're you’re your".split())
PLAIN = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "…": "...", "–": "-", "—": "-", " ": " ", "é": "e", "è": "e", "ê": "e",
                       "á": "a", "à": "a", "ä": "a", "ç": "c", "ñ": "n", "ö": "o", "ó": "o", "ü": "u", "ú": "u", "í": "i", "ï": "i"})


def scratch(text):
    """Take out the sentence before each “scratch that”, back to the last full stop or line break."""
    while found := SCRATCH.search(text):
        head = text[:found.start()].rstrip()
        head = head[:max(head.rstrip(".!?,;: ").rfind(mark) for mark in ".!?\n") + 1]
        rest = text[found.end():].lstrip()
        text = head + (" " if head and rest and not head.endswith("\n") else "") + (rest if not rest else rest[0].upper() + rest[1:])
    return text


def line_breaks(text, lines=True):
    def put(found):
        before, after = found["before"], found["next"]
        # “a new line of shoes” is about shoes. A pause on both sides always means the command.
        paused = found["after"] and (not before or found["gap"].strip())
        if not paused and (before and re.fullmatch(NOT_BEFORE, before, re.I) or after and re.fullmatch(NOT_AFTER, after, re.I)):
            return found[0]
        kept = (before + found["gap"].rstrip()) if before else ""
        return kept + ("\n\n" if "para" in found["what"].lower() else "\n")

    text = BREAK.sub(put, text)
    if not lines:
        return re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"[ \t]*(\n+)[ \t]*", r"\1", text)
    return re.sub(r"(\n)([a-z])", lambda m: m[1] + m[2].upper(), text)


def shape(heard, kind="keys", before=""):
    """The text to put in. `before` is what stands right in front of the cursor, where the app says so."""
    text = "".join(c for c in heard if c in "\n " or c.isprintable())
    text = re.sub(r"\s+", " ", FILLER.sub("", text)).strip()
    text = scratch(line_breaks(text, kind in BREAKS)).strip(" ")
    if not text.strip():
        return "\n" * text.count("\n")
    if text[0].islower() and not before.strip():
        text = text[0].upper() + text[1:]
    if kind == "line":              # a search, a name, an address
        text = re.sub(r"(?<!\.)\.$", "", text)
    elif kind == "terminal" and len(text.split()) <= 3 and not re.search(r"[.!?,] ", text):
        text = re.sub(r"\.$", "", text)
        first = text.split()[0]
        if first[1:].islower() or len(first) == 1 and first != "I":
            text = text[0].lower() + text[1:]
    before = before.replace("\v", "\n")
    last = before.rstrip(" ")[-1:]
    if last and last not in ".!?:\n":
        first = re.match(r"[\w’']+", text)
        if first and first[0].lower() in SMALL:
            text = first[0].lower() + text[first.end():]
    if before and not before[-1].isspace() and before[-1] not in "([{/\"“‘@#-_" and not text.startswith("\n"):
        text = " " + text
    if kind in ("keys", "terminal"):
        text = "".join(c for c in text.translate(PLAIN) if " " <= c <= "~")
    return text


def join(pieces):
    """Pieces cut at a pause, back in one text. After a cut without a real pause the model's full stop isn't one."""
    text = ""
    for piece, sure in pieces:
        if not piece:
            continue
        if text and not held:
            first = re.match(r"[\w’']+", piece)
            if first and first[0].lower() in SMALL:
                text, piece = re.sub(r"\.$", "", text), first[0].lower() + piece[first.end():]
        text += (" " if text else "") + piece
        held = sure
    return text
