"""Show authored Drip weights and app routes alongside production effect captures."""
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
MEDIA = HERE / "previews"
sys.path.insert(0, str(HERE.parent))
from settings import DEFAULTS, checked_weights, resolved


def text(draw, x, y, caption, size=18, color="#f0f2fb"):
    font = ImageFont.truetype("DejaVuSans.ttf", size)
    while draw.textlength(caption, font=font) > 536 - x:
        caption = caption[:-2] + "…" if not caption.endswith("…") else caption[:-3] + "…"
    draw.text((x, y), caption, font=font, fill=color)


def thumbnail(image, kind, x, y, width=112):
    if kind in ("none", "off", "inherit", "shuffle", "random"):
        return
    preview = MEDIA / f"fx-{kind}.jpg"
    if preview.is_file():
        with Image.open(preview) as frame:
            image.paste(ImageOps.fit(frame, (width, 48)), (x, y))


def weights(image, direction, value):
    draw = ImageDraw.Draw(image)
    try:
        checked_weights(direction, value)
    except ValueError as error:
        text(draw, 20, 28, "Enter effect:weight pairs", 25)
        text(draw, 20, 76, str(error), 17)
        return
    amounts = {}
    withheld = []
    allow_glitch = resolved()["glitch_opt_in"]
    for token in re.split(r"[ ,;\t]+", value.strip().lower()):
        name, sep, raw = token.partition(":")
        if name in ("glitchout", "glitch_out"):
            name = "glitch-out"
        weight = float(raw) if sep else 1
        if weight <= 0:
            continue
        if name in ("glitch", "glitch-out") and not allow_glitch:
            withheld.append(name)
            continue
        amounts[name] = amounts.get(name, 0) + weight
    if amounts:
        text(draw, 20, 18, "Relative draw weights", 25)
    else:
        text(draw, 20, 18, "Default weights fallback", 25)
        defaults = (pair.split(":") for pair in DEFAULTS["random_" + direction].split())
        amounts = {name: float(weight) for name, weight in defaults if not name.startswith("glitch")}
    high = max(amounts.values())
    columns = 1 if len(amounts) <= 4 else 2
    for n, (effect, amount) in enumerate(amounts.items()):
        x, y = 20 + n % columns * 270, 61 + n // columns * 54
        thumbnail(image, effect, x, y, 88)
        text(draw, x + 98, y, f"{effect.replace('-', ' ').title()}  ·  {amount:g}")
        draw.rectangle((x + 98, y + 30, x + 98 + 140 * amount / high, y + 39), fill="#7dddc8")
    if withheld:
        text(draw, 20, 288, "Glitch needs permission for weighted draws", 16)


def rules(image, entries):
    draw = ImageDraw.Draw(image)
    text(draw, 20, 18, "App rules · first match wins", 25)
    for n, (matcher, fields) in enumerate(list(entries.items())[:3]):
        if not isinstance(fields, dict):
            continue
        y = 58 + 72 * n
        text(draw, 20, y, matcher, 17)
        for x, direction in ((20, "open"), (284, "close")):
            kind = fields.get(direction, "inherit")
            seconds = fields.get(direction + "_duration", fields.get("duration", 0))
            timing = f" · {seconds:g} s" if seconds else ""
            text(draw, x, y + 25, f"{direction.title()}  {kind}{timing}", 16)
            thumbnail(image, kind, x + 163, y + 13, 84)
    if len(entries) > 3:
        text(draw, 20, 288, f"{len(entries) - 3} additional rules", 16)


def main():
    key, raw, output = sys.argv[1:]
    value = json.loads(raw)
    image = Image.new("RGB", (576, 324), "#1b202c")
    if key == "per_app":
        if not value:
            image = Image.open(MEDIA / "per-app.jpg")
        else:
            rules(image, value)
    else:
        weights(image, key.removeprefix("random_"), value)
    image.save(output, "PNG")


if __name__ == "__main__":
    main()
