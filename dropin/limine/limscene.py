"""The BrOS boot-menu wallpaper: a composed scene drawn around the text Limine will print on it.

Limine paints its menu as a text grid over the wallpaper (term_background fully transparent, so the picture is
exactly what shows behind the text). limlayout.py knows where every row and column lands, so the chrome here is
placed in grid units: Bouncer's bands (a white-hot edge line with an accent glow over a field of scanlines,
stepping into chamfered tabs) around the header and the countdown, the house ring behind, and a chamfered
smoked-glass card with a rainbow edge over the tree window, with notches where Limine prints ↑↑↑ / ↓↓↓ when the
list scrolls. The card is sized for the whole window, so the collapsed menu and a long snapshot list both sit in
it. Faint circuit traces fill the dark at the sides. Deterministic for a given size and palette.
"""
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import ringart as ra  # noqa: E402
from dropin_common import cyclic_gradient, hex_rgb  # noqa: E402


def _mask(W, H, pts, reach, draw, ss=3):
    """Anti-aliased coverage (float HxW) of what `draw` puts within `reach` px of the points."""
    from PIL import Image, ImageDraw
    out = np.zeros((H, W))
    xs, ys = zip(*pts)
    x0, y0 = max(0, math.floor(min(xs) - reach)), max(0, math.floor(min(ys) - reach))
    x1, y1 = min(W, math.ceil(max(xs) + reach) + 1), min(H, math.ceil(max(ys) + reach) + 1)
    if x0 < x1 and y0 < y1:
        im = Image.new("L", ((x1 - x0) * ss, (y1 - y0) * ss), 0)
        draw(ImageDraw.Draw(im), [((x - x0) * ss, (y - y0) * ss) for x, y in pts], ss)
        out[y0:y1, x0:x1] = np.asarray(im, np.float64).reshape(y1 - y0, ss, x1 - x0, ss).mean(axis=(1, 3)) / 255.0
    return out


def _poly_mask(W, H, pts, fill=True, width=1.0):
    """A polygon, filled or as an outline (width in px)."""
    if fill:
        return _mask(W, H, pts, 1, lambda dr, sp, ss: dr.polygon(sp, fill=255))
    return _polyline_mask(W, H, pts + [pts[0]], width)


def _polyline_mask(W, H, pts, width):
    return _mask(W, H, pts, width + 1, lambda dr, sp, ss: dr.line(sp, fill=255, width=max(1, int(round(width * ss))), joint="curve"))


def chamfer_rect(x0, y0, x1, y1, c):
    return [(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c),
            (x0, y0 + c)]


def _blur(a, sigma):
    return ra._blur(a, max(0.6, sigma))


def _over(img, rgb, a):
    """Straight 'over' of a color layer with coverage a onto img (float HxWx3)."""
    a = np.clip(a, 0, 1)[..., None]
    img *= 1 - a
    img += np.asarray(rgb, np.float64).reshape((1, 1, 3) if np.ndim(rgb) == 1 else rgb.shape) * a
    return img


def _add(img, rgb, a):
    img += np.asarray(rgb, np.float64) * np.clip(a, 0, None)[..., None] if np.ndim(rgb) == 1 else rgb * a[..., None]
    return img


def hue_field(W, H, cx, cy, palette):
    """The house rainbow by angle around (cx, cy): 0 at 12 o'clock, clockwise (like every ring)."""
    yy, xx = np.mgrid[0:H, 0:W]
    t = np.mod(np.arctan2(xx - cx + 0.5, -(yy - cy + 0.5)) / (2 * np.pi), 1.0)
    return cyclic_gradient(palette["rainbow"], t)


