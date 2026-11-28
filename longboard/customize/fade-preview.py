"""Show the two endpoints and midpoint of a workspace wallpaper fade."""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

DECKS = Path(__file__).resolve().parents[1] / "decks"


def render(duration, output):
    image = Image.new("RGB", (640, 360), "#101820")
    draw = ImageDraw.Draw(image)
    title = ImageFont.load_default(size=26)
    text = ImageFont.load_default(size=18)

    def label(x, y, message, font=text):
        draw.text((x, y), message, font=font, fill="#e8f0f8")

    def wallpaper(deck, size):
        with Image.open(DECKS / deck / "wallpaper.jpg") as art:
            return ImageOps.fit(art, size).convert("RGB")

    label(24, 24, "Workspace wallpaper fade", title)
    if duration == 0:
        for x, deck, caption in [(24, "sunset-cruise", "Before switch"), (327, "brain-freeze", "After switch")]:
            image.paste(wallpaper(deck, (289, 163)), (x, 83))
            label(x, 258, caption)
        label(24, 305, "Instant switch · 0 ms")
    else:
        before = wallpaper("sunset-cruise", (187, 105))
        after = wallpaper("brain-freeze", (187, 105))
        frames = [before, Image.blend(before, after, 0.5), after]
        for index, frame in enumerate(frames):
            x = 24 + index * 202
            image.paste(frame, (x, 104))
            label(x, 223, f"{duration * index / 2:g} ms")
        draw.line((24, 269, 616, 269), fill="#52697f", width=3)
        draw.line((24, 269, 24 + round(592 * min(duration / 2000, 1)), 269), fill="#89dedc", width=3)
        label(24, 288, "0 ms")
        label(544, 288, "2000 ms")
    image.save(output)


if __name__ == "__main__":
    render(float(sys.argv[1]), sys.argv[2])
