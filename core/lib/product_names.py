"""Display names only. Commands, component IDs and stored values keep their original keys."""
import json
from pathlib import Path
import re


def spellings(name):
    """Teach the spaced name, also accept hyphenated and joined words."""
    words = name.casefold().split()
    return tuple(dict.fromkeys(sep.join(words) for sep in (" ", "-", "")))


def load(path):
    names = json.loads(path.read_text())
    if not {"tutorial_guide", "desktop_pet"} <= names.keys():
        raise ValueError(f"{path}: missing a product role")
    seen = set()
    for role, name in names.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?: [A-Za-z0-9]+)*", name):
            raise ValueError(f"{path}: expected words for {role}")
        forms = spellings(name)
        if seen.intersection(forms):
            raise ValueError(f"{path}: ambiguous product name for {role}")
        seen.update(forms)
    return names


NAMES = load(Path(__file__).resolve().parents[1] / "product-names.json")
TUTORIAL_GUIDE = NAMES["tutorial_guide"]
DESKTOP_PET = NAMES["desktop_pet"]


def guide_value(value):
    """Welcome accepts the current guide name but writes the original preference."""
    return "lilbro" if value.casefold() in spellings(TUTORIAL_GUIDE) else value


def pet_args(words):
    """Resolve only a leading product name, never arbitrary arguments or setting values."""
    for spelling in spellings(DESKTOP_PET):
        count = len(spelling.split())
        if " ".join(words[:count]).casefold() == spelling:
            return ["bruddy", *words[count:]]
        if words and words[0].casefold() == spelling:
            return ["bruddy", *words[1:]]
    return words


def command(text):
    """Public spelling of a validated command. Execution still uses the original argv."""
    if "bruddy" not in text and "lil" not in text:
        return text
    pet = DESKTOP_PET.lower()
    # Boombox has multiword setting keys. The canonical renderer may quote them.
    if m := re.fullmatch(r"bro (set|get|try|list|reset) sound '?bruddy (sounds|moves|props|magic)'?( .*)?", text):
        return f"bro {m[1]} sound {pet} {m[2]}{m[3] or ''}"
    if m := re.fullmatch(r"bro (?:boombox|sound) (set|get|preview) bruddy-(level|moves|props|magic)( .*)?", text):
        verb = "try" if m[1] == "preview" else m[1]
        group = "sounds" if m[2] == "level" else m[2]
        return f"bro {verb} sound {pet} {group}{m[3] or ''}"
    if m := re.fullmatch(r"bro bruddy (get|set) (screen_awareness|idle_moments)( .*)?", text):
        return f"bro {m[1]} {pet} {m[2].replace('_', ' ')}{m[3] or ''}"
    for prefix in ("bro ", "bro set ", "bro get ", "bro list ", "bro try ", "bro reset "):
        old = prefix + "bruddy"
        if text == old or text.startswith(old + " "):
            return prefix + pet + text[len(old):].replace("screen-awareness", "screen awareness").replace("idle-moments", "idle moments")
    if text == "bro set welcome lilbro":
        return "bro set welcome guide " + TUTORIAL_GUIDE.lower()
    if text == "bro what lil-bro":
        return "bro what " + TUTORIAL_GUIDE.lower()
    for prefix in ("bro welcome set guide ", "bro set welcome guide ", "bro welcome --guide "):
        if text == prefix + "lilbro":
            return prefix + TUTORIAL_GUIDE.lower()
    return text