def scanlines(H, W, pitch, phase=0):
    """1 on the scanline rows (pitch px), else 0."""
    rows = ((np.arange(H) + phase) % pitch) < max(1, pitch // 3)
    return np.broadcast_to(rows[:, None], (H, W)).astype(np.float64)


def nameplate(img, grid, palette, regions, font=None):
    """The branding on a small chamfered nameplate, its O ringed in the house rainbow. Only the top of `img` is touched."""
    ch, cw, u = grid.ch, grid.cw, grid.sy
    bc, brow, bw = regions["branding"]
    # As far down as its widest glow goes.
    img = img[:min(grid.H, int(grid.y(brow + 1) + ch + 11 * u))]
    H, W = img.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]
    bg, fg = np.array(hex_rgb(palette["bg"])), np.array(hex_rgb(palette["fg"]))
    bx0, by0, bx1, by1 = grid.rect(bc, brow, bw, 1)
    px0, px1 = bx0 - 1.3 * cw, bx1 + 1.1 * cw
    py0, py1 = by0 - 0.30 * ch, by1 + 0.30 * ch
    ppts = chamfer_rect(px0, py0, px1, py1, 0.42 * ch)
    _over(img, bg * 0.5, _poly_mask(W, H, ppts) * 0.9)
    pe = _poly_mask(W, H, ppts, fill=False, width=max(1.0, 0.6 * u))
    phue = hue_field(W, H, (px0 + px1) / 2, (py0 + py1) / 2, palette)
    _add(img, phue, _blur(pe, 1.8 * u) * 0.9)
    _over(img, phue * 0.4 + 0.6, pe * 0.75)
    glow = np.zeros((H, W))
    glow[int(by0 + 0.2 * ch):int(by1 - 0.15 * ch), int(bx0):int(bx1)] = 1
    _add(img, fg, _blur(glow, 3.0 * u) * 0.14)
    # the O: the glyph's own ink box (font dots -> pixels), a rainbow tube just outside it
    if regions["ringed"] < 0:
        return
    ox0, oy0, _, _ = grid.rect(bc + regions["ringed"], brow)
    if font is not None:
        g = np.unpackbits(np.frombuffer(font, np.uint8)[0x4F * grid.font_h:0x50 * grid.font_h]).reshape(grid.font_h, 8)
        ys, xs = np.nonzero(g)
        gx0, gx1, gy0, gy1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    else:
        gx0, gx1, gy0, gy1 = 1, 7, 2, 12
    ocx = ox0 + (gx0 + gx1) / 2.0 * grid.sx
    ocy = oy0 + (gy0 + gy1) / 2.0 * grid.sy
    rx = (gx1 - gx0) / 2.0 * grid.sx + 1.6 * u
    ry = (gy1 - gy0) / 2.0 * grid.sy + 1.6 * u
    d = np.abs(np.hypot((xx - ocx) / rx, (yy - ocy) / ry) - 1.0) * min(rx, ry)
    tube = np.exp(-(d / (0.75 * u)) ** 2)
    ohue = hue_field(W, H, ocx, ocy, palette)
    _add(img, ohue, tube * 0.9)
    _add(img, ohue, _blur(tube, 2.5 * u) * 1.4)


