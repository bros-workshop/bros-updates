"""Ring motif renderer shared by every dropin stage (Limine wallpaper, Plymouth assets, greeter, entrance).

Geometry is defined relative to S = the short side of the output in pixels, so every stage draws the same
ring at the same place: center of the output, radius RING_R*S. Images are straight-alpha RGBA (uint8).
"""
import math

import numpy as np

from dropin_common import cyclic_gradient, hex_rgb

RING_R = 0.10          # ring radius / S
BIG_R = 0.25           # Limine's frame ring radius / S (Plymouth opens on it and collapses it to RING_R)
RING_W = 0.0075        # core tube width / S (min 2 px)
GLOW_SIGMA = 0.016     # outer glow sigma / S
BLOOM_SIGMA = 0.045    # wide bloom sigma / S
KEY_BLOOM = 0.35       # bloom opacity in the resolved keyframe (all stages agree on it)
N_PIECES = 72          # ring shards (5 degrees each)
N_HUES = 24            # hue buckets for tinted dots


def geometry(S, radius_f=RING_R):
    R = radius_f * S
    w = max(2.0, RING_W * S)
    sigma = GLOW_SIGMA * S
    ext = R + 3.4 * sigma + w
    n = 2 * int(math.ceil(ext)) + 2
    return {"S": S, "R": R, "w": w, "sigma": sigma, "size": n}


def _grid(n, ss=1, part=None):
    """pixel-center coordinates of an n×n image (optionally supersampled), origin at the image center.
    part (x0, y0, x1, y1): only those pixels of it."""
    c = (np.arange(n * ss) + 0.5) / ss - n / 2.0
    x0, y0, x1, y1 = part or (0, 0, n, n)
    x, y = np.meshgrid(c[x0 * ss:x1 * ss], c[y0 * ss:y1 * ss])
    return x, y


def _downsample(a, ss):
    if ss == 1:
        return a
    h, w = a.shape[0] // ss, a.shape[1] // ss
    return a.reshape(h, ss, w, ss, *a.shape[2:]).mean(axis=(1, 3))


def _hue_t(x, y):
    """0 at 12 o'clock, increasing clockwise, in [0,1)."""
    return np.mod(np.arctan2(x, -y) / (2 * np.pi), 1.0)


def ring_layers(S, palette, ss=3, lit=1.0, glow=1.0, n=None, radius_f=RING_R, part=None):
    """Return (premultiplied rgb, alpha) float arrays of the ring centered in an n×n canvas, or of a part of it."""
    g = geometry(S, radius_f)
    n = n or g["size"]
    R, w, sigma = g["R"], g["w"], g["sigma"]
    x, y = _grid(n, ss, part)
    r = np.hypot(x, y)
    d = r - R
    t = _hue_t(x, y)
    hue = cyclic_gradient(palette["rainbow"], t)
    # anti-aliased tube coverage (supersampled box) and a hot center line
    half = w / 2.0
    core = np.clip(half + 0.5 - np.abs(d), 0.0, 1.0)
    hot = np.clip(1.0 - (np.abs(d) / max(half, 0.5)) ** 2, 0.0, 1.0)
    white = np.ones_like(hue)
    core_col = hue * (1 - 0.55 * hot[..., None]) + white * (0.55 * hot[..., None])
    gl = glow * (0.50 * np.exp(-d * d / (2 * sigma * sigma)) +
                 0.38 * np.exp(-d * d / (2 * (sigma / 3.5) ** 2)))
    gl = np.clip(gl, 0, 1)
    if lit < 1.0:
        # unlit tube: dim, desaturated glass, almost no glow
        gray = hue.mean(axis=-1, keepdims=True)
        core_col = (hue * 0.55 + gray * 0.45) * (0.45 + 0.55 * lit)
        gl = gl * lit * lit
        core = core * (0.55 + 0.45 * lit)
    a = core + (1 - core) * gl
    prem = core[..., None] * core_col + ((1 - core) * gl)[..., None] * hue
    return _downsample(prem, ss), _downsample(a, ss)


