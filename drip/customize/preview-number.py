"""Draw the proposed Drip setting without starting a compositor or writing settings."""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MEDIA = Path(__file__).resolve().parent / "previews"
INK = "#f0f2fb"
MUTED = "#afb9cc"
ACCENT = "#7dddc8"


def label(draw, xy, text, size=18, color=INK):
    draw.text(xy, text, fill=color, font=ImageFont.truetype("DejaVuSans.ttf", size))


def cadence(draw, cap):
    label(draw, (24, 16), f"Frame cap   {cap:g} fps" if cap else "Follow display refresh", 25)
    label(draw, (24, 55), "Effect steps in the first 250 ms", color=MUTED)
    for row, hz in enumerate((60, 144)):
        y = 106 + row * 78
        # plugin/pacing.cpp schedules steps on whole refresh periods.
        periods = max(1, math.ceil(hz / cap - 0.05)) if cap else 1
        label(draw, (24, y), f"{hz} Hz    ·    {hz / periods:.1f} steps/s")
        for tick in range(hz // 4 + 1):
            x = 25 + round(522 * tick * 4 / hz)
            active = tick % periods == 0
            draw.line((x, y + 28, x, y + (48 if active else 35)),
                      fill=ACCENT if active else MUTED, width=3 if active else 1)


def slide(draw, seconds):
    label(draw, (24, 16), "Tiled neighbor after Burn", 25)
    label(draw, (24, 56), f"Slide duration   {seconds:g} s" if seconds else "Use Hyprland’s movement timing")
    # Plot the compositor's hyprdripHold timing curve (neighbor_hold.cpp).
    x0, y0, width, height = 52, 218, 473, 108
    draw.line((x0, y0-height, x0, y0, x0+width, y0), fill=MUTED, width=2)
    for i in range(4):
        label(draw, (x0 + width * i / 3 - 4, y0 + 8), f"{i} s", 15, MUTED)
    if seconds <= 0.05:
        label(draw, (80, 154), "Drip leaves the slide to the compositor.", 18, MUTED)
        return
    points = []
    for i in range(101):
        t = i / 100
        u = 1 - t
        x = 3*u*u*t*.55 + 3*u*t*t*.15 + t**3
        progress = 3*u*t*t + t**3
        points.append((x0 + width*x*seconds/3, y0-height*progress))
    points.append((x0+width, y0-height))
    draw.line(points, fill=ACCENT, width=4)
    label(draw, (x0, 82), "Neighbor reaches its new size", 16, MUTED)


def duration(draw, key, value):
    opening = key == "open_duration"
    label(draw, (24, 16), "Default opening timing" if opening else "Default closing timing", 25)
    effects = (("Stardust", .9), ("Portal", .85)) if opening else (("Burn", 1.8), ("Scatter", 1.1))
    label(draw, (24, 58), "Full quality  ·  regular motion  ·  no app rule", color=MUTED)
    for n, (effect, default) in enumerate(effects):
        seconds = max(.15, value) if value else default
        y = 102 + 65 * n
        label(draw, (24, y), f"{effect}    {seconds:g} s")
        draw.rectangle((25, y+30, 545, y+39), fill="#384051")
        draw.rectangle((25, y+30, 25+52*seconds, y+39), fill=ACCENT)
    label(draw, (24, 230), "0 s", 15, MUTED)
    label(draw, (508, 230), "10 s", 15, MUTED)


def eligibility(draw, side):
    label(draw, (24, 16), f"Minimum side   {side:g} logical px", 25)
    label(draw, (24, 60), "Example windows", color=MUTED)
    for n, (w, h) in enumerate(((96, 160), (320, 180), (1280, 720))):
        x = 24 + n*180
        color = ACCENT if min(w, h) >= side else MUTED
        width, height = (min(150, 92 * w/h), min(92, 150 * h/w))
        draw.rounded_rectangle((x, 106, x+width, 106+height), 5, outline=color, width=3)
        label(draw, (x, 202), f"{w} × {h}", 17)
        label(draw, (x, 228), "Eligible" if min(w, h) >= side else "Too small", 16, color)


def concurrency(draw, limit):
    label(draw, (24, 16), f"{int(limit)} Drip slots per direction", 25)
    label(draw, (24, 58), "Example burst of 33 eligible openings", color=MUTED)
    for i in range(33):
        x, y = 24 + (i % 11)*49, 106 + (i // 11)*37
        draw.rounded_rectangle((x, y, x+36, y+24), 4,
                               fill=ACCENT if i < limit else "#384051")
    label(draw, (24, 224), f"{int(limit)} Drip    ·    {33-int(limit)} Hyprland animations", 18)


def render(key, value):
    bounds = {"quality": (.25, 1), "neighbor_delay": (0, 3), "max_fps": (0, 500),
              "open_duration": (0, 10), "close_duration": (0, 10),
              "min_size": (0, 100000), "max_concurrent": (1, 32)}
    low, high = bounds[key]
    if not low <= value <= high or (key in ("max_fps", "min_size", "max_concurrent") and not value.is_integer()):
        raise ValueError(f"Invalid {key}")
    if key == "quality":
        # Every selectable 0.05 step has a native same-seed Stardust capture.
        percent = round(value * 20) * 5
        return Image.open(MEDIA / f"quality-{percent:03}.jpg")
    image = Image.new("RGB", (576, 270), "#1b202c")
    draw = ImageDraw.Draw(image)
    if key == "max_fps":
        cadence(draw, value)
    elif key == "neighbor_delay":
        slide(draw, value)
    elif key == "min_size":
        eligibility(draw, value)
    elif key == "max_concurrent":
        concurrency(draw, value)
    else:
        duration(draw, key, value)
    return image


if __name__ == "__main__":
    key, candidate, output = sys.argv[1:]
    render(key, float(candidate)).save(output, "PNG")
