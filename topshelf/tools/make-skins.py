#!/usr/bin/env python3
"""Top Shelf: draw the battery skin sprites (our own original pixel art, MIT) into plugin/assets/skins/.

    make-skins.py [OUT_DIR]          default: ../plugin/assets/skins

hearts/   heart containers: full, q3 (3/4), half, q1 (1/4), empty, flash (white, for losing a heart)
          fill grows in vertical slices from the left so a quarter reads at bar size.
potion/   a flask whose liquid shows the charge: L0..L10 (10 % steps, heat-colored liquid), plus bubble frames
          L{n}b1 / L{n}b2 for the charging animation.
Pixels are drawn on a small grid and scaled up with nearest-neighbor (SCALE) so Noctalia's downscale stays crisp-ish.
Needs Pillow (dev time only; the PNGs are committed).
"""
import sys
from pathlib import Path

from PIL import Image

SCALE = 4
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "plugin" / "assets" / "skins"


def rgba(h, a=255):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def save(grid, palette, path):
    hgt, wid = len(grid), len(grid[0])
    img = Image.new("RGBA", (wid, hgt), (0, 0, 0, 0))
    for y, row in enumerate(grid):
        for x, ch in enumerate(row):
            if ch in palette:
                img.putpixel((x, y), palette[ch])
    img = img.resize((wid * SCALE, hgt * SCALE), Image.NEAREST)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


# ------------------------------------------------------------------------------------------ hearts
HEART = [
    "..OO...OO..",
    ".OHHO.ORRO.",
    "OHWHROrRRRO",
    "OHHRRRRRRRO",
    "ORRRRRRRRRO",
    ".ORRRRRRRO.",
    "..ORRRRRO..",
    "...ORRRO...",
    "....ORO....",
    ".....O.....",
]
HEART_PAL = {"O": rgba("#1a0b10"), "R": rgba("#e8233a"), "r": rgba("#c8152c"), "H": rgba("#ff7a8a"),
             "W": rgba("#fff1f3"), "E": rgba("#3a1a22"), "e": rgba("#2a1219")}
FLASH_PAL = dict(HEART_PAL, R=rgba("#ffffff"), r=rgba("#ffe4ea"), H=rgba("#ffffff"), W=rgba("#ffffff"))


def heart(fill):
    """fill in quarters (0..4): columns 1..9 are the inside; the first fill*9/4 columns stay red."""
    cols = round(fill * 9 / 4)
    out = []
    for row in HEART:
        r = ""
        for x, ch in enumerate(row):
            if ch in "RrHW" and not (1 <= x <= cols):
                ch = "E" if (x + len(out)) % 2 else "e"   # empty container: dark, faintly dithered
            r += ch
        out.append(r)
    return out


def make_hearts():
    d = OUT / "hearts"
    for name, q in (("full", 4), ("q3", 3), ("half", 2), ("q1", 1), ("empty", 0)):
        save(heart(q), HEART_PAL, d / f"{name}.png")
    save(HEART, FLASH_PAL, d / "flash.png")


# ------------------------------------------------------------------------------------------ potion
FLASK = [
    "....OOOO....",
    "....OccO....",
    "....OGGO....",
    "....OGGO....",
    "...OOGGOO...",
    "..OGGGGGGO..",
    ".OGGGGGGGGO.",
    "OGGGGGGGGGGO",
    "OGGGGGGGGGGO",
    "OGGGGGGGGGGO",
    "OGGGGGGGGGGO",
    "OGGGGGGGGGGO",
    "OGGGGGGGGGGO",
    "OGGGGGGGGGGO",
    ".OGGGGGGGGO.",
    "..OOOOOOOO..",
]
# liquid rows (bottom up) that the 10 levels fill: rows 14..5 (10 rows)
LIQ_ROWS = list(range(14, 4, -1))
HEAT = ["#ff4545", "#ff6a3a", "#ff922b", "#ffb833", "#ffdf44", "#c4e04a", "#8ddc55", "#5fda66", "#45da72", "#38d9a0"]


def potion(level, bubbles=0):
    liquid = HEAT[max(0, level - 1)]
    pal = {"O": rgba("#20242e"), "c": rgba("#b07a44"), "G": rgba("#9fb4d8", 70), "L": rgba(liquid),
           "S": rgba("#ffffff", 140), "B": rgba("#ffffff", 220), "D": rgba(liquid, 255)}
    grid = [list(r) for r in FLASK]
    filled = set(LIQ_ROWS[:level])
    for y in filled:
        for x, ch in enumerate(grid[y]):
            if ch == "G":
                grid[y][x] = "L"
    # glass shine on the left wall
    for y in (6, 7, 8):
        if grid[y][2] in "GL":
            grid[y][2] = "S"
    if bubbles and level >= 2:
        top = min(filled)
        spots = [(5, top + 1), (8, top + 3), (4, top + 4)] if bubbles == 1 else [(7, top + 1), (4, top + 2), (8, top + 4)]
        for x, y in spots:
            if y in filled and grid[y][x] == "L":
                grid[y][x] = "B"
    return ["".join(r) for r in grid], pal


def make_potion():
    d = OUT / "potion"
    for lv in range(11):
        g, pal = potion(lv)
        save(g, pal, d / f"L{lv}.png")
        for b in (1, 2):
            if lv >= 2:
                g, pal = potion(lv, b)
                save(g, pal, d / f"L{lv}b{b}.png")


if __name__ == "__main__":
    make_hearts()
    make_potion()
    print(OUT)
