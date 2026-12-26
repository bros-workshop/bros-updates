"""The boot log's pictures: panels, words, gauges and digits, drawn once here so the start only has to place them.

Plymouth starts four programs to find a font each time it draws a word, so the log never asks it to while BrOS starts.
Everything a usual start says is in units.tsv. Other names are spelled from single letters (con_glyph.png).

Three looks share the parts:
  verbose           Terminal: the ring in the middle, five acts on the left, instruments on the right, a timeline below.
  verbose-phosphor  Phosphor: one big tube with large type, and the number of parts that are ready in huge figures.
  verbose-ledger    Ledger: every part on one time axis, when it began and how long it took.

draw() writes the pictures and returns the lines the splash's script reads their places from (con.NAME).
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import ringart as ra
from dropin_common import hex_rgb

HERE = os.path.dirname(os.path.abspath(__file__))
ACTS = ("HARDWARE", "DISKS", "SYSTEM", "NETWORK", "SIGN-IN")
SEGMENTS = 72
BANDS = 12
LETTERS = "".join(chr(c) for c in range(33, 127))
WORDS = 28          # letters in the longest line


def units():
    rows = []
    with open(os.path.join(HERE, "units.tsv"), encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                name, act, words = line.rstrip("\n").split("\t")
                rows.append((name, int(act), words))
    return sorted(rows, key=lambda row: row[1])


def mix(a, b, t):
    return tuple(x * (1 - t) + y * t for x, y in zip(a, b))


def save_mask(mask, rgb, path, levels=16):
    """One color with soft edges: a small picture with a palette of see-through steps."""
    index = np.rint(np.clip(mask, 0, 1) * (levels - 1)).astype(np.uint8)
    im = Image.fromarray(index, "P")
    im.putpalette([round(v * 255) for v in rgb] * levels)
    im.save(path, optimize=True, bits=4 if levels <= 16 else 8,
            transparency=bytes(round(i * 255 / (levels - 1)) for i in range(levels)))


def save_art(prem, a, path, colors=128):
    """Several colors with soft edges, in one palette picked for how they look laid over the screen."""
    a = np.clip(a, 0, 1)
    a = np.where(a < 0.003, 0, a)
    lit = np.rint(np.dstack([np.clip(prem, 0, 1) * (a > 0)[..., None], a]) * 255).astype(np.uint32)
    flat = lit[..., 0] << 24 | lit[..., 1] << 16 | lit[..., 2] << 8 | lit[..., 3]
    seen, back, many = np.unique(flat, return_inverse=True, return_counts=True)
    parts = np.stack([seen >> 24, seen >> 16 & 255, seen >> 8 & 255, seen & 255], 1).astype(np.float64)
    if len(seen) > colors:
        weight = np.sqrt(many)
        near = np.full(len(seen), np.inf)
        pick, at = [], int(np.argmax(many))
        for _ in range(colors):                        # start from colors far apart, the common ones first
            pick.append(at)
            near = np.minimum(near, ((parts - parts[at]) ** 2).sum(1))
            at = int(np.argmax(near * weight))
        table = parts[pick]
        for _ in range(8):
            to = ((parts[:, None] - table[None]) ** 2).sum(2).argmin(1)
            total = np.bincount(to, weight, colors)
            for k in range(4):
                table[:, k] = np.where(total > 0, np.bincount(to, weight * parts[:, k], colors) / np.maximum(total, 1e-9), table[:, k])
        to = ((parts[:, None] - table[None]) ** 2).sum(2).argmin(1)
    else:
        table, to = parts, np.arange(len(seen))
    clear = table[:, 3] < 0.6
    rgb = np.where(clear[:, None], 0, table[:, :3] / np.maximum(table[:, 3:], 1e-6) * 255)
    im = Image.fromarray(to[back].reshape(flat.shape).astype(np.uint8), "P")
    im.putpalette(np.clip(np.rint(rgb), 0, 255).astype(np.uint8).tobytes())
    im.save(path, optimize=True, transparency=np.where(clear, 0, np.rint(table[:, 3])).astype(np.uint8).tobytes())


class Art:
    """Light laid over light, in float color with its own alpha."""

    def __init__(self, w, h):
        self.w, self.h = int(w), int(h)
        self.rgb = np.zeros((self.h, self.w, 3))
        self.a = np.zeros((self.h, self.w))

    def over(self, mask, rgb, at=(0, 0)):
        x, y = int(round(at[0])), int(round(at[1]))
        x0, y0, x1, y1 = max(0, x), max(0, y), min(self.w, x + mask.shape[1]), min(self.h, y + mask.shape[0])
        if x1 <= x0 or y1 <= y0:
            return
        m = mask[y0 - y:y1 - y, x0 - x:x1 - x]
        part = (slice(y0, y1), slice(x0, x1))
        self.rgb[part] = self.rgb[part] * (1 - m[..., None]) + np.asarray(rgb) * m[..., None]
        self.a[part] = self.a[part] * (1 - m) + m

    def line(self, x0, y0, x1, y1, rgb, alpha, glow=0.0, reach=6):
        """A level or upright line, one or more pixels thick, with light around it."""
        x0, x1, y0, y1 = (int(round(v)) for v in (x0, x1, y0, y1))
        if glow:
            r = int(reach)
            mask = np.zeros((y1 - y0 + 2 * r, x1 - x0 + 2 * r))
            yy = np.arange(mask.shape[0]) - r
            xx = np.arange(mask.shape[1]) - r
            dy = np.maximum(np.maximum(-yy, yy - (y1 - y0 - 1)), 0)
            dx = np.maximum(np.maximum(-xx, xx - (x1 - x0 - 1)), 0)
            mask = glow * np.exp(-(dy[:, None] ** 2 + dx[None] ** 2) / (2 * (r / 2.6) ** 2))
            self.over(mask, rgb, (x0 - r, y0 - r))
        self.over(np.full((max(1, y1 - y0), max(1, x1 - x0)), alpha), rgb, (x0, y0))


def part_name(unit):
    """A part's own name as the log says it. The script's con_short says the names that aren't in units.tsv the same way."""
    return unit.removesuffix(".service").rstrip("@").removeprefix("cachyos-")


