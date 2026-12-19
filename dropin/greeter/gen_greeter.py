#!/usr/bin/env python3
"""Build the HyprBro SDDM theme from the deck.

usage: gen_greeter.py OUTDIR [--deck DECK.json] [--size WxH] [--kit KIT_DIR] [--art-dir DECKS_DIR]

OUTDIR becomes a complete SDDM theme directory (Main.qml, Glass.qml, HexButton.qml, Kit.qml, metadata.desktop,
theme.conf, assets/). install-root copies it to /usr/share/sddm/themes/hyprbro. The ring/bloom assets are
rendered by the same code and geometry as the Plymouth theme, so the greeter's first frame is the splash's last.

The page is the lock screen's sibling: its plate (scene, bands, field), neon clock glyphs and layout come from
the greeter kit Bouncer exports as the user (--kit; interface: bouncer/KIT.md), validated and re-encoded by
greeter/kit.py. Without a usable kit for this panel, kit.py draws one from the deck: the deck's own bundled art
(longboard/decks/<name>/wallpaper.jpg) with the bands and field over it. The greeter runs before anyone logs in,
so it never shows a personal picture: the deck's `wallpaper` key is ignored, only the public bundled file is
used, and a deck that isn't bundled gets the plain background.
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
sys.path.insert(0, HERE)
import kit as greeter_kit  # noqa: E402


DECKS_DIR = os.path.normpath(os.path.join(HERE, "..", "..", "longboard", "decks"))


def deck_art(deck, art_dir=None):
    """Path of the deck's bundled public wallpaper, or None. Only `<art_dir>/<name>/wallpaper.jpg` is accepted."""
    name = str(deck.get("name") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", name):
        return None
    root = os.path.realpath(art_dir or DECKS_DIR)
    p = os.path.realpath(os.path.join(root, name, "wallpaper.jpg"))
    return p if p.startswith(root + os.sep) and os.path.isfile(p) else None


def choose_kit(kit_dir, deck, size, outdir, art, kit_uid=None):
    """The kit to build from: Bouncer's when it is valid and has this panel's size, else one drawn from the deck.
    Returns (kit, note)."""
    note = ""
    if kit_dir:
        try:
            k = greeter_kit.load_kit(kit_dir, kit_uid)
            if any((e["w"], e["h"]) == tuple(size) for e in k["sizes"]):
                return k, "lock screen kit (%s)" % ", ".join(e["tag"] for e in k["sizes"])
            note = "the lock screen kit has no %dx%d plate; " % tuple(size)
        except greeter_kit.KitError as e:
            note = "lock screen kit not used (%s); " % e
    tmp = os.path.join(outdir, ".selfkit")
    shutil.rmtree(tmp, ignore_errors=True)
    greeter_kit.self_kit(deck, size, tmp, art)
    k = greeter_kit.load_kit(tmp)
    return k, note + "drawn from the deck (%dx%d)" % tuple(size)


def build(outdir, deck, size, art_dir=None, kit_dir=None, kit_uid=None):
    pal = deck["palette"]
    S = min(size)
    os.makedirs(os.path.join(outdir, "assets"), exist_ok=True)
    for f in ("Main.qml", "Glass.qml", "HexButton.qml", "metadata.desktop"):
        shutil.copyfile(os.path.join(HERE, "theme", f), os.path.join(outdir, f))
    art = deck_art(deck, art_dir)
    kit, kit_note = choose_kit(kit_dir, deck, size, outdir, art, kit_uid)
    kit_sizes = greeter_kit.install_kit(kit, outdir)
    shutil.rmtree(os.path.join(outdir, ".selfkit"), ignore_errors=True)
    ring, _pieces = ra.lit_ring(S, pal)
    ra.save_png(ring, os.path.join(outdir, "assets", "ring.png"))
    ra.save_png(ra.bloom_image(S, pal, half=True), os.path.join(outdir, "assets", "bloom.png"))
    # password gems, one set per rainbow stop, at the lock screen's gem size for this panel (2x for HiDPI)
    panel = next((e for e in kit_sizes if (e["w"], e["h"]) == tuple(size)), kit_sizes[0])
    gem_r = panel["gems"]["radius"] * min(size) / min(panel["w"], panel["h"])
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
        "accent": pal["accent"], "accent2": pal.get("accent2", pal["accent"]), "warn": pal.get("warn", "#ffdf44"),
        "bad": pal["bad"], "rainbow": ",".join(pal["rainbow"]),
        "font": "Inter", "ambient": "true", "hold_ms": 260, "gem_r": round(gem_r, 3),
        "kit": kit["source"], "art": "bundled" if art else "",
        "clock_format": "auto", "date_format": "dddd  \u00b7  MMMM d",
        "placeholder": "let yourself in", "error_text": "That password didn’t work. Try again.", "timeout_text": "Sign-in is taking too long. Starting over.",
        "form_on_every_screen": "false", "n_stops": len(pal["rainbow"]),
    }
    with open(os.path.join(outdir, "theme.conf"), "w") as f:
        f.write("[General]\n")
        for k, v in conf.items():
            f.write(("%s=\"%s\"\n" if isinstance(v, str) else "%s=%s\n") % (k, v))
    conf["kit_note"] = kit_note
    return conf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--deck")
    ap.add_argument("--size")
    ap.add_argument("--art-dir", help="bundled deck art (default: longboard/decks next to dropin)")
    ap.add_argument("--kit", help="the greeter kit Bouncer exported (bouncer/KIT.md); without it the frame is drawn here")
    ap.add_argument("--kit-uid", type=int, help="the kit and its files must belong to this uid (root reading a user's kit)")
    a = ap.parse_args()
    deck = load_deck(a.deck)
    size = tuple(int(v) for v in a.size.split("x")) if a.size else panel_size()
    conf = build(a.outdir, deck, size, a.art_dir, a.kit, a.kit_uid if a.kit_uid is not None and a.kit_uid >= 0 else None)
    print("%s: sddm theme for %dx%d; page: %s" % (a.outdir, size[0], size[1], conf["kit_note"]))


if __name__ == "__main__":
    main()