def to_rgba8(prem, a):
    a = np.clip(a, 0, 1)
    rgb = np.where(a[..., None] > 1e-6, prem / np.maximum(a[..., None], 1e-6), 0.0)
    out = np.concatenate([np.clip(rgb, 0, 1), a[..., None]], axis=-1)
    return (out * 255.0 + 0.5).astype(np.uint8)


def ring_image(S, palette, **kw):
    return to_rgba8(*ring_layers(S, palette, **kw))


def _blur(a, sigma):
    """2D gaussian blur via FFT (zero padded)."""
    h, w = a.shape
    pad = int(math.ceil(3.5 * sigma))
    H, Wd = h + 2 * pad, w + 2 * pad
    big = np.zeros((H, Wd))
    big[pad:pad + h, pad:pad + w] = a
    fy = np.fft.fftfreq(H)[:, None]
    fx = np.fft.fftfreq(Wd)[None, :]
    k = np.exp(-2 * (np.pi ** 2) * (sigma ** 2) * (fx * fx + fy * fy))
    out = np.real(np.fft.ifft2(np.fft.fft2(big) * k))
    return np.clip(out[pad:pad + h, pad:pad + w], 0, None)


def _canvas(rgba, n, px, py):
    """Cut the non-transparent part of an n×n layer into a square canvas centered on (px, py)."""
    cxi, cyi = int(round(px)), int(round(py))
    ys, xs = np.nonzero(rgba[..., 3] > 0)
    dmax = np.sqrt(np.max((xs + 1 - cxi) ** 2 + (ys + 1 - cyi) ** 2 + 0.0)) if len(xs) else 2
    h = int(math.ceil(dmax)) + 1
    L = 2 * h
    img = np.zeros((L, L, 4), np.uint8)
    ox, oy = cxi - h, cyi - h
    sx0, sy0 = max(0, ox), max(0, oy)
    sx1, sy1 = min(n, ox + L), min(n, oy + L)
    img[sy0 - oy:sy1 - oy, sx0 - ox:sx1 - ox] = rgba[sy0:sy1, sx0:sx1]
    return {"img": img, "ox": ox, "oy": oy, "L": L}


def ring_pieces(S, palette):
    """The lit ring as N_PIECES neon segments, each in two layers:
      glow: the 2D-blurred glow of that segment's tube (rounded, overlapping its neighbors),
      core: the tube itself inside the 5-degree wedge, partitioned per output pixel so the cores tile
            exactly (no seams, no beading).
    The script stacks all glows below all cores; ring_image_from_pieces() does the same for ring.png.
    Returns list of dicts {core: canvas, glow: canvas, theta}."""
    g = geometry(S)
    n = g["size"]
    R, w, sigma = g["R"], g["w"], g["sigma"]
    ss = 3
    xs_, ys_ = _grid(n, ss)
    d_ss = np.hypot(xs_, ys_) - R
    half = w / 2.0
    core_ss = np.clip(half + 0.5 - np.abs(d_ss), 0.0, 1.0)
    hot_ss = np.clip(1.0 - (np.abs(d_ss) / max(half, 0.5)) ** 2, 0.0, 1.0)
    core_all = _downsample(core_ss, ss)
    hot_all = _downsample(core_ss * hot_ss, ss)
    x, y = _grid(n)
    t = _hue_t(x, y)
    k_px = np.floor(t * N_PIECES).astype(int) % N_PIECES
    hue = cyclic_gradient(palette["rainbow"], t)
    white = np.ones_like(hue)
    hot_frac = np.where(core_all > 1e-6, hot_all / np.maximum(core_all, 1e-6), 0)
    core_col = hue * (1 - 0.55 * hot_frac[..., None]) + white * (0.55 * hot_frac[..., None])
    g1 = 0.50 * math.sqrt(2 * math.pi) * sigma / w
    s2 = sigma / 3.5
    g2 = 0.38 * math.sqrt(2 * math.pi) * s2 / w
    pieces = []
    for k in range(N_PIECES):
        sel = k_px == k
        core = np.where(sel, core_all, 0.0)
        gl = np.clip(g1 * _blur(core, sigma) + g2 * _blur(core, s2), 0, 1)
        th = (k + 0.5) / N_PIECES * 2 * np.pi
        px, py = n / 2.0 + R * math.sin(th), n / 2.0 - R * math.cos(th)
        glow = _canvas(to_rgba8(hue * gl[..., None], gl), n, px, py)
        corec = _canvas(to_rgba8(core_col * core[..., None], core), n, px, py)
        pieces.append({"glow": glow, "core": corec, "theta": th})
    return pieces


