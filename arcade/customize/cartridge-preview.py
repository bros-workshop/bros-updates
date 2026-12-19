"""Studio's silent illustration of the cartridge sound switch and volume."""

import json
import sys

from PIL import Image, ImageDraw, ImageFont


def render(value, output):
    switch = isinstance(value, bool)
    if not switch and value is not None and (not isinstance(value, int) or not 0 <= value <= 5):
        raise ValueError("Choose a cartridge volume from 0 to 5.")
    ink, dim, teal = "#edf5ff", "#38536a", "#5eefe0"
    color = teal if value else "#ffac80"
    image = Image.new("RGB", (1280, 720), "#101820")
    draw = ImageDraw.Draw(image)

    # The same poster is used before the first real setting arrives.
    def caption(y, text):
        draw.text((838, y), text, font=ImageFont.load_default(size=94), fill=ink, anchor="mm")

    draw.polygon([(116, 156), (370, 156), (434, 220), (434, 564), (84, 564), (84, 188)],
                 fill="#152b3c", outline="#6acde0", width=8)
    draw.rounded_rectangle((128, 224, 388, 456), radius=24, fill="#0b1422", outline=dim, width=6)
    for x in range(140, 380, 32):
        draw.rectangle((x, 506, x + 16, 556), fill="#ffcd7a")
    draw.polygon([(164, 312), (204, 312), (258, 268), (258, 412), (204, 368), (164, 368)], fill=ink)
    if value or value is None:
        for radius in (52, 86):
            draw.arc((258 - radius, 340 - radius, 258 + radius, 340 + radius), -48, 48,
                     fill=teal, width=12)
    else:
        draw.line((288, 310, 344, 370), fill=color, width=12)
        draw.line((288, 370, 344, 310), fill=color, width=12)

    if value is None:
        caption(360, "Cartridges")
    elif switch:
        caption(154, "Cartridges")
        draw.rounded_rectangle((692, 298, 984, 426), radius=64, fill="#213846", outline=dim, width=6)
        x = 916 if value else 760
        draw.ellipse((x - 42, 320, x + 42, 404), fill=color)
        caption(546, "Sound on" if value else "Sound off")
    else:
        caption(154, "Cartridges")
        for index in range(5):
            x = 524 + 130 * index
            draw.rounded_rectangle((x, 414 - 32 * (index + 1), x + 104, 432), radius=10,
                                   fill=teal if index < value else dim)
        caption(546, f"{value} of 5" if value else "Silent")
    image.resize((640, 360), Image.Resampling.LANCZOS).save(output)


if __name__ == "__main__":
    render(json.loads(sys.argv[1]), sys.argv[2])
