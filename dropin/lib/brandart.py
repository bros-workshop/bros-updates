"""BrOS brand art: the wordmark "Br◯S" (the O is the house ring: a conic-rainbow neon tube), the badge (the
ring with "BrOS" inside, like the boot keyframe and Peace Out's menu), and the bare mark (the ring).

Rendered from real glyph outlines (Pango + cairo, Inter Display Bold, falling back to any bold sans), so the
same geometry comes out as PNG (numpy/cairo) and SVG (paths written by hand, no font needed to view them).
MIT license, original artwork.
"""
import math

import cairo
import numpy as np

import ringart as ra
from dropin_common import cyclic_gradient, hex_rgb

try:
    import gi
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo
except (ImportError, ValueError):  # pragma: no cover - Pango is part of every desktop install
    Pango = PangoCairo = None

FONT = "Inter Display Bold"
TEXT = "BrOS"


def _layout(cr, text, px, font=FONT):
    lay = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string(font)
    fd.set_absolute_size(px * Pango.SCALE)
    lay.set_font_description(fd)
    lay.set_text(text, -1)
    return lay


# the ring that replaces the O: outer diameter = the O's own ink height (cap height + the round overshoot), so
# it stands exactly as tall as a round capital between "B" and "S"; tube width (color marks) = this × stem
RING_TUBE = 0.62
RING_AIR = 0.025


def glyph_geometry(cap_px, font=FONT):
    """Outlines and metrics for "BrOS" at cap height cap_px, with the O replaced by the ring.

    The ring is a circle as tall as the O, which makes it wider than the O, so "S" moves right by the
    difference; the gaps r|ring and ring|S are Inter's own spacing around its O (ink to ink). Returns the
    paths of "Br" and "S" (S already moved), "ring": (cx, cy, outer diameter), the stem width and the total
    ink box (x, y, w, h)."""
    rec = cairo.RecordingSurface(cairo.CONTENT_ALPHA, None)
    cr = cairo.Context(rec)
    # font size such that the cap height of "H" equals cap_px
    probe = _layout(cr, "H", 100, font)
    ink, _ = probe.get_pixel_extents()
    size = 100.0 * cap_px / max(1, ink.height)
    lay = _layout(cr, TEXT, size, font)
    S = Pango.SCALE
    base = lay.get_baseline() / S

    def pos_x(i):
        return lay.index_to_pos(i).x / S

    def ink_of(text):
        e, _ = _layout(cr, text, size, font).get_extents()
        return e.x / S, e.y / S, e.width / S, e.height / S

    bx, by, bw, bh = ink_of(TEXT[0:2])
    ox, oy, ow, oh = ink_of(TEXT[2])
    sx, sy, sw, sh = ink_of(TEXT[3])
    br_right = pos_x(0) + bx + bw
    o_left, o_right = pos_x(2) + ox, pos_x(2) + ox + ow
    s_left = pos_x(3) + sx
    # Inter's own gaps around its O, plus a little air for the tube's glow (a neon O reads tighter than ink)
    gap_l = o_left - br_right + RING_AIR * cap_px
    gap_r = s_left - o_right + RING_AIR * cap_px
    D = oh
    ring_left = br_right + gap_l
    shift = (ring_left + D + gap_r) - s_left
    paths = {}
    for name, (a, b, dx) in {"Br": (0, 2, 0.0), "S": (3, 4, shift)}.items():
        cr.new_path()
        cr.move_to(pos_x(a) + dx, 0)
        PangoCairo.layout_path(cr, _layout(cr, TEXT[a:b], size, font))
        paths[name] = cr.copy_path()
    cx, cy = ring_left + D / 2.0, oy + oh / 2.0
    # stem width of "B": the ink width of "l" is a good proxy
    stem = ink_of("l")[2]
    x0 = pos_x(0) + bx
    x1 = pos_x(3) + shift + sx + sw
    y0 = min(by, sy, cy - D / 2.0)
    y1 = max(by + bh, sy + sh, cy + D / 2.0)
    return {"size": size, "baseline": base, "paths": paths, "ring": (cx, cy, D), "stem": stem,
            "gaps": (gap_l, gap_r), "ink": (x0, y0, x1 - x0, y1 - y0)}