def ring_image_from_pieces(S, pieces):
    """Composite the segments (straight-alpha over; all glows, then all cores) into one ring image."""
    n = geometry(S)["size"]
    prem = np.zeros((n, n, 3))
    a = np.zeros((n, n))
    for layer in ("glow", "core"):
        for p in pieces:
            c = p[layer]
            img = c["img"].astype(np.float64) / 255.0
            ox, oy, L = c["ox"], c["oy"], c["L"]
            sx0, sy0 = max(0, ox), max(0, oy)
            sx1, sy1 = min(n, ox + L), min(n, oy + L)
            src = img[sy0 - oy:sy1 - oy, sx0 - ox:sx1 - ox]
            sa = src[..., 3]
            prem[sy0:sy1, sx0:sx1] = src[..., :3] * sa[..., None] + prem[sy0:sy1, sx0:sx1] * (1 - sa[..., None])
            a[sy0:sy1, sx0:sx1] = sa + a[sy0:sy1, sx0:sx1] * (1 - sa)
    return to_rgba8(prem, a)


def lit_ring(S, palette):
    """(ring_rgba, pieces): the lit ring built from its segments."""
    pieces = ring_pieces(S, palette)
    return ring_image_from_pieces(S, pieces), pieces


def bloom_image(S, palette, half=True):
    """Wide soft bloom around the ring plus faint light pooled inside it. Rendered at half resolution when
    half=True (the script scales it ×2 once at start)."""
    R = RING_R * S
    bs = BLOOM_SIGMA * S
    ext = R + 3.2 * bs
    f = 0.5 if half else 1.0
    n = 2 * int(math.ceil(ext * f)) + 2
    x, y = _grid(n)
    x, y = x / f, y / f
    r = np.hypot(x, y)
    d = r - R
    hue = cyclic_gradient(palette["rainbow"], _hue_t(x, y))
    a = 0.62 * np.exp(-d * d / (2 * bs * bs))
    inner = 0.10 * np.clip(1 - r / R, 0, 1) ** 1.5
    a = np.clip(a + inner, 0, 1)
    col = hue * 0.85 + 0.15
    return to_rgba8(col * a[..., None], a)


def glow_dot(size_px, core_sigma, glow_sigma, rgb, core_white=0.6, glow_amp=0.55):
    n = int(size_px) + (int(size_px) % 2)
    x, y = _grid(n, 3)
    r2 = x * x + y * y
    core = np.exp(-r2 / (2 * core_sigma ** 2))
    gl = glow_amp * np.exp(-r2 / (2 * glow_sigma ** 2))
    a = np.clip(core + (1 - core) * gl, 0, 1)
    c = np.array(rgb, dtype=np.float64)
    core_col = c * (1 - core_white) + core_white
    prem = core[..., None] * core_col + ((1 - core) * gl)[..., None] * c
    return to_rgba8(_downsample(prem, 3), _downsample(a, 3))


def hue_colors(palette, n=N_HUES):
    return cyclic_gradient(palette["rainbow"], (np.arange(n) + 0.5) / n)


