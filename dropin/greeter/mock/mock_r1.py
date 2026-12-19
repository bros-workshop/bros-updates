#!/usr/bin/env python3
"""Greeter redesign, round 1: direction mocks (not the theme). Composes full-screen stills from
  * Bouncer's own renders (bin: render-test --only copy): the neon clock, the neon capsule + gems, the
    house wrong-password tag, and (Twin) the scene + tabbed bands, i.e. what a per-deck "greeter kit"
    exported from Bouncer would contain;
  * Drop In's greeter assets (gen_greeter.py): the keyframe ring, its bloom, the deck's blurred art;
  * house-style primitives drawn here: chamfered smoked glass, neon edges, Peace Out hex tiles, scanline bands.
usage: mock_r1.py WORKDIR DECK DIRECTION STATE OUT.png      DIRECTION twin|card|dial, STATE prompt|checking|wrong
"""
import json, math, os, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
S = min(W, H)
REPO = os.path.expanduser("~/.local/src/hyprbro")
INTER = "/usr/share/fonts/inter/Inter.ttc"
CHAKRA = os.path.join(REPO, "bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf")


def font(size, idx=10):
    return ImageFont.truetype(INTER, int(size), index=idx)


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def arr(im):
    return np.asarray(im.convert("RGB")).astype(np.float32) / 255


def img(a):
    return Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))


def screen(base, layer, mask=None):
    out = 1 - (1 - base) * (1 - layer)
    if mask is not None:
        out = base * (1 - mask[..., None]) + out * mask[..., None]
    return out


def over(base, rgb, alpha):
    a = alpha[..., None]
    return base * (1 - a) + np.asarray(rgb, np.float32) * a


def add(base, layer):
    return base + layer


def blur(a, r):
    if a.ndim == 2:
        return np.asarray(Image.fromarray((a * 65535).astype(np.uint16) if False else (np.clip(a, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r))).astype(np.float32) / 255
    return arr(img(a).filter(ImageFilter.GaussianBlur(r)))


def poly_mask(pts, w=W, h=H, ss=4):
    m = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(m).polygon([(x * ss, y * ss) for x, y in pts], fill=255)
    return np.asarray(m.resize((w, h), Image.LANCZOS)).astype(np.float32) / 255


def line_mask(pts, width, closed=True, w=W, h=H, ss=4):
    m = Image.new("L", (w * ss, h * ss), 0)
    p = [(x * ss, y * ss) for x, y in pts] + ([(pts[0][0] * ss, pts[0][1] * ss)] if closed else [])
    ImageDraw.Draw(m).line(p, fill=255, width=max(1, int(width * ss)), joint="curve")
    return np.asarray(m.resize((w, h), Image.LANCZOS)).astype(np.float32) / 255


def chamfer(x0, y0, x1, y1, c):
    return [(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c), (x0, y0 + c)]


def hexagon(cx, cy, r):
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(0, 360, 60)]


def scanlines(h=H, pitch=3):
    y = np.arange(h, dtype=np.float32)
    return 0.5 + 0.5 * np.cos(2 * math.pi * y / pitch)


def rainbow_field(pal, w=W, h=H, angle_from=None):
    """a horizontal sweep through the deck rainbow (for neon edges)"""
    stops = [np.array(hexrgb(c)) for c in pal["rainbow"]]
    x = np.linspace(0, 1, w)
    n = len(stops)
    f = np.clip(x, 0, 0.9999) * (n - 1)
    i = np.floor(f).astype(int)
    t = (f - i)[:, None]
    t = t * t * (3 - 2 * t)
    row = np.array([stops[k] for k in i]) * (1 - t) + np.array([stops[min(k + 1, n - 1)] for k in i]) * t
    return np.broadcast_to(row[None], (h, w, 3)).copy()


def neon_edge(base, pts, color_field, width, glow, closed=True, core=0.55):
    """white-hot core + tight + wide glow along a path (the house neon edge)"""
    lm = line_mask(pts, width, closed)
    tight = blur(lm, glow * 0.35)
    wide = blur(lm, glow)
    col = color_field if color_field.ndim == 3 else np.broadcast_to(color_field, base.shape)
    out = base + col * (wide[..., None] * 1.1 + tight[..., None] * 0.9)
    out = out * (1 - lm[..., None]) + (col * (1 - core) + core) * lm[..., None]
    return out