def _path_to_svg(path, dx=0.0, dy=0.0):
    out = []
    for kind, pts in path:
        if kind == cairo.PATH_MOVE_TO:
            out.append("M%.2f %.2f" % (pts[0] + dx, pts[1] + dy))
        elif kind == cairo.PATH_LINE_TO:
            out.append("L%.2f %.2f" % (pts[0] + dx, pts[1] + dy))
        elif kind == cairo.PATH_CURVE_TO:
            out.append("C%.2f %.2f %.2f %.2f %.2f %.2f" % (pts[0] + dx, pts[1] + dy, pts[2] + dx, pts[3] + dy,
                                                           pts[4] + dx, pts[5] + dy))
        elif kind == cairo.PATH_CLOSE_PATH:
            out.append("Z")
    return "".join(out)


def _letters_alpha(geo, W, H, dx, dy, ss=1):
    """Coverage (float HxW) of the "Br" and "S" outlines placed at (dx, dy)."""
    surf = cairo.ImageSurface(cairo.FORMAT_A8, W, H)
    cr = cairo.Context(surf)
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    cr.translate(dx, dy)
    for name in ("Br", "S"):
        cr.new_path()
        cr.append_path(geo["paths"][name])
        cr.fill()
    surf.flush()
    stride = surf.get_stride()
    a = np.frombuffer(surf.get_data(), np.uint8).reshape(H, stride)[:, :W].astype(np.float64) / 255.0
    return a


def _tube(W, H, cx, cy, R, w, palette, glow=1.0, sigma=None):
    """Premultiplied rgb + alpha of a conic-rainbow neon tube (the house ring) on a WxH canvas."""
    ss = 3
    xs = (np.arange(W * ss) + 0.5) / ss - cx
    ys = (np.arange(H * ss) + 0.5) / ss - cy
    x, y = np.meshgrid(xs, ys)
    r = np.hypot(x, y)
    d = r - R
    hue = cyclic_gradient(palette["rainbow"], np.mod(np.arctan2(x, -y) / (2 * np.pi), 1.0))
    half = w / 2.0
    core = np.clip(half + 0.5 - np.abs(d), 0, 1)
    hot = np.clip(1 - (np.abs(d) / max(half, 0.5)) ** 2, 0, 1)
    sg = sigma if sigma is not None else max(1.0, w * 1.6)
    gl = np.clip(glow * (0.50 * np.exp(-d * d / (2 * sg * sg)) + 0.38 * np.exp(-d * d / (2 * (sg / 3.5) ** 2))), 0, 1)
    cc = hue * (1 - 0.45 * hot[..., None]) + 0.45 * hot[..., None]
    a = core + (1 - core) * gl
    prem = core[..., None] * cc + ((1 - core) * gl)[..., None] * hue
    return ra._downsample(prem, ss), ra._downsample(a, ss)


def wordmark(cap_px, palette, glow=1.0, letter_rgb=None, pad=None):
    """RGBA uint8 of "Br◯S" with cap height cap_px. Letters white-hot (deck fg), O = neon ring."""
    geo = glyph_geometry(cap_px)
    ix, iy, iw, ih = geo["ink"]
    p = int(math.ceil(pad if pad is not None else cap_px * 0.6))
    W, H = int(math.ceil(iw)) + 2 * p, int(math.ceil(ih)) + 2 * p
    dx, dy = p - ix, p - iy
    la = _letters_alpha(geo, W, H, dx, dy)
    col = np.array(letter_rgb or hex_rgb(palette["fg"]))
    cx, cy, D = geo["ring"]
    w = geo["stem"] * RING_TUBE
    prem_r, a_r = _tube(W, H, cx + dx, cy + dy, D / 2.0 - w / 2.0, w, palette, glow=glow,
                        sigma=max(1.0, cap_px * 0.07))
    # a soft cool halo behind the letters (smoked-glass glow), then letters over the ring layer
    halo = ra._blur(la, max(1.0, cap_px * 0.06)) * 0.35 * glow
    prem = prem_r + (1 - a_r)[..., None] * (col * halo[..., None])
    a = a_r + (1 - a_r) * halo
    prem = la[..., None] * col + (1 - la)[..., None] * prem
    a = la + (1 - la) * a
    return ra.to_rgba8(prem, a)


