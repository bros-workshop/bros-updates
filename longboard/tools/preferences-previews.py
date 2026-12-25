#!/usr/bin/env python3
"""Render the desktop order cards from the shipped panel art."""

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageOps

LB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LB / "lib"))
from longboard import deck, walls

OUT = LB / "customize/previews/preferences"
SIZE = (480, 270)


def panel_card(mode, name, rule=None):
    look = deck.resolve(name, use_overrides=False)
    paths = look["wallpapers"][mode]
    if rule:
        look["wallpapers"].update(mode=mode, rule=rule)
        passed = walls.build(look)
        paths = [walls.panel_for(passed, index) for index in range(3, 7)]
    image = Image.new("RGB", SIZE, "#10141b")
    draw = ImageDraw.Draw(image)
    for index, path in enumerate(paths):
        width = SIZE[0] // len(paths)
        with Image.open(path) as frame:
            image.paste(ImageOps.fit(frame.convert("RGB"), (width, 232)), (index * width, 0))
        draw.text((index * width + 12, 244), f"Desktop {index + (3 if rule else 1)}", fill="#ffffff")
    image.save(OUT / f"{rule or mode}-order.webp", quality=88)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    look = deck.resolve("golden-era", use_overrides=False)
    panel_card("continuation", "golden-era")
    panel_card("variants", "business")
    panel_card("variants", "business", "cycle")
    panel_card("variants", "business", "first")
    with Image.open(look["wallpaper"]) as frame:
        ImageOps.fit(frame.convert("RGB"), SIZE).save(OUT / "single.webp", quality=88)


if __name__ == "__main__":
    main()
