"""The floppy pointer: whatever the main pointer looks like, it has lost its stiffness. In the numbers its motion reads.

`cursor.floppy` is the switch, and `cursor.floppiness` goes from 0 to 10. A line below gives droop, jiggle, bounce and
softness, each from 0 to 10 (floppy/floppy.hpp). Anywhere between two lines is between their numbers. The middle is the
house mix. A new one is a change to its line and nothing else.

Halfpipe moves and draws the pointer (`cursor:floppy`). An older one does not know the setting and is not asked.
"""
import re

MIXES = {0: "D0 J2 B2 S7", 5: "D2 J4 B2 S7", 10: "D7 J7 B4 S6"}
HOUSE = 5
SETTING = "cursor:floppy"


def dials(code):
    return {name: float(number) for name, number in re.findall(r"([DJBS])([\d.]+)", code)}


def mix(floppiness):
    """-> "D2 J4 B2 S7" for a floppiness from 0 to 10."""
    try:
        want = max(0.0, min(10.0, float(floppiness)))
    except (TypeError, ValueError):
        want = HOUSE
    low, high = max(k for k in MIXES if k <= want), min(k for k in MIXES if k >= want)
    way = (want - low) / (high - low) if high > low else 0
    here, there = dials(MIXES[low]), dials(MIXES[high])
    return " ".join(f"{name}{round(value + way * (there[name] - value), 1):g}" for name, value in here.items())


def on(deck):
    cursor = deck.get("cursor")
    return isinstance(cursor, dict) and cursor.get("floppy") is True


def code(deck, calm=False):
    """What the desktop is told for this Deck: a mix, or nothing for a stiff pointer. Less motion keeps it stiff."""
    return mix(deck["cursor"].get("floppiness", HOUSE)) if on(deck) and not calm else ""


STUCK = 'if not hl.get_pointer_bends() then error("stiff") end'    # an outside theme's picture may show no place to bend


def lua(code, otherwise=""):
    """The desktop's own words for it. `otherwise` is what one that does not know the setting does instead."""
    return (f'if hl.get_config("{SETTING}") ~= nil then hl.config({{ cursor = {{ floppy = "{code}" }} }}) '
            + (f"else {otherwise} end" if otherwise else "end"))
