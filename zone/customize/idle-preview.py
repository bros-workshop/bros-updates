"""Draw a comparison of the candidate idle timer with the shipped profile."""
from pathlib import Path
import sys
import tomllib

from PIL import Image, ImageDraw, ImageFont

DEFAULTS = tomllib.loads((Path(__file__).resolve().parents[1] /
                          "config/zone.example.toml").read_text())
EVENTS = {
    "idle": ("Desktop idle", "Saver or lock", "Idle trigger off"),
    "saver": ("Idle timer expires", "Lock handoff", "Straight to lock"),
    "screen_off": ("Session locked", "Screens dark", "Screens stay on"),
    "suspend": ("Desktop idle", "Lock and sleep", "Idle sleep off"),
}
MUTED = "#b7cbe0"
CYAN = "#48eaff"
VIOLET = "#a88aff"


def render(key, candidate, output):
    profile, timer = key.split(".")
    start, event, zero = EVENTS[timer]
    reference = DEFAULTS[profile][timer]
    scale = max(reference, candidate, 1)
    image = Image.new("RGB", (960, 480), "#0d1528")
    draw = ImageDraw.Draw(image)
    regular = ImageFont.truetype("DejaVuSans.ttf", 27)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 36)

    def label(x, y, text, color=MUTED, font=regular, anchor="lm"):
        draw.text((x, y), text, fill=color, font=font, anchor=anchor)

    heading = "Plugged in" if profile == "ac" else "On battery"
    label(480, 61, f"{heading} · {event}", "#eaf5ff", title, "mm")
    label(225, 121, start)
    for y, name, seconds, color in [(201, "Default", reference, VIOLET),
                                    (329, "Candidate", candidate, CYAN)]:
        label(35, y, name, color)
        left, right = 225, 905
        draw.line((left, y, right, y), fill="#293c59", width=3)
        draw.line((left, y-14, left, y+14), fill=MUTED, width=2)
        endpoint = left + round((right-left) * seconds / scale)
        if seconds:
            draw.line((left, y, endpoint, y), fill=color, width=5)
            draw.polygon([(endpoint, y-10), (endpoint+10, y),
                          (endpoint, y+10), (endpoint-10, y)], fill=color)
            label(endpoint, y+34, f"{seconds:g} s", color,
                  anchor="mm" if endpoint < 850 else "rm")
        else:
            if timer == "saver":
                draw.polygon([(left, y-10), (left+10, y),
                              (left, y+10), (left-10, y)], fill=color)
            label(left+16, y+34, zero, color)
    label(480, 434, "Elapsed without input" if timer != "saver" else "Elapsed during saver",
          anchor="mm")
    image.save(output)


if __name__ == "__main__":
    render(sys.argv[1], float(sys.argv[2]), sys.argv[3])