def badge(size_px, palette, text_scale=1.0, bloom=True):
    """RGBA uint8 square: the house ring (keyframe proportions: ring radius = 0.36 of the canvas) with
    "BrOS" in white-hot Inter Display Bold inside, like the boot keyframe and Peace Out's menu."""
    n = int(size_px)
    S = n / (2 * 0.36) * ra.RING_R * 2  # pick the short side S so that RING_R*S = 0.36*n
    S = 0.36 * n / ra.RING_R
    prem, a = ra.ring_layers(S, palette, n=n)
    if bloom:
        b = ra.bloom_image(S, palette, half=False)
        bb = np.zeros((n, n, 4), np.uint8)
        o = (b.shape[0] - n) // 2
        if o >= 0:
            bb = b[o:o + n, o:o + n]
        ba = bb[..., 3].astype(np.float64) / 255.0 * ra.KEY_BLOOM
        # fade the bloom out before the canvas edge so the badge has no visible square on any background
        yy, xx = np.mgrid[0:n, 0:n]
        rr = np.hypot(xx - n / 2 + 0.5, yy - n / 2 + 0.5) / n
        ba *= np.clip((0.5 - rr) / 0.12, 0, 1) ** 2
        bp = bb[..., :3].astype(np.float64) / 255.0 * ba[..., None]
        prem = prem + (1 - a)[..., None] * bp
        a = a + (1 - a) * ba
    cap = 0.165 * n * text_scale
    rec = cairo.RecordingSurface(cairo.CONTENT_ALPHA, None)
    cr = cairo.Context(rec)
    lay = _layout(cr, TEXT, 100.0)
    ink, _ = _layout(cr, "H", 100.0).get_pixel_extents()
    size = 100.0 * cap / max(1, ink.height)
    surf = cairo.ImageSurface(cairo.FORMAT_A8, n, n)
    cr = cairo.Context(surf)
    lay = _layout(cr, TEXT, size)
    tink, _ = lay.get_extents()
    S_ = Pango.SCALE
    cr.move_to(n / 2 - (tink.x + tink.width / 2) / S_, n / 2 - (tink.y + tink.height / 2) / S_)
    PangoCairo.layout_path(cr, lay)
    cr.fill()
    surf.flush()
    la = np.frombuffer(surf.get_data(), np.uint8).reshape(n, surf.get_stride())[:, :n].astype(np.float64) / 255.0
    col = np.array(hex_rgb(palette["fg"]))
    halo = ra._blur(la, max(1.0, cap * 0.08)) * 0.30
    prem = prem + (1 - a)[..., None] * (col * halo[..., None])
    a = a + (1 - a) * halo
    prem = la[..., None] * col + (1 - la)[..., None] * prem
    a = la + (1 - la) * a
    return ra.to_rgba8(prem, a)


def keyframe_text(S, palette):
    """The wordmark that sits inside the keyframe ring on every boot stage: "BrOS" in white-hot Inter
    Display Bold, cap height 0.035*S (small and confident), with a faint halo. RGBA uint8, centered."""
    cap = 0.035 * S
    rec = cairo.RecordingSurface(cairo.CONTENT_ALPHA, None)
    cr = cairo.Context(rec)
    ink, _ = _layout(cr, "H", 100.0).get_pixel_extents()
    size = 100.0 * cap / max(1, ink.height)
    lay = _layout(cr, TEXT, size)
    tink, _ = lay.get_extents()
    S_ = Pango.SCALE
    pad = int(math.ceil(cap * 0.8))
    W = int(math.ceil(tink.width / S_)) + 2 * pad
    H = int(math.ceil(tink.height / S_)) + 2 * pad
    W += W % 2
    H += H % 2
    surf = cairo.ImageSurface(cairo.FORMAT_A8, W, H)
    cr = cairo.Context(surf)
    lay = _layout(cr, TEXT, size)
    cr.move_to(W / 2 - (tink.x + tink.width / 2) / S_, H / 2 - (tink.y + tink.height / 2) / S_)
    PangoCairo.layout_path(cr, lay)
    cr.fill()
    surf.flush()
    la = np.frombuffer(surf.get_data(), np.uint8).reshape(H, surf.get_stride())[:, :W].astype(np.float64) / 255.0
    col = np.array(hex_rgb(palette["fg"]))
    halo = ra._blur(la, max(1.0, cap * 0.10)) * 0.30
    prem = la[..., None] * col + (1 - la)[..., None] * (col * halo[..., None])
    a = la + (1 - la) * halo
    return ra.to_rgba8(prem, a)


def _ring_svg(cx, cy, R, sw, palette, glow_sd=None, core=True, n=72):
    """SVG fragment: the house ring as n conic-rainbow arc segments (+ a blurred copy as the glow, + the
    white-hot center line)."""
    cols = cyclic_gradient(palette["rainbow"], (np.arange(n) + 0.5) / n)
    segs = []
    for k in range(n):
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1.06) / n
        x0, y0 = cx + R * math.sin(a0), cy - R * math.cos(a0)
        x1, y1 = cx + R * math.sin(a1), cy - R * math.cos(a1)
        c = "#%02x%02x%02x" % tuple(int(v * 255 + 0.5) for v in cols[k])
        segs.append('<path d="M%.2f %.2fA%.2f %.2f 0 0 1 %.2f %.2f" stroke="%s"/>' % (x0, y0, R, R, x1, y1, c))
    ring = '<g fill="none" stroke-width="%.2f" stroke-linecap="butt">%s</g>' % (sw, "".join(segs))
    out = ('<g filter="url(#glow)" opacity="0.9">%s</g>' % ring) if glow_sd else ""
    out += ring
    if core:
        out += ('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="none" stroke="#ffffff" stroke-opacity="0.45" '
                'stroke-width="%.2f"/>' % (cx, cy, R, sw * 0.28))
    return out


