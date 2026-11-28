"""Reference composite of the Dolphin live-preview plugin (folderthumb/hyprbrofolderthumbnail.cpp) in Python,
for contact sheets: back layer -> fanned cards (soft shadow on the back plate) -> frost through the mask layer
-> front layer. Mirrors the plugin's geometry and constants; the shots in fit/shots/ compare it with the real
plugin in nested Dolphin."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

import originals as O  # noqa: E402
import render  # noqa: E402
import tron  # noqa: E402

ANG = {1: [0], 2: [-7, 7], 3: [-11, 0, 11], 4: [-14, -5, 5, 14]}
XS = {1: [0.5], 2: [0.39, 0.61], 3: [0.33, 0.50, 0.67], 4: [0.30, 0.44, 0.57, 0.70]}
RB = [(255, 69, 69), (255, 146, 43), (255, 223, 68), (69, 218, 114), (56, 217, 222), (81, 133, 255), (182, 105, 255)]


def art(k, w=900, h=600):
    """The rainbow test picture the Dolphin fixtures use (worst case: saturated stripes)."""
    im = Image.new("RGB", (w, h), (12, 14, 22))
    d = ImageDraw.Draw(im)
    for i in range(14):
        d.polygon([(i * 70 - 200, h), (i * 70 + 40, 0), (i * 70 + 110, 0), (i * 70 - 130, h)], fill=RB[(i + k) % 7])
    d.ellipse((w * 0.55, h * 0.15, w * 0.85, h * 0.6), fill=RB[(k + 3) % 7])
    return im


def photo(k, w=900, h=600):
    """A photographic-ish card: sky gradient, sun, hills, high-frequency grass."""
    import random
    rnd = random.Random(k)
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    top, bot = [(40, 90, 200), (250, 140, 60), (20, 30, 70)][k % 3], [(170, 220, 255), (255, 220, 150), (200, 90, 160)][k % 3]
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)))
    d.ellipse((w * 0.62, h * 0.12, w * 0.80, h * 0.39), fill=(255, 245, 210))
    for j, col in enumerate([(30, 90, 50), (20, 60, 35)]):
        pts = [(0, h)] + [(x, h * (0.55 + 0.1 * j) + 40 * math.sin(x / (90 + 30 * j) + k)) for x in range(0, w + 30, 30)] + [(w, h)]
        d.polygon(pts, fill=col)
    for _ in range(900):
        x, y = rnd.randrange(w), rnd.randrange(int(h * 0.62), h)
        d.line([(x, y), (x + rnd.randint(-4, 4), y - rnd.randint(6, 18))], fill=(rnd.randint(60, 140), rnd.randint(140, 220), 60))
    return im


def mime_card(look, name, box):
    e = O.all_names()[name]
    return render.svg_to_pil(O.render_entry(look, e, False, box), box)


def cards_for(look, kind, box):
    """kind: pictures | photos | documents | music | mixed -> list of (PIL RGBA, photo?)."""
    if kind == "pictures":
        return [(art(k), True) for k in range(4)]
    if kind == "photos":
        return [(photo(k), True) for k in range(4)]
    if kind == "documents":
        return [(mime_card(look, n, box), False) for n in ("text-x-generic", "application-pdf", "text-x-generic", "x-office-spreadsheet")]
    if kind == "music":
        return [(mime_card(look, n, box), False) for n in ("audio-x-generic", "audio-x-generic")]
    return [(art(1), True), (mime_card(look, "application-pdf", box), False), (photo(2), True)]


def _card_image(img, photo_, box, L):
    im = img.convert("RGBA")
    im.thumbnail((box, box), Image.LANCZOS)
    if not photo_:
        return im
    b = max(2, round(L / 90.0))
    framed = Image.new("RGBA", (im.width + 2 * b, im.height + 2 * b), (246, 248, 252, 255))
    framed.paste(im, (b, b))
    ImageDraw.Draw(framed).rectangle((0, 0, framed.width - 1, framed.height - 1), outline=(8, 10, 16, 200),
                                     width=max(1, round(L / 200.0)))
    return framed


def frost(canvas, mask, L, blur, lift, refract, tinted=True):
    """The plugin's frost: blur what is behind, lift it toward the mask layer's color (v5; v4: white), shift it a
    little (refraction) and keep it only inside the mask."""
    fr = np.asarray(canvas.filter(ImageFilter.GaussianBlur(blur * L / 256.0)), dtype=np.float32)
    m = np.asarray(mask, dtype=np.float32)
    lift_c = m[..., :3] if tinted else np.full_like(fr[..., :3], 255.0)
    rgb = fr[..., :3] * (1 - lift) + lift_c * lift
    sh = round(refract * L / 256.0)
    out = np.zeros_like(fr)
    out[sh:, sh:, :3] = rgb[: L - sh, : L - sh]
    out[sh:, sh:, 3] = fr[: L - sh, : L - sh, 3]
    out[..., 3] *= m[..., 3] / 255.0
    return Image.alpha_composite(canvas, Image.fromarray(np.clip(out + 0.5, 0, 255).astype("uint8"), "RGBA"))


def compose(look, name, L, kind, ver=5, glass=None, etch=None, soft_shadow=None):
    """The plugin's picture for folder icon `name` at L px with `kind` cards (None -> plain icon)."""
    e = O.all_names()[name]
    tint = O.color_of(look, e[3])
    glass = glass or look.folder_glass
    if ver == 4:
        fn = lambda mode: tron.folder_v4_svg(look, e[2], tint, mode, L, previews=True)  # noqa: E731
        blur, lift, refract = tron.FROST_BLUR, tron.FROST_LIFT, tron.REFRACT
        soft = False if soft_shadow is None else soft_shadow
    else:
        fn = lambda mode: tron.folder_v5_svg(look, e[2], tint, mode, L, glass=glass, etch=etch)  # noqa: E731
        blur, lift, refract = tron.V5_FROST_BLUR, tron.V5_FROST_LIFT, tron.V5_REFRACT
        soft = True if soft_shadow is None else soft_shadow
    if kind is None or L < 48:
        if ver == 4:
            return render.svg_to_pil(tron.folder_v4_svg(look, e[2], tint, "full", L) if L >= 32
                                     else tron.folder_svg(look, e[2], tint, True), L)
        return render.svg_to_pil(tron.folder_v5_svg(look, e[2], tint, "full", L, glass=glass, etch=etch) if L >= 32
                                 else tron.folder_svg(look, e[2], tint, True), L)
    out = render.svg_to_pil(fn("back"), L).convert("RGBA")
    items = cards_for(look, kind, L)[:4]
    n = len(items)
    box = round(L * (0.56 if n == 1 else 0.46))
    layer = Image.new("RGBA", (L, L), (0, 0, 0, 0))
    for i, (img, ph) in enumerate(items):
        card = _card_image(img, ph, box, L)
        lift_ = abs(i - (n - 1) / 2.0) * 0.025 if n > 1 else 0.0
        cx, cy = L * XS[n][i], L * (0.47 + lift_)
        rot = card.rotate(-ANG[n][i], resample=Image.BICUBIC, expand=True)
        # shadow onto the back plate: soft (v5) or the hard offset (v4)
        sh_a = rot.split()[3].point(lambda v: v * (0.55 if soft else 0.43))
        shadow = Image.new("RGBA", rot.size, (0, 0, 0, 0))
        shadow.putalpha(sh_a)
        pad = max(4, round(L / 20))
        sh_big = Image.new("RGBA", (rot.width + 2 * pad, rot.height + 2 * pad), (0, 0, 0, 0))
        sh_big.paste(shadow, (pad, pad))
        if soft:
            sh_big = sh_big.filter(ImageFilter.GaussianBlur(L / 70.0))
            off = (round(L / 110.0), round(L / 55.0))
        else:
            off = (round(L / 80.0), round(L / 60.0))
        layer.alpha_composite(sh_big, (round(cx - rot.width / 2 - pad + off[0]), round(cy - rot.height / 2 - pad + off[1])))
        layer.alpha_composite(rot, (round(cx - rot.width / 2), round(cy - rot.height / 2)))
    clip = Image.new("L", (L, L), 0)
    ImageDraw.Draw(clip).rectangle((L * 24 / 256, L * 58 / 256, L * 232 / 256, L * 218 / 256), fill=255)
    la = layer.split()[3]
    layer.putalpha(Image.fromarray(np.minimum(np.asarray(la), np.asarray(clip)).astype("uint8")))
    out = Image.alpha_composite(out, layer)
    out = frost(out, render.svg_to_pil(fn("mask"), L).convert("RGBA"), L, blur, lift, refract, tinted=ver != 4)
    return Image.alpha_composite(out, render.svg_to_pil(fn("front"), L).convert("RGBA"))
