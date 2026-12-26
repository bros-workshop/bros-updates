"""How the returning windows come in this time. Pure: no window is touched here.

Every return takes one entrance from glide.json and changes it a little, so two mornings are never quite the same. Where a
window comes from fits where it goes: the left half from the left, one on a second display from that display's own side.
The edge of a window comes in lit by the hour, sunrise in the morning and blue at night, and cools as it lands.
"""
import json
from pathlib import Path
import random

DATA = json.loads(Path(__file__).with_name("glide.json").read_text())


def side(offset):
    """-1, 0 or 1. Something in the middle has no side."""
    return 0 if abs(offset) < .06 else 1 if offset > 0 else -1


class Glide:
    def __init__(self, hour, rand=None):
        self.rand = rand = rand or random.SystemRandom()
        self.entrance = rand.choices(DATA["entrances"], [row["often"] for row in DATA["entrances"]])[0]
        light = next(row for row in DATA["edges"] if hour < row["until"])
        self.colors = light["colors"]
        self.reach = rand.uniform(.85, 1.2)
        self.ms = round(self.entrance["ms"] * light["tempo"] * rand.uniform(.9, 1.12))
        self.lit = round(self.ms * .7)  # how long an edge stays lit
        self.turn = rand.choice((-1, 1))  # which way around the middle
        self.idle = rand.choice(((-1, 0), (1, 0), (0, 1)))  # for a window that fills its display

    def start(self, box, extent, home=(0, 0), floating=False):
        """Where a window starts: "glide <right> <down> [size%]", in pixels off its place.
        box: the window in parts of its display. home: the side its display is on, seen from the first one."""
        row, (width, height) = self.entrance, extent
        x, y = side(box[0] + box[2]/2 - .5), side(box[1] + box[3]/2 - .5)
        if any(home):
            x, y = home[0] or x, home[1] or (0 if home[0] else y)
        elif not x and not y:
            x, y = self.idle
        across, down = x * row["across"], y * row["across"] if not x else 0
        if row.get("turn"):
            across, down = across - (y if not x else 0) * self.turn * row["down"], down + x * self.turn * row["down"]
        elif row["down"]:
            down += row["down"]  # from above, whichever side it is on
        reach = self.reach * (.5 if floating else 1)
        size = f" {row['size']}%" if row["size"] != 100 else ""
        return f"glide {round(across*width*reach)} {round(down*height*reach)}{size}"

    def light(self):
        """The color of an edge, for Halfpipe: the same with and without the focus."""
        one = "rgba({}ff) rgba({}ff) 45deg".format(*self.colors)
        return f"{one} {one}"

    def lua(self):
        """The way in, for Halfpipe: its curve and its length."""
        x1, y1, x2, y2 = self.entrance["curve"]
        return (f'hl.curve("bros-back", {{ type = "bezier", points = {{ {{{x1}, {y1}}}, {{{x2}, {y2}}} }} }}); '
                f'hl.animation({{ leaf = "windowsGlide", enabled = true, speed = {self.ms/100}, bezier = "bros-back" }})')
