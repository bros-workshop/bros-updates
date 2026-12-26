"""Display names, and the fixed commands behind them. Component IDs and stored values keep their original keys."""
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
# "lil bro" is how people say it. The hyphenated lil-bro stays the guide's stable catalog ID.
PET_SPELLINGS = (*spellings(DESKTOP_PET), "lil bro")
# The command behind `bro little bro`. It says the role, so no character's name can ever claim it.
PET_COMMAND = "desktop-pet"


def named(text):
    """What people read for "@hand_control"."""
    return re.sub(r"@([a-z_]+)", lambda role: NAMES.get(role[1], role[0]), text)


def guide_value(value):
    """Welcome accepts the current guide name but writes the original preference."""
    return "lilbro" if value.casefold() in spellings(TUTORIAL_GUIDE) else value


def _leading(words, names, target):
    for spelling in names:
        count = len(spelling.split())
        if " ".join(words[:count]).casefold() == spelling:
            return [*target, *words[count:]]
        if words and words[0].casefold() == spelling:
            return [*target, *words[1:]]
    return words


def pet_args(words):
    """Resolve only a leading product name, never arbitrary arguments or setting values."""
    return _leading(words, PET_SPELLINGS, [PET_COMMAND])


def setting_args(words):
    """`bro set NAME ...`: the pet has its own settings, and the guide is a Welcome setting."""
    possessives = (name + suffix for name in PET_SPELLINGS for suffix in ("'s", "’s"))
    words = _leading(words, possessives, [PET_COMMAND])
    return _leading(pet_args(words), spellings(TUTORIAL_GUIDE), ["welcome", "guide"])


def page_argv(argv):
    """Settings pages written before the guide was called Bruddy run the pet as `bro bruddy ...`."""
    return ["bro", PET_COMMAND, *argv[2:]] if argv[:2] == ["bro", "bruddy"] else argv


def command(text):
    """Public spelling of a validated command. Execution still uses the original argv."""
    if m := re.fullmatch(r"bro (?:set copies(?: check[- ]every[- ]file)?|bigbro set check_every_file) (true|false|on|off|<value>)", text):
        action = "on" if m[1] in ("true", "on") else "off"
        return f"bro turn {action} Check every file"
    if text in {"bro get copies check-every-file", "bro bigbro get check_every_file"}:
        return "bro is Check every file on"
    if text in {"bro reset copies check-every-file", "bro bigbro unset check_every_file"}:
        return "bro reset Check every file"
    pet = DESKTOP_PET.lower()
    # Boombox has multiword setting keys. The canonical renderer may quote them.
    if m := re.fullmatch(r"bro (set|get|try|list|reset) sound '?pet (sounds|moves|props|magic)'?( .*)?", text):
        return f"bro {m[1]} sound {pet} {m[2]}{m[3] or ''}"
    if m := re.fullmatch(r"bro (?:boombox|sound) (set|get|preview) bruddy-(level|moves|props|magic)( .*)?", text):
        verb = "try" if m[1] == "preview" else m[1]
        group = "sounds" if m[2] == "level" else m[2]
        return f"bro {verb} sound {pet} {group}{m[3] or ''}"
    if m := re.fullmatch(rf"bro {PET_COMMAND} (get|set) (screen_awareness|idle_moments|more_skater)( .*)?", text):
        return f"bro {m[1]} {pet} {m[2].replace('_', ' ')}{m[3] or ''}"
    for prefix in ("bro ", "bro set ", "bro get ", "bro list ", "bro try ", "bro reset "):
        old = prefix + PET_COMMAND
        if text == old or text.startswith(old + " "):
            tail = text[len(old):]
            for term in ("screen-awareness", "idle-moments", "more-skater", "golden-era"):
                tail = tail.replace(term, term.replace("-", " "))
            return prefix + pet + tail
    if text == "bro set welcome lilbro":
        return "bro set welcome guide " + TUTORIAL_GUIDE.lower()
    if text == "bro what lil-bro":
        return "bro what " + TUTORIAL_GUIDE.lower()
    for prefix in ("bro welcome set guide ", "bro set welcome guide ", "bro welcome --guide "):
        if text == prefix + "lilbro":
            return prefix + TUTORIAL_GUIDE.lower()
    return text
