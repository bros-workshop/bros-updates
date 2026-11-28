"""App tiles: how an app's own icon goes onto a HyprBro tile (round 6 adds the legibility treatments).

  plate    the logo on the glass plate, the logo's color as the backglow (default)
  keyout   flat squares (a symbol on a uniform colored/black/white square): the square is keyed out, its
           color becomes the plate tint, the symbol sits on the glass; a symbol too dark for the plate is
           re-lit in its own hue
  halo     a logo that drowns in its own backglow (same hue, close lightness) gets a soft light backlight
           hugging its silhouette instead
  monogram no icon at all: the app's initials, neon on the plate, tinted from the deck rainbow
Recipes (RECIPES) hand-tune single apps on top of these, still drawn from the app's own logo on this machine.
"""
import base64
import io
import math
import os
import sys
import zlib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import fitdeck  # noqa: E402
import glyphs as G  # noqa: E402
import tiles  # noqa: E402

KEYOUT_RING_SHARE = 0.60     # this share of the border ring must be one color (OKLab within 0.05) ...
KEYOUT_BG_SHARE = 0.30       # ... and that color must cover at least this much of the icon: a flat square
KEYOUT_MIN_INK = 0.10        # a keyed-out symbol thinner than this (mean alpha of its box) keeps its card
HALO_DE = 0.13               # OKLab distance logo <-> its backglow below which the halo replaces the glow
HALO_DARKER = -0.10          # ... or the logo is this much darker than its backglow (a dark silhouette)


def _png(arr):
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA").save(buf, "PNG")
    return buf.getvalue()