def smoked_glass(base, mask, bg, dim=0.55, tint=0.55, sheen=True):
    """frosted dark glass: the backdrop blurred more, darkened, tinted with the deck's bg; faint scanlines"""
    fro = blur(base, S * 0.018) * dim
    g = fro * (1 - tint) + np.asarray(bg, np.float32) * tint
    if sheen:
        ys = np.nonzero(mask.max(1) > 0.5)[0]
        if len(ys):
            y0, y1 = ys[0], ys[-1]
            yy = np.arange(H, dtype=np.float32)
            s = np.clip(1 - (yy - y0) / max(1, (y1 - y0) * 0.45), 0, 1) * 0.06
            g = g + s[:, None, None]
    g = g * (0.94 + 0.06 * scanlines()[:, None, None])
    return base * (1 - mask[..., None]) + g * mask[..., None]


def text(base, xy, s, f, rgb, anchor="mm", tracking=0, alpha=1.0, glow=0, glow_rgb=None):
    layer = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(layer)
    if tracking:
        # draw letter by letter with extra spacing
        widths = [d.textlength(ch, font=f) for ch in s]
        total = sum(widths) + tracking * (len(s) - 1)
        x, y = xy
        if anchor[0] == "m":
            x -= total / 2
        elif anchor[0] == "r":
            x -= total
        for ch, wch in zip(s, widths):
            d.text((x, y), ch, font=f, fill=255, anchor="l" + anchor[1])
            x += wch + tracking
    else:
        d.text(xy, s, font=f, fill=255, anchor=anchor)
    m = np.asarray(layer).astype(np.float32) / 255 * alpha
    if glow:
        g = blur(m, glow)
        base = base + np.asarray(glow_rgb or rgb, np.float32) * g[..., None] * 0.9
    return over(base, rgb, m)


def paste_rgba(base, path, cx, cy, scale=1.0, mode="over", alpha=1.0):
    im = Image.open(path).convert("RGBA")
    if scale != 1.0:
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(im, (round(cx - im.width / 2), round(cy - im.height / 2)), im)
    a = np.asarray(layer).astype(np.float32) / 255
    rgb, al = a[..., :3], a[..., 3] * alpha
    if mode == "add":
        return base + rgb * al[..., None]
    if mode == "screen":
        return screen(base, rgb * al[..., None])
    return base * (1 - al[..., None]) + rgb * al[..., None]


def crop_layer(layer, box):
    """a region of a Bouncer render on black, as an emissive layer (everything else zero)"""
    x0, y0, x1, y1 = box
    out = np.zeros_like(layer)
    out[y0:y1, x0:x1] = layer[y0:y1, x0:x1]
    return out


def shift(a, dx, dy):
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    xs0, xs1 = max(0, -dx), min(w, w - dx)
    ys0, ys1 = max(0, -dy), min(h, h - dy)
    out[ys0 + dy:ys1 + dy, xs0 + dx:xs1 + dx] = a[ys0:ys1, xs0:xs1]
    return out


# --------------------------------------------------------------------------------------- shared parts
def avatar(base, pal, assets, cx, cy, r, initial="O", name="Guest", name_dy=None, plate=True):
    """the ring as the avatar frame: dark glass disc, the initial in the wordmark's face, the lit ring"""
    k = r / (0.10 * S)
    disc = poly_mask([(cx + (r - S * 0.012) * math.cos(t), cy + (r - S * 0.012) * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 180)])
    base = smoked_glass(base, disc, hexrgb(pal["bg"]), dim=0.4, tint=0.7, sheen=False)
    base = paste_rgba(base, os.path.join(assets, "bloom.png"), cx, cy, 2 * k, mode="add", alpha=0.35)
    base = text(base, (cx, cy + r * 0.02), initial, font(r * 0.78, 32), hexrgb("#ffffff"), glow=r * 0.08, glow_rgb=hexrgb(pal["accent"]))
    base = paste_rgba(base, os.path.join(assets, "ring.png"), cx, cy, k, mode="screen")
    if name:
        ny = cy + r + (name_dy if name_dy is not None else S * 0.05)
        f = font(S * 0.030, 12)
        if plate:
            tw = ImageDraw.Draw(Image.new("L", (1, 1))).textlength(name, font=f)
            pw, ph = tw + S * 0.07, S * 0.052
            pts = chamfer(cx - pw / 2, ny - ph / 2, cx + pw / 2, ny + ph / 2, ph * 0.28)
            base = smoked_glass(base, poly_mask(pts), hexrgb(pal["bg"]), dim=0.5, tint=0.6)
            base = neon_edge(base, pts, np.asarray(hexrgb(pal["accent"]), np.float32) * 0.55, 1.2, 5, core=0.2)
        base = text(base, (cx, ny), name, f, hexrgb(pal["fg"]))
    return base


