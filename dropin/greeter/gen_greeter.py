#!/usr/bin/env python3
"""Build the HyprBro SDDM theme from the deck.

usage: gen_greeter.py OUTDIR [--deck DECK.json] [--size WxH] [--art-dir DECKS_DIR]

OUTDIR becomes a complete SDDM theme directory (Main.qml, PowerButton.qml, metadata.desktop, theme.conf,
assets/). install-root copies it to /usr/share/sddm/themes/hyprbro. The ring/bloom assets are rendered by
the same code and geometry as the Plymouth theme, so the greeter's first frame is the splash's last.

Depth comes from the deck's own bundled art (longboard/decks/<name>/wallpaper.jpg), blurred, dimmed and given a
scrim behind the form. The greeter runs before anyone logs in, so it never shows a personal wallpaper: the deck's
`wallpaper` key (which can point at a user's own picture) is ignored, only the public bundled file is used, and a
deck that isn't bundled gets the plain background.
"""
import argparse
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import ringart as ra  # noqa: E402
from dropin_common import load_deck, panel_size  # noqa: E402


DECKS_DIR = os.path.normpath(os.path.join(HERE, "..", "..", "longboard", "decks"))


def deck_art(deck, art_dir=None):
    """Path of the deck's bundled public wallpaper, or None. Only `<art_dir>/<name>/wallpaper.jpg` is accepted."""
    name = str(deck.get("name") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", name):
        return None
    root = os.path.realpath(art_dir or DECKS_DIR)
    p = os.path.realpath(os.path.join(root, name, "wallpaper.jpg"))
    return p if p.startswith(root + os.sep) and os.path.isfile(p) else None


def backdrop(src, out, size, bg, form_cy=0.42):
    """Cover-crop the art to the panel, blur it into depth, dim it, and lay a soft scrim where the form sits."""
    from PIL import Image, ImageFilter, ImageDraw
    W, H = size
    im = Image.open(src).convert("RGB")
    k = max(W / im.width, H / im.height)
    im = im.resize((max(W, round(im.width * k)), max(H, round(im.height * k))), Image.LANCZOS)
    im = im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width - W) // 2 + W, (im.height - H) // 2 + H))
    S = min(W, H)
    im = im.filter(ImageFilter.GaussianBlur(S * 0.010))
    from PIL import ImageEnhance, ImageChops
    from dropin_common import hex_rgb
    base = Image.new("RGB", (W, H), tuple(round(c * 255) for c in hex_rgb(bg)))
    # dim by multiplying (keeps the art's neon saturated; blending toward bg turns highlights muddy), then lift
    # the floor to the deck's bg so the darkest parts still match the keyframe's color
    im = ImageEnhance.Color(im).enhance(1.15)
    im = ImageEnhance.Brightness(im).enhance(0.55)
    im = ImageChops.lighter(im, Image.blend(Image.new("RGB", (W, H)), base, 0.9))
    # scrim: an ellipse of the deck's own bg around the ring/name/password column, feathered wide, plus a
    # gentle floor so the session and power controls sit on calm ground
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    cx, cy, rx, ry = W / 2, H * (form_cy + 0.04), S * 0.42, S * 0.36
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=170)
    d.rectangle((0, H - S * 0.07, W, H), fill=90)
    m = m.filter(ImageFilter.GaussianBlur(S * 0.11))
    im = Image.composite(base, im, m)
    im.save(out, quality=90, optimize=True)