def raster(data, mime, size=256):
    """-> straight-alpha float RGBA (size x size) of the app's icon, aspect kept, centered."""
    from PIL import Image
    if mime == "image/svg+xml":
        import render
        im = render.svg_to_pil(_svg_wrap(data), size)
    else:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        k = size / max(im.size)
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        can = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        can.paste(im, ((size - im.width) // 2, (size - im.height) // 2))
        im = can
    return np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0


def _svg_wrap(data):
    b64 = base64.b64encode(data).decode()
    return ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="256" '
            'height="256" viewBox="0 0 256 256"><image width="256" height="256" preserveAspectRatio="xMidYMid meet" '
            f'xlink:href="data:image/svg+xml;base64,{b64}"/></svg>')


def _lab(rgb):
    return fitdeck.rgb_to_oklab(np.clip(np.asarray(rgb, dtype=float), 0, 1))


def keyout(arr, margin=0.06):
    """Flat square -> (fg RGBA, bg rgb) or None. arr: straight-alpha float RGBA."""
    n = arr.shape[0]
    a = arr[..., 3]
    if float((a > 0.6).mean()) < 0.70:
        return None
    # ring just inside the square's own rounded corners: sides only, away from the corners
    k0, k1 = int(n * 0.06), int(n * 0.11)
    mid = slice(int(n * 0.30), int(n * 0.70))
    ring = np.concatenate([arr[k0:k1, mid].reshape(-1, 4), arr[-k1:-k0, mid].reshape(-1, 4),
                           arr[mid, k0:k1].reshape(-1, 4), arr[mid, -k1:-k0].reshape(-1, 4)])
    ring = ring[ring[:, 3] > 0.6]
    if len(ring) < 20:
        return None
    bg = np.median(ring[:, :3], axis=0)
    rl = _lab(ring[:, :3])
    if float((np.linalg.norm(rl - _lab(bg)[None, :], axis=-1) < 0.05).mean()) < KEYOUT_RING_SHARE:
        return None
    lab = _lab(arr[..., :3].reshape(-1, 3)).reshape(n, n, 3)
    dist = np.linalg.norm(lab - _lab(bg)[None, None, :], axis=-1)
    fg_a = np.clip((dist - 0.06) / 0.10, 0, 1) * a
    # the square's own rim, bevel and rounded corners are not the symbol: keep fg only where the square is
    # solid at least `margin` in from its edge (erosion of its alpha)
    from PIL import Image, ImageFilter
    m = max(1, int(n * margin))
    padded = np.pad((a > 0.6).astype(np.uint8) * 255, m + 2)     # a square touching the canvas edge erodes too
    solid = Image.fromarray(padded, "L")
    for _ in range(m):      # m passes of a 3x3 min = a (2m+1) square erosion, at a fraction of the cost
        solid = solid.filter(ImageFilter.MinFilter(3))
    solid = solid.filter(ImageFilter.GaussianBlur(max(1.0, m * 0.12)))
    keep = np.asarray(solid, dtype=np.float32)[m + 2:m + 2 + n, m + 2:m + 2 + n] / 255.0
    fg_a = fg_a * keep
    inside = a > 0.6
    if float(((fg_a < 0.2) & inside).sum()) / max(1, inside.sum()) < KEYOUT_BG_SHARE:
        return None
    if float((fg_a > 0.5).mean()) < 0.012:
        return None
    out = arr.copy()
    out[..., 3] = fg_a
    # de-fringe: un-mix the background from semi-transparent edge pixels
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.where(fg_a > 1e-3, 1.0 / np.maximum(fg_a, 1e-3), 0)[..., None]
        un = bg + (arr[..., :3] - bg) * np.minimum(t, 4.0)
    out[..., :3] = np.where(fg_a[..., None] > 0.02, np.clip(un, 0, 1), arr[..., :3])
    # trim the fg to the part inside the square (the square's own rim/shadow is background too)
    return out, tuple(float(v) for v in bg)


def keyout_box(small=False):
    """A keyed-out symbol has no square around it any more: it gets a bigger box than a glyph."""
    s = 212.0 if small else 176.0
    return (128 - s / 2, 128 - s / 2 + (0 if small else 2), s, s)


def crop_to_symbol(fg, pad=0.06):
    """Crop a keyed-out symbol to its bounding box (square, centered) so it fills the glyph box."""
    a = fg[..., 3]
    ys, xs = np.nonzero(a > 0.08)
    if len(xs) == 0:
        return fg
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    side = int(max(x1 - x0, y1 - y0) * (1 + 2 * pad))
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    out = np.zeros((side, side, 4), np.float32)
    sx0, sy0 = cx - side // 2, cy - side // 2
    for dy in range(side):
        yy = sy0 + dy
        if 0 <= yy < fg.shape[0]:
            xa, xb = max(0, sx0), min(fg.shape[1], sx0 + side)
            out[dy, xa - sx0:xb - sx0] = fg[yy, xa:xb]
    return out


def relight(fg, plate_L, min_gap=0.45, floor=0.80):
    """Lift a symbol that is too dark for the dark glass: keep its hue, raise its lightness."""
    a = fg[..., 3]
    sel = a > 0.5
    if not sel.any():
        return fg
    lab = _lab(fg[..., :3].reshape(-1, 3)).reshape(fg.shape[0], fg.shape[1], 3)
    L = float(np.median(lab[..., 0][sel]))
    want = max(plate_L + min_gap, floor)
    if L >= want:
        return fg
    lift = want + 0.08 - L
    lab2 = lab.copy()
    lab2[..., 0] = np.clip(lab[..., 0] + lift, 0, 0.97)
    rgb = fitdeck.oklab_to_rgb(lab2.reshape(-1, 3)).reshape(fg.shape[0], fg.shape[1], 3)
    out = fg.copy()
    out[..., :3] = np.clip(rgb, 0, 1)
    return out


def logo_color(arr):
    """alpha-weighted mean OKLab of the opaque logo pixels."""
    a = arr[..., 3]
    sel = a > 0.5
    if sel.sum() < 30:
        return None
    return _lab(arr[..., :3][sel]).mean(axis=0)


def plate_lab(look, tint):
    tint_n = look.norm_tint(tint)
    top = fitdeck.mix(fitdeck.lighten(look.surface, 0.07), tint_n, 0.26)
    bot = fitdeck.mix(look.bg, tint_n, 0.10)
    glow = fitdeck.mix(fitdeck.mix(top, bot, 0.5), tint_n, 0.55)    # what sits right behind the logo
    return _lab(fitdeck.mix(top, bot, 0.5)), _lab(glow)


def halo_inner(data, mime, box, color, strength=0.85):
    """The logo with a soft light backlight hugging its silhouette (instead of a same-hue backglow)."""
    b64 = base64.b64encode(data).decode()
    x, y, w, h = box
    img = (f'<image x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" preserveAspectRatio="xMidYMid meet" '
           f'xlink:href="data:{mime};base64,{b64}"/>')
    c = tiles.hexc(color)
    return (f'<filter id="halo" x="-30%" y="-30%" width="160%" height="160%">'
            f'<feMorphology in="SourceAlpha" operator="dilate" radius="3"/><feGaussianBlur stdDeviation="7"/>'
            f'<feComponentTransfer><feFuncA type="linear" slope="{strength}"/></feComponentTransfer>'
            f'<feFlood flood-color="{c}"/><feComposite operator="in" in2="SourceAlpha"/>'
            f'<feComposite operator="in" in2="SourceGraphic" result="x"/></filter>'
            f'<filter id="halo2" x="-30%" y="-30%" width="160%" height="160%">'
            f'<feMorphology in="SourceAlpha" operator="dilate" radius="3" result="d"/><feGaussianBlur in="d" stdDeviation="7" result="b"/>'
            f'<feFlood flood-color="{c}" flood-opacity="{strength}"/><feComposite operator="in" in2="b" result="g"/>'
            f'<feMerge><feMergeNode in="g"/><feMergeNode in="SourceGraphic"/></feMerge></filter>'
            f'<g filter="url(#halo2)">{img}</g>')


def monogram_letters(name):
    words = [w for w in "".join(ch if ch.isalnum() else " " for ch in (name or "?")).split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        w = words[0]
        return (w[0].upper() + (w[1].lower() if len(w) > 1 else ""))
    return (words[0][0] + words[1][0]).upper()


def monogram_svg(look, name, small=False):
    import originals as O
    i = zlib.crc32((name or "?").encode()) % max(1, len(look.rainbow))
    tint = look.rb(i)
    letters = monogram_letters(name)
    size = 112 if len(letters) == 1 else 96
    return O.app_svg(look, lambda c: G.letters(c, letters, size), tint, small=small), tint


def app_tile(look, data, mime, prev, recipe=None):
    """-> (big_svg, small_svg, info) for an app's own icon."""
    import sources
    an = sources.analyze(prev)
    tint = an["tint"] or look.accent
    info = {"treatment": "plate", "fullbleed": an["fullbleed"]}
    if recipe:
        return recipe(look, data, mime, prev, an)
    if an["fullbleed"] or an["card"]:
        arr = raster(data, mime, 256)
        ko = keyout(arr)
        if ko:
            fg, bg = ko
            bg_lab = _lab(bg)
            if math.hypot(bg_lab[1], bg_lab[2]) > 0.05:
                tint = bg
            else:
                lc = logo_color(fg)
                tint = an["tint"] or (fitdeck.oklab_to_rgb(lc).tolist() if lc is not None and
                                      math.hypot(lc[1], lc[2]) > 0.05 else look.accent)
            plate_L = float(plate_lab(look, tint)[0][0])
            fg = crop_to_symbol(relight(fg, plate_L))
            if float(fg[..., 3].mean()) < KEYOUT_MIN_INK:
                ko = None      # thin text on a card (e.g. a wordmark): the card reads better than the bare text
                tint = an["tint"] or look.accent
        if ko:
            png = _png(fg)
            info = {"treatment": "keyout", "fullbleed": False, "keyed_bg": fitdeck.to_hex(bg)}
            # a light symbol on a light plate (light decks): the plate becomes the app's own color, mid-tone glass
            plate = None
            lc = logo_color(fg)
            if lc is not None and float(lc[0]) - float(plate_lab(look, tint)[0][0]) < 0.30:
                plate = (look.norm_tint(tint, L=0.52, cmax=0.16), look.norm_tint(tint, L=0.36, cmax=0.13))
                info["plate"] = "own color"
            big = tiles.tile_svg(look, tint, tiles.image_inner(png, "image/png", keyout_box()), plate=plate)
            small = tiles.tile_svg(look, tint, tiles.image_inner(png, "image/png", keyout_box(True), small=True),
                                   small=True, plate=plate)
            info["tint"] = fitdeck.to_hex(tint)
            return big, small, info
    if an["fullbleed"]:
        big = tiles.tile_svg(look, tint, tiles.image_inner(data, mime, tiles.full_bleed_box(), shadow=False),
                             mask_mode=True)
        small = tiles.tile_svg(look, tint, tiles.image_inner(data, mime, tiles.full_bleed_box(True), small=True),
                               small=True, mask_mode=True)
        info["tint"] = fitdeck.to_hex(tint)
        return big, small, info
    # plate: does the logo drown in its own backglow?
    arr = raster(data, mime, 128)
    lc = logo_color(arr)
    halo = False
    if lc is not None and not an["card"]:
        _plate, glow = plate_lab(look, tint)
        halo = float(np.linalg.norm(lc - glow)) < HALO_DE or float(lc[0] - glow[0]) < HALO_DARKER
    if halo:
        light = look.norm_tint(tint, L=0.93, cmax=0.05)
        info["treatment"] = "halo"
        big = tiles.tile_svg(look, tint, halo_inner(data, mime, tiles.glyph_box(), light), glow_scale=0.35)
        small = tiles.tile_svg(look, tint, halo_inner(data, mime, tiles.glyph_box(True), light, 0.7), small=True,
                               glow_scale=0.35)
    else:
        big = tiles.tile_svg(look, tint, tiles.image_inner(data, mime, tiles.glyph_box(), card=an["card"]))
        small = tiles.tile_svg(look, tint, tiles.image_inner(data, mime, tiles.glyph_box(True), small=True,
                                                             card=an["card"]), small=True)
    info["tint"] = fitdeck.to_hex(tint)
    return big, small, info


# ---------------------------------------------------------------------------------------- recipes
def _mask_png(fg):
    m = np.zeros_like(fg)
    m[..., :3] = 1.0
    m[..., 3] = fg[..., 3]
    return _png(m)


def neon_letters_tile(look, data, mime, prev, an, glow="rainbow", tint=None, small_scale=1.0):
    """Hand-tuned: a logo that is light letterforms on a dark square (T3 Code). The letterforms are keyed out of
    the app's own logo and set on the glass plate white-hot, with a deck-rainbow neon rim and bloom."""
    arr = raster(data, mime, 320)
    ko = keyout(arr, margin=0.10)       # T3's square has a deep bevel band
    if not ko:
        return None
    fg = crop_to_symbol(ko[0], pad=0.02)
    mpng = base64.b64encode(_mask_png(fg)).decode()
    fpng = base64.b64encode(_png(fg)).decode()
    tint = tint or look.accent
    rb = [tiles.hexc(look.norm_tint(c, L=0.76, cmax=0.20)) for c in look.rainbow] or [tiles.hexc(look.accent)]
    if glow != "rainbow":
        rb = [tiles.hexc(look.norm_tint(tint, L=0.78, cmax=0.20))] * 2
    stops = "".join(f'<stop offset="{i / max(1, len(rb) - 1):.3f}" stop-color="{c}"/>' for i, c in enumerate(rb))

    def inner(box, small):
        x, y, w, h = box
        im = (f'x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" preserveAspectRatio="xMidYMid meet"')
        dil = 2.2 if small else 3.2
        blur = 4 if small else 9
        return (f'<defs><linearGradient id="t3rb" gradientUnits="userSpaceOnUse" x1="{x}" y1="0" x2="{x + w}" y2="0">'
                f'{stops}</linearGradient>'
                f'<mask id="t3m" maskContentUnits="userSpaceOnUse"><image {im} xlink:href="data:image/png;base64,{mpng}"/></mask>'
                f'<filter id="t3d" x="-20%" y="-20%" width="140%" height="140%"><feMorphology operator="dilate" '
                f'radius="{dil}"/></filter>'
                f'<filter id="t3b" x="-40%" y="-40%" width="180%" height="180%"><feMorphology operator="dilate" '
                f'radius="{dil}"/><feGaussianBlur stdDeviation="{blur}"/></filter>'
                f'<linearGradient id="t3w" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/>'
                f'<stop offset="1" stop-color="#e4ecfa"/></linearGradient></defs>'
                # bloom + rim: the letterforms grown, filled with the deck rainbow
                f'<g filter="url(#t3b)" opacity="0.85"><rect x="0" y="0" width="256" height="256" fill="url(#t3rb)" mask="url(#t3m)"/></g>'
                f'<g filter="url(#t3d)"><rect x="0" y="0" width="256" height="256" fill="url(#t3rb)" mask="url(#t3m)"/></g>'
                # white-hot letters, carrying the logo's own bevel shading
                f'<rect x="0" y="0" width="256" height="256" fill="url(#t3w)" mask="url(#t3m)"/>'
                f'<image {im} opacity="0.55" xlink:href="data:image/png;base64,{fpng}"/>')
    # always smoked dark glass (light decks too, like the folders): white-hot letters need the dark
    plate = (fitdeck.mix((0.10, 0.11, 0.16), tint, 0.24), fitdeck.mix((0.025, 0.03, 0.045), tint, 0.10))
    big = tiles.tile_svg(look, tint, inner(keyout_box(), False), glow_scale=0.55, plate=plate)
    small = tiles.tile_svg(look, tint, inner(keyout_box(True), True), small=True, glow_scale=0.55, plate=plate)
    return big, small, {"treatment": "recipe:neon-letters", "tint": fitdeck.to_hex(tint), "fullbleed": False}