def glyph(d, kind, cx, cy, r, w, fill=255):
    if kind == "sleep":
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)
        d.ellipse((cx - r * 0.35, cy - r * 1.15, cx + r * 1.35, cy + r * 0.55), fill=0)
    elif kind == "restart":
        d.arc((cx - r, cy - r, cx + r, cy + r), 300, 250, fill=fill, width=int(w))
        ax, ay = cx + r * math.cos(math.radians(255)), cy + r * math.sin(math.radians(255))
        d.polygon([(ax + r * 0.55, ay - r * 0.05), (ax - r * 0.15, ay - r * 0.5), (ax - r * 0.05, ay + r * 0.45)], fill=fill)
    elif kind == "power":
        d.arc((cx - r, cy - r, cx + r, cy + r), 300, 240, fill=fill, width=int(w))
        d.line((cx, cy - r * 1.2, cx, cy - r * 0.15), fill=fill, width=int(w))


def hex_button(base, pal, cx, cy, r, kind, color, label=None, focus=False):
    """Peace Out's tile: a flat-top hex of smoked glass, neon edge in the action's color, the glyph lit"""
    pts = hexagon(cx, cy, r)
    base = smoked_glass(base, poly_mask(pts), hexrgb(pal["bg"]), dim=0.5, tint=0.6)
    col = np.asarray(color, np.float32)
    base = neon_edge(base, pts, col * (1.0 if focus else 0.7), 1.6 if not focus else 2.4, 6 if not focus else 10, core=0.35 if not focus else 0.8)
    ss = 4
    gm = Image.new("L", (W * ss, H * ss), 0)
    glyph(ImageDraw.Draw(gm), kind, cx * ss, cy * ss, r * 0.36 * ss, r * 0.085 * ss)
    g = np.asarray(gm.resize((W, H), Image.LANCZOS)).astype(np.float32) / 255
    base = base + col * blur(g, r * 0.12)[..., None] * 0.6
    base = over(base, np.asarray(color) * 0.35 + 0.65 * np.asarray(hexrgb(pal["fg"])), g * 0.95)
    if label:
        base = text(base, (cx, cy + r * 1.28), label, font(S * 0.0145, 12), hexrgb(pal["muted"]), tracking=S * 0.0018)
    return base


def power_row(base, pal, x_right, cy, r, labels=True):
    cols = [hexrgb(pal["accent2"]), hexrgb(pal["warn"]), hexrgb(pal["bad"])]
    kinds = [("sleep", "SLEEP"), ("restart", "RESTART"), ("power", "SHUT DOWN")]
    gap = r * 3.9
    for i, ((k, lab), c) in enumerate(zip(kinds, cols)):
        x = x_right - (2 - i) * gap
        base = hex_button(base, pal, x, cy, r, k, c, lab if labels else None)
    return base


