"""Render Studio's offline desktop samples with the worker's House model."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import actor
from figure import Renderer
from moves import pose, travel


@lru_cache
def desktop(game):
    """One full tiled window, ten pixels from the bar and the screen edges."""
    with Image.open(ROOT.parent / "qoopa/assets/house-stock.jpg") as photo:
        image = ImageOps.fit(photo, (640, 360)).convert("RGB")
    d = ImageDraw.Draw(image)

    def text(x, y, s, color="#e4eaf7", size=13, bold=False, anchor="lm"):
        font = ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)
        d.text((x, y), s, fill=color, font=font, anchor=anchor)

    d.rectangle((0, 0, 639, 27), "#111326")
    text(13, 14, "BrOS", "#84e3ed", bold=True)
    for i in range(4):
        x = 69 + i * 17
        d.ellipse((x, 10, x+7, 17), "#f8c979" if not i else "#5b607c")
    text(320, 14, "Wed, Dec 16    10:42", anchor="mm", size=12)
    text(622, 14, "Wi-Fi      82%", anchor="rm", size=12)
    d.rounded_rectangle((10, 38, 629, 349), 12, "#1a2034", "#88cbd9", 2)
    if game:
        text(320, 65, "03     •     02", size=20, bold=True, anchor="mm")
        d.rounded_rectangle((32, 92, 607, 325), 10, "#123c44", "#68bcae", 2)
        d.line((320, 94, 320, 323), "#68bcae", 2)
        d.ellipse((268, 157, 372, 261), outline="#68bcae", width=2)
        for x, y in [(55, 140), (570, 184)]:
            d.rounded_rectangle((x, y, x+10, y+56), 5, "#ecf7ff")
        d.ellipse((388, 143, 403, 158), "#ffd586")
        return image

    text(28, 60, "Files", bold=True)
    text(169, 60, "‹     ›", size=21)
    d.rounded_rectangle((226, 47, 564, 73), 7, "#101729")
    text(239, 60, "Home    /    Projects", size=12)
    text(587, 60, "☰", size=16)
    d.line((12, 82, 627, 82), "#37405b")
    d.rectangle((12, 83, 149, 336), "#151b2d")
    text(27, 105, "Places", "#939ebb", 12, True)
    for i, label in enumerate(["Home", "Projects", "Downloads", "Pictures", "Music", "Trash"]):
        y = 134 + i*30
        if i == 1:
            d.rounded_rectangle((18, y-13, 142, y+13), 6, "#344569")
        text(28, y, ["⌂", "▣", "↓", "▧", "♫", "♲"][i], "#87d9ec", 16)
        text(52, y, label)
    for i, (label, color) in enumerate(zip(["Artwork", "Mixes", "Notes", "Photos"],
                                          ["#72cde2", "#b7a1ff", "#efb06b", "#80d5ae"])):
        x = 185 + i*110
        d.rounded_rectangle((x, 111, x+25, 126), 4, color)
        d.rounded_rectangle((x, 117, x+58, 154), 5, color)
        d.rounded_rectangle((x+4, 122, x+54, 141), 3, "#d9e7fa")
        d.rounded_rectangle((x, 127, x+58, 155), 4, color)
        text(x+29, 173, label, anchor="mm")
    text(169, 332, "4 folders", "#9aa9c9", 11)
    return image


def frame(renderer, name, t):
    game = name.startswith("games-")
    image = desktop(game).copy()
    if name in ("off", "games-yield"):
        return image
    x, y = 551, 348
    height = int(name) if name.isdecimal() else 80
    body, clip = pose("neutral"), "idle"
    if name == "world-camp":
        body, clip, x, y = pose("camp_sit"), "mapped", 438, 295
        body["_beat"] = ("floor_sit", 1.5, {"variant": 0, "dim": 0})
    elif name == "on-foot":
        clip, x = "walk", round(285 + 125*t)
    elif name == "quick":
        body, (x, y) = travel("magic", t, (285, y), (535, y), height)
        clip = "mapped"
    elif name == "held":
        body, clip, x = "held", "mapped", 420
        y -= round(53 * min(1, t, 3-t))
    elif name == "reduced":
        body, clip = ("eye_right" if 1 <= t < 2.6 else "standing"), "mapped"
    elif name == "idle":
        clip = "sack"
    surface = actor.render({}, height, body, density=2, renderer=renderer,
                           sample=(clip, t, 0), look=("house", "fire", False, 50, name == "reduced"))
    if renderer.failed:
        raise RuntimeError("The House preview requires a working offscreen figure renderer")
    sprite = actor.draw.surface_to_pil(surface)
    sprite = sprite.resize((sprite.width//2, sprite.height//2), Image.Resampling.LANCZOS)
    if name == "world-camp":
        ImageDraw.Draw(image).ellipse((x-31, y-8, x+30, y+1), "#101527")
    if name == "held":
        tip = y - 85
        ImageDraw.Draw(image).polygon([(x, tip), (x+6, tip-19), (x+9, tip-12),
                                       (x+17, tip-11)], fill="white", outline="#111326")
    image.paste(sprite, (round(x)-sprite.width//2, round(y)-sprite.height), sprite)
    return image


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--review-sheet", type=Path)
    parser.add_argument("--games-only", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    renderer = Renderer()
    posters = []
    samples = {"games-yield": 1, "games-show": 1}
    if not args.games_only:
        samples.update({"off": 1, "on": 20, "64": 1, "72": 1, "80": 1, "still": 1,
                        "world-camp": 1, "motion": 20, "reduced": 20, "held": 16,
                        "idle": 24, "on-foot": 21, "quick": 13})
    for name, count in samples.items():
        dt = {"quick": .05, "on-foot": .1, "idle": .15}.get(name, .2)
        frames = [frame(renderer, name, i*dt) for i in range(count)]
        still = frames[{"motion": 9, "reduced": 9, "on-foot": 7, "held": 7, "idle": 12,
                        "quick": 12, "on": 2}.get(name, 0)]
        still.save(args.output / (name + ".png"))
        posters.append(still)
        if count > 1:
            times = [round(dt*1000)] * count
            if name in ("quick", "on-foot"):
                times[0] += 500
                times[-1] += 750
            frames[0].save(args.output / (name + ".gif"), save_all=True, append_images=frames[1:],
                           duration=times, loop=0)
    if args.review_sheet:
        sheet = Image.new("RGB", (960, 180*((len(posters)+2)//3)))
        for i, poster in enumerate(posters):
            sheet.paste(poster.resize((320, 180)), (i%3*320, i//3*180))
        sheet.save(args.review_sheet)


if __name__ == "__main__":
    main()
