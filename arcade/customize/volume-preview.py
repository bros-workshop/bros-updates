"""Illustrate Arcade's relative sound gain with the shape of its food pickup cue."""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def render(level, output, music=False):
    image = Image.new("RGB", (640, 360), "#101820")
    draw = ImageDraw.Draw(image)
    title = ImageFont.load_default(size=27)
    text = ImageFont.load_default(size=19)
    draw.text((24, 18), "Survivors music" if music else "Sound effects", font=title, fill="#e8f0f8")
    with Image.open(Path(__file__).parent / "previews" / ("numbers.png" if music else "grind-walls.webp")) as game:
        image.paste(ImageOps.fit(game, (250, 180)), (24, 76))

    # Match SFX_EAT's 70 ms glide and envelope in src/sfx.c. The envelope
    # stays legible at preview size even though the tone has about 58 cycles.
    points = []
    for index in range(145):
        phase = index / 144
        envelope = min(phase * 40, 1) * math.exp(-4 * phase) if music else min(phase * 0.07 / 0.004, 1) * math.exp(-4.5 * phase)
        points.append((300 + index * 2, 157 - envelope * level / 5 * 65))
    draw.line((300, 157, 588, 157), fill="#52697f")
    for sign in (-1, 1):
        draw.line([(x, 157 + sign * (157 - y)) for x, y in points], fill="#89dedc", width=3)

    for index in range(5):
        x = 302 + 56 * index
        draw.rounded_rectangle((x, 205, x + 44, 225), radius=4,
                               fill="#89dedc" if index < level else "#35495e")
    draw.text((300, 242), f"Level {level} of 5", font=text, fill="#e8f0f8")
    draw.text((24, 304), "Bell envelope · game sounds must be on" if music else "Food pickup cue envelope · game sounds must be on",
              font=text, fill="#a2b4c8")
    image.save(output)


if __name__ == "__main__":
    render(int(sys.argv[1]), sys.argv[2], sys.argv[3:] == ["music"])
