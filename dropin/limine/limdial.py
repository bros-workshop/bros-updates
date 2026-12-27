"""The startup menu's dial as the BrOS loader draws it (bros-limine, common/look.c, draw_dial), for Studio.

It lays the same pictures (limlook.py) out in the same places. The rest of the menu is the loader's alone.
"""
import numpy as np
from PIL import Image

import limlook
import limscene
from limlook import FONTS, LINE, ORBIT, SMALLEST, WHITE

MIDDLE = -22
WAYS = ((0, -1), (1, 0), (0, 1), (-1, 0))
MARKS = ("ring", "window", "wheel", "back")
NAMES = ("BrOS", "House settings", "Spare BrOS", "Earlier versions")


class Canvas:
    def __init__(self, w, h, pal):
        self.p = p = limlook.Pack(w, h, pal)
        self.own = [np.array(c) for c in limlook.colors(pal)]
        limlook.dial_art(p)
        limlook.key_art(p, self.own[1])
        self.rgb = np.empty((h, w, 3))
        self.rgb[:] = self.own[0]

    def at(self, units):
        return int(np.floor(units * self.p.u + 0.5))

    def lay(self, rgb, a, x, y):
        """Premultiplied color and its coverage, top left at x, y from the middle of the screen."""
        H, W = self.rgb.shape[:2]
        x, y = x + W // 2, y + H // 2
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + a.shape[1]), min(H, y + a.shape[0])
        if x0 < x1 and y0 < y1:
            part, seen = np.s_[y0 - y:y1 - y, x0 - x:x1 - x], self.rgb[y0:y1, x0:x1]
            seen *= 1 - a[part][..., None]
            seen += rgb[part]

    def width(self, name):
        return self.p.table[self.p.names.index(name)][1]

    def picture(self, name, x=0, y=0, alpha=1.0, tint=WHITE):
        i = self.p.names.index(name)
        _, w, h, dx, dy, depth, scale, *_ = self.p.table[i]
        art = np.frombuffer(self.p.data[i][:w * h * depth], np.uint8).reshape(h, w, depth).astype(np.float32)
        if scale > 1:
            size = w * scale, h * scale
            art = np.dstack([Image.fromarray(art[..., k]).resize(size, Image.BILINEAR) for k in range(depth)])
        art = art / 255 * alpha
        self.lay(art[..., :3] if depth == 4 else art * np.array(tint), art[..., -1], x + dx, y + dy)

    def words(self, font, text, x, y, align, tint, alpha=1.0):
        size, weight, _ = FONTS[font]
        face = limlook.font_face(int(round(max(size * self.p.u, SMALLEST[font]))), weight)
        width, cap = face.getlength(text), -face.getbbox("H", anchor="ls")[1]
        x -= width / 2 if align == "middle" else 0
        got, (dx, dy) = face.getmask2(text, mode="L", anchor="ls", start=(x % 1, 0))
        w, h = got.size
        a = np.array(got, np.uint8).reshape(h, w) / 255 * alpha
        self.lay(a[..., None] * np.array(tint), a, int(np.floor(x)) + dx, int(np.floor(y + cap / 2 + 0.5)) + dy)
        return width


def mix(a, b, t):
    return np.array(a) * (1 - t) + np.array(b) * t


def dial(w, h, pal, wait=0):
    """The dial with everything on it, before the first key. `wait` seconds are left, or it stays."""
    c = Canvas(w, h, pal)
    at, middle, (_, fg, soft, _, _, _, *tints, glass, glass_lit) = c.at, c.at(MIDDLE), c.own
    c.picture("ring_glow", 0, middle)
    c.picture("ring", 0, middle)
    c.picture("orbit", 0, middle, 82 / 256, LINE)
    for k in range(72):
        i = c.p.names.index("tick%d" % k)
        c.picture("tick%d" % k, 0, middle, (230 if wait else 96) / 256, np.array(c.p.table[i][7:10]) / 255)
    for i, (dx, dy) in enumerate(WAYS):
        x, y, tint = at(dx * ORBIT), at(MIDDLE + dy * ORBIT), tints[i]
        if i == 0:
            c.picture("hexagon_glow", x, y, tint=tint)
            c.picture("hexagon", x, y, 236 / 256, np.minimum(glass_lit + tint * 26 / 256, 1))
            c.picture("hexagon_inner", x, y, tint=tint)
            c.picture("hexagon_outer", x, y, 192 / 256, mix(tint, WHITE, 0.4))
            c.picture("hexagon_lit", x, y, tint=mix(tint, WHITE, 0.82))
            c.picture("mark_ring_glow", x, y, 0.9)
            c.picture("mark_ring", x, y)
            y = middle - at((144 + ORBIT - 76) / 2)
            c.picture("beam0_halo", x, y, tint=tint)
            c.picture("beam0", x, y, tint=mix(tint, WHITE, 0.85))
        else:
            c.picture("hexagon", x, y, 0.8, np.minimum(glass + tint * 9 / 256, 1))
            c.picture("hexagon_rim", x, y, 159 / 256, tint)
            c.picture("mark_" + MARKS[i], x, y, 0.8, tint)
            c.picture("mark_%s_hot" % MARKS[i], x, y, 0.5)
        ink = fg if i == 0 else soft
        if dx:
            c.words(1, NAMES[i], at(dx * ORBIT), at(MIDDLE + 116), "middle", ink)
        else:
            c.words(1, NAMES[i], at(110), at(MIDDLE + dy * ORBIT), "left", ink)
    c.words(0, NAMES[0], 0, middle - at(16), "middle", fg)
    c.words(3, "Starts in %d" % wait if wait else "Press Enter", 0, middle + at(28), "middle", soft)

    hints = ((("key_left", "key_up", "key_right", "key_down"), "Choose"), (("key_enter",), "Start"), (("key_s",), "Firmware setup"))
    face = limlook.font_face(int(round(max(FONTS[3][0] * c.p.u, SMALLEST[3]))), FONTS[3][1])
    whole = sum(sum(c.width(k) + at(5) for k in keys) + at(6) + face.getlength(does) for keys, does in hints) + 2 * at(34)
    x, y = -whole / 2, at(446)
    for keys, does in hints:
        for k in keys:
            c.picture(k, int(x), y)
            x += c.width(k) + at(5)
        x += at(6)
        x += c.words(3, does, x, y, "left", soft) + at(34)
    return c


def titled(c, title):
    """A title of the menu's own stands above the dial, when the loader has its letters."""
    if title and title != "BrOS" and all(" " <= letter <= "~" for letter in title):
        c.words(1, title, 0, c.at(-452), "middle", c.own[2])
    return Image.fromarray(limscene.dither(c.rgb))
