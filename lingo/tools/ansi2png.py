#!/usr/bin/env python3
"""Render terminal output (ANSI SGR: truecolor/256/16, bold, bg) to a PNG, for quick looks and snapshots.

  ansi2png.py IN.txt OUT.png [--cols N] [--bg #0b0d12] [--fg #e8ecf4] [--size 15] [--alpha 0.62]
  --alpha < 1 paints the default background translucent over a dark "glass" backdrop (an approximation of
  the HyprBro terminal over a blurred wallpaper), only for looking at it. Dev tool: needs python-pillow.
"""
import argparse
import re
import sys
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

LINGO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(LINGO / "lib"), str(LINGO.parent / "core/lib")]
from lingo.welcome import OCT  # noqa: E402

# No font has the octants the welcome art is lettered in: kitty draws them itself, and so does this.
OCTANTS = {ch: bits for bits, ch in OCT.items() if ch != " "}

FONTS = {
    "regular": ["/usr/share/fonts/TTF/JetBrainsMono-Regular.ttf"],
    "bold": ["/usr/share/fonts/TTF/JetBrainsMono-Bold.ttf"],
    "fallback": ["/usr/share/fonts/TTF/SymbolsNerdFontMono-Regular.ttf", "/usr/share/fonts/noto/NotoSansSymbols2-Regular.ttf",
                 "/usr/share/fonts/noto/NotoSansSymbols-Regular.ttf", "/usr/share/fonts/TTF/DejaVuSansMono.ttf"],
}
BASE16 = ["#1b1e28", "#ff5c57", "#5af78e", "#f3f99d", "#57c7ff", "#ff6ac1", "#9aedfe", "#e8ecf4",
          "#686868", "#ff5c57", "#5af78e", "#f3f99d", "#57c7ff", "#ff6ac1", "#9aedfe", "#ffffff"]


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def c256(n):
    if n < 16:
        return hexrgb(BASE16[n])
    if n < 232:
        n -= 16
        f = lambda v: 0 if v == 0 else 55 + v * 40  # noqa: E731
        return (f(n // 36), f((n // 6) % 6), f(n % 6))
    v = 8 + (n - 232) * 10
    return (v, v, v)


def cw(ch):
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


SGR = re.compile(r"\x1b\[([0-9;:]*)m")
OTHER = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


def parse(text, fg0, bg0):
    rows = []
    for line in text.split("\n"):
        cells = []
        fg, bg, bold = None, None, False
        pos = 0
        line = OTHER.sub(lambda m: "" if not m.group(0).endswith("m") else m.group(0), line)
        for m in SGR.finditer(line + "\x1b[m"):
            for ch in line[pos:m.start()]:
                cells.append((ch, fg, bg, bold))
                if cw(ch) == 2:
                    cells.append(("", fg, bg, bold))
            pos = m.end()
            ps = [int(x) if x else 0 for x in re.split("[;:]", m.group(1))] if m.group(1) else [0]
            i = 0
            while i < len(ps):
                v = ps[i]
                if v == 0:
                    fg, bg, bold = None, None, False
                elif v == 1:
                    bold = True
                elif v == 22:
                    bold = False
                elif v in (38, 48) and i + 1 < len(ps):
                    if ps[i + 1] == 2 and i + 4 < len(ps):
                        col = tuple(ps[i + 2:i + 5])
                        i += 4
                    elif ps[i + 1] == 5 and i + 2 < len(ps):
                        col = c256(ps[i + 2])
                        i += 2
                    else:
                        col = None
                    if v == 38:
                        fg = col
                    else:
                        bg = col
                elif 30 <= v <= 37:
                    fg = hexrgb(BASE16[v - 30])
                elif 90 <= v <= 97:
                    fg = hexrgb(BASE16[v - 90 + 8])
                elif 40 <= v <= 47:
                    bg = hexrgb(BASE16[v - 40])
                elif 100 <= v <= 107:
                    bg = hexrgb(BASE16[v - 100 + 8])
                elif v == 39:
                    fg = None
                elif v == 49:
                    bg = None
                i += 1
        rows.append(cells)
    while rows and not rows[-1]:
        rows.pop()
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--cols", type=int, default=0)
    ap.add_argument("--bg", default="#0b0d12")
    ap.add_argument("--fg", default="#e8ecf4")
    ap.add_argument("--size", type=int, default=15)
    ap.add_argument("--alpha", type=float, default=1.0)
    ap.add_argument("--pad", type=int, default=18)
    a = ap.parse_args()
    text = open(a.inp, encoding="utf-8", errors="replace").read()
    fg0, bg0 = hexrgb(a.fg), hexrgb(a.bg)
    rows = parse(text, fg0, bg0)
    fr = ImageFont.truetype(FONTS["regular"][0], a.size)
    fb = ImageFont.truetype(FONTS["bold"][0], a.size)
    fbs = [ImageFont.truetype(f, a.size) for f in FONTS["fallback"]]
    asc, desc = fr.getmetrics()
    chw = round(fr.getlength("M"))
    chh = asc + desc + 3
    cols = a.cols or max((len(r) for r in rows), default=80)
    W, H = cols * chw + 2 * a.pad, len(rows) * chh + 2 * a.pad
    if a.alpha < 1:
        # a dark blurred "wallpaper" with a faint luminous ribbon, then the translucent terminal bg over it
        img = Image.new("RGB", (W, H), (6, 8, 14))
        d0 = ImageDraw.Draw(img)
        for x in range(W):
            t = x / W
            y = int(H * (0.62 - 0.25 * t))
            col = (int(70 + 120 * t), int(40 + 30 * (1 - t)), int(120 + 80 * (1 - t)))
            d0.ellipse([x - 90, y - 90, x + 90, y + 90], fill=tuple(int(c * 0.35) for c in col))
        from PIL import ImageFilter
        img = img.filter(ImageFilter.GaussianBlur(40))
        over = Image.new("RGB", (W, H), bg0)
        img = Image.blend(img, over, a.alpha)
    else:
        img = Image.new("RGB", (W, H), bg0)
    d = ImageDraw.Draw(img)

    def font_for(ch, bold):
        f = fb if bold else fr
        try:
            if f.getmask(ch).getbbox() is not None or ch == " ":
                # JetBrains Mono maps missing glyphs to .notdef with a box; check the cmap via getbbox of a known-missing
                return f
        except Exception:  # noqa: BLE001
            pass
        for ff in fbs:
            try:
                if ff.getmask(ch).getbbox() is not None:
                    return ff
            except Exception:  # noqa: BLE001
                continue
        return f

    cmap = set()
    try:
        from fontTools.ttLib import TTFont  # optional, exact coverage
        for t in TTFont(FONTS["regular"][0])["cmap"].tables:
            cmap |= set(t.cmap.keys())
    except Exception:  # noqa: BLE001
        cmap = None
    for y, row in enumerate(rows):
        for x, (ch, fg, bg, bold) in enumerate(row):
            px, py = a.pad + x * chw, a.pad + y * chh
            if bg is not None:
                d.rectangle([px, py, px + chw * (2 if cw(ch) == 2 else 1), py + chh], fill=bg)
            if not ch or ch == " ":
                continue
            if cmap is not None:
                f = (fb if bold else fr) if ord(ch) in cmap else next((ff for ff in fbs if ff.getmask(ch).getbbox()), fr)
            else:
                f = font_for(ch, bold)
            col = fg or fg0
            if ch in "█▀▄▔▌▎━─│╭╮╰╯":
                # block/box glyphs: draw geometrically so they tile without gaps
                x0, x1, y0, y1 = px, px + chw, py, py + chh
                if ch == "█":
                    d.rectangle([x0, y0, x1, y1], fill=col)
                elif ch == "▀":
                    d.rectangle([x0, y0, x1, y0 + chh // 2], fill=col)
                elif ch == "▄":
                    d.rectangle([x0, y0 + chh // 2, x1, y1], fill=col)
                elif ch == "▔":
                    d.rectangle([x0, y0, x1, y0 + max(1, chh // 8)], fill=col)
                elif ch == "▌":
                    d.rectangle([x0, y0, x0 + chw // 2, y1], fill=col)
                elif ch == "▎":
                    d.rectangle([x0, y0, x0 + chw // 4, y1], fill=col)
                elif ch in "━─":
                    t = 2 if ch == "━" else 1
                    d.rectangle([x0, y0 + chh // 2 - t // 2, x1, y0 + chh // 2 + (t - 1)], fill=col)
                elif ch == "│":
                    d.rectangle([x0 + chw // 2, y0, x0 + chw // 2, y1], fill=col)
                else:
                    mx, my = x0 + chw // 2, y0 + chh // 2
                    r = chw // 2
                    if ch == "╭":
                        d.arc([mx, my, mx + 2 * r, my + 2 * r], 180, 270, fill=col)
                        d.line([mx, my + r, mx, y1], fill=col)
                        d.line([mx + r, my, x1, my], fill=col)
                    elif ch == "╮":
                        d.arc([mx - 2 * r, my, mx, my + 2 * r], 270, 360, fill=col)
                        d.line([mx, my + r, mx, y1], fill=col)
                        d.line([x0, my, mx - r, my], fill=col)
                    elif ch == "╰":
                        d.arc([mx, my - 2 * r, mx + 2 * r, my], 90, 180, fill=col)
                        d.line([mx, y0, mx, my - r], fill=col)
                        d.line([mx + r, my, x1, my], fill=col)
                    elif ch == "╯":
                        d.arc([mx - 2 * r, my - 2 * r, mx, my], 0, 90, fill=col)
                        d.line([mx, y0, mx, my - r], fill=col)
                        d.line([x0, my, mx - r, my], fill=col)
                continue
            if ch in OCTANTS:
                for bit in range(8):
                    if OCTANTS[ch] >> bit & 1:
                        cx, cy = bit % 2, bit // 2
                        d.rectangle([px + chw * cx // 2, py + chh * cy // 4,
                                     px + chw * (cx + 1) // 2 - 1, py + chh * (cy + 1) // 4 - 1], fill=col)
                continue
            d.text((px, py + 1), ch, font=f, fill=col)
    img.save(a.out)


if __name__ == "__main__":
    main()