def _glow_defs(sd):
    return ('<filter id="glow" x="-50%%" y="-50%%" width="200%%" height="200%%">'
            '<feGaussianBlur stdDeviation="%.2f"/></filter>' % sd) if sd else ""


def _svg(W, H, defs, body, title="BrOS"):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %.1f %.1f" width="%d" height="%d">'
            '<title>%s</title><defs>%s</defs>%s</svg>\n') % (W, H, int(W + 0.5), int(H + 0.5), title, defs, body)


def _text_path(text, cap_px, cx, cy, font=FONT):
    """SVG path data of text set at cap height cap_px, its ink box centered on (cx, cy)."""
    rec = cairo.RecordingSurface(cairo.CONTENT_ALPHA, None)
    cr = cairo.Context(rec)
    ink, _ = _layout(cr, "H", 100.0, font).get_pixel_extents()
    size = 100.0 * cap_px / max(1, ink.height)
    lay = _layout(cr, text, size, font)
    tink, _ = lay.get_extents()
    S_ = Pango.SCALE
    cr.move_to(cx - (tink.x + tink.width / 2) / S_, cy - (tink.y + tink.height / 2) / S_)
    PangoCairo.layout_path(cr, lay)
    return _path_to_svg(cr.copy_path())


# the bare mark's proportions (radius and tube width per canvas side): chunkier than the boot ring's
# (w/R 0.075) so it still reads as a ring at 16 px
MARK_R, MARK_W = 0.34, 0.075


def ring_mark(size_px, palette):
    """RGBA uint8 square: the bare mark, the house ring alone, tube thick enough to read at favicon sizes."""
    n = int(size_px)
    w = max(2.0, MARK_W * n)
    prem, a = _tube(n, n, n / 2.0, n / 2.0, MARK_R * n, w, palette, glow=0.9, sigma=max(0.7, 0.045 * n))
    return ra.to_rgba8(prem, a)


def ring_svg(size_px, palette, glow=True):
    n = float(size_px)
    sw = max(2.0, MARK_W * n)
    sd = 0.045 * n if glow else None
    return _svg(n, n, _glow_defs(sd), _ring_svg(n / 2, n / 2, MARK_R * n, sw, palette, glow_sd=sd))


def badge_svg(size_px, palette, glow=True):
    """SVG of the badge: the ring (keyframe proportions, radius 0.36 of the side) with "BrOS" inside."""
    n = float(size_px)
    R = 0.36 * n
    sw = max(2.0, R * ra.RING_W / ra.RING_R)
    sd = R * ra.GLOW_SIGMA / ra.RING_R * 0.6 if glow else None
    body = _ring_svg(n / 2, n / 2, R, sw, palette, glow_sd=sd)
    body += '<path d="%s" fill="%s"/>' % (_text_path(TEXT, 0.165 * n, n / 2, n / 2), palette["fg"])
    return _svg(n, n, _glow_defs(sd), body)


def mono_svg(kind, size_px, color="currentColor"):
    """Single-color SVG (symbolic icons, monochrome UIs): kind = "ring" | "badge" | "wordmark"."""
    n = float(size_px)
    if kind == "ring":
        return _svg(n, n, "", '<circle cx="%.2f" cy="%.2f" r="%.2f" fill="none" stroke="%s" stroke-width="%.2f"/>'
                    % (n / 2, n / 2, MARK_R * n, color, max(1.5, MARK_W * n * 1.4)))
    if kind == "badge":
        R = 0.36 * n
        return _svg(n, n, "", '<circle cx="%.2f" cy="%.2f" r="%.2f" fill="none" stroke="%s" stroke-width="%.2f"/>'
                    '<path d="%s" fill="%s"/>' % (n / 2, n / 2, R, color, max(1.5, 0.045 * n),
                                                   _text_path(TEXT, 0.165 * n, n / 2, n / 2), color))
    geo = glyph_geometry(n)
    ix, iy, iw, ih = geo["ink"]
    p = n * 0.15
    W, H = iw + 2 * p, ih + 2 * p
    dx, dy = p - ix, p - iy
    cx, cy, D = geo["ring"]
    w = geo["stem"] * 0.8
    letters = _path_to_svg(geo["paths"]["Br"], dx, dy) + _path_to_svg(geo["paths"]["S"], dx, dy)
    return _svg(W, H, "", '<circle cx="%.2f" cy="%.2f" r="%.2f" fill="none" stroke="%s" stroke-width="%.2f"/>'
                '<path d="%s" fill="%s"/>' % (cx + dx, cy + dy, D / 2.0 - w / 2.0, color, w, letters, color))


