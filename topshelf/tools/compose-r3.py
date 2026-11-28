#!/usr/bin/env python3
"""compose-r3.py - round-3 boards for topshelf/shots from the test bed's captures (test/shoot.sh r3* sets).

Panels are cropped by diffing each shot against a no-panel frame of the same scene (the bar row excluded)."""
import sys
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFont

S = Path(sys.argv[1] if len(sys.argv) > 1 else Path.home() / ".cache/hyprbro/tmp/topshelf/out/shots")
OUT = Path(__file__).resolve().parent.parent / "shots"
BG = (16, 14, 13)
try:
    FONT = ImageFont.truetype("/usr/share/fonts/TTF/Inter-Bold.ttf", 26)
    SMALL = ImageFont.truetype("/usr/share/fonts/TTF/Inter-Regular.ttf", 20)
except OSError:
    FONT = SMALL = ImageFont.load_default()


def panel_box(shot, base, pad=12):
    a, b = Image.open(shot).convert("RGB"), Image.open(base).convert("RGB")
    d = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 38 else 0)
    w, h = d.size
    d = d.crop((0, 58, w, h))
    box = d.getbbox()
    if box is None:
        return a, (0, 0, w, h)
    x0, y0, x1, y1 = box
    return a, (max(0, x0 - pad), max(0, y0 + 58 - pad - 40), min(w, x1 + pad), min(h, y1 + 58 + pad))


def board(items, title, name, cols, cell_w):
    crops = []
    for label, img in items:
        r = cell_w / img.width
        crops.append((label, img.resize((cell_w, int(img.height * r)), Image.LANCZOS)))
    rows = [crops[i:i + cols] for i in range(0, len(crops), cols)]
    row_h = [max(c[1].height for c in row) + 44 for row in rows]
    W = cols * cell_w + (cols + 1) * 24
    H = 70 + sum(row_h) + 24
    out = Image.new("RGB", (W, H), BG)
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
    base = S / "r3-bar-final.png"
    # 91: before/after (round 2 panels vs house geometry)
    items = []
    for p in ("audio", "wifi", "shelf"):
        after, box = panel_box(S / f"r3-panel-after-{p}.png", base)
        # the "before" shots predate the scene (no common base frame); the panel sits in the same place
        before = Image.open(S / f"r3-panel-before-{p}.png").convert("RGB")
        items.append((f"{p} - round 2", before.crop(box)))
        items.append((f"{p} - round 3 (chamfered, rainbow selection)", after.crop(box)))
    board(items, "Top Shelf panels: before / after (HOUSE-STYLE 8, not boxy)", "91-panels-before-after.webp", 2, 560)
    # 93: the click map's new panels and modes
    items = []
    for p, label in (("notifications", "bell -> notifications"), ("calendar", "clock -> calendar"), ("media", "media -> media"),
                     ("customize", "middle click / shelf -> HyprBro Customize"), ("mixer", "audio 'full mixer'"),
                     ("network", "Wi-Fi 'network settings'")):
        img, box = panel_box(S / f"r3-panel-{p}.png", base)
        items.append((label, img.crop(box)))
    board(items, "No click leads to a stock panel: the new house panels", "93-house-panels.webp", 3, 460)
    # 92: sparkline treatments (bar crops)
    items = []
    for k, label in (("rainbow-split", "rainbow by value · network: down cool / up warm (default)"),
                     ("rainbow-mirror", "rainbow by value · network mirrored (up below the line)"),
                     ("time-split", "rainbow along time"), ("accent-accent", "one color (round 2)")):
        im = Image.open(S / f"r3-spark-{k}.png").convert("RGB")
        items.append((label, im.crop((560, 0, 1700, 54))))
    board(items, "Sparklines: the deck rainbow (and what the blue graph was)", "92-sparkline-options.webp", 1, 1400)
    # 94: the bar
    im = Image.open(base).convert("RGB")
    board([("PWR (was PKG) with hover text · rainbow sparklines · gem workspaces · the chip opens the shelf",
            im.crop((0, 0, 1920, 54)))], "Top Shelf bar, round 3", "94-bar-r3.webp", 1, 1800)


if __name__ == "__main__":
    main()
