#!/usr/bin/env python3
"""The BrOS logo kit: wordmark ("Br◯S", the O is the house ring), badge (the ring with "BrOS" inside, as on
every boot keyframe) and the bare mark (the ring alone), as SVG + PNG sizes + terminal art.

usage: gen_brand.py OUTDIR [--deck DECK.json | --house]

--house (or no deck at all) uses the house palette; the committed set in dropin/brand/house/ is made that
way. With --deck the rainbow, fg and bg come from that deck, so a deck switch can restyle the logo too.
MIT, original artwork (see dropin/LICENSES.md). Needs Pango + cairo and Inter Display (any bold sans works,
the outlines then follow that font).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import brandart  # noqa: E402
import ringart as ra  # noqa: E402
from dropin_common import DEFAULT_PALETTE, load_deck  # noqa: E402

WORDMARK_CAPS = (16, 24, 32, 48, 64, 96, 128)        # cap height, px
BADGE_SIZES = (64, 128, 256, 512, 1024)
RING_SIZES = (16, 22, 24, 32, 48, 64, 128, 256)


def build(outdir, pal, name="house"):
    os.makedirs(outdir, exist_ok=True)
    out = lambda f: os.path.join(outdir, f)  # noqa: E731
    files = []

    def svg(fname, text):
        with open(out(fname), "w") as f:
            f.write(text)
        files.append(fname)

    def png(fname, arr):
        ra.save_png(arr, out(fname))
        files.append(fname)

    svg("BrOS-wordmark.svg", brandart.wordmark_svg(64, pal))
    svg("BrOS-badge.svg", brandart.badge_svg(256, pal))
    svg("BrOS-ring.svg", brandart.ring_svg(64, pal))
    for kind in ("wordmark", "badge", "ring"):
        svg("BrOS-%s-mono.svg" % kind, brandart.mono_svg(kind, 64))
    for c in WORDMARK_CAPS:
        png("BrOS-wordmark-cap%d.png" % c, brandart.wordmark(c, pal, pad=round(c * 0.35)))
    for n in BADGE_SIZES:
        png("BrOS-badge-%d.png" % n, brandart.badge(n, pal))
    for n in RING_SIZES:
        png("BrOS-ring-%d.png" % n, brandart.ring_mark(n, pal))
    with open(out("BrOS-badge.ansi"), "w") as f:
        f.write(brandart.ansi_badge(pal))
    files.append("BrOS-badge.ansi")
    with open(out("palette.json"), "w") as f:
        json.dump({"made_with": name, "rainbow": pal["rainbow"], "fg": pal["fg"], "bg": pal["bg"]}, f, indent=1)
        f.write("\n")
    files.append("palette.json")
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--deck")
    g.add_argument("--house", action="store_true")
    a = ap.parse_args()
    if a.deck and not a.house:
        d = load_deck(a.deck)
        pal, name = d["palette"], d["name"]
    else:
        pal, name = dict(DEFAULT_PALETTE), "house"
    files = build(a.outdir, pal, name)
    print("%s: %d files (%s palette)" % (a.outdir, len(files), name))


if __name__ == "__main__":
    main()
