"""The live cut. Indices into music are zero based. Script bars start at one."""
from dataclasses import dataclass, replace
import json, statistics

from showoff import reel

BAR = 2.
STRETCH = 1.25
CENTER_AT = .20668 * STRETCH
WIPE_S = .96 * STRETCH
HOME = "golden-era"
SWEEP = (("studio", 16), ("gamergirl", 6), ("hellfire", 6), ("hackerman", 6),
         ("hyperborea", 6), ("vaporwave", 4), ("zalgo", 4), ("business", 2))
ROULETTE = ("hackerman", "hellfire", "hyperborea", "vaporwave", "zalgo", "gamergirl", HOME)


def consent():
    return reel._lb()[2].acknowledged("zalgo", ["glitch"])


@dataclass(frozen=True)
class Bar:
    number: int
    deck: str
    stage: int
    music: str
    index: int
    count: int
    gate: str = ""
    cut: str = ""
    fill: str = ""
    card: bool = False


def has_market(root):
    path = root / "score/cues.json"
    if not path.is_file():
        return False
    parts = json.loads(path.read_text())["segments"]
    return "nightmarket" in parts and "H-nightmarket" in parts


def plan(glitch, roulette=True, market=False):
    bars = []

    def add(deck, stage, music, count, gate="", cut=""):
        for i in range(count):
            bars.append(Bar(len(bars)+1, deck, stage, music, i, count,
                            "E1" if music == "studio" and i == 2 else gate if not i else "",
                            cut if not i else ""))

    add("", -1, "coldopen", 4)
    stage = 0
    for i, (name, count) in enumerate(SWEEP):
        if name == "zalgo" and market:
            add("vaporwave", -2, "nightmarket", 4, "E6n", "wipe")
        if name == "zalgo" and not glitch:
            continue
        gate = "" if not i else "E7z" if name == "zalgo" else "E7" if name == "business" else f"E{i+1}"
        add(HOME if not i else name, stage, name, count, gate, "cut" if name == "business" else "wipe")
        stage ^= 1
    if roulette:
        order = [d for d in ROULETTE if glitch or d != "zalgo"]
        for i, name in enumerate(order):
            bars.append(Bar(len(bars)+1, name, stage, "roulette", i, len(order), "", "wipe" if i else "cut"))
            stage ^= 1
        stage ^= 1
    add(HOME, stage, "outro", 6, cut="" if roulette else "cut")
    return bars


def summary(bars):
    return {"bars": len(bars), "sections": [
        dict(id=b.music, bar=b.number, bars=b.count) for b in bars if b.index == 0]}


def fill(previous, repeat, empty, cube):
    """The only two points inside Studio are its opening gate and its exit."""
    kind = "V2" if repeat == 2 and empty else "V3" if repeat == 3 and cube else "V1"
    if previous.music == "nightmarket":
        kind = "V5"
    return replace(previous, music="H-" + previous.music, count=1, index=0,
                   gate="", cut="", fill=kind)


def insert(bars, index, repeat, empty, cube):
    assert bars[index].gate and 1 <= repeat <= 4
    bars.insert(index, fill(bars[index-repeat], repeat, empty, cube))


def prefer_short(rides):
    # The finale changes Decks every two seconds, and rides there take about twice as long as earlier ones. The usual
    # ride decides: one slow ride is a hiccup, not a slow PC.
    return bool(rides) and statistics.median(rides) > .75
