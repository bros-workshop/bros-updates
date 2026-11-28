#!/usr/bin/env python3
"""compose-r4.py - round-4 boards for topshelf/shots from the test bed's captures (test/shoot.sh r4customize,
the dense-bar shots). Fixture/sandbox data only (no real devices or networks)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

S = Path.home() / ".cache/hyprbro/tmp/topshelf/out/shots"
OUT = Path(__file__).resolve().parent.parent / "shots"
BG = (16, 14, 13)
try:
    FONT = ImageFont.truetype("/usr/share/fonts/TTF/Inter-Bold.ttf", 26)
    SMALL = ImageFont.truetype("/usr/share/fonts/TTF/Inter-Regular.ttf", 19)
except OSError:
    FONT = SMALL = ImageFont.load_default()


def board(items, title, name, cols, cell_w):
    crops = [(label, img.resize((cell_w, int(img.height * cell_w / img.width)), Image.LANCZOS)) for label, img in items]
    rows = [crops[i:i + cols] for i in range(0, len(crops), cols)]
    row_h = [max(c[1].height for c in row) + 44 for row in rows]
    out = Image.new("RGB", (cols * cell_w + (cols + 1) * 24, 70 + sum(row_h) + 24), BG)
    dr = ImageDraw.Draw(out)
    dr.text((24, 20), title, fill=(56, 217, 222), font=FONT)
    y = 70
    for row, rh in zip(rows, row_h):
        for i, (label, im) in enumerate(row):
            x = 24 + i * (cell_w + 24)
            dr.text((x, y), label, fill=(220, 214, 205), font=SMALL)
            out.paste(im, (x, y + 30))
        y += rh
    out.save(OUT / name, quality=88)
    print("wrote", OUT / name, out.size)


def main():
    crop = (440, 40, 1480, 1080)
    items = [(lbl, Image.open(S / f"r4-customize-{k}.png").convert("RGB").crop(crop)) for k, lbl in (
        ("longboard-1", "Decks: ride a deck from its preview card"), ("kickflip-1", "Cube (kickflip): turning"),
        ("drip-2", "Effects (drip): per-app rules"), ("bouncer-1", "Lock screen (Bouncer's shape): 16:9 tiles, try"),
        ("lingo-1", "Terminal: lingo's own page"), ("topshelf-1", "Top Shelf"))]
    board(items, "HyprBro Customize: every component's page", "110-customize-pages.webp", 3, 470)
    bars = [("4 tray items, full-send, 1280 logical px (laptop ×1.5, UI 1.2)", Image.open(S / "r4-bar-dense.png").convert("RGB").crop((0, 0, 1920, 56))),
            ("+ a track playing", Image.open(S / "r4-bar-dense-media.png").convert("RGB").crop((0, 0, 1920, 56))),
            ("the island's notification card over it (the center stage is narrower than the card)", Image.open(S / "r4-dense-notify.png").convert("RGB").crop((0, 0, 1920, 140)))]
    board(bars, "Right cluster at the laptop's width, tray populated", "111-dense-bar.webp", 1, 1800)


if __name__ == "__main__":
    main()