def band_strip(base, pal, top=True, depth=S * 0.034):
    """a full-width band without tabs: the scanline field with the white-hot edge line (bouncer FS_BAND)"""
    acc = np.asarray(hexrgb(pal["accent"]), np.float32)
    glowc = acc * 0.75 + np.asarray([0.62, 0.80, 1.0], np.float32) * 0.25
    yy = np.arange(H, dtype=np.float32)
    dist = (yy if top else H - 1 - yy) - depth
    inside = (dist < 0).astype(np.float32)
    sl = scanlines()
    field = inside * (0.06 + 0.32 * np.exp(dist / (depth * 0.45))) * (0.35 + 0.65 * sl)
    base = base * (1 - inside[:, None, None] * 0.75) + glowc * field[:, None, None]
    edge = np.exp(-np.abs(dist) / (S * 0.0022))
    halo = np.exp(-np.abs(dist) / (S * 0.016)) * 0.45
    base = base + glowc * (halo)[:, None, None] + (np.asarray([1, 1, 1], np.float32) * 0.6 + glowc * 0.4) * edge[:, None, None] * 0.9
    return base


def date_line(base, pal, cy, size=S * 0.0175):
    return text(base, (W / 2, cy), "WEDNESDAY  ·  DECEMBER 2", font(size, 10), hexrgb(pal["fg"]), tracking=size * 0.24, alpha=0.88)


def brand_label(base, pal, x, cy):
    f = font(S * 0.022, 32)
    return text(base, (x, cy), "BrOS", f, hexrgb(pal["fg"]), anchor="lm", alpha=0.75)


# --------------------------------------------------------------------------------------- directions
def twin(work, deck, pal, assets, state):
    """A: the lock screen's own frame (scene, tabbed bands, neon clock, capsule) with the avatar inside the
    scene's ring; power hexes in the bottom band's right shoulder; BrOS on the left shoulder."""
    base = arr(Image.open(os.path.join(work, "bl", "%s-full-%s.png" % (deck, state))))
    base = date_line(base, pal, 212)
    base = avatar(base, pal, assets, W / 2, 452, S * 0.085, name_dy=S * 0.052)
    base = power_row(base, pal, W - 92, 1006, S * 0.03)
    base = brand_label(base, pal, 64, 1010)
    return base


def card(work, deck, pal, assets, state):
    """B: the boot menu's card: deck art, full-width bands, a chamfered smoked-glass card with a rainbow
    neon edge holding the user; the avatar ring breaks the card's top edge; power hexes bottom right."""
    base = arr(Image.open(os.path.join(assets, "backdrop.jpg")))
    base = base * 0.85
    lay = arr(Image.open(os.path.join(work, "bl", "%s-layer-%s.png" % (deck, state))))
    base = band_strip(base, pal, True)
    base = band_strip(base, pal, False)
    # clock + date, a little lower than the lock's (no tab)
    base = screen(base, shift(crop_layer(lay, (700, 40, 1220, 200)), 0, 34))
    base = date_line(base, pal, 252)
    # the card
    cw, ch = 920, 400
    x0, y0 = W / 2 - cw / 2, 420
    pts = chamfer(x0, y0, x0 + cw, y0 + ch, S * 0.034)
    base = smoked_glass(base, poly_mask(pts), hexrgb(pal["bg"]), dim=0.45, tint=0.62)
    base = neon_edge(base, pts, rainbow_field(pal) * 0.9, 1.6, 7, core=0.45)
    # corner tabs (Limine card): short bright strokes along the chamfers
    for (ax, ay), (bx, by) in [((x0, y0 + 60), (x0, y0 + S * 0.034)), ((x0 + cw, y0 + 60), (x0 + cw, y0 + S * 0.034)),
                               ((x0, y0 + ch - 60), (x0, y0 + ch - S * 0.034)), ((x0 + cw, y0 + ch - 60), (x0 + cw, y0 + ch - S * 0.034))]:
        base = neon_edge(base, [(ax, ay), (bx, by)], rainbow_field(pal), 3.0, 6, closed=False, core=0.8)
    base = avatar(base, pal, assets, W / 2, y0 + 8, S * 0.085, name_dy=S * 0.048)
    # the capsule (+ gems, + the wrong tag) from Bouncer, moved into the card
    cap = crop_layer(lay, (540, 870, 1380, 1060))
    dy = int(y0 + ch - 88 - 995)
    capm = shift(poly_mask(chamfer(578, 970, 1342, 1022, 22)), 0, dy)
    base = base * (1 - capm[..., None] * 0.55)
    base = screen(base, shift(cap, 0, dy))
    base = power_row(base, pal, W - 92, H - 92, S * 0.03)
    base = brand_label(base, pal, 64, H - 92)
    return base


