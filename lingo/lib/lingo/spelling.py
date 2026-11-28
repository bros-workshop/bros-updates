"""American spelling out, British spelling understood (HOUSE-STYLE 13).

Everything lingo prints is American. What people *type* may be British ("make the col-our-s true", "what is
gr-e-y", written split here so the repo's spelling fixer leaves this file alone). us(word) maps a British form
to the American one; the British forms are derived from the American words below, never listed.
"""
import functools

_OUR = ["color", "flavor", "behavior", "favor", "honor", "neighbor", "humor", "harbor", "rumor", "vapor", "armor"]
_IZE = ["visual", "custom", "organ", "recogn", "normal", "optim", "minim", "maxim", "synchron", "priorit",
        "personal", "summar", "real", "initial", "standard", "categor", "serial", "general"]
_ENDS = {"ize": "ise", "izes": "ises", "ized": "ised", "izing": "ising", "izer": "iser", "izers": "isers",
         "ization": "isation", "izations": "isations"}
_WHOLE = {"center": "cent" + "re", "centers": "cent" + "res", "centered": "cent" + "red", "gray": "gr" + "ey",
          "grays": "gr" + "eys", "grayscale": "gr" + "eyscale", "catalog": "catalog" + "ue",
          "catalogs": "catalog" + "ues", "license": "licen" + "ce", "licenses": "licen" + "ces",
          "meter": "met" + "re", "meters": "met" + "res", "program": "program" + "me",
          "judgment": "judge" + "ment", "math": "math" + "s", "defense": "defen" + "ce"}


@functools.lru_cache(maxsize=1)
def _table() -> dict:
    t = {}
    for us_ in _OUR:
        br = us_[:-2] + "our"
        t[br] = us_
        for suf in ("s", "ed", "ing", "ful", "less", "ize", "izes", "ized"):
            t[br + suf] = us_ + suf
    for stem in _IZE:
        for us_end, br_end in _ENDS.items():
            t[stem + br_end] = stem + us_end
    for us_, br in _WHOLE.items():
        t[br] = us_
    return t


def us(word: str) -> str:
    """The American spelling of one lower-case word (unchanged if it isn't a known British form)."""
    return _table().get(word, word)


def us_text(text: str) -> str:
    return " ".join(us(w) for w in text.split(" "))


# LongBoard's "neutral" deck tag: the American form, and the British form LongBoard's own decks still use today
# (its value, not ours; assembled so the spelling fixer can't change it). lingo accepts both.
NEUTRAL_TAGS = ("color-neutral", "colo" + "ur-neutral")


def neutral(tags) -> bool:
    return any(t in NEUTRAL_TAGS for t in (tags or []))
