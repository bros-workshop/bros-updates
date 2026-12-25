#!/usr/bin/env python3
"""Build the Cursor page specimens from the same frames and clock as the installed themes."""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw

import render_looks as render

SIZES = (32, 48, 64, 72, 96)
MODES = ("full", "chill", "still")
BG = "#101620"
SURFACE = "#1e2939"
INK = "#ecf4ff"
MUTED = "#adbed0"
ACCENT = "#6adcd5"


def label(draw, xy, text, size, color=INK, anchor=None):
    draw.text(xy, text, font=render.B._font(size), fill=color, anchor=anchor)


def pointer(shape, size, paint, phase=.08):
    return render.frame(shape, size, paint, phase, motion=True)


def put(frame, cursor, xy):
    frame.paste(cursor, xy, cursor)


def sizes(out, shape, paint):
    rendered = {size: pointer(shape, size, paint) for size in SIZES}
    for selected in SIZES:
        im = Image.new("RGB", (640, 360), BG)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((16, 12, 624, 192), 12, fill=SURFACE, outline="#506078")
        label(d, (37, 25), "Files", 20)
        d.line((32, 58, 610, 58), fill="#44516a")
        for i, name in enumerate(("Documents", "Downloads", "Pictures")):
            y = 78 + i * 38
            if i == 1:
                d.rounded_rectangle((30, y - 6, 609, y + 25), 7, fill="#30485f")
            d.rounded_rectangle((42, y + 3, 66, y + 18), 2, fill="#6ec4ca")
            d.rectangle((43, y, 53, y + 4), fill="#6ec4ca")
            label(d, (79, y - 1), name, 17)
        tip = render.B.hotspot_px(shape, selected)
        put(im, rendered[selected], (435 - tip[0], 117 - tip[1]))
        for i, size in enumerate(SIZES):
            cx = 64 + i * 128
            if size == selected:
                d.rounded_rectangle((cx - 55, 200, cx + 55, 350), 11, outline=ACCENT, width=2)
            put(im, rendered[size], (cx - size // 2, 260 - size // 2))
            label(d, (cx, 328), f"{size} px", 18, ACCENT if size == selected else MUTED, "mm")
        im.save(out / f"size-{selected}.webp", quality=94)


def buttons(out):
    for mode in ("righty", "lefty"):
        im = Image.new("RGB", (384, 216), BG)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((138, 17, 246, 193), 51, fill=SURFACE, outline=MUTED, width=2)
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((141, 20, 243, 190), 49, fill=255)
        paint = Image.new("RGB", im.size, ACCENT)
        bounds = (141, 20, 191, 91) if mode == "righty" else (193, 20, 244, 91)
        im.paste(paint.crop(bounds), bounds, mask.crop(bounds))
        d.rounded_rectangle((187, 38, 197, 68), 5, fill=BG)
        im.save(out / f"button-{mode}.webp", quality=92)


def tilt(out, paint):
    cell = 112
    atlas = Image.new("RGBA", (cell * 8, cell * 7))
    for angle in range(51):
        shape = render.S.make_set("sharp", angle, False)[0]
        cursor = pointer(shape, cell, paint)
        atlas.paste(cursor, (angle % 8 * cell, angle // 8 * cell))
    atlas.save(out / "tilt - atlas.webp", lossless=True, method=4)


def animations(out, shape, paint, fps):
    phases = [render.B.phases(mode, fps) for mode in MODES]
    clocks = [render.naming.timing(mode, fps)[1] for mode in MODES]
    art = [[pointer(shape, 92, paint, p) for p in series] for series in phases]
    cycle = len(phases[0]) * clocks[0]
    # Sample both moving variants on the Full clock. Sub-millisecond differences
    # between rounded native delays would make image players stall on tiny frames.
    times = list(range(0, cycle + 1, clocks[0]))

    def index(mode, time):
        return time // clocks[mode] % len(art[mode]) if clocks[mode] else 0

    def panel(selected, t):
        image = Image.new("RGB", (480, 270), BG)
        d = ImageDraw.Draw(image)
        for i, mode in enumerate(MODES):
            x = 12 + i * 155
            d.rounded_rectangle((x, 10, x + 145, 256), 8, fill=SURFACE,
                                outline=ACCENT if i == selected else "#344255", width=2)
            label(d, (x + 72, 34), mode.title(), 20, ACCENT if i == selected else INK, "mm")
            put(image, art[i][index(i, t)], (x + 29, 55))
            # Sample the same instants, even on a still or reduced-motion display.
            for j, offset in enumerate((0, clocks[0], 2 * clocks[0], 3 * clocks[0])):
                small = art[i][index(i, offset)].resize((32, 32), Image.Resampling.LANCZOS)
                put(image, small, (x + 6 + j * 34, 176))
            label(d, (x + 72, 228), f"{round(1000 / clocks[i], 1):g} fps" if clocks[i] else "Fixed", 16, MUTED, "mm")
        return image

    for i, mode in enumerate(MODES):
        seq = [panel(i, t) for t in times[:-1]]
        seq[0].save(out / f"motion-{mode}.jpg", quality=92)
        seq[0].save(out / f"motion-{mode}.webp", save_all=True, append_images=seq[1:], loop=0,
                    duration=[b - a for a, b in zip(times, times[1:])], lossless=True, method=4)


def tiles(out, deck):
    """The small picture on each choice: the pointer itself, with nothing printed on it."""
    width, height = 288, 146
    glass = render._glass_bg(width, height)
    cursors = render.S.by_name(render.S.make_set("sharp"))
    rainbow = render.paint_for("rainbow", deck)
    fps = render.naming.deck_border_fps(deck)

    def save(name, art, gap=26):
        # Centered on the pointer without its glow; its own square leans to the hot spot.
        boxes = [im.getchannel("A").point(lambda a: 255 * (a > 160)).getbbox() for im in art]
        x = (width - sum(b[2] - b[0] for b in boxes) - gap * (len(art) - 1)) // 2
        image = glass.copy()
        for im, b in zip(art, boxes):
            put(image, im, (x - b[0], (height - (b[3] - b[1])) // 2 - b[1]))
            x += b[2] - b[0] + gap
        image.save(out / f"tile-{name}.jpg", quality=92)

    for look in render.L.ORDER:
        paint = render.paint_for(look, deck)
        save(f"look-{look}", [pointer(cursors[n], 128, paint) for n in ("default", "pointer")])
    for size in SIZES:
        save(f"size-{size}", [pointer(cursors["default"], size * 4 // 3, rainbow)])
    # How many pictures each one draws in the same moment.
    for mode, count in zip(MODES, (4, 2, 1)):
        phases = render.B.phases(mode, fps)
        save(f"motion-{mode}", [pointer(cursors["default"], 84, rainbow, phases[i * len(phases) // count])
                                  for i in range(count)], gap=8)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--deck", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    deck = render.fitdeck.load(args.deck)
    paint = render.paint_for("rainbow", deck)
    shape = render.S.make_set("sharp")[0]
    sizes(args.output, shape, paint)
    buttons(args.output)
    tilt(args.output, paint)
    animations(args.output, shape, paint, render.naming.deck_border_fps(deck))
    tiles(args.output, deck)