class Pen:
    def __init__(self, file):
        self.file = file
        base, ext = os.path.splitext(file)
        bold = base[:-len("Regular")] + "Bold" + ext if base.endswith("Regular") else ""
        self.bold = bold if os.path.isfile(bold) else file
        self.kept = {}

    def font(self, px, bold=False):
        key = (int(px), bold)
        if key not in self.kept:
            self.kept[key] = ImageFont.truetype(self.bold if bold else self.file, int(px))
        return self.kept[key]

    def cell(self, px):
        return self.font(px).getlength("0")

    def mask(self, text, px, h, bold=False, w=None, track=0.0):
        """The words as a soft-edged mask h high, on a line of their own."""
        font = self.font(px, bold)
        wide = int(math.ceil(font.getlength(text) + track * len(text))) + 2 if w is None else int(w)
        im = Image.new("L", (max(1, wide), int(h)))
        up, down = font.getmetrics()
        y = (h - up - down) / 2
        d = ImageDraw.Draw(im)
        if track:
            x = 0.0
            for letter in text:
                d.text((x, y), letter, 255, font)
                x += font.getlength(letter) + track
        else:
            d.text((0, y), text, 255, font)
        return np.asarray(im, dtype=np.float64) / 255


def halo(mask, sigma, gain):
    pad = int(math.ceil(3 * sigma))
    big = np.pad(mask, pad)
    return np.clip(gain * ra._blur(big, sigma), 0, 1), pad


def polar(n):
    x, y = ra._grid(n, 2)
    return np.hypot(x, y), np.mod(np.arctan2(x, -y) / (2 * np.pi), 1.0)