def build(outdir, deck, size, art_dir=None):
    pal = deck["palette"]
    S = min(size)
    os.makedirs(os.path.join(outdir, "assets"), exist_ok=True)
    for f in ("Main.qml", "PowerButton.qml", "metadata.desktop"):
        shutil.copyfile(os.path.join(HERE, "theme", f), os.path.join(outdir, f))
    ring, _pieces = ra.lit_ring(S, pal)
    ra.save_png(ring, os.path.join(outdir, "assets", "ring.png"))
    ra.save_png(ra.bloom_image(S, pal, half=True), os.path.join(outdir, "assets", "bloom.png"))
    for h, rgb in enumerate(ra.hue_colors(pal)):
        ra.save_png(ra.glow_dot(0.030 * S, 0.0026 * S, 0.0065 * S, rgb, core_white=0.45),
                    os.path.join(outdir, "assets", "dot_m_%d.png" % h))
    # password gems, one set per rainbow stop (rendered at 2x the panel's gem size for HiDPI)
    gem_r = 0.0092 * S
    from dropin_common import hex_rgb
    for i, c in enumerate(pal["rainbow"]):
        gem, shards, flash, glow, ember = ra.gem_images(gem_r * 2, hex_rgb(c))
        ra.save_png(gem, os.path.join(outdir, "assets", "gem_%d.png" % i))
        ra.save_png(glow, os.path.join(outdir, "assets", "gemglow_%d.png" % i))
        for k, sh in enumerate(shards):
            ra.save_png(sh, os.path.join(outdir, "assets", "shard_%d_%d.png" % (i, k)))
        if i == 0:
            ra.save_png(flash, os.path.join(outdir, "assets", "gem_flash.png"))
            ra.save_png(ember, os.path.join(outdir, "assets", "gem_ember.png"))
    art = deck_art(deck, art_dir)
    if art:
        backdrop(art, os.path.join(outdir, "assets", "backdrop.jpg"), size, pal["bg"])
    # the BrOS wordmark inside the keyframe ring (same art as the splash's); without Pango/cairo the theme
    # simply has no word in the ring (Main.qml's Image then shows nothing)
    W, H = 960, 540
    prev = ra.keyframe(W, H, pal)
    try:
        import brandart
        ra.save_png(brandart.keyframe_text(S, pal), os.path.join(outdir, "assets", "wordmark.png"))
        wm = brandart.keyframe_text(min(W, H), pal)
        ra.composite_over(prev, wm, W // 2 - wm.shape[1] // 2, H // 2 - wm.shape[0] // 2)
    except Exception as e:  # noqa: BLE001
        print("gen_greeter: no wordmark (%s)" % e, file=sys.stderr)
    # preview for theme pickers: the keyframe at a small size
    ra.save_png(prev, os.path.join(outdir, "assets", "preview.png"))
    conf = {
        "ref_S": S, "ring_r": ra.RING_R, "key_bloom": ra.KEY_BLOOM, "n_hues": ra.N_HUES,
        "bg": pal["bg"], "fg": pal["fg"], "muted": pal["muted"], "surface": pal["surface"],
        "accent": pal["accent"], "bad": pal["bad"], "rainbow": ",".join(pal["rainbow"]),
        "font": deck["font_family"], "ambient": "true", "hold_ms": 260,
        "backdrop": "assets/backdrop.jpg" if art else "",
        "clock_format": "HH:mm", "date_format": "dddd  \u00b7  MMMM d",
        "placeholder": "password", "error_text": "nope. try again, BrOS.", "timeout_text": "no answer. try again, BrOS.",
        "form_on_every_screen": "false", "n_stops": len(pal["rainbow"]),
    }
    with open(os.path.join(outdir, "theme.conf"), "w") as f:
        f.write("[General]\n")
        for k, v in conf.items():
            f.write(("%s=\"%s\"\n" if isinstance(v, str) else "%s=%s\n") % (k, v))
    return conf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--deck")
    ap.add_argument("--size")
    ap.add_argument("--art-dir", help="bundled deck art (default: longboard/decks next to dropin)")
    a = ap.parse_args()
    deck = load_deck(a.deck)
    size = tuple(int(v) for v in a.size.split("x")) if a.size else panel_size()
    build(a.outdir, deck, size, a.art_dir)
    print("%s: sddm theme for %dx%d" % (a.outdir, size[0], size[1]))


if __name__ == "__main__":
    main()
