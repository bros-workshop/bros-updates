"""Produce the offline previews used by both Studio and Welcome."""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import actor

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
parser.add_argument("--review-sheet", type=Path)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
W, H = 384, 216
FLOOR = 190
deck = json.loads((ROOT.parent / "longboard/decks/golden-era/deck.json").read_text())
deck["name"] = "golden-era"


def window(draw, rect, active=False):
    x, y, w, h = rect
    draw.rounded_rectangle((x, y, x+w, y+h), radius=9,
                           fill="#35263d" if active else "#231e35",
                           outline="#f1bd7d" if active else "#7a64b6",
                           width=3 if active else 1)
    color = "#ebbb8f" if active else "#64577c"
    draw.line((x+14, y+14, x+w-14, y+14), fill=color, width=3)
    for offset, end in ((29, .76), (38, .63)):
        draw.line((x+14, y+offset, x+int(w*end), y+offset), fill="#685975", width=3)


def frame(height, pose, zoom, focus=None, comparison=False):
    image = Image.new("RGB", (W, H), "#14101e")
    draw = ImageDraw.Draw(image)
    for y in range(FLOOR):
        draw.line((0, y, W, y), fill=(22 + y//15, 17 + y//20, 35 + y//8))
    draw.rectangle((0, 0, W, 18), fill="#232034")
    draw.rectangle((0, FLOOR, W, H), fill="#21192b")
    draw.line((0, FLOOR, W, FLOOR), fill="#514268", width=1)
    if comparison:
        window(draw, (16, 48, 110, 75), focus == "left")
        window(draw, (258, 48, 110, 75), focus == "right")
        x = W // 2
    else:
        window(draw, (24, 45, 179, 126))
        x = 277
    if pose:
        # Cairo draws paths at the requested pixel density. The placement
        # below only translates the resulting pixels onto the preview plate.
        sprite = actor.draw.surface_to_pil(actor.render(deck, height, pose, density=zoom))
        y = FLOOR + 1 - sprite.height
        if pose == "standing":
            y = FLOOR + 1 - sprite.getbbox()[3]
        image.paste(sprite, (x-sprite.width//2, y), sprite)
    return image


def preview(name, height, poses, durations, *, zoom=1, focuses=None, poster=None):
    images = [frame(height, pose, zoom, focuses[i] if focuses else None, focuses is not None)
              for i, pose in enumerate(poses)]
    images[0].save(args.output / f"{name}.webp", save_all=len(images) > 1, append_images=images[1:],
                   duration=durations, loop=0, lossless=True)
    if poster is not None:
        images[poster].save(args.output / f"{name}.png")


preview("off", 72, [None], [1000])
preview("on", 72, ["standing", "left", "standing", "sleep"], [850, 600, 700, 1500], poster=0)
for height in (64, 72, 80):
    preview(str(height), height, ["standing"], [1000])
shoe = [f"idle_{i}" for i in range(0, actor.POSES["idle"]["frames"], 2)]
preview("idle", 72, ["standing", *shoe, "standing"], [700]+[200]*len(shoe)+[700], zoom=1.9, poster=19)
# The same desk, focus shift and timing isolate the head motion.
timing = [800, 1450, 650, 1450, 800]
focuses = [None, "left", None, "right", None]
preview("motion", 72, ["standing", "left", "standing", "right", "standing"],
        timing, zoom=1.92, focuses=focuses, poster=3)
preview("reduced", 72, ["standing", "eye_left", "standing", "eye_right", "standing"],
        timing, zoom=1.92, focuses=focuses, poster=3)
preview("still", 72, ["standing"], [1000])
preview("held", 72, ["standing", "rising", "held", "rising", "standing"],
        [550, 140, 1150, 140, 500], zoom=1.35, poster=2)

if args.review_sheet:
    samples = [
        ("64 px", "64", 0), ("72 px", "72", 0), ("80 px", "80", 0),
        ("Normal motion", "motion", 3), ("Reduced motion", "reduced", 3), ("72 px asleep", "on", 3),
        ("Idle moments", "idle", 19), ("Pick him up", "held", 2), ("Off", "off", 0),
    ]
    # Resize down, as the Studio tile does, and retain the full decoded frame next to it.
    cell_width, cell_height = W + 100, H + 22
    sheet = Image.new("RGB", (cell_width*3, cell_height*3), "#17121e")
    labels = ImageDraw.Draw(sheet)
    for i, (label, name, index) in enumerate(samples):
        with Image.open(args.output / f"{name}.webp") as asset:
            asset.seek(index)
            tile = asset.convert("RGB")
        x, y = (i % 3)*cell_width, (i // 3)*cell_height
        sheet.paste(tile, (x, y))
        sheet.paste(tile.resize((96, 54), Image.Resampling.LANCZOS), (x+W+2, y+84))
        labels.text((x+8, y+H+3), label, fill="white")
    sheet.save(args.review_sheet)
