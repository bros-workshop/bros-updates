"""Render the notice hold times for a Studio slider candidate."""

import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
from notices import model, render, settings


def preview(percent):
    deck = json.loads((ROOT / "longboard/decks/hyperborea/deck.json").read_text())
    colors = render.palette(deck)
    card = model.friendly(model.Event("doctor", "warning", "Desktop configuration needs review."))
    sample, _ = render.image(card, colors)
    canvas = Image.new("RGBA", (1028, 422), colors["surface"])
    canvas.alpha_composite(sample, ((canvas.width - sample.width) // 2, 12))
    draw = ImageDraw.Draw(canvas)
    heading = render.font("OpenSans-SemiBold", 18)
    label = render.font("OpenSans-SemiBold", 14)
    meter_left, meter_right = 48, canvas.width - 48
    draw.text((meter_left, 250), f"Time on screen · {percent}%", colors["fg"], heading)
    for index, (key, title) in enumerate((("good", "Info"), ("warn", "Heads-up and Problem"))):
        duration = model.BASE_SECONDS[key] * percent / 100
        y = 319 + index * 58
        draw.text((meter_left, y), title, colors[key], label, anchor="ls")
        draw.text((meter_right, y), f"{duration:g} seconds", colors["fg"], label, anchor="rs")
        start, stop = (meter_left, y + 12), (meter_right, y + 12)
        draw.line((start, stop), fill="#3A465B", width=6)
        maximum = max(model.BASE_SECONDS.values()) * settings.DURATION_MAX / 100
        fill_x = round(meter_left + (meter_right - meter_left) * duration / maximum)
        draw.line((start, (fill_x, y + 12)), fill=colors[key], width=6)
    return canvas.convert("RGB").resize((771, 317), Image.Resampling.LANCZOS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("percent", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not settings.valid("duration", args.percent):
        parser.error("Percentage is outside the supported range.")
    preview(args.percent).save(args.output)


if __name__ == "__main__":
    main()
