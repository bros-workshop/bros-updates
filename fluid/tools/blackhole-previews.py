#!/usr/bin/env python3
"""The Black hole's pictures on the Mouse effects page (fluid/previews/), drawn by the effect itself and bent by Outline's
own shader over Totality's picture. Headless, nothing live. Needs `make -C fluid fxbook` first (or FXBOOK=PATH).

    blackhole-previews.py            # mouse-blackhole.jpg and .mp4, blackhole-windows-on.jpg and -off.jpg
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FLUID = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(FLUID / "lib"))
import mouse  # noqa: E402

DECK = FLUID.parent / "longboard/decks/totality"
FXBOOK = os.environ.get("FXBOOK", str(FLUID / "tools/fxbook"))
OUT = FLUID / "previews"
# seconds, and where on a 960 x 540 desktop: in from the dark side, along the crown, and round the sun
TILE = "0 120 470\n.2 120 470\n.9 230 260\n1.7 420 130\n2.5 640 120\n3.2 850 250\n3.8 800 440\n4.6 560 505\n5.4 260 500\n6.0 120 470\n9 120 470\n"
STILL = "0 120 470\n.2 120 470\n1.4 330 170\n9 330 170\n"
TEXT = "0 120 60\n.2 120 60\n.9 250 118\n9 252 118\n"
ALONE = "0 250 118\n9 250 118\n"
WORDS = ("The Moon is four hundred times smaller than", "the Sun, and the Sun is four hundred times", "farther away. That is why one can cover the",
         "other exactly, and why, for two minutes, you", "can see the crown with your own eyes. The", "birds go quiet. The shadows sharpen. Then a",
         "single bead of light comes back, and it is", "over.")


def pointer(to, look):
    """The Deck's own two-color arrow, as an Outline cursor record (outline/FORMAT.md)."""
    gold, blue = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) + (255,) for c in look)
    big = Image.new("RGBA", (384, 384))
    draw = ImageDraw.Draw(big)
    tail, head = ([(x * 8, y * 8) for x, y in p] for p in (((14, 24), (19, 21), (26, 36), (20, 39)), ((4, 3), (31, 21), (18, 24), (10, 35))))
    for shape in (tail, head):
        draw.line([*shape, *shape[:2]], fill=(14, 10, 24, 255), width=24, joint="curve")
    draw.polygon(tail, fill=blue)
    draw.polygon(head, fill=gold)
    arrow = big.resize((48, 48), Image.LANCZOS).convert("RGBa").tobytes()
    to.write_bytes(struct.pack("<8sIIII5f", b"BROSCUR1", 1, 3, 48, 48, 3, 2, 1.5, 32, 32) + arrow)
    return to


def picture(size, to):
    Image.open(DECK / "wallpaper.jpg").convert("RGB").resize(size, Image.LANCZOS).save(to)
    return str(to)


def page(size, to):
    """One full window of text on the Deck's glass."""
    wide, high = size
    ground = Image.open(DECK / "wallpaper.jpg").convert("RGB").resize(size, Image.LANCZOS)
    glass = Image.blend(ground.filter(ImageFilter.GaussianBlur(wide / 40)), Image.new("RGB", size, "#080a14"), .72)
    mask = Image.new("L", size, 0)
    edge = (wide // 48, high // 27, wide - wide // 48, high - high // 27)
    ImageDraw.Draw(mask).rounded_rectangle(edge, wide // 40, fill=255)
    ground.paste(glass, mask=mask)
    draw = ImageDraw.Draw(ground)
    draw.rounded_rectangle(edge, wide // 40, outline="#c98f2e", width=max(1, wide // 384))
    font = ImageFont.truetype(subprocess.run(["fc-match", "-f", "%{file}", "Inter"], capture_output=True, text=True, check=True).stdout, high // 15)
    for i, line in enumerate(WORDS):
        draw.text((wide // 16, high // 10 + i * high // 10), line, font=font, fill="#ece4d2")
    ground.save(to)
    return str(to)


def frames(to, path, size, scale, first, last, every, back, *more, sun=True):
    """One run of the effect, in `to`."""
    to.mkdir()
    (to / "path").write_text(path)
    env = {**os.environ, "CF_CURSOR_SHAPE": str(to.parent / "pointer")}
    if sun:
        env["CF_SUN"] = mouse.SUNS["totality"]
    colors = subprocess.run([sys.executable, "-I", str(FLUID / "lib/mouse.py"), "colors", "blackhole", "deck", "totality"], capture_output=True, text=True, check=True).stdout
    subprocess.run([FXBOOK, "blackhole", str(to), "--size", size, "--scale", str(scale), "--path", str(to / "path"), "--from", str(first), "--frames", str(last), "--every",
                    str(every), "--seed", "5", "--pass", "--bg", back, *[w for line in colors.splitlines() if ".colors=" in line for w in ("--set", line)], *more], check=True, capture_output=True, text=True, env=env)
    return sorted(to.glob("f*.png"))


def main():
    with tempfile.TemporaryDirectory(prefix="blackhole.", dir=os.environ.get("TMPDIR")) as tmp:
        tmp = Path(tmp)
        pointer(tmp / "pointer", json.loads((DECK / "deck.json").read_text())["cursor"]["colors"])
        tile, text = picture((960, 540), tmp / "tile.png"), page((768, 432), tmp / "text.png")

        def still():
            Image.open(frames(tmp / "still", STILL, "960x540", 1, 108, 109, 1000, tile)[0]).convert("RGB").save(OUT / "mouse-blackhole.jpg", quality=90)

        def moving():
            frames(tmp / "loop", TILE, "960x540", 1, 12, 372, 2, tile)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "30", "-pattern_type", "glob", "-i", str(tmp / "loop/f*.png"), "-vf", "scale=640:360", "-c:v", "libx264", "-preset",
                            "veryslow", "-crf", "25", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(OUT / "mouse-blackhole.mp4")], check=True)

        def window(value):
            done = frames(tmp / value, TEXT if value == "on" else ALONE, "512x288", 1.5, 66, 67, 1000, text, "--window", "10,10,492,268", "--set", f"blackhole.windows={value}", sun=False)
            Image.open(done[0]).convert("RGB").resize((512, 288), Image.LANCZOS).save(OUT / f"blackhole-windows-{value}.jpg", quality=92)

        with ThreadPoolExecutor(2) as two:
            for done in [two.submit(still), two.submit(moving), two.submit(window, "on"), two.submit(window, "off")]:
                done.result()
    print(f"4 pictures, {sum(f.stat().st_size for f in OUT.glob('*blackhole*')) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
