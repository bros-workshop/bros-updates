#!/usr/bin/env python3
"""Deck sheets for the Fit (dev tool, nothing installed).

  deck_sheets.py pairings OUT.webp ART_DIR   every deck: its paired cursor on its wallpaper + its terminal art
                                             (ART_DIR holds <deck>-<piece>.png, e.g. from lingo/tools/ansi2png.py)
  deck_sheets.py compare OUT.webp            candidate looks per deck (why phosphor/brimstone/ice exist)
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.dirname(HERE)
D = os.path.join(os.path.dirname(F), "longboard", "decks")
sys.path[:0] = [F + "/cursors", F + "/lib"]
import build as B  # noqa: E402
import fitdeck  # noqa: E402
import looks as L  # noqa: E402
import render_looks as R  # noqa: E402
import shapes as S  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402


def deck_of(dk):
    raw = json.load(open(f"{D}/{dk}/deck.json"))
    tf = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(raw, tf)
    tf.close()
    try:
        return raw, fitdeck.load(tf.name)
    finally:
        os.unlink(tf.name)

def pairings(out_path, art_dir):
    decks = ["golden-era", "vaporwave", "hackerman", "hellfire", "hyperborea", "business"]
    reg = S.by_name(S.make_set("sharp", 32, False)); goof = S.by_name(S.make_set("sharp", 32, True))
    W, RH = 1100, 210
    out = Image.new("RGB", (W, 56 + RH * len(decks)), (8, 9, 13))
    dr = ImageDraw.Draw(out)
    dr.text((16, 14), "Deck pairings: every deck brings its cursor and its terminal art (your own pick wins until deck-default)",
            fill=(236, 239, 247), font=B._font(17))
    for i, dk in enumerate(decks):
        raw, deck = deck_of(dk)
        look = L.deck_look(deck)[0]
        art = (raw.get("lingo") or {}).get("welcome", "neon")
        y = 56 + i * RH
        wp = Image.open(f"{D}/{dk}/wallpaper.jpg").convert("RGB")
        cw = 860
        wp = wp.resize((cw, int(wp.height * cw / wp.width)))
        top = max(0, (wp.height - (RH - 10)) // 2)
        cell = wp.crop((0, top, cw, top + RH - 10)).filter(ImageFilter.GaussianBlur(1.2))
        shade = Image.new("RGB", cell.size, (0, 0, 0)); cell = Image.blend(cell, shade, 0.18)
        P = R.paint_for(look, deck)
        x = 282
        for n, sz in (("default", 96), ("pointer", 72), ("text", 72), ("wait", 72)):
            im = R.frame(reg[n], sz, P, 0.3); cell.paste(im, (x, (RH - 10 - sz) // 2), im); x += sz + 26
        im = R.frame(goof["default"], 72, P); cell.paste(im, (x + 10, (RH - 10 - 72) // 2), im)
        d2 = ImageDraw.Draw(cell)
        d2.rectangle((0, 0, 268, RH - 10), fill=(6, 7, 10))
        d2.text((14, 16), raw.get("title", dk), fill=(240, 242, 250), font=B._font(22))
        d2.text((14, 50), dk, fill=(130, 136, 152), font=B._font(14))
        d2.text((14, 92), "cursor", fill=(120, 126, 142), font=B._font(13))
        d2.text((14, 110), L.LOOKS[look]["title"] + "  (" + L.LOOKS[look]["base"] + ")", fill=(225, 228, 238), font=B._font(15))
        d2.text((14, 142), "terminal art", fill=(120, 126, 142), font=B._font(13))
        d2.text((14, 160), art + ("  (the default)" if "welcome" not in (raw.get("lingo") or {}) else ""), fill=(225, 228, 238), font=B._font(15))
        out.paste(cell, (0, y))
        a = Image.open(f"{art_dir}/{dk}-{art}.png").convert("RGB")
        a = a.resize((int(a.width * (RH - 10) / a.height), RH - 10))
        out.paste(a.crop((0, 0, min(a.width, W - cw - 10), RH - 10)), (cw + 10, y))
    out.save(out_path, quality=90)
    print(out_path)


def compare(out_path):
    rows = [("hackerman", ["phosphor", "deck", "neon", "rainbow"]), ("hellfire", ["brimstone", "rainbow", "pink", "deck"]),
            ("hyperborea", ["ice", "deck", "chrome", "rainbow"]), ("vaporwave", ["deck", "pink", "rainbow", "neon"])]
    shapes = S.by_name(S.make_set("sharp", 32, False))
    names = ["default", "pointer", "text", "wait"]
    cw, ch = 470, 170
    out = Image.new("RGB", (cw * 4, ch * len(rows) + 10), (8, 8, 12))
    dr = ImageDraw.Draw(out)
    f = B._font(15)
    for r, (deck, looks) in enumerate(rows):
        _raw, deckd = deck_of(deck)
        wp = Image.open(f"{D}/{deck}/wallpaper.jpg").convert("RGB")
        wp = wp.resize((cw, int(wp.height * cw / wp.width))).crop((0, 40, cw, 40 + ch)).filter(ImageFilter.GaussianBlur(1.5))
        for c, look in enumerate(looks):
            cell = wp.copy()
            P = R.paint_for(look, deckd)
            x = 16
            for k, n in enumerate(names):
                sz = [96, 72, 64, 48][k]
                im = R.frame(shapes[n], sz, P, 0.3)
                cell.paste(im, (x, (ch - sz) // 2 - 6), im); x += sz + 18
            d2 = ImageDraw.Draw(cell)
            d2.rectangle((0, ch - 24, cw, ch), fill=(0, 0, 0))
            d2.text((8, ch - 21), f"{deck}: {look}", fill=(235, 235, 245), font=f)
            out.paste(cell, (c * cw, r * ch))
    out.save(out_path, quality=90)
    print(out_path)


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "pairings":
        pairings(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 3 and sys.argv[1] == "compare":
        compare(sys.argv[2])
    else:
        sys.exit(__doc__)
