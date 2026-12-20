"""The words that wake Big Bro. Checked here, spotted by wake.py, shown by Studio and Top Shelf.

The limits come from synthesized-speech trials with the shipped spotter. See WAKE-PHRASE.md.
"""
import re
import unicodedata

DEFAULT = "Hey Bro"
MIN_SYLLABLES = 2
MAX_WORDS = 5
MAX_SYLLABLES = 8
MAX_CHARACTERS = 40

# Phrases made only of these words come up in ordinary talk, so Big Bro would wake mid-conversation.
EVERYDAY = set("""
a an the and or but so to of in on at for with from up down out off over here there now then
i me my you your yours we us our he him his she her it its they them this that these those
is am are was were be been do does did can could will would should have has had not no yes yeah yep
yo hey hi hello hiya howdy okay ok alright right well oh ah um uh hmm huh wow please thanks thank
sorry excuse pardon what whats who where when why how which good morning night evening afternoon bye
goodbye see later soon come go going get got let lets look listen wait stop start help just one
man dude guys buddy friend everyone everybody somebody someone nobody wake turn tell say said
hear know think want need like love time day today tonight again more never mind sure fine
""".split())

SPOKEN_NUMBERS = "Spell numbers as words, like “Hey Agent Nine”."


class Refused(ValueError):
    """A phrase the wake model would handle badly. The message is shown to the person as is."""


def clean(text):
    """The person's words with tidy spacing. Lowercase or shouted input gets title case."""
    text = unicodedata.normalize("NFKC", str(text)).replace("’", "'").replace("‘", "'")
    # Fold accents the model can't spell: "Héy" says the same as "Hey".
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = re.sub(r"[-_‐–—/]+", " ", text)
    text = text.strip().strip("\"“”'.,!?;: ").strip()
    text = re.sub(r"\s*,\s*|\s+", " ", text)
    if text and (text.islower() or text.isupper()):
        text = " ".join(word[:1].upper() + word[1:].lower() for word in text.split())
    return text


def syllables(word):
    """Spoken syllables in one English word, by vowel groups. Close enough to sort short from long."""
    word = word.lower().replace("'", "")
    groups = re.findall(r"[aeiouy]+", word)
    count = len(groups)
    if count > 1 and word.endswith("e") and not word.endswith(("le", "ee", "ye")):
        count -= 1  # a silent final e: "there", "excuse"
    if re.search(r"[^aeiou]ed$", word) and count > 1 and not re.search(r"[td]ed$", word):
        count -= 1  # "called", but not "wanted"
    return max(1, count)


def count(phrase):
    return sum(syllables(word) for word in phrase.split())


def check(text):
    """Return the phrase to save, or raise Refused with a short reason a person can act on."""
    phrase = clean(text)
    if not phrase:
        raise Refused("Type the words you want to say to wake Big Bro.")
    if re.search(r"\d", phrase):
        raise Refused(SPOKEN_NUMBERS)
    if not re.fullmatch(r"[A-Za-z' ]+", phrase) or not re.search(r"[A-Za-z]", phrase):
        raise Refused("Use English letters only. The wake model only knows English words.")
    words = phrase.split()
    if len(phrase) > MAX_CHARACTERS or len(words) > MAX_WORDS or count(phrase) > MAX_SYLLABLES:
        raise Refused("Make it shorter, like “Hey Computer”. Long phrases often get missed.")
    if count(phrase) < MIN_SYLLABLES:
        example = "Hey Max" if phrase.lower() in EVERYDAY else "Hey " + phrase
        raise Refused(f"Add a word, like “{example}”. One short word wakes Big Bro by mistake.")
    if all(word.lower().replace("'", "") in EVERYDAY for word in words):
        raise Refused("People say that in everyday talk, so Big Bro would wake by mistake. "
                      "Add a name, like “Hey Max”.")
    return phrase


def current(saved):
    """The phrase in use for a saved settings dict. A hand-edited bad phrase falls back to the default."""
    value = saved.get("wake_phrase") if isinstance(saved, dict) else None
    if not isinstance(value, str):
        return DEFAULT
    try:
        return check(value)
    except Refused:
        return DEFAULT


# One tuning for every phrase. Scaling it with length only added false wakes (WAKE-PHRASE.md).
SCORE, THRESHOLD = 0.5, 0.2


def keyword(phrase, tokenizer, known):
    """One keywords-file line. known is the set of model tokens."""
    pieces = tokenizer.encode(phrase.upper(), out_type=str)
    if not pieces or any(piece not in known for piece in pieces):
        raise Refused("Use English letters only. The wake model only knows English words.")
    return f"{' '.join(pieces)} :{SCORE} #{THRESHOLD} @WAKE"


def key(phrase):
    """Lowercase words for comparing with a transcript."""
    return " ".join(re.findall(r"[a-z0-9]+", phrase.lower().replace("'", "")))