def compose(grid, palette, regions, card_cols=None, seed=7, font=None):
    """The wallpaper as float rgb (H, W, 3) in [0, 1] (before dithering). regions: limlayout.layout's dict;
    font: the term_font bytes (the O of the branding gets its halo from the glyph's real outline)."""
    W, H = grid.W, grid.H
    S = min(W, H)
    u = grid.sy                      # one font dot, in pixels (the art's line widths follow the text)
    bg = np.array(hex_rgb(palette["bg"]))
    fg = np.array(hex_rgb(palette["fg"]))
    accent = np.array(hex_rgb(palette["accent"]))
    img = np.broadcast_to(bg, (H, W, 3)).copy()
    yy, xx = np.mgrid[0:H, 0:W]
    cx, cy = W / 2.0, H / 2.0

    # ---- ground: a soft lift in the middle, darker corners
    r = np.hypot((xx - cx) / W, (yy - cy) / H)
    img *= (1.0 - 0.45 * np.clip(r / 0.75, 0, 1) ** 2)[..., None]
    img += (0.018 * np.exp(-(r / 0.35) ** 2))[..., None] * accent

    # grid geometry of the menu (pixels)
    rows = regions["rows"]
    cols = regions["cols"]
    ch, cw = grid.ch, grid.cw
    top_row_mid = lambda row: grid.y(row) + ch / 2.0  # noqa: E731
    up_row, down_row = regions["up_row"], regions["down_row"]
    card_cols = card_cols or max(44, regions.get("tree_max_len", 30) + 10, int(round(0.34 * W / cw)))
    card_cols = min(card_cols, cols - 4)
    c0 = (cols - card_cols) // 2
    card = (grid.x(c0) - cw * 0.5, top_row_mid(up_row), grid.x(c0 + card_cols) + cw * 0.5, top_row_mid(down_row))
    chamf = 1.2 * ch

    # ---- the ring, behind everything, passing just outside the card and behind both bands
    R = (card[2] - card[0]) / 2.0 + 1.1 * ch
    ring_S = R / ra.BIG_R
    prem, a = ra.ring_layers(ring_S, palette, ss=1, lit=0.62, glow=0.9, radius_f=ra.BIG_R)
    ring = ra.to_rgba8(prem, a)
    rcy = (card[1] + card[3]) / 2.0
    ra.composite_over(img, ring, int(cx) - ring.shape[1] // 2, int(rcy) - ring.shape[0] // 2, 0.95)

    # ---- circuit traces in the dark at the sides (behind the bands and the card)
    rng = np.random.default_rng(seed)
    hue = hue_field(W, H, cx, cy, palette)
    trace = np.zeros((H, W))
    pads = np.zeros((H, W))
    for side in (-1, 1):
        for k in range(9):
            y = card[1] + (k + 0.5) * (card[3] - card[1]) / 9 + rng.uniform(-0.2, 0.2) * ch
            x = cx + side * (R + rng.uniform(0.25, 1.2) * ch)
            pts = [(x, y)]
            for _ in range(rng.integers(2, 4)):
                run = rng.uniform(1.5, 5.5) * ch
                x += side * run
                pts.append((x, y))
                if rng.random() < 0.6:
                    d = rng.choice([-1, 1]) * rng.uniform(0.4, 1.4) * ch
                    x += side * abs(d)
                    y += d
                    pts.append((x, y))
            if 0 < x < W and 0 < y < H:
                trace += _polyline_mask(W, H, pts, max(1.0, 0.75 * u))
                pr = max(2.0, 1.6 * u)
                pads += np.clip(pr + 0.5 - np.hypot(xx - x, yy - y), 0, 1) - \
                    np.clip(pr * 0.45 + 0.5 - np.hypot(xx - x, yy - y), 0, 1)
    trace = np.clip(trace + pads, 0, 1)
    fade = np.clip((np.abs(xx - cx) - R * 0.95) / (0.6 * R), 0, 1) * (1 - np.clip((np.abs(xx - cx) - 0.47 * W) / (0.03 * W), 0, 1))
    img += hue * (trace * 0.20 * fade)[..., None]
    img += hue * (_blur(trace * fade, 2.0 * u) * 0.18)[..., None]

    # ---- Bouncer's bands: dark fields with scanlines, edge line stepping into a chamfered tab
    def band(points_poly, edge_pts, field_dir):
        m = _poly_mask(W, H, points_poly)
        _over(img, bg * 0.55, m * 0.88)
        edge = _polyline_mask(W, H, edge_pts, max(1.0, 0.75 * u))
        dist = _blur(edge, 6 * u)
        dist = dist / (dist.max() + 1e-9)
        field = scanlines(H, W, 3 * u) * m * (0.10 + 0.55 * dist)
        _add(img, accent, field * 0.22)
        _add(img, accent, _blur(edge, 2.2 * u) * 1.1)
        _add(img, accent, _blur(edge, 9 * u) * 1.6)
        _over(img, np.array([1.0, 1.0, 1.0]) * 0.92 + fg * 0.08, edge * 0.95)

    sec = regions.get("secondary_help", (0, 5, 33))
    help_w = max(49, sec[2], regions.get("primary_help", (0, 3, 37))[2])
    tab_half = (help_w + 6) * cw / 2.0
    y_side = top_row_mid(0) - 0.15 * ch
    y_tab = top_row_mid(regions["header_offset"] + 2) - 0.05 * ch
    step = y_tab - y_side
    top_edge = [(-10, y_side), (cx - tab_half - step, y_side), (cx - tab_half, y_tab), (cx + tab_half, y_tab),
                (cx + tab_half + step, y_side), (W + 10, y_side)]
    band(top_edge + [(W + 10, -10), (-10, -10)], top_edge, 1)

    cd_half = max(36, regions.get("countdown", (0, 0, 29))[2] + 12) * cw / 2.0
    yb_side = top_row_mid(rows - 1) + 0.15 * ch
    yb_tab = grid.y(rows - 3) - 0.30 * ch
    stepb = yb_side - yb_tab
    bot_edge = [(-10, yb_side), (cx - cd_half - stepb, yb_side), (cx - cd_half, yb_tab), (cx + cd_half, yb_tab),
                (cx + cd_half + stepb, yb_side), (W + 10, yb_side)]
    band(bot_edge + [(W + 10, H + 10), (-10, H + 10)], bot_edge, -1)

    # ---- the card: chamfered smoked glass over the tree window, rainbow edge, corner tabs, scroll notches
    pts = chamfer_rect(card[0], card[1], card[2], card[3], chamf)
    body = _poly_mask(W, H, pts)
    _over(img, bg * 0.62, body * 0.80)
    sheen = np.clip(1 - (yy - card[1]) / (0.35 * (card[3] - card[1])), 0, 1) ** 2
    _add(img, fg, body * sheen * 0.025)
    _add(img, accent, body * scanlines(H, W, 3 * u) * 0.018)
    edge = _poly_mask(W, H, pts, fill=False, width=max(1.0, 0.75 * u))
    chue = hue_field(W, H, (card[0] + card[2]) / 2, (card[1] + card[3]) / 2, palette)
    _add(img, chue, _blur(edge, 2.0 * u) * 1.0)
    _add(img, chue, _blur(edge, 7.0 * u) * 0.9)
    _over(img, chue * 0.35 + 0.65, edge * 0.9)
    # corner tabs: a heavier segment along each chamfer (Bouncer's chamfered tabs, in the card's colors)
    tabs = np.zeros((H, W))
    t = chamf * 0.75
    for (ax, ay), (bx, by) in (((card[0] + chamf, card[1]), (card[0], card[1] + chamf)),
                               ((card[2] - chamf, card[1]), (card[2], card[1] + chamf)),
                               ((card[2], card[3] - chamf), (card[2] - chamf, card[3])),
                               ((card[0], card[3] - chamf), (card[0] + chamf, card[3]))):
        mx, my = (ax + bx) / 2, (ay + by) / 2
        dx, dy = (bx - ax) / math.hypot(bx - ax, by - ay), (by - ay) / math.hypot(bx - ax, by - ay)
        nx, ny = dy, -dx
        if (mx - (card[0] + card[2]) / 2) * nx + (my - (card[1] + card[3]) / 2) * ny < 0:
            nx, ny = -nx, -ny
        o = 1.6 * u
        tabs += _polyline_mask(W, H, [(mx - dx * t / 2 + nx * o, my - dy * t / 2 + ny * o),
                                      (mx + dx * t / 2 + nx * o, my + dy * t / 2 + ny * o)], max(2.0, 2.2 * u))
    _add(img, chue, _blur(tabs, 3 * u) * 0.9)
    _over(img, chue * 0.25 + 0.75, np.clip(tabs, 0, 1))
    # notches where ↑↑↑ / ↓↓↓ appear: small chamfered plates straddling the edge
    nc = (cols - 3) // 2
    for row in (up_row, down_row):
        x0, x1 = grid.x(nc) - 0.6 * cw, grid.x(nc + 3) + 0.6 * cw
        y0, y1 = grid.y(row) + 0.06 * ch, grid.y(row + 1) - 0.06 * ch
        npts = chamfer_rect(x0, y0, x1, y1, 0.3 * ch)
        _over(img, bg * 0.5, _poly_mask(W, H, npts) * 0.92)
        ne = _poly_mask(W, H, npts, fill=False, width=max(1.0, 0.6 * u))
        _add(img, chue, _blur(ne, 1.6 * u) * 0.8)
        _over(img, chue * 0.4 + 0.6, ne * 0.7)

    if "branding" in regions:
        nameplate(img, grid, palette, regions, font)
    return np.clip(img, 0, 1), {"card": card, "ring_r": R, "tab_y": y_tab, "bottom_tab_y": yb_tab}


def dither(img):
    """Ordered (Bayer 4x4) dither to 8 bits: no banding on the dark gradients, compresses well on the ESP."""
    H, W = img.shape[:2]
    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0 - 0.47
    img = img + np.tile(bayer, (H // 4 + 1, W // 4 + 1))[:H, :W][..., None] / 255.0
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
