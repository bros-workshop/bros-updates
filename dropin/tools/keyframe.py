#!/usr/bin/env python3
"""Render the shared boot-chain keyframe (ring + bloom + "BrOS") to a PNG, as every stage hands it over.

usage: keyframe.py WxH OUT.png [--deck DECK.json] [--no-word]

For other components' tests (Peace Out's send-off end, zone's ring savers): compare your last frame with this
one instead of ringart.keyframe(), which has no word. Default palette = the house palette.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import brandart  # noqa: E402
import ringart as ra  # noqa: E402
from dropin_common import DEFAULT_PALETTE, load_deck  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("size")
ap.add_argument("out")
ap.add_argument("--deck")
ap.add_argument("--no-word", action="store_true")
a = ap.parse_args()
W, H = (int(v) for v in a.size.split("x"))
pal = load_deck(a.deck)["palette"] if a.deck else dict(DEFAULT_PALETTE)
ra.save_png(brandart.keyframe_full(W, H, pal, word=not a.no_word), a.out)
print(a.out)
