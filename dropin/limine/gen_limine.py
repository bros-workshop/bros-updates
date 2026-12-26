#!/usr/bin/env python3
"""Generate the Limine menu theme from the deck.

usage: gen_limine.py OUTDIR [--deck DECK.json] [--size WxH] [--wallpaper-path boot():/hyprbro/dropin-wallpaper.png]
                            [--font-path boot():/hyprbro/dropin-font.bin] [--style neon|minimal]

Style `neon` (default, dropin.limine.style): the wallpaper is a composed scene drawn around the menu text
(limscene.py, positions from limlayout.py, a port of Limine 12.11.1's menu layout), the menu is set in the house
bitmap font (limfont.py, JetBrains Mono based) and the terminal background is fully transparent so the scene shows
exactly. Outputs: dropin-wallpaper.png, dropin-font.bin + dropin-font-OFL.txt (the font's license travels with it),
limine-block.conf ("@WALLPAPER_HASH@" / "@FONT_HASH@" are filled in by install-root once the files are on the ESP).
look-WIDTHxHEIGHT.gz (limlook.py) are the pictures of the menu our own loader draws instead, for this screen and the
smaller ones it may find. Their "@LOOK_HASH_WIDTHxHEIGHT@" is filled in the same way. Any other loader ignores them,
and the text menu above is what shows when they cannot be used.
Style `minimal`: round 5's unlit ring and bottom wordmark with the stock font, and always the text menu.

Writes OUTDIR/dropin-wallpaper.png (panel resolution: the unlit ring, so the boot reads as "the ring powers
on" when Plymouth lights it, with a small BrOS wordmark under it) and OUTDIR/limine-block.conf: the managed block of GLOBAL options that
hooks/install-root places at the top of limine.conf. Only global options are emitted; entries are never
touched. "@WALLPAPER_HASH@" in the block is replaced by install-root with the file's BLAKE2b once the PNG is
on the ESP.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import limfont  # noqa: E402
import limlayout  # noqa: E402
import limscene  # noqa: E402
import ringart as ra  # noqa: E402
from dropin_common import hex_rgb, load_deck, panel_size, rgb_hex  # noqa: E402

BEGIN = "# >>> hyprbro dropin: managed block (hooks/install-root writes it, --uninstall removes it)"
END = "# <<< hyprbro dropin"

# global options this block sets; install-root comments out earlier copies of exactly these keys
INTER_LICENSE = "/usr/share/licenses/inter-font/LICENSE.txt"
MANAGED_KEYS = [
    "wallpaper", "wallpaper_style", "backdrop", "interface_branding", "interface_branding_colour",
    "interface_branding_color", "interface_help_colour", "interface_help_color", "interface_help_colour_bright",
    "interface_help_color_bright", "interface_resolution", "term_palette", "term_palette_bright",
    "term_background", "term_foreground", "term_background_bright", "term_foreground_bright", "term_margin",
    "term_margin_gradient", "term_font_scale", "timeout", "skip_menu", "terse", "term_font", "term_font_size",
    "term_font_spacing", "bros_look",
]


# the term_margin (fraction of the short side): the wallpaper shows at full strength only out there, since
# the terminal grid inside it is tinted by term_background
MARGIN = 0.06
# the BrOS wordmark sits in the bottom margin, centered, like a signature: cap height and center height
# (fractions of the short side, measured from the bottom edge)
MARK_CAP, MARK_FROM_BOTTOM, MARK_GLOW = 0.022, 0.029, 0.7


def wallpaper(W, H, pal, mark=True):
    S = min(W, H)
    # the large unlit ring frames Limine's centered menu; Plymouth opens on the same ring
    big = ra.ring_image(S, pal, lit=0.0, radius_f=ra.BIG_R)
    img = ra.keyframe(W, H, pal, bloom_opacity=0.0, lit=0.0, ring=big)
    # a whisper of the bloom so the unlit tube reads as glass, plus a soft vignette
    yy, xx = np.mgrid[0:H, 0:W]
    r = np.hypot(xx - W / 2 + 0.5, yy - H / 2 + 0.5) / (0.75 * max(W, H))
    vig = 1 - 0.35 * np.clip(r, 0, 1) ** 2
    img *= vig[..., None]
    if mark:
        try:
            import brandart
            wm = brandart.wordmark(MARK_CAP * S, pal, glow=MARK_GLOW)
            cy = int(round(H - MARK_FROM_BOTTOM * S))
            ra.composite_over(img, wm, W // 2 - wm.shape[1] // 2, cy - wm.shape[0] // 2)
        except Exception as e:  # no Pango/Inter: the plain ring is still a fine menu
            print("gen_limine: no wordmark (%s)" % e, file=sys.stderr)
    # ordered (Bayer 4x4) dither so the dark gradient does not band on the panel; compresses far better
    # than random noise (the PNG lives on the FAT ESP)
    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0 - 0.47
    img += np.tile(bayer, (H // 4 + 1, W // 4 + 1))[:H, :W][..., None] / 255.0
    return img


def mix(a, b, t):
    return tuple(a[i] * (1 - t) + b[i] * t for i in range(3))


def menu_grid(W, H):
    """The text grid the neon scene is drawn for: 8x16 house font, scale (H + 180) // 540 (1 below ~900 px, 2 at
    1080-1200, 3 at 1440-1600, 4 at 2160), one dot of spacing (a 9-dot cell), margin 6 % of the short side."""
    s = max(1, min(8, (H + 180) // 540))
    return limlayout.Grid(W, H, font_h=limfont.H, sx=s, sy=s, spacing=1, margin=int(round(MARGIN * min(W, H))))


def palettes(pal):
    bg, fg, muted = hex_rgb(pal["bg"]), hex_rgb(pal["fg"]), hex_rgb(pal["muted"])
    rb = [hex_rgb(c) for c in pal["rainbow"]]

    def pick(i):
        return rb[min(i, len(rb) - 1)]
    red, orange, yellow, green, cyan, blue, violet = (pick(i) for i in range(7))
    # ANSI order: black red green brown blue magenta cyan gray. The menu itself uses only cyan (\e[36m: the
    # selected entry's comment), so cyan is the quiet muted tone; the editor's highlighting uses the rest.
    normal = [mix(bg, fg, 0.10), red, green, yellow, blue, violet, mix(muted, fg, 0.25), mix(muted, fg, 0.4)]
    bright = [muted, mix(red, (1, 1, 1), 0.25), mix(green, (1, 1, 1), 0.25), mix(yellow, (1, 1, 1), 0.25),
              mix(blue, (1, 1, 1), 0.25), mix(violet, (1, 1, 1), 0.25), mix(cyan, (1, 1, 1), 0.25), fg]
    return normal, bright


def menu_wait(choice):
    """The startup menu setting. `skip_menu` is ours (bros-limine, docs/forks/BOOT-LINEUP.md): `yes` steps
    aside for another system, `always` does not. A loader without it uses the wait and shows the menu."""
    if choice is None:
        return ["skip_menu: yes"]
    if choice == 0:
        return ["timeout: 4", "skip_menu: always"]
    return ["timeout: %s" % ("no" if choice < 0 else choice)]


def start_looks(outdir, size, pal):
    """The drawn menu's files, each made beside the scene by a program of its own: name -> (its size, the program)."""
    try:
        import limlook
    except ImportError as e:
        print("gen_limine: no drawn menu (%s)" % e, file=sys.stderr)
        return {}
    made = {}
    for w, h in limlook.sizes(*size):
        name = "look-%dx%d.gz" % (w, h)
        job = subprocess.Popen([sys.executable, "-B", os.path.join(HERE, "limlook.py"), os.path.join(outdir, name),
                                "%dx%d" % (w, h), "-"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
        json.dump(pal, job.stdin)
        job.stdin.close()
        made[name] = job
    return made


def finish_looks(outdir, made):
    """The ones that worked, largest first. Without any the text menu shows."""
    good = []
    for name, job in made.items():
        if job.wait() == 0:
            good.append(name)
        else:
            print("gen_limine: %s could not be made" % name, file=sys.stderr)
            if os.path.exists(os.path.join(outdir, name)):
                os.unlink(os.path.join(outdir, name))
    return good


def block(deck, size, wp_path, font_path=None, style="neon", looks=()):
    pal = deck["palette"]
    lim = deck["dropin"].get("limine") or {}
    bg, fg, muted = hex_rgb(pal["bg"]), hex_rgb(pal["fg"]), hex_rgb(pal["muted"])
    normal, bright = palettes(pal)
    W, H = size
    lines = [BEGIN,
             "wallpaper: %s#@WALLPAPER_HASH@" % wp_path,
             "wallpaper_style: centered",
             # no "Loading kernel/module" lines over the wallpaper while the entry boots
             "terse: yes",
             "backdrop: %s" % rgb_hex(bg),
             "interface_branding: %s" % (lim.get("branding") or "BrOS")]
    if style == "neon":
        g = menu_grid(W, H)
        lines += [
            "interface_branding_colour: %s" % rgb_hex(fg),
            "interface_help_colour: %s" % pal["accent2"].lstrip("#").lower(),
            "interface_help_colour_bright: %s" % rgb_hex(fg),
            "term_palette: %s" % ";".join(rgb_hex(c) for c in normal),
            "term_palette_bright: %s" % ";".join(rgb_hex(c) for c in bright),
            # TT = ff: fully transparent, the scene is exactly what shows behind the text; the RGB is what a
            # reverse-video cell would use if Limine ever painted one with the default background
            "term_background: ff%s" % rgb_hex(bg),
            # the menu text and tree, and the selected entry's bar (reverse video: the bar takes this color and
            # the letters show the glass behind it)
            "term_foreground: %s" % pal["accent"].lstrip("#").lower(),
            "term_background_bright: %s" % rgb_hex(mix(bg, fg, 0.12)),
            "term_foreground_bright: %s" % rgb_hex(fg),
            "term_margin: %d" % g.margin,
            "term_margin_gradient: 0",
            "term_font_scale: %dx%d" % (g.sx, g.sy),
            "term_font_spacing: %d" % g.spacing]
        if font_path:
            lines += ["term_font: %s#@FONT_HASH@" % font_path, "term_font_size: 8x%d" % g.font_h]
        for name in looks:
            lines.append("bros_look: %s/%s#@LOOK_HASH_%s@" % (os.path.dirname(wp_path), name, name[5:-3]))
    else:
        lines += [
            "interface_branding_colour: %s" % pal["accent"].lstrip("#").lower(),
            "interface_help_colour: %s" % pal["muted"].lstrip("#").lower(),
            "interface_help_colour_bright: %s" % pal["accent2"].lstrip("#").lower(),
            "term_palette: %s" % ";".join(rgb_hex(c) for c in normal),
            "term_palette_bright: %s" % ";".join(rgb_hex(c) for c in bright),
            # TTRRGGBB, TT = transparency: let the wallpaper through behind the menu text
            "term_background: 60%s" % rgb_hex(bg),
            "term_foreground: %s" % rgb_hex(mix(fg, muted, 0.15)),
            "term_background_bright: %s" % rgb_hex(mix(bg, fg, 0.12)),
            "term_foreground_bright: %s" % rgb_hex(fg),
            "term_margin: %d" % int(min(W, H) * MARGIN),
            "term_margin_gradient: %d" % int(min(W, H) * 0.02)]
        if 1000 <= H < 1440:
            lines.append("term_font_scale: 2x2")
    if lim.get("resolution"):
        lines.append("interface_resolution: %s" % lim["resolution"])
    elif W and H:
        lines.append("interface_resolution: %dx%d" % (W, H))
    lines += menu_wait(lim.get("timeout"))
    lines.append(END)
    return "\n".join(lines) + "\n"


def neon_scene(W, H, deck, font):
    """The neon wallpaper (uint8 HxWx3) and the layout it was drawn for."""
    g = menu_grid(W, H)
    branding = (deck["dropin"].get("limine") or {}).get("branding") or "BrOS"
    texts, regions = limlayout.layout(g, limlayout.example_tree(), selected=1, branding=branding)
    img, info = limscene.compose(g, deck["palette"], regions, font=font)
    return limscene.dither(img), g, regions, info


def build(outdir, deck, size, wp_path, font_path, style=None):
    lim = deck["dropin"].get("limine") or {}
    style = style or lim.get("style") or "neon"
    if style not in ("neon", "minimal"):
        style = "neon"
    os.makedirs(outdir, exist_ok=True)
    W, H = size
    files, licenses = ["dropin-wallpaper.png"], []
    font = None
    # No artwork is no drawn menu either: the text on a plain color.
    looks = start_looks(outdir, size, deck["palette"]) if style == "neon" and lim.get("wallpaper") is not False else {}
    if style == "neon":
        try:
            font = limfont.build()
        except Exception as e:  # no TTF / no FreeType: the stock font still lines up (it is 8x16 too)
            print("gen_limine: house font unavailable (%s); Limine's own font is used" % e, file=sys.stderr)
        if font is not None:
            with open(os.path.join(outdir, "dropin-font.bin"), "wb") as f:
                f.write(font)
            files.append("dropin-font.bin")
            ofl = limfont.ofl_text()
            if ofl:
                licenses.append("dropin-font.bin is a bitmap rendering of JetBrains Mono NL Bold (code page 437, 8x16)\n"
                                "made by HyprBro's dropin/limine/limfont.py, with hand-drawn line and arrow glyphs.\n"
                                "It is distributed under the SIL Open Font License 1.1 below.\n\n" + ofl)
    if lim.get("wallpaper") is False:
        wp = np.asarray([[hex_rgb(deck["palette"]["bg"])]])
    elif style == "neon":
        wp, _, _, _ = neon_scene(W, H, deck, font)
    else:
        wp = wallpaper(W, H, deck["palette"], mark=lim.get("wordmark", True) is not False)
    ra.save_png(wp, os.path.join(outdir, "dropin-wallpaper.png"))
    looks = finish_looks(outdir, looks)
    files += looks
    if looks and os.path.isfile(INTER_LICENSE):
        with open(INTER_LICENSE, encoding="utf-8", errors="replace") as f:
            licenses.append("The letters in %s are pictures of Inter's, made by dropin/limine/limlook.py.\n"
                            "They are distributed under the SIL Open Font License 1.1 below.\n\n" % " and ".join(looks) + f.read())
    if licenses:
        with open(os.path.join(outdir, "dropin-font-OFL.txt"), "w") as f:
            f.write("\n\n".join(licenses))
        files.append("dropin-font-OFL.txt")
    with open(os.path.join(outdir, "limine-block.conf"), "w") as f:
        f.write(block(deck, size, wp_path, font_path if font is not None else None, style, looks))
    return style, files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--deck")
    ap.add_argument("--size")
    ap.add_argument("--wallpaper-path", default="boot():/hyprbro/dropin-wallpaper.png")
    ap.add_argument("--font-path", default="boot():/hyprbro/dropin-font.bin")
    ap.add_argument("--style", choices=("neon", "minimal"))
    a = ap.parse_args()
    deck = load_deck(a.deck)
    size = tuple(int(v) for v in a.size.split("x")) if a.size else panel_size()
    style, files = build(a.outdir, deck, size, a.wallpaper_path, a.font_path, a.style)
    total = sum(os.path.getsize(os.path.join(a.outdir, f)) for f in files)
    print("%s: %s menu for %dx%d, ESP files %s (%d bytes)" % (a.outdir, style, size[0], size[1], " ".join(files), total))


if __name__ == "__main__":
    main()