def ansi_badge(palette, rows=11, bg=None):
    """Terminal art: the ring drawn with half blocks in 24-bit color, "BrOS" as real bold text in the middle
    row (fastfetch "file-raw" logo, MOTDs). rows is odd so the word sits on the ring's center line. Cells are
    1:2, so one cell = two square pixels stacked. Transparent where the ring is not (no background set)."""
    n = 2 * rows
    img = ring_mark(n, palette).astype(np.float64) / 255.0
    base = np.array(hex_rgb(bg or palette["bg"]))
    fg = hex_rgb(palette["fg"])

    def px(y, x):
        a = img[y, x, 3]
        if a < 0.12:
            return None
        c = img[y, x, :3] * a + base * (1 - a)   # blend the glow against the terminal's (deck) background
        return tuple(int(v * 255 + 0.5) for v in c)

    word_row, cols = rows // 2, n
    w0 = (cols - len(TEXT)) // 2
    fgc = tuple(int(v * 255 + 0.5) for v in fg)
    lines = []
    for r in range(rows):
        cells = []                       # (char, fg rgb | None, bg rgb | None, bold)
        for x in range(cols):
            if r == word_row and w0 <= x < w0 + len(TEXT):
                cells.append((TEXT[x - w0], fgc, None, True))
                continue
            top, bot = px(2 * r, x), px(2 * r + 1, x)
            if top is None and bot is None:
                cells.append((" ", None, None, False))
            elif bot is None:
                cells.append(("\u2580", top, None, False))
            elif top is None:
                cells.append(("\u2584", bot, None, False))
            else:
                cells.append(("\u2580", top, bot, False))
        while cells and cells[-1][0] == " ":
            cells.pop()
        out, state = [], (None, None, False)
        for ch, f, b_, bold in cells:
            st = (f, b_, bold) if ch != " " else (None, None, False)
            if st != state:
                sgr = ["0"] + (["1"] if bold else []) + (["38;2;%d;%d;%d" % f] if f else []) + \
                      (["48;2;%d;%d;%d" % b_] if b_ else [])
                out.append("\x1b[%sm" % ";".join(sgr))
                state = st
            out.append(ch)
        if state != (None, None, False):
            out.append("\x1b[0m")
        lines.append("".join(out))
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines) + "\n"


def wordmark_svg(cap_px, palette, glow=True):
    """SVG text of "Br◯S": glyph outlines as paths, the O as 72 conic-rainbow arc segments, glow as an
    feGaussianBlur filter. Viewable without any font installed."""
    geo = glyph_geometry(cap_px)
    ix, iy, iw, ih = geo["ink"]
    p = cap_px * 0.6
    W, H = iw + 2 * p, ih + 2 * p
    dx, dy = p - ix, p - iy
    cx, cy, D = geo["ring"]
    w = geo["stem"] * RING_TUBE
    sd = cap_px * 0.07 if glow else None
    letters = _path_to_svg(geo["paths"]["Br"], dx, dy) + _path_to_svg(geo["paths"]["S"], dx, dy)
    body = _ring_svg(cx + dx, cy + dy, D / 2.0 - w / 2.0, w, palette, glow_sd=sd)
    body += '<path d="%s" fill="%s"/>' % (letters, palette["fg"])
    return _svg(W, H, _glow_defs(sd), body)


def keyframe_full(W, H, palette, word=True):
    """THE shared keyframe as one picture (float rgb HxWx3): ringart.keyframe (ring + bloom on bg) with the
    "BrOS" keyframe_text centered on it, exactly where Plymouth, the greeter and the entrance put it. Other
    stages (Peace Out's send-off end, zone's ring savers) should match this frame."""
    img = ra.keyframe(W, H, palette)
    if word:
        wm = keyframe_text(min(W, H), palette)
        ra.composite_over(img, wm, W // 2 - wm.shape[1] // 2, H // 2 - wm.shape[0] // 2)
    return img
