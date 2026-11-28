"""Explain lock scene cadence and idle transitions using the draft value."""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ART = Path(__file__).parent / "previews"


def render(key, value, output):
    image = Image.new("RGB", (640, 360), "#101820")
    draw = ImageDraw.Draw(image)
    title = ImageFont.load_default(size=26)
    text = ImageFont.load_default(size=18)

    def label(x, y, message, font=text, fill="#e8f0f8"):
        draw.text((x, y), message, font=font, fill=fill)

    if key == "background_fps":
        label(26, 24, "Maximum scene frames per second", title)
        for tick in range(value):
            x = 30 + int(tick * 580 / value)
            draw.rounded_rectangle((x, 113, x + min(6, 300 // value), 224),
                                   radius=2, fill="#89dedc")
        label(26, 247, f"{value} frames in 1 second · one mark per frame")
        label(26, 279, f"At the cap, frames are {1000 / value:.1f} ms apart.", fill="#a2b4c8")
    else:
        password = key == "password_seconds"
        label(26, 24, "Password field timeout" if password else "Slider shimmer timeout", title)
        sample = "text_prompt-sample.jpg" if password else "slider-neon.jpg"
        for x, name in [(26, sample), (333, "slider-neon-idle.jpg")]:
            with Image.open(ART / name) as still:
                image.paste(ImageOps.fit(still, (281, 158)), (x, 82))
        label(26, 260, "After input")
        label(333, 260, f"After {value} s idle")
        label(26, 300, "Password field folds back to the slider." if password else
              ("Shimmer is disabled." if value == 0 else "Slider stops shimmering."), fill="#a2b4c8")
    image.save(output)


if __name__ == "__main__":
    key, value, output = sys.argv[1:]
    render(key, round(float(value)), output)
