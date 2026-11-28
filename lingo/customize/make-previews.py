#!/usr/bin/env python3
"""Render the Terminal page media from Lingo’s terminal artwork and ANSI renderer.

Run without arguments to regenerate the posters and WebP loops in customize/previews.
Use --pink VALUE --output FILE for a single rainbow text candidate on the golden-era palette.
Both modes use the same text sample, fonts, and glass background. Requires Pillow and the
fonts used by tools/ansi2png.py.
"""
import argparse
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

LINGO = Path(__file__).resolve().parent.parent
OUT = LINGO / "customize" / "previews"
sys.path.insert(0, str(LINGO / "lib"))
from lingo import prefs, term, welcome  # noqa: E402

W, H = 480, 270
SETS = ["rainbow", "deck", "synthwave", "sunset", "ice", "candy"]


def sgr(hexc: str) -> str:
    r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
    return f"\x1b[38;2;{r};{g};{b}m"


def grad(s: str, colors: list[str], bold: bool = False) -> str:
    vis = [c for c in s if c != " "]
    n, out, k = max(1, len(vis) - 1), [], 0
    for ch in s:
        if ch == " ":
            out.append(ch)
            continue
        out.append(sgr(term.along(colors, k / n)) + ("\x1b[1m" if bold else "") + ch)
        k += 1
    return "".join(out) + "\x1b[0m"


def terminal_frame(lines, cols, size):
    with tempfile.TemporaryDirectory() as td:
        src, png = Path(td) / "frame.txt", Path(td) / "frame.png"
        src.write_text("\n".join(lines) + "\n", encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(LINGO / "tools" / "ansi2png.py"), str(src), str(png),
                        "--cols", str(cols), "--size", str(size), "--alpha", "0.62"], check=True)
        with Image.open(png) as source:
            im = source.convert("RGB")
    canvas = Image.new("RGB", (W, H), im.getpixel((2, 2)))
    im.thumbnail((W, H), Image.LANCZOS)
    canvas.paste(im, ((W - im.width) // 2, (H - im.height) // 2))
    return canvas


def text_frame(mode, bias):
    cols = prefs.text_gradient(term.GOLDEN, mode, bias)
    return terminal_frame(["", "  " + grad("bro make wallpapers infinite", cols, True), "",
                           "  " + grad("◆ golden-era ▶ full-send", cols), "",
                           "  " + grad("━━━━━━━━━━━━━━━━━━━━━━━━━━━━", cols), ""], 32, 22)


def welcome_policies(pieces):
    font = ImageFont.truetype("/usr/share/fonts/TTF/JetBrainsMono-Regular.ttf", 16)
    for policy, sequence in (("random", ("neon", "cube", "neon", "sunset")),
                             ("daily", ("neon", "neon", "motif", "motif"))):
        frames = []
        for index, piece in enumerate(sequence):
            frame = pieces[piece].copy()
            draw = ImageDraw.Draw(frame)
            draw.rectangle((0, 0, W, 30), fill=term.GOLDEN["bg"])
            day = 1 if policy == "random" else 1 + index // 2
            launch = index + 1 if policy == "random" else 1 + index % 2
            draw.text((12, 4), f"Day {day}  ·  Launch {launch}", font=font, fill=term.GOLDEN["fg"])
            frames.append(frame)
        stem = OUT / f"welcome-{policy}"
        frames[0].save(stem.with_suffix(".webp"), save_all=True, append_images=frames[1:], duration=1050, loop=0,
                       lossless=True)
        poster = Image.new("RGB", (W, H))
        for i, frame in enumerate(frames):
            poster.paste(frame.resize((W // 2, H // 2), Image.LANCZOS), (i % 2 * W // 2, i // 2 * H // 2))
        poster.save(stem.with_suffix(".jpg"), quality=90)


def motion_frames():
    pal = dict(term.GOLDEN, art=prefs.text_gradient(term.GOLDEN, "rainbow", 0.25))
    canvas = welcome.Canvas(48, 24)
    welcome.piece_sunset(canvas, pal, random.Random(41))
    art = canvas.cells()
    footer = [" try: bro what can i say", sgr("#ff6ac1") + "❯\x1b[0m"]
    idle = terminal_frame(art + footer, 48, 15)
    idle.save(OUT / "motion.jpg", quality=90)
    frames = []
    for row, line in enumerate(art):
        lit = art.copy()
        lit[row] = welcome._brighten(line, 0.55)
        frames.append(terminal_frame(lit + footer, 48, 15))
    idle.save(OUT / "motion.webp", save_all=True, append_images=frames, duration=[1500] + [30] * len(art),
              loop=0, lossless=True)
    terminal_frame([footer[-1]] + [" "] * (len(art) + 1), 48, 15).save(OUT / "welcome-off.jpg", quality=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pink", type=float)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.pink is not None or args.output is not None:
        if args.output is None or args.pink is None or not 0 <= args.pink <= 1:
            parser.error("supply --pink in [0, 1] and --output PNG")
        text_frame("rainbow", args.pink).save(args.output, format="PNG")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    # Use the same word art that Lingo renders in a text-only terminal.
    os.environ["LINGO_NO_IMAGES"] = "1"
    palette = dict(term.GOLDEN, art=prefs.text_gradient(term.GOLDEN, "rainbow", 0.25), motif="ring")
    pieces = {}
    for p in welcome.PIECES:
        canvas = welcome.Canvas(60, 32)
        welcome.DRAW[p](canvas, palette, random.Random(41))
        im = terminal_frame(canvas.cells(), 60, 16)
        im.save(OUT / f"welcome-{p}.jpg", quality=86, optimize=True, progressive=True)
        pieces[p] = im
    for s in SETS:
        text_frame(s, 0.25).save(OUT / f"text-{s}.jpg", quality=88, optimize=True, progressive=True)
    welcome_policies(pieces)
    motion_frames()


if __name__ == "__main__":
    main()
