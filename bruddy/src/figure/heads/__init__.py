"""The material numbers in bro.frag and the matching Quick travel lights."""
from typing import NamedTuple


class Material(NamedTuple):
    style: int
    trail: tuple[float, float, float]


MATERIALS = {
    "fire": Material(0, (.23, .59, 1)),
    "aurora": Material(1, (.08, 1, .73)),
    "golden-era": Material(9, (1, .55, .30)),
    "hellfire": Material(3, (1, .27, .06)),
    "hackerman": Material(4, (.05, 1, .33)),
    "vaporwave": Material(5, (1, .38, .65)),
    "zalgo": Material(6, (0, .91, 1)),
    "gamergirl": Material(10, (1, .55, .75)),
    "business": Material(8, (.78, .81, .88)),
    "ring": Material(2, (1, .68, .16)),
    "cats": Material(7, (1, .38, .62)),
    "abracadabro": Material(11, (1, .48, .17)),
    "moonshine": Material(12, (1, .74, .30)),
}


DECK_HEADS = {key: key for key in MATERIALS if key not in ("fire", "aurora", "ring", "cats")}
DECK_HEADS["hyperborea"] = "aurora"


def resolve(choice, deck):
    if choice == "match":
        name = deck.get("name")
        return DECK_HEADS.get(name, "fire") if isinstance(name, str) else "fire"
    return choice if isinstance(choice, str) and choice in MATERIALS else "fire"
