#!/usr/bin/env python3
"""Evidence renderer: one PNG per deck of the terminal page in content.json (JetBrains Mono, PIL).

  python3 -I showoff/film/terminal/render_png.py CONTENT.json DECKS_DIR OUT_DIR [--cols 72] [--size 15]

DECKS_DIR holds <deck>.json (capture.py leaves the resolved decks in WORKDIR/decks). Pure file work.
The prompt glyph before each typed line is this renderer's choice (the user's shell draws its own); everything
after it, and every output line, comes from content.json. Output lines wider than --cols soft-wrap like a terminal.
"""
import argparse
import json
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REG = "/usr/share/fonts/TTF/JetBrainsMono-Regular.ttf"
BOLD = "/usr/share/fonts/TTF/JetBrainsMono-Bold.ttf"
FALLBACK = ["/usr/share/fonts/noto/NotoSansSymbols2-Regular.ttf", "/usr/share/fonts/TTF/DejaVuSansMono.ttf"]


def rgb(h, default=(232, 236, 244)):
    if not h or not h.startswith("#") or len(h) < 7:
        return default
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def width(ch):
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def cells(spans):
    """[(text_of_cell, span)] with combining marks attached to their base character."""
    out = []
    for sp in spans:
        for ch in sp["text"]:
            if width(ch) == 0 and out:
                out[-1] = (out[-1][0] + ch, out[-1][1])
            else:
                out.append((ch, sp))
                if width(ch) == 2:
                    out.append(("", sp))
    return out


def wrap(cl, cols):
    return [cl[i:i + cols] for i in range(0, max(1, len(cl)), cols)] or [[]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("content")
    ap.add_argument("decks")
    ap.add_argument("out")
    ap.add_argument("--cols", type=int, default=72)
    ap.add_argument("--size", type=int, default=15)
    a = ap.parse_args()
    data = json.loads(Path(a.content).read_text())
    fr, fb = ImageFont.truetype(REG, a.size), ImageFont.truetype(BOLD, a.size)
    fallbacks = [ImageFont.truetype(f, a.size) for f in FALLBACK if Path(f).is_file()]
    cw = round(fr.getlength("M"))
    lh = round(a.size * 1.45)
    pad = 24
    Path(a.out).mkdir(parents=True, exist_ok=True)
    for deck, rows in data.items():
        pal = json.loads((Path(a.decks) / f"{deck}.json").read_text()).get("palette", {})
        bg, fg, muted, accent = rgb(pal.get("bg"), (11, 13, 18)), rgb(pal.get("fg")), rgb(pal.get("muted")), rgb(pal.get("accent"))
        lines = [[("", {"text": "", "fg": None})], [(c, {"fg": pal.get("muted"), "bold": True}) for c in f" {deck} "]]
        lines.append([])
        for r in rows:
            prompt = [(c, {"fg": pal.get("accent")}) for c in "❯ "]
            typed = cells(r["typed_spans"])
            lines += wrap(prompt + typed, a.cols)
            if r["typed_only"]:
                lines.append([(c, {"fg": pal.get("muted")}) for c in "  (typed only: not run for the film)"])
            for ol in r["output_spans"]:
                lines += wrap(cells(ol), a.cols)
            if r.get("clipped"):
                lines.append([(c, {"fg": pal.get("muted")}) for c in f"  … clipped ({r['lines_total']} lines in all)"])
            lines.append([])
        img = Image.new("RGB", (pad * 2 + cw * a.cols, pad * 2 + lh * len(lines)), bg)
        d = ImageDraw.Draw(img)
        for y, line in enumerate(lines):
            for x, (txt, sp) in enumerate(line):
                X, Y = pad + x * cw, pad + y * lh
                if sp.get("bg"):
                    d.rectangle([X, Y, X + cw, Y + lh], fill=rgb(sp["bg"]))
                if not txt or txt == " ":
                    continue
                font = fb if sp.get("bold") else fr
                if not all(font.getmask(ch).getbbox() or ch.isspace() for ch in txt[:1]):
                    font = next((f for f in fallbacks if f.getmask(txt[0]).getbbox()), font)
                col = rgb(sp.get("fg"), fg)
                if sp.get("dim"):
                    col = tuple((c + b) // 2 for c, b in zip(col, bg))
                d.text((X, Y + (lh - a.size) // 2 - 1), txt, font=font, fill=col)
        p = Path(a.out) / f"{deck}.png"
        img.save(p, optimize=True)
        print(p, img.size)


if __name__ == "__main__":
    main()