def dial(work, deck, pal, assets, state):
    """C: the keyframe never moves: the ring stays where the splash left it (same size) and becomes the
    avatar frame; a Peace Out dial around it carries state (the sweep while checking, red on a miss)."""
    base = arr(Image.open(os.path.join(assets, "backdrop.jpg"))) * 0.7
    lay = arr(Image.open(os.path.join(work, "bl", "%s-layer-%s.png" % (deck, state))))
    cx, cy, R = W / 2, H / 2, 0.10 * S
    # the dial: an orbit line and a tick ring (Peace Out)
    acc = np.asarray(hexrgb(pal["accent"]), np.float32)
    muted = np.asarray(hexrgb(pal["muted"]), np.float32)
    orbit = [(cx + R * 1.75 * math.cos(t), cy + R * 1.75 * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 240)]
    base = base + muted * line_mask(orbit, 1.2)[..., None] * 0.35
    ss = 4
    tm = Image.new("L", (W * ss, H * ss), 0)
    d = ImageDraw.Draw(tm)
    lit = Image.new("L", (W * ss, H * ss), 0)
    dl = ImageDraw.Draw(lit)
    sweep = {"prompt": 0.0, "checking": 0.62, "wrong": 1.0}[state]
    for i in range(96):
        a = -math.pi / 2 + i * 2 * math.pi / 96
        r0, r1 = R * 2.25, R * (2.38 if i % 8 else 2.48)
        seg = ((cx + r0 * math.cos(a)) * ss, (cy + r0 * math.sin(a)) * ss, (cx + r1 * math.cos(a)) * ss, (cy + r1 * math.sin(a)) * ss)
        (dl if i / 96 < sweep else d).line(seg, fill=255, width=int(2.2 * ss))
    t = np.asarray(tm.resize((W, H), Image.LANCZOS)).astype(np.float32) / 255
    tl = np.asarray(lit.resize((W, H), Image.LANCZOS)).astype(np.float32) / 255
    lc = np.asarray(hexrgb(pal["bad"]), np.float32) if state == "wrong" else acc
    base = base + muted * t[..., None] * 0.45
    base = base + lc * (blur(tl, 6)[..., None] * 1.2) + (lc * 0.4 + 0.6) * tl[..., None]
    base = avatar(base, pal, assets, cx, cy, R, name=None)
    # name under the dial, the capsule under the name
    base = text(base, (cx, cy + R * 1.42), "Guest", font(S * 0.030, 12), hexrgb(pal["fg"]))
    cap = crop_layer(lay, (540, 870, 1380, 1060))
    dy = int(cy + R * 3.75 - 995)
    capm = shift(poly_mask(chamfer(578, 970, 1342, 1022, 22)), 0, dy)
    base = base * (1 - capm[..., None] * 0.55)
    base = screen(base, shift(cap, 0, dy))
    # clock top-left in a corner tab, date under it
    tab = chamfer(-40, -40, 560, 196, 60)
    base = smoked_glass(base, poly_mask(tab), hexrgb(pal["bg"]), dim=0.45, tint=0.6)
    base = neon_edge(base, tab, np.broadcast_to(acc, base.shape) * 0.9, 1.6, 7, core=0.6)
    base = screen(base, shift(crop_layer(lay, (780, 50, 1160, 190)), -700, -24))
    base = text(base, (270, 168), "WEDNESDAY  ·  DECEMBER 2", font(S * 0.0165, 10), hexrgb(pal["fg"]), tracking=S * 0.004, alpha=0.88)
    base = power_row(base, pal, W - 92, H - 92, S * 0.03)
    base = brand_label(base, pal, 64, H - 92)
    return base


def main():
    work, deck, direction, state, out = sys.argv[1:6]
    with open(os.path.join(REPO, "longboard/decks", deck, "deck.json")) as f:
        pal = json.load(f)["palette"]
    assets = os.path.join(work, "theme-" + deck, "assets")
    fn = {"twin": twin, "card": card, "dial": dial}[direction]
    img(fn(work, deck, pal, assets, state)).save(out)


if __name__ == "__main__":
    main()