def hud_ring(S, palette, radius_f, ticks, tick_len_f, tick_w_f, alpha, accent_every=0, size_f=None):
    """Monochrome tick ring (HUD) used by the spectrum act."""
    R = radius_f * S
    tl, tw = tick_len_f * S, max(1.0, tick_w_f * S)
    n = 2 * int(math.ceil(R + tl + 4)) + 2 if size_f is None else int(size_f * S)
    x, y = _grid(n, 3)
    r = np.hypot(x, y)
    th = np.mod(np.arctan2(x, -y), 2 * np.pi)
    per = 2 * np.pi / ticks
    k = np.floor(th / per)
    phase = th - (k + 0.5) * per
    arcpos = phase * r
    duty = 0.45
    inside_tick = np.abs(arcpos) < (per * R * duty / 2)
    radial = np.clip(tl / 2 + 0.5 - np.abs(r - R), 0, 1)
    cov = radial * inside_tick
    fg = np.array(hex_rgb(palette["fg"]))
    acc = np.array(hex_rgb(palette["accent"]))
    col = np.broadcast_to(fg, cov.shape + (3,)).copy()
    if accent_every:
        is_acc = (k.astype(int) % accent_every) == 0
        col[is_acc] = acc
        cov = np.where(is_acc, np.clip(cov * 1.6, 0, 1), cov)
    a = cov * alpha
    return to_rgba8(_downsample(col * a[..., None], 3), _downsample(a, 3))


def capsule(width, height, palette, border=1.5):
    """Password field: rounded pill, surface fill, rainbow hairline border."""
    ss = 3
    W, H = int(width), int(height)
    pad = int(H * 0.5)
    n_w, n_h = W + 2 * pad, H + 2 * pad
    xs = (np.arange(n_w * ss) + 0.5) / ss - n_w / 2.0
    ys = (np.arange(n_h * ss) + 0.5) / ss - n_h / 2.0
    x, y = np.meshgrid(xs, ys)
    rad = H / 2.0
    qx = np.maximum(np.abs(x) - (W / 2.0 - rad), 0)
    sd = np.hypot(qx, y) - rad          # signed distance to the pill outline
    fill = np.clip(0.5 - sd, 0, 1)
    edge = np.clip(border / 2 + 0.5 - np.abs(sd + border / 2), 0, 1)
    glow = 0.22 * np.exp(-np.maximum(sd, 0) ** 2 / (2 * (H * 0.22) ** 2)) * (sd > 0)
    t = np.clip((x + W / 2.0) / W, 0, 1) * (1 - 1.0 / len(palette["rainbow"]))
    hue = cyclic_gradient(palette["rainbow"], t)
    surf = np.array(hex_rgb(palette["surface"]))
    fa = fill * 0.92
    a = np.clip(edge + (1 - edge) * (fa + (1 - fa) * glow), 0, 1)
    prem = edge[..., None] * hue + ((1 - edge) * fa)[..., None] * surf + \
        ((1 - edge) * (1 - fa) * glow)[..., None] * hue
    return to_rgba8(_downsample(prem, ss), _downsample(a, ss)), pad


def composite_over(dst_rgb, src_rgba, x0, y0, opacity=1.0):
    """Straight-alpha 'over' of src (uint8 RGBA) onto dst (float rgb HxWx3) at integer offset."""
    h, w = src_rgba.shape[:2]
    H, W = dst_rgb.shape[:2]
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(W, x0 + w), min(H, y0 + h)
    if dx1 <= dx0 or dy1 <= dy0:
        return dst_rgb
    s = src_rgba[sy0:sy0 + (dy1 - dy0), sx0:sx0 + (dx1 - dx0)].astype(np.float64) / 255.0
    a = s[..., 3:4] * opacity
    dst_rgb[dy0:dy1, dx0:dx1] = s[..., :3] * a + dst_rgb[dy0:dy1, dx0:dx1] * (1 - a)
    return dst_rgb