def draw(outdir, look, W, H, pal, mono_file, label, crt):
    """Pictures of one look, and the lines that say where everything goes."""
    S = min(W, H)
    # The bigger the dots, the fewer in-between steps an edge needs. It keeps the start image small on big screens.
    few = lambda n: max(4, round(n * min(1.0, 1100 / S)))  # noqa: E731
    crt = crt or look == "verbose-phosphor"
    wide = W >= 1.25 * H
    core = look == "verbose" and wide
    huge = look == "verbose-phosphor" and wide
    tone = {k: hex_rgb(pal[k]) for k in ("bg", "surface", "fg", "muted", "accent", "accent2", "good", "warn", "bad")}
    pen = Pen(mono_file)
    ink = mix(tone["accent"], tone["fg"], 0.40) if crt else mix(tone["bg"], tone["fg"], 0.93)
    dim = mix(tone["bg"], tone["accent"], 0.50) if crt else mix(tone["bg"], tone["muted"], 0.80)
    edge = tone["accent"]
    cx, cy = W // 2, H // 2
    out = {}
    kind = {"verbose": "t", "verbose-phosphor": "p", "verbose-ledger": "l"}[look]
    save = lambda name: os.path.join(outdir, "con_%s_%s.png" % (kind, name))  # noqa: E731
    out.update(file='"%s"' % kind, ref_w=W, ref_h=H)
    vy = lambda v: cy + (v - 0.5) * S  # noqa: E731

    # ---------------------------------------------------------------- places
    scan = max(2, round(S / 360))
    if core:
        total, lh, px, idpx = min(0.955 * W, 2.0 * S), 0.0241 * S, 0.0160 * S, 0.0135 * S
    elif look == "verbose-ledger":
        total, lh, px, idpx = min(0.94 * W, 1.80 * S), 0.0262 * S, 0.0172 * S, 0.0145 * S
    else:
        total, lh, px, idpx = min(0.90 * W, 1.62 * S), 0.0385 * S, 0.0250 * S, 0.0190 * S
    lh, px, idpx = int(round(lh)), max(11, int(round(px))), max(9, int(round(idpx)))
    small = max(10, int(round((0.0148 if look != "verbose-phosphor" else 0.0185) * S)))
    x0, x1 = int(cx - total / 2), int(cx + total / 2)
    cell, idcell, gcell = pen.cell(px), pen.cell(idpx), pen.cell(small)
    out.update(lh=lh, gw="%.3f" % gcell, scan=scan, core=int(core), crt=int(crt), x0=x0, x1=x1)
    out["look"] = '"%s"' % ("terminal" if core else "ledger" if look == "verbose-ledger" else "phosphor")

    plate = Art(W, H)
    rc = 0.235 * S
    if core:
        left, right = (x0, int(cx - rc - 0.026 * S)), (int(cx + rc + 0.026 * S), x1)
        top = vy(0.158)
        rows = (4, 4, 6, 3, 3)
        heads, at = [], top
        panes = []
        for n in rows:
            heads.append(int(at))
            panes.append((left[0], int(at + lh * 0.62), n))
            at += lh * (n + 1.45)
        end = left[1]
    else:
        left = (x0, x1)
        top = vy(0.170 if look == "verbose-phosphor" else 0.178)
        last = vy(0.868 if look == "verbose-phosphor" else 0.898)
        panes, heads = [(x0, int(top), int((last - top) / lh))], []
        end = int(x0 + 0.655 * (x1 - x0)) if huge else x1
    out["n_panes"], out["rule_w"] = len(panes), end - x0
    for i, (px_, py_, n) in enumerate(panes):
        out["pane_x[%d]" % i], out["pane_y[%d]" % i], out["pane_rows[%d]" % i] = px_, py_, n

    # Columns: when it began (Ledger), its tag, what happened, the part's own name, the time axis (Ledger), how long.
    began = int(cell * 7) if look == "verbose-ledger" else 0
    out["tag_dx"] = began
    out["word_dx"] = began + int(cell * 7.2)
    out["id_dx"] = out["word_dx"] + int(cell * (WORDS + 0.6))
    out["took_dx"] = end - panes[0][0]
    room = out["took_dx"] - int(cell * 5.6) - out["id_dx"]
    axis = None
    if look == "verbose-ledger":
        room = int(room * 0.36)
        axis = (x0 + out["id_dx"] + room + int(cell * 1.5), x1 - int(cell * 6.5))
    fits = max(6, int(room / idcell))
    out["fits"] = fits

    # ---------------------------------------------------------------- words
    table = units()
    glow = max(1.0, 0.0030 * S)
    for act in range(5):
        mine = [row for row in table if row[1] == act]
        strip = np.zeros((lh * len(mine), int(cell * WORDS) + 4))
        names = np.zeros((lh * len(mine), int(idcell * fits) + 4))
        for i, (name, _, words) in enumerate(mine):
            m = pen.mask(words, px, lh, w=strip.shape[1])
            strip[i * lh:(i + 1) * lh] = m
            shown = part_name(name)
            shown = shown if len(shown) <= fits else shown[:fits - 1] + "…"
            names[i * lh:(i + 1) * lh] = pen.mask(shown, idpx, lh, w=names.shape[1])
            key = '"%s"' % name
            out["unit[%s]" % key] = act * 100 + i + 1
            n = act * 100 + i + 1
            out["word_w[%d]" % n] = int(pen.font(px).getlength(words)) + 2
            out["id_w[%d]" % n] = int(pen.font(idpx).getlength(shown)) + 2
        save_mask(strip, ink, save("words_%d" % act), few(9))
        save_mask(names, dim, save("names_%d" % act), few(6))
    save_mask(np.hstack([pen.mask(c, small, lh, w=math.ceil(gcell)) for c in LETTERS]), ink, save("glyph"), few(12))
    out["glyph_w"] = math.ceil(gcell)
    out["letters"] = '"%s"' % LETTERS.replace("\\", "\\\\").replace('"', '\\"')
    # Seconds and hundredths, a hundred of each.
    pair = int(math.ceil(cell * 3)) + 1, int(math.ceil(cell * 2)) + 1
    save_mask(np.vstack([np.hstack([pen.mask("%2d." % i, px, lh, w=pair[0]), pen.mask("%02d" % i, px, lh, w=pair[1])])
                         for i in range(100)]), mix(dim, ink, 0.45), save("times"), few(6))
    out["sec_w"], out["cen_w"] = pair

    # ---------------------------------------------------------------- tags, in the only colors a line has
    tags = Art(int(cell * 6) + 2 * lh // 3, lh * 4)
    pad = lh // 3
    for i, (word, color) in enumerate((("  OK  ", "good"), (" FAIL ", "bad"), (" WAIT ", "warn"), (" INFO ", "accent2"))):
        m = pen.mask(word, px, lh, True)
        soft, p = halo(m, glow * 1.3, 1.5 if crt else 1.0)
        light = np.zeros((lh, tags.w))
        w = min(tags.w, soft.shape[1])
        light[:, :w] = soft[p:p + lh, :w]
        tags.over(light * (0.62 if crt else 0.40), tone[color], (max(0, pad - p), i * lh))
        tags.over(pen.mask("[", px, lh), dim, (pad, i * lh))
        tags.over(pen.mask("]", px, lh), dim, (pad + 5 * cell, i * lh))
        tags.over(m, mix(tone[color], (1, 1, 1), 0.12), (pad, i * lh))
    save_art(tags.rgb, tags.a, save("tags"), few(56))
    out["tag_pad"], out["tag_w"] = pad, tags.w
    save_mask(pen.mask("didn't start", px, lh, True), mix(tone["bad"], (1, 1, 1), 0.12), save("didnt"), 9)

    # ---------------------------------------------------------------- the clock's digits
    cpx = int((0.058 if core else 0.050) * S)
    ch = int(cpx * 1.25)
    digit = int(math.ceil(pen.font(cpx, True).getlength("0")))
    side = int(0.012 * S)
    clock = Art((digit + 2 * side) * 11, ch)
    for i, c in enumerate("0123456789."):
        m = pen.mask(c, cpx, ch, True)
        soft, p = halo(m, 0.0065 * S, 1.6)
        soft = soft[p:p + ch]
        clock.over(soft * (0.60 if crt else 0.42), edge, (i * (digit + 2 * side) + side - p, 0))
        clock.over(m, mix(edge, (1, 1, 1), 0.80), (i * (digit + 2 * side) + side, 0))
    save_art(clock.rgb, clock.a, save("clock"), few(28))
    out.update(clock_h=ch, digit=digit, digit_pad=side)
    if core:
        out["clock_x"], out["clock_y"] = int(cx - 2.5 * digit), int(cy - 0.352 * S)
    else:
        out["clock_x"], out["clock_y"] = int(x1 - 5 * digit), int(vy(0.040))

    # ---------------------------------------------------------------- the panels
    def words(text, at, px_, rgb, alpha=1.0, bold=False, track=0.0, light=0.0, right=False):
        h = int(px_ * 1.5)
        m = pen.mask(text, px_, h, bold, track=track)
        x, y = at[0] - (m.shape[1] if right else 0), at[1] - h // 2
        if light:
            soft, p = halo(m, max(1.5, px_ * 0.20), 1.7)
            plate.over(soft * light, edge, (x - p, y - p))
        plate.over(m * alpha, rgb, (x, y))
        return x + m.shape[1]

    def head(text, xa, xb, y, number=None, gap=0):
        """A title on a glowing rule, as rich draws them."""
        hpx = max(10, int(0.0145 * S))
        x = xa
        plate.line(x, y, x + 0.016 * S, y + max(1, S // 900), edge, 0.75, 0.30, 0.007 * S)
        x += 0.021 * S
        if number:
            x = words(number, (x, y), hpx, edge, 0.95, True) + 0.006 * S
        x = words(text, (x, y), hpx, mix(ink, (1, 1, 1), 0.15), 0.95, True, hpx * 0.14, 0.30 if crt else 0.12) + 0.007 * S
        plate.line(x, y, xb - gap, y + max(1, S // 900), edge, 0.30, 0.10, 0.006 * S)
        return x

    hpx = max(10, int(0.0145 * S))
    out["head_px"] = hpx
    if crt:
        # A tube: light pooled in the middle, darker corners, and the lines the beam leaves.
        nx, ny = np.linspace(-1, 1, W), np.linspace(-1, 1, H)
        pool = np.exp(-1.3 * ny ** 2)[:, None] * np.exp(-1.1 * nx ** 2)[None]
        strength = 0.085 if look == "verbose-phosphor" else 0.060
        steps = np.rint(pool * 14) / 14                    # few steps, so the picture stays small
        beam = np.where(np.arange(H) % scan == scan - 1, 0.35, 1.0)[:, None]
        plate.over(steps * strength * beam, edge)
    # The top line: the name, the Deck, and room for what the kernel says about this computer.
    big = int((0.040 if core else 0.046) * S)
    if core:
        # The ring says BrOS, so the corner says whose machine room this is.
        words(label.upper(), (x0, vy(0.058)), big, mix(edge, (1, 1, 1), 0.55), 1, True, big * 0.10, 0.60 if crt else 0.30)
    else:
        end_x = words("BrOS", (x0, vy(0.062)), big, mix(ink, (1, 1, 1), 0.55), 1, True, 0, 0.55 if crt else 0.32)
        words(label.upper(), (end_x + 0.014 * S, vy(0.050)), hpx, edge, 0.95, True, hpx * 0.18, 0.35 if crt else 0.15)
        words("STARTING UP", (end_x + 0.014 * S, vy(0.074)), hpx, dim, 1, False, hpx * 0.18)
    out["fact_x"], out["fact_y"] = x0, int(vy(0.110) - lh / 2)
    out["stage_x"], out["stage_y"] = x1, int(vy(0.062) - lh / 2) if core else int(vy(0.110) - lh / 2)
    if not core and (x1 - x0) < 150 * gcell:
        # No room beside this computer's line: up beside the clock, or nowhere.
        out["stage_x"], out["stage_y"] = int(out["clock_x"] - 0.03 * S), int(vy(0.062) - lh / 2)
        if out["stage_x"] - 60 * gcell < end_x + 0.15 * S:
            out["stage_x"] = 0
    plate.line(x0, vy(0.133), x1, vy(0.133) + max(1, S // 900), edge, 0.42, 0.20, 0.008 * S)
    for x in (x0, x1 - int(0.05 * S)):
        plate.line(x, vy(0.133) - max(1, S // 720), x + 0.05 * S, vy(0.133) + max(2, S // 540), edge, 0.95, 0.5, 0.010 * S)

    leds = (0, 0, 0, 0)
    if core:
        for i, name in enumerate(ACTS):
            head(name, left[0], left[1], heads[i], str(i + 1), 3.4 * gcell)
            out["head_y[%d]" % i] = heads[i]
        lines = {"cpu": 0, "memory": 5.4, "reads": 8.0, "network": 12.0, "screen": 15.5, "now": 18.2}
        titles = {"cpu": "PROCESSOR", "memory": "MEMORY", "reads": "DISK READS", "network": "CONNECTIONS", "screen": "GRAPHICS",
                  "now": "STILL STARTING"}
        gaps = {"cpu": 5, "memory": 17, "reads": 10, "network": 7.5, "screen": 12.5, "now": 3}
        for key, at in lines.items():
            y = int(top + at * lh)
            head(titles[key], right[0], right[1], y, None, gaps[key] * gcell)
            out[key + "_y"] = y
        out["right_x"], out["right_end"] = right
        width = right[1] - right[0]
        # The processor's threads: a column of lights each. The script lights them.
        leds = (right[0], int(top + 0.95 * lh), width, int(3.7 * lh))
        out["cpu_h"], out["cpu_top"] = leds[3], leds[1]
        cells = 40
        cw = width // cells * cells
        m = np.zeros((int(0.50 * lh), cw))
        for i in range(cells):
            m[:, cw * i // cells:cw * (i + 1) // cells - max(1, S // 540)] = 1
        out["cells_y"], out["cells_h"], out["cells_w"], out["cells_n"] = int(top + (lines["memory"] + 0.85) * lh), m.shape[0], cw, cells
        plate.over(m * 0.13, edge, (right[0], out["cells_y"]))
        save_mask(m, mix(edge, (1, 1, 1), 0.16), save("cells"), 8)
        out["reads_n"] = 24
        out["reads_top"], out["reads_h"] = int(top + (lines["reads"] + 0.95) * lh), int(2.3 * lh)
        # The timeline.
        ty = int(vy(0.842))
        head("TIMELINE", x0, x1, ty)
        lane = int(0.0205 * S)
        lx = int(x0 + 0.118 * S)
        axis = (lx, x1 - int(0.012 * S))
        for i, name in enumerate(ACTS):
            y = ty + int(0.022 * S) + i * lane
            words(name, (x0, y + lane / 2), max(9, int(0.0118 * S)), dim, 1, False, 1)
            plate.line(lx, y + lane - 1, x1, y + lane, edge, 0.10)
        out["lane_y"], out["lane_h"] = ty + int(0.022 * S), lane
        grid = (ty + int(0.018 * S), ty + int(0.022 * S) + 5 * lane)
        out["axis_y"] = grid[1]
    elif look == "verbose-ledger":
        y = int(vy(0.152))
        for text, x, r in (("BEGAN", x0 + 5 * cell, True), ("WHAT HAPPENED", x0 + out["word_dx"], False),
                           ("PART", x0 + out["id_dx"], False), ("TOOK", x1, True)):
            words(text, (x, y), hpx, edge, 0.95, True, hpx * 0.12, 0.10, r)
        plate.line(x0, y + 0.013 * S, x1, y + 0.013 * S + 1, edge, 0.34)
        for r in range(1, panes[0][2] + 1):          # ruled paper
            plate.line(x0, panes[0][1] + r * lh - 1, x1, panes[0][1] + r * lh, edge, 0.055 if r % 5 else 0.13)
        grid = (int(y + 0.013 * S), panes[0][1] + panes[0][2] * lh)
        plate.line(x0, grid[1] + 2, x1, grid[1] + 3, edge, 0.5)
        plate.line(x0, grid[1] + 5, x1, grid[1] + 6, edge, 0.5)
        out["axis_y"] = y - lh // 2
    if axis:
        out["axis_x"], out["axis_w"] = axis[0], axis[1] - axis[0]
        for i in range(5):
            x = axis[0] + (axis[1] - axis[0]) * i / 4
            plate.line(x, grid[0], x + 1, grid[1], edge, 0.16 if core else 0.20)
    if not core:
        foot = int(vy(0.915 if look == "verbose-phosphor" else 0.937))
        plate.line(x0, foot - lh * 0.62, x1, foot - lh * 0.62 + 1, edge, 0.36, 0.12, 0.006 * S)
        out["foot_y"] = foot - lh // 2
    if look == "verbose-phosphor" or not wide:
        # The edge of the glass.
        r_ = 0.07 * S
        yy, xx = np.arange(H)[:, None], np.arange(W)[None]
        inset = 0.012 * S
        qx, qy = np.abs(xx - W / 2) - (W / 2 - inset - r_), np.abs(yy - H / 2) - (H / 2 - inset - r_)
        d = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r_
        rim = 0.55 * np.exp(-(d / (0.0016 * S)) ** 2) + 0.16 * np.exp(-np.abs(d) / (0.010 * S))
        plate.over(np.where(rim > 0.004, rim, 0), edge)
    if huge:
        # How many parts are ready, in figures you could read from across the room.
        xa = int(end + 0.075 * S)
        mid_ = (xa + x1) // 2
        big, bh = int(0.27 * S), int(0.30 * S)
        dw = int(math.ceil(pen.font(big, True).getlength("0") * 0.94))
        figures = np.zeros((bh, (dw + 2 * side) * 10))
        for i in range(10):
            m = pen.mask(str(i), big, bh, True, w=dw + side)
            a = i * (dw + 2 * side) + side
            figures[:, a:a + m.shape[1]] = m
        figures[scan - 1::scan] *= 0.62
        save_mask(figures, mix(edge, (1, 1, 1), 0.42), save("figures"), 6)
        out.update(fig_w=dw, fig_h=bh, fig_x=mid_, fig_y=int(vy(0.335)))
        caption = "PARTS READY"
        head("READY SO FAR", xa, x1, int(vy(0.232)))
        words(caption, (mid_ - pen.font(hpx).getlength(caption) / 2 - hpx * 0.15 * 5.5, vy(0.655)), hpx, ink, 0.9, False, hpx * 0.15)
        blocks = 28
        bw = (x1 - xa) // blocks * blocks
        m = np.zeros((int(0.030 * S), bw))
        for i in range(blocks):
            m[:, bw * i // blocks:bw * (i + 1) // blocks - max(2, S // 270)] = 1
        m[scan - 1::scan] *= 0.62
        out.update(jobs_x=xa, jobs_n=blocks, jobs_w=bw, jobs_h=m.shape[0], jobs_top=int(vy(0.735)))
        plate.over(m * 0.15, edge, (xa, out["jobs_top"]))
        save_mask(m, mix(edge, (1, 1, 1), 0.30), save("jobs"), 8)

    # The plate opens from the middle outward, so it's kept in bands and each frame reads one pair.
    for b in range(BANDS):
        a, z = H * b // BANDS, H * (b + 1) // BANDS
        save_art(plate.rgb[a:z], plate.a[a:z], save("band_%d" % b), few(40))
        out["band_y[%d]" % b] = a
    out["n_bands"], out["band_y[%d]" % BANDS] = BANDS, H

    # ---------------------------------------------------------------- lit things
    unit = lambda h, a: np.full((int(h), 1), float(a))  # noqa: E731
    thick = max(2, S // 540)
    rule = np.exp(-((np.arange(int(0.022 * S)) - 0.011 * S) / (0.0042 * S)) ** 2) * 0.45
    mid = len(rule) // 2
    rule[mid - thick // 2:mid - thick // 2 + thick] = 1
    save_mask(rule[:, None], mix(edge, (1, 1, 1), 0.25), save("live"))
    bar = max(3, int(0.0052 * S)) if core else max(6, int(lh * 0.46))
    save_mask(unit(bar, 1), mix(edge, tone["bg"], 0.18), save("bar"))
    save_mask(unit(bar, 1), tone["warn"], save("bar_slow"))
    save_mask(unit(bar, 1), tone["bad"], save("bar_bad"))
    out["bar_h"] = bar
    hand = np.zeros((1, int(0.022 * S)))
    hand[0] = 0.40 * np.exp(-((np.arange(hand.shape[1]) - hand.shape[1] // 2) / (0.0040 * S)) ** 2)
    hand[0, hand.shape[1] // 2] = 1
    save_mask(hand, mix(edge, (1, 1, 1), 0.4), save("hand"))
    save_mask(unit(1, 1), mix(edge, (1, 1, 1), 0.6), save("cursor"))
    light = np.exp(-((np.arange(int(0.05 * S)) - 0.025 * S) / (0.007 * S)) ** 2)[:, None]
    save_mask(light, mix(edge, (1, 1, 1), 0.7), save("beam"))
    if core:
        # Lights: one column of ten, dark and lit, for the processor, memory and reads.
        n = 10
        h, w = leds[3], 8
        for name, a in (("led_off", 0.13), ("led_on", 0.95)):
            m = np.zeros((h, 1))
            for i in range(n):
                ya, yb = h * i // n, h * (i + 1) // n - max(1, S // 540)
                m[ya:yb] = a
            save_mask(m, mix(edge, (1, 1, 1), 0.16) if a > 0.5 else edge, save(name))
        out["cpu_x"], out["cpu_w"] = leds[0], leds[2]
        m = np.ones((out["reads_h"], 1)) * 0.9
        m[scan - 1::scan] = 0.25
        save_mask(m, edge, save("read"))
        # The heart: rings around the ring. Seventy-two marks light up as PID 1 finishes its jobs.
        n = 2 * int(rc + 0.004 * S)
        r, turn = polar(n)
        hair = max(1.0, S / 1080)
        art = Art(n, n)
        down = lambda m: ra._downsample(m, 2)  # noqa: E731
        band = lambda at, w: np.clip(w / 2 + 0.5 - np.abs(r - at), 0, 1)  # noqa: E731
        art.over(down((r < 0.224 * S) * 0.30), mix(tone["bg"], edge, 0.06))
        art.over(down(band(0.166 * S, hair) * 0.42), edge)
        fine = np.abs(np.mod(turn * 120 + 0.5, 1) - 0.5) / 120 * 2 * np.pi * r < hair * 0.6
        long_ = np.abs(np.mod(turn * 12 + 0.5, 1) - 0.5) / 12 * 2 * np.pi * r < hair
        art.over(down(np.where(fine & (r > 0.170 * S) & (r < 0.177 * S), 0.45, 0)), edge)
        art.over(down(np.where(long_ & (r > 0.166 * S) & (r < 0.183 * S), 0.95, 0)), edge)
        mark = (np.abs(np.mod(turn * SEGMENTS, 1) - 0.5) < 0.33) & (r > 0.191 * S) & (r < 0.209 * S)
        art.over(down(mark * 0.15), edge)
        quarter = np.abs(np.mod(turn * 4 + 0.5, 1) - 0.5)
        art.over(down(band(0.226 * S, hair * 2.4) * (quarter > 0.17) * 0.85), edge)
        art.over(down(band(0.226 * S, hair) * 0.30), edge)
        soft = np.exp(-((r - 0.226 * S) / (0.006 * S)) ** 2) * (quarter > 0.17) * 0.20
        art.over(down(np.rint(soft * 20) / 20), edge)
        save_art(art.rgb, art.a, save("core"), few(28))
        from dropin_common import cyclic_gradient
        size = int(0.034 * S) + 2
        size += size % 2
        colors = cyclic_gradient(pal["rainbow"], (np.arange(SEGMENTS) + 0.5) / SEGMENTS)
        sheet = Art(size * 12, size * 6)
        for i in range(SEGMENTS):
            a = (i + 0.5) / SEGMENTS * 2 * math.pi
            mx, my = n / 2 + 0.200 * S * math.sin(a), n / 2 - 0.200 * S * math.cos(a)
            ox, oy = int(mx - size / 2), int(my - size / 2)
            part = (slice(oy * 2, (oy + size) * 2), slice(ox * 2, (ox + size) * 2))
            m = down(((np.abs(turn[part] * SEGMENTS - i - 0.5) < 0.33) & (r[part] > 0.191 * S) & (r[part] < 0.209 * S)) * 1.0)
            at = ((i % 12) * size, (i // 12) * size)
            sheet.over(np.clip(ra._blur(m, 0.0030 * S)[:size, :size] * 0.55, 0, 1), colors[i], at)
            sheet.over(m, mix(tuple(colors[i]), (1, 1, 1), 0.28), at)
            out["seg_x[%d]" % i], out["seg_y[%d]" % i] = int(cx - n / 2 + ox), int(cy - n / 2 + oy)
        save_art(sheet.rgb, sheet.a, save("marks"), few(96))
        out.update(core_x=int(cx - n / 2), core_y=int(cy - n / 2), seg=size, n_segs=SEGMENTS, orbit="%.2f" % (0.1865 * S))
    if not core:
        # The line each act opens with.
        rules = Art(end - x0, lh * 5)
        keep, plate = plate, rules
        for i, name in enumerate(ACTS):
            head(name, 0, end - x0, i * lh + lh // 2, str(i + 1))
        plate = keep
        save_art(rules.rgb, rules.a, save("rules"), few(24))
    # The act under way, in large letters.
    tpx = int(0.030 * S)
    th = int(tpx * 1.4)
    act = Art(int(max(pen.font(tpx, True).getlength(a) + tpx * 0.16 * len(a) for a in ACTS)) + 4 * side, th * 5)
    for i, name in enumerate(ACTS):
        m = pen.mask(name, tpx, th, True, track=tpx * 0.16)
        soft, p = halo(m, 0.0045 * S, 1.5)
        x = (act.w - m.shape[1]) // 2
        act.over(soft[p:p + th] * (0.55 if crt else 0.35), edge, (x - p, i * th))
        act.over(m, mix(ink, (1, 1, 1), 0.5), (x, i * th))
    save_art(act.rgb, act.a, save("acts"), few(24))
    out.update(act_w=act.w, act_h=th, act_y=int(cy + 0.250 * S), jobs_y=int(cy + 0.250 * S + th), huge=int(huge))
    if huge:
        out.update(act_y=int(vy(0.268)), jobs_y=int(vy(0.780)))
    out["msg_y"] = out["jobs_y"] + lh // 2 if core else int(vy(0.962))
    return ["con.%s = %s;" % item for item in out.items()]
