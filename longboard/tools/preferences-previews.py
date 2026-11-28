#!/usr/bin/env python3
"""Render swatches from actual LongBoard and Noctalia palettes and the shipped panel art."""

import json
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageOps

LB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LB / "lib"))
from longboard import deck, noctalia, walls

OUT = LB / "customize/previews/preferences"
SIZE = (480, 270)


def swatches(name, colors, labels, background, foreground, heading):
    picture = Image.new("RGB", SIZE, background)
    draw = ImageDraw.Draw(picture)
    draw.text((20, 16), heading, fill=foreground)
    for i, (color, label) in enumerate(zip(colors, labels)):
        x, y = 20 + (i % 4) * 110, 43 + (i // 4) * 108
        draw.rectangle((x, y, x + 98, y + 67), fill=color, outline=foreground)
        draw.text((x, y + 73), label, fill=foreground)
    picture.save(OUT / f"{name}.webp", quality=90)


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
    terminal = noctalia.terminal(look)
    for bank, title in (("normal", "Standard ANSI colors"), ("bright", "Bright ANSI colors")):
        colors = terminal[bank]
        swatches("terminal-" + bank, colors.values(), colors.keys(), terminal["background"],
                 terminal["foreground"], title)
    roles = ("primary", "secondary", "tertiary", "error", "surface", "surface_container",
             "on_surface", "outline_variant")
    labels = ("Primary", "Secondary", "Accent", "Error", "Surface", "Panel", "Text", "Outline")
    schemes = deck.schema.schema()["properties"]["noctalia"]["properties"]["wallpaper_scheme"]["enum"]
    for scheme in schemes:
        palette = noctalia.frozen_palette(look["wallpaper"], scheme)
        if palette is None:
            raise SystemExit(f"Noctalia did not render {scheme}")
        dark = palette["dark"]
        swatches(scheme, [dark[role] for role in roles], labels, dark["surface"], dark["on_surface"],
                 scheme + " · Golden Era")
    light = json.loads(subprocess.check_output(
        [noctalia.noctalia_bin(), "theme", look["wallpaper"], "--scheme", "m3-tonal-spot", "--light"], text=True))
    swatches("shell-light", [light[role] for role in roles], labels, light["surface"], light["on_surface"],
             "Golden Era · light shell colors")
    dark = noctalia.palette_json(look)["dark"]
    swatches("deck-palette", [dark[role] for role in roles], labels, dark["surface"], dark["on_surface"],
             "Golden Era · deck palette")
    panel_card("continuation", "golden-era")
    panel_card("variants", "business")
    panel_card("variants", "business", "cycle")
    panel_card("variants", "business", "first")
    with Image.open(look["wallpaper"]) as frame:
        ImageOps.fit(frame.convert("RGB"), SIZE).save(OUT / "single.webp", quality=88)


if __name__ == "__main__":
    main()