def keyframe(W, H, palette, ring=None, bloom=None, bloom_opacity=KEY_BLOOM, lit=1.0):
    """Full-screen resolved keyframe: bg + bloom + ring at the center. Returns float rgb HxWx3."""
    from PIL import Image
    S = min(W, H)
    bg = np.array(hex_rgb(palette["bg"]))
    img = np.broadcast_to(bg, (H, W, 3)).copy()
    if bloom is None:
        bloom = bloom_image(S, palette)
        bloom = np.asarray(Image.fromarray(bloom).resize((bloom.shape[1] * 2, bloom.shape[0] * 2), Image.BILINEAR))
    if bloom_opacity > 0:
        composite_over(img, bloom, W // 2 - bloom.shape[1] // 2, H // 2 - bloom.shape[0] // 2, bloom_opacity * lit)
    if ring is None:
        ring = lit_ring(S, palette)[0] if lit >= 1.0 else ring_image(S, palette, lit=lit)
    composite_over(img, ring, W // 2 - ring.shape[1] // 2, H // 2 - ring.shape[0] // 2)
    return img


def save_png(arr, path):
    from PIL import Image
    if arr.dtype != np.uint8:
        arr = (np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8)
    mode = "RGBA" if arr.shape[-1] == 4 else "RGB"
    Image.fromarray(arr, mode).save(path, optimize=True)


def streak(length, width, angle, rgb, head_white=0.5):
    """Radial light streak pointing along angle (0 = up, clockwise): bright head at the outer end, tail
    fading towards the center. The canvas is square and centered on the streak's midpoint."""
    n = int(math.ceil(length + 4 * width)) + 2
    n += n % 2
    x, y = _grid(n, 3)
    ux, uy = math.sin(angle), -math.cos(angle)
    along = x * ux + y * uy                    # -L/2 (tail) .. +L/2 (head)
    across = -x * uy + y * ux
    u = np.clip(along / length + 0.5, 0, 1)
    inside = (along > -length / 2) & (along < length / 2 + width)
    prof = np.exp(-across * across / (2 * (width / 2.2) ** 2))
    a = np.where(inside, prof * (u ** 1.6), 0)
    hd = np.exp(-((along - length / 2) ** 2 + across ** 2) / (2 * (width * 0.9) ** 2))
    a = np.clip(a + hd, 0, 1)
    c = np.array(rgb, dtype=np.float64)
    col = c[None, None, :] * (1 - head_white * hd[..., None]) + head_white * hd[..., None]
    return to_rgba8(_downsample(col * a[..., None], 3), _downsample(a, 3))


def segment(w, h, rgb, alpha=1.0, glow=0.35):
    """Rounded LED segment for meters/equalizer, with a little glow around it."""
    pad = int(math.ceil(h * 0.35))
    W, H = int(w) + 2 * pad, int(h) + 2 * pad
    ss = 3
    xs = (np.arange(W * ss) + 0.5) / ss - W / 2.0
    ys = (np.arange(H * ss) + 0.5) / ss - H / 2.0
    x, y = np.meshgrid(xs, ys)
    r = min(w, h) * 0.3
    qx = np.maximum(np.abs(x) - (w / 2.0 - r), 0)
    qy = np.maximum(np.abs(y) - (h / 2.0 - r), 0)
    sd = np.hypot(qx, qy) - r
    body = np.clip(0.5 - sd, 0, 1)
    gl = glow * np.exp(-np.maximum(sd, 0) ** 2 / (2 * (pad * 0.5) ** 2)) * (sd > 0)
    a = np.clip(body + gl, 0, 1) * alpha
    c = np.array(rgb, dtype=np.float64)
    col = c * 0.8 + 0.2 * body[..., None]   # a whiter core
    return to_rgba8(_downsample(col * a[..., None], ss), _downsample(a, ss))


def sweep(w, h, rgb):
    """Soft horizontal highlight band (the color sweep behind a log line as it completes)."""
    n_w, n_h = int(w), int(h)
    x = (np.arange(n_w) + 0.5) / n_w
    y = (np.arange(n_h) + 0.5) / n_h
    ax = np.exp(-((x - 0.5) ** 2) / (2 * 0.17 ** 2))
    ay = np.exp(-((y - 0.5) ** 2) / (2 * 0.32 ** 2))
    a = np.outer(ay, ax) * 0.85
    c = np.array(rgb, dtype=np.float64)
    return to_rgba8(c[None, None, :] * a[..., None], a)


# ------------------------------------------------------------------ password gems (mirrors bouncer's FS_GEM)
def _sd_hex(px, py):
    # bouncer/src/shaders.h sdHex (note the yx swap: same orientation as the lock screen)
    x, y = np.abs(py), np.abs(px)
    k = (-0.866025404, 0.5, 0.577350269)
    r = 0.866025404
    d = np.minimum(k[0] * x + k[1] * y, 0.0)
    x = x - 2.0 * d * k[0]
    y = y - 2.0 * d * k[1]
    x = x - np.clip(x, -k[2] * r, k[2] * r)
    y = y - r
    return np.hypot(x, y) * np.sign(y)


def gem_images(radius_px, rgb, ss=4):
    """(gem, shards[6], flash, glow) RGBA images for one rainbow color. The gem is bouncer's hex with
    facet lighting, table, facet lines and glint; shards are the six facets on the same canvas (for the
    backspace shatter); flash is the white silhouette; glow a soft halo (canvas 11 radii wide, like
    bouncer's quad span of 5.5 r)."""
    R = float(radius_px)
    n = int(math.ceil(R * 11)) | 1
    c = (np.arange(n * ss) + 0.5) / ss - n / 2.0
    X, Y = np.meshgrid(c, c)
    px, py = X / R, Y / R                     # gem space, y down like gl_FragCoord-in-px in bouncer
    sd = _sd_hex(px, py)
    inside = np.clip(0.5 - sd * R, 0, 1)       # AA in pixels
    col = np.array(rgb, dtype=np.float64)
    n_sec, seg = 6.0, 2 * math.pi / 6.0
    a = np.arctan2(py, px)
    f = (a + math.pi) / seg
    ac = (np.floor(f) + 0.5) * seg - math.pi
    fnx, fny = np.cos(ac), np.sin(ac)
    L = np.array([-0.55, -0.85]); L = L / np.linalg.norm(L)
    lit = 0.38 + 0.72 * np.clip((fnx * L[0] + fny * L[1]) * 0.5 + 0.5, 0, 1)
    table = _sd_hex(px / 0.5, py / 0.5)
    cc = col[None, None, :] * lit[..., None]
    tab = np.clip(np.minimum(col * 0.84 + 0.16, 1.0) * 1.12, 0, 1.4)
    cc = np.where((table < 0)[..., None], tab[None, None, :], cc)
    edge = (0.5 - np.abs((f % 1.0) - 0.5)) * seg * np.hypot(px, py)
    line = np.clip((0.05 - edge) / 0.05, 0, 1) * (table >= 0)
    line = np.maximum(line, np.clip((0.05 - np.abs(table) * 0.5) / 0.05, 0, 1))
    cc = cc * (1 - 0.35 * line[..., None])
    g = np.exp(-((px + 0.20) ** 2 + (py + 0.30) ** 2) / 0.012)
    cc = np.clip(cc + 0.9 * g[..., None], 0, 1)
    gem = to_rgba8(_downsample(cc * inside[..., None], ss), _downsample(inside, ss))
    shards = []
    sec = np.floor(f).astype(int) % 6
    for i in range(6):
        m = inside * (sec == i)
        shards.append(to_rgba8(_downsample(cc * m[..., None], ss), _downsample(m, ss)))
    flash = to_rgba8(_downsample(np.ones_like(cc) * inside[..., None], ss), _downsample(inside, ss))
    r = np.hypot(px, py)
    ga = np.clip(0.9 * np.exp(-np.maximum(sd, 0) / 0.9), 0, 1) * 0.85
    glow = to_rgba8(_downsample(col[None, None, :] * ga[..., None], ss), _downsample(ga, ss))
    ember_a = np.clip(np.exp(-r / 1.1) * 0.95, 0, 1)
    ember = to_rgba8(_downsample(np.array([1.0, 0.45, 0.1])[None, None, :] * ember_a[..., None], ss), _downsample(ember_a, ss))
    return gem, shards, flash, glow, ember
