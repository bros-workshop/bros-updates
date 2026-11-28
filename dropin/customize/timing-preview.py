"""Show the candidate timing or layer threshold without launching a boot preview."""

import sys

from PIL import Image, ImageDraw, ImageFont


def render(key, value, output):
    image = Image.new("RGB", (640, 360), "#101820")
    draw = ImageDraw.Draw(image)
    title = ImageFont.load_default(size=27)
    text = ImageFont.load_default(size=19)

    def label(x, y, message, font=text, fill="#e8f0f8"):
        draw.text((x, y), message, font=font, fill=fill)

    if key == "dropin.min_layers":
        count = int(value)
        label(32, 36, "Layers required before the reveal", title)
        for index in range(20):
            x, y = 34 + index % 10 * 56, 115 + index // 10 * 55
            color = "#89dedc" if index < count else "#35495e"
            draw.rounded_rectangle((x, y, x + 42, y + 33), radius=4, fill=color)
        label(34, 250, f"{count} of 20 layers")
        label(34, 288, "The time limit can start the reveal earlier.", fill="#a2b4c8")
    else:
        reveal = key == "dropin.entrance_duration"
        maximum = 8 if reveal else 30
        label(32, 36, "Reveal duration" if reveal else "Maximum wait for the desktop", title)
        x = 40 + round(560 * value / maximum)
        draw.rounded_rectangle((40, 154, 600, 170), radius=8, fill="#35495e")
        if x > 40:
            draw.rounded_rectangle((40, 154, x, 170), radius=8, fill="#89dedc")
        draw.ellipse((x - 8, 154, x + 8, 170), fill="#89dedc")
        label(40, 186, "0 s")
        label(550, 186, f"{maximum} s")
        label(40, 245, f"{value:g} s · " + ("first frame to desktop" if reveal else "wait limit"))
        if not reveal:
            label(40, 280, "The reveal starts sooner if the desktop is ready.", fill="#a2b4c8")
    image.save(output)


if __name__ == "__main__":
    key, value, output = sys.argv[1:]
    render(key, float(value), output)
