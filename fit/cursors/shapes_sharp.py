"""HyprBro-Rainbow house style (round 2): sharp, faceted neon. Laser-cut acrylic, light-cycle energy.

Same 64-unit grid, names, hotspots logic, lean and goofy mirroring as shapes.py, but every shape is built
from straight edges: miter corners, chamfers instead of round blobs, a blade arrow with a ridge, an
octagon stop sign, a segmented ring for wait/progress. The renderer (build.py, style "sharp") adds the
bevel facets, full-saturation neon gradient, inner edge line and a tight glow.
"""
import math

from shapes import (BADGE, U, Layer, Shape, goofy_shape, mirrored_x, rotated, scaled, translated)  # noqa: F401

DEFAULT_LEAN = 32.0


# ---------------------------------------------------------------------------------------- geometry helpers
def chamfer(pts, c):
    """Cut every corner of a polygon by c (scalar or per-vertex list; 0 keeps a miter corner)."""
    n = len(pts)
    cs = c if isinstance(c, (list, tuple)) else [c] * n
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        ci = cs[i]
        if ci <= 0:
            out.append(p1)
            continue
        l1 = math.hypot(p0[0] - p1[0], p0[1] - p1[1])
        l2 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        k1, k2 = min(ci, l1 * 0.45) / l1, min(ci, l2 * 0.45) / l2
        out.append((p1[0] + (p0[0] - p1[0]) * k1, p1[1] + (p0[1] - p1[1]) * k1))
        out.append((p1[0] + (p2[0] - p1[0]) * k2, p1[1] + (p2[1] - p1[1]) * k2))
    return out


def poly(cr, pts):
    cr.new_sub_path()
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()


def cpoly(cr, pts, c):
    poly(cr, chamfer(pts, c))


def crect(x, y, w, h, c=0.0):
    pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    return chamfer(pts, c) if c else pts


def rot_pts(pts, deg, cx, cy):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca) for x, y in pts]


def bar(x0, y0, x1, y1, w, c_end=0.0):
    """A straight bar from p0 to p1 of width w, optionally with chamfered ends."""
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    nx, ny = -dy / L * w / 2, dx / L * w / 2
    pts = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
    return chamfer(pts, c_end) if c_end else pts


def ngon(cx, cy, r, n, rot_deg=0.0):
    return [(cx + r * math.cos(math.radians(rot_deg + 360.0 * i / n)),
             cy + r * math.sin(math.radians(rot_deg + 360.0 * i / n))) for i in range(n)]


def ngon_ring(cr, cx, cy, ro, ri, n, rot_deg=0.0):
    poly(cr, ngon(cx, cy, ro, n, rot_deg))
    inner = ngon(cx, cy, ri, n, rot_deg)[::-1]
    poly(cr, inner)


def seg_ring(cx, cy, ro, ri, nseg, gap_deg, start_deg=-90.0):
    """Ring cut into nseg straight-edged segments (faceted trapezoids) separated by gaps."""
    def draw(cr):
        step = 360.0 / nseg
        for i in range(nseg):
            a0 = math.radians(start_deg + i * step + gap_deg / 2)
            a1 = math.radians(start_deg + (i + 1) * step - gap_deg / 2)
            am = (a0 + a1) / 2
            pts = [(cx + ro * math.cos(a0), cy + ro * math.sin(a0)),
                   (cx + ro / math.cos((a1 - a0) / 2) * math.cos(am), cy + ro / math.cos((a1 - a0) / 2) * math.sin(am)),
                   (cx + ro * math.cos(a1), cy + ro * math.sin(a1)),
                   (cx + ri * math.cos(a1), cy + ri * math.sin(a1)),
                   (cx + ri * math.cos(a0), cy + ri * math.sin(a0))]
            poly(cr, pts)
    return draw


# ---------------------------------------------------------------------------------------- the blade arrow
ARROW_BASE = [(8.0, 4.5), (8.0, 52.0), (19.6, 41.4), (27.6, 58.2), (34.6, 54.9), (26.8, 38.9), (42.6, 38.9)]
ARROW_TIP = (8.0, 4.5)
ARROW_TAILMID = ((27.6 + 34.6) / 2, (58.2 + 54.9) / 2)
ARROW_BASE_AXIS = math.degrees(math.atan2(ARROW_TAILMID[0] - ARROW_TIP[0], ARROW_TAILMID[1] - ARROW_TIP[1]))


def lean_xform(lean_deg):
    """Point transform: rotate about the tip to the lean, then rescale to keep the design's height."""
    phi = math.radians(lean_deg - ARROW_BASE_AXIS)
    tx, ty = ARROW_TIP

    def r(p):
        dx, dy = p[0] - tx, p[1] - ty
        return (tx + dx * math.cos(phi) + dy * math.sin(phi), ty - dx * math.sin(phi) + dy * math.cos(phi))
    pts = [r(p) for p in ARROW_BASE]
    k = min((58.6 - ty) / (max(p[1] for p in pts) - ty), (54.0 - tx) / (max(p[0] for p in pts) - tx), 1.2)

    def f(p):
        q = r(p)
        return (tx + (q[0] - tx) * k, ty + (q[1] - ty) * k)
    return f


# ---------------------------------------------------------------------------------------- glyph layers
def hexagon(cx, cy, r):
    return ngon(cx, cy, r, 6, -90.0)


def badge_plate(cr):
    poly(cr, hexagon(BADGE[0] + 0.5, BADGE[1] + 0.5, 13.2))


def badge_rim(cr):
    ngon_ring(cr, BADGE[0] + 0.5, BADGE[1] + 0.5, 13.2, 10.6, 6, -90.0)


def glyph_q(cr):
    cx, cy = BADGE[0] + 0.5, BADGE[1] + 0.5
    cr.move_to(cx - 3.8, cy - 3.0)
    cr.line_to(cx - 3.8, cy - 6.4)
    cr.line_to(cx + 3.8, cy - 6.4)
    cr.line_to(cx + 3.8, cy - 1.0)
    cr.line_to(cx, cy + 1.0)
    cr.line_to(cx, cy + 3.2)


def glyph_q_dot(cr):
    cx, cy = BADGE[0] + 0.5, BADGE[1] + 0.5
    poly(cr, [(cx, cy + 5.0), (cx + 1.9, cy + 6.9), (cx, cy + 8.8), (cx - 1.9, cy + 6.9)])


def glyph_plus(cr):
    cx, cy = BADGE[0] + 0.5, BADGE[1] + 0.5
    cr.move_to(cx - 6.0, cy)
    cr.line_to(cx + 6.0, cy)
    cr.move_to(cx, cy - 6.0)
    cr.line_to(cx, cy + 6.0)


def glyph_link(cr):
    cx, cy = BADGE[0] + 0.5, BADGE[1] + 0.5
    cr.move_to(cx - 5.0, cy + 5.5)
    cr.line_to(cx - 5.0, cy - 0.5)
    cr.line_to(cx + 2.5, cy - 0.5)


def glyph_link_head(cr):
    cx, cy = BADGE[0] + 0.5, BADGE[1] + 0.5
    poly(cr, [(cx + 7.0, cy - 0.5), (cx + 1.5, cy - 5.5), (cx + 1.5, cy + 4.5)])


def glyph_forbid(cr):
    cx, cy = BADGE[0] + 0.5, BADGE[1] + 0.5
    ngon_ring(cr, cx, cy, 7.4, 4.9, 8, 22.5)
    poly(cr, bar(cx - 4.0, cy - 4.0, cx + 4.0, cy + 4.0, 2.6))


def menu_plate(cr):
    cpoly(cr, crect(34.5, 34.5, 24.0, 23.0), 4.0)


def menu_lines(cr):
    for i in range(3):
        poly(cr, crect(39.5, 40.0 + i * 5.3, 14.0 - (i == 2) * 4.0, 2.6))


# ---------------------------------------------------------------------------------------- hands
def hand_point(cr):
    cpoly(cr, crect(21.0, 3.5, 9.6, 34.0), [3.6, 3.6, 0, 0])          # index finger, chamfered tip
    cpoly(cr, crect(30.6, 20.5, 8.6, 20.0), [3.0, 3.0, 0, 0])
    cpoly(cr, crect(39.2, 23.5, 8.2, 19.0), [3.0, 3.0, 0, 0])
    cpoly(cr, crect(47.4, 27.5, 7.0, 17.0), [2.6, 2.6, 0, 0])
    cpoly(cr, [(21.0, 32.0), (54.4, 35.0), (54.4, 47.5), (48.0, 59.5), (26.0, 59.5), (21.0, 52.0)], [0, 2.0, 2.0, 3.0, 3.0, 2.0])
    cpoly(cr, [(25.0, 52.5), (11.0, 39.5), (11.0, 33.0), (17.0, 33.0), (27.0, 42.0)], [0, 2.0, 2.0, 1.5, 0])


def hand_point_detail(cr):
    for x, y0, y1 in ((30.6, 24.0, 37.0), (39.2, 27.0, 39.0), (47.4, 31.0, 41.0)):
        cr.move_to(x, y0)
        cr.line_to(x, y1)


def hand_open(cr):
    for (x0, y0, x1, y1, w) in ((24.5, 34.0, 20.0, 10.0, 8.4), (31.5, 32.0, 31.0, 6.5, 8.6),
                                (38.5, 33.0, 41.5, 9.5, 8.4), (45.0, 37.0, 50.0, 17.5, 7.4)):
        poly(cr, bar(x0, y0, x1, y1, w, 2.8))
    poly(cr, bar(22.0, 48.0, 8.5, 33.5, 8.6, 2.6))
    cpoly(cr, [(18.0, 31.0), (51.0, 33.0), (51.0, 46.5), (46.0, 58.5), (24.5, 58.5), (17.5, 48.0)], [2, 2, 2, 3, 3, 2])


def hand_open_detail(cr):
    for (x0, y0, x1, y1) in ((28.0, 31.0, 27.4, 22.0), (35.0, 31.5, 35.6, 22.0), (42.0, 34.0, 43.4, 26.0)):
        cr.move_to(x0, y0)
        cr.line_to(x1, y1)


def hand_fist(cr):
    for i, x in enumerate((15.5, 24.0, 32.5, 41.0)):
        cpoly(cr, crect(x, 18.5 + (1.5 if i in (0, 3) else 0), 8.4, 14.0), [2.8, 2.8, 0, 0])
    cpoly(cr, [(15.5, 27.0), (50.5, 27.0), (50.5, 46.0), (45.0, 57.5), (22.5, 57.5), (15.5, 47.0)], [0, 0, 2, 3, 3, 2])


def hand_fist_detail(cr):
    for x in (24.0, 32.5, 41.0):
        cr.move_to(x, 21.0)
        cr.line_to(x, 30.0)
    cr.move_to(17.5, 41.0)
    cr.line_to(32.0, 38.0)


# ---------------------------------------------------------------------------------------- the rest
def ibeam(cr):
    poly(cr, crect(29.3, 10.5, 5.4, 43.0))
    poly(cr, [(19.5, 6.0), (27.8, 6.0), (32.0, 9.6), (36.2, 6.0), (44.5, 6.0), (44.5, 11.4), (37.6, 11.4),
              (34.7, 14.0), (29.3, 14.0), (26.4, 11.4), (19.5, 11.4)])
    poly(cr, [(19.5, 52.6), (26.4, 52.6), (29.3, 50.0), (34.7, 50.0), (37.6, 52.6), (44.5, 52.6), (44.5, 58.0),
              (36.2, 58.0), (32.0, 54.4), (27.8, 58.0), (19.5, 58.0)])


def crosshair(cr):
    w = 4.6
    for pts in (crect(4.0, 32 - w / 2, 20.5, w), crect(39.5, 32 - w / 2, 20.5, w),
                crect(32 - w / 2, 4.0, w, 20.5), crect(32 - w / 2, 39.5, w, 20.5)):
        poly(cr, pts)
    poly(cr, [(32, 27.5), (36.5, 32), (32, 36.5), (27.5, 32)])


def cell(cr):
    cpoly(cr, [(25, 7), (39, 7), (39, 25), (57, 25), (57, 39), (39, 39), (39, 57), (25, 57), (25, 39), (7, 39),
               (7, 25), (25, 25)], [3, 3, 0, 3, 3, 0, 3, 3, 0, 3, 3, 0])


def four_way(cr):
    s, h, L, hl, c = 3.3, 9.0, 29.0, 11.0, 32.0
    pts = []
    for k in range(4):
        arm = [(c - s, c - s), (c - s, c - L + hl), (c - h, c - L + hl), (c, c - L), (c + h, c - L + hl),
               (c + s, c - L + hl)]
        pts += rot_pts(arm, 90 * k, c, c)
    poly(cr, pts)
    poly(cr, [(32, 26.0), (38.0, 32), (32, 38.0), (26.0, 32)])      # hub


def double_arrow_h(cr, half=28.5):
    c, s, h, hl = 32, 3.3, 12.5, 15.0
    poly(cr, [(c - half, c), (c - half + hl, c - h), (c - half + hl, c - s), (c + half - hl, c - s),
              (c + half - hl, c - h), (c + half, c), (c + half - hl, c + h), (c + half - hl, c + s),
              (c - half + hl, c + s), (c - half + hl, c + h)])


def double_arrow_diag(cr):
    double_arrow_h(cr, half=26.0)


def split_h(cr):
    c, s, h, hl = 32, 3.2, 11.5, 12.5
    poly(cr, crect(26.6, 10.0, 4.2, 44.0))
    poly(cr, crect(33.2, 10.0, 4.2, 44.0))
    poly(cr, [(3.5, c), (3.5 + hl, c - h), (3.5 + hl, c - s), (23.5, c - s), (23.5, c + s), (3.5 + hl, c + s),
              (3.5 + hl, c + h)])
    poly(cr, [(60.5, c), (60.5 - hl, c + h), (60.5 - hl, c + s), (40.5, c + s), (40.5, c - s), (60.5 - hl, c - s),
              (60.5 - hl, c - h)])


def edge_n(cr):
    c, s, h, hl, tip = 32, 3.4, 13.0, 14.5, 14.0
    poly(cr, crect(14.0, 4.5, 36.0, 5.4))
    poly(cr, [(c, tip), (c + h, tip + hl), (c + s, tip + hl), (c + s, 58), (c - s, 58), (c - s, tip + hl),
              (c - h, tip + hl)])


def corner_n_arrow(cr):
    c, s, h, hl, tip = 32, 3.4, 12.0, 13.5, 13.5
    poly(cr, [(c, tip), (c + h, tip + hl), (c + s, tip + hl), (c + s, 56), (c - s, 56), (c - s, tip + hl),
              (c - h, tip + hl)])


def corner_n_bracket(cr):
    cr.move_to(15.5, 21.5)
    cr.line_to(32.0, 5.0)
    cr.line_to(48.5, 21.5)


def not_allowed(cr):
    ngon_ring(cr, 32, 32, 24.0, 16.2, 8, 22.5)
    d = 16.6 / math.sqrt(2)
    poly(cr, bar(32 - d, 32 - d, 32 + d, 32 + d, 7.6))


def x_cross(cr):
    poly(cr, bar(12.5, 12.5, 51.5, 51.5, 9.0, 2.5))
    poly(cr, bar(51.5, 12.5, 12.5, 51.5, 9.0, 2.5))


def lens_ring(cr):
    ngon_ring(cr, 26, 26, 19.0, 12.6, 8, 22.5)
    poly(cr, bar(39.0, 39.0, 56.5, 56.5, 9.8, 2.5))


def lens_glass(cr):
    poly(cr, ngon(26, 26, 13.2, 8, 22.5))


def glyph_zoom_plus(cr):
    cr.move_to(19.0, 26.0)
    cr.line_to(33.0, 26.0)
    cr.move_to(26.0, 19.0)
    cr.line_to(26.0, 33.0)


def glyph_zoom_minus(cr):
    cr.move_to(19.0, 26.0)
    cr.line_to(33.0, 26.0)


def pencil(cr):
    poly(cr, [(45.0, 9.0), (55.0, 19.0), (22.0, 52.0), (12.0, 42.0)])


def pencil_tip(cr):
    poly(cr, [(12.0, 42.0), (22.0, 52.0), (6.0, 58.0)])


def pencil_lead(cr):
    poly(cr, [(9.2, 49.6), (14.4, 54.8), (6.0, 58.0)])


def pencil_cap(cr):
    cpoly(cr, [(45.0, 9.0), (49.5, 4.5), (59.5, 14.5), (55.0, 19.0)], [0, 1.5, 1.5, 0])


def pipette(cr):
    poly(cr, [(36.5, 16.5), (47.5, 27.5), (18.5, 56.5), (10.0, 58.5), (6.0, 54.5), (8.0, 46.0)])


def pipette_bulb(cr):
    poly(cr, bar(42.0, 22.0, 54.0, 10.0, 13.5, 3.5))
    poly(cr, bar(32.5, 21.5, 42.5, 31.5, 6.0))


def up_arrow(cr):
    poly(cr, [(32, 3.5), (54.0, 34.0), (38.0, 28.5), (38.0, 59.5), (26.0, 59.5), (26.0, 28.5), (10.0, 34.0)])


# ---------------------------------------------------------------------------------------- the set
def make_shapes(lean=DEFAULT_LEAN, goofy=False):
    f = lean_xform(lean)
    apts = [f(p) for p in ARROW_BASE]
    tip = ARROW_TIP
    tail = f(ARROW_TAILMID)
    ridge = (tip[0], tip[1], tail[0], tail[1])

    def arrow(cr):
        poly(cr, chamfer(apts, [0, 0, 0, 1.0, 1.0, 0, 0]))

    def small_arrow(cr):
        scaled(0.80, tip[0], tip[1], arrow)(cr)

    sridge = (tip[0], tip[1], tip[0] + (tail[0] - tip[0]) * 0.8, tip[1] + (tail[1] - tip[1]) * 0.8)
    acen = (sum(p[0] for p in apts) / len(apts), sum(p[1] for p in apts) / len(apts))
    scen = (tip[0] + (acen[0] - tip[0]) * 0.8, tip[1] + (acen[1] - tip[1]) * 0.8)
    anc = (BADGE[0] + 0.5, BADGE[1] + 0.5)

    def badge(glyph_stroke, glyph_fill=None):
        L = [Layer("rb", small_arrow), Layer("dark", badge_plate), Layer("rb", badge_rim, outline=False),
             Layer("light", glyph_stroke, outline=False, min_size=28, anchor=anc, stroke=2.7)]
        if glyph_fill:
            L.append(Layer("light", glyph_fill, outline=False, min_size=28, anchor=anc))
        return L

    def sh(name, hot, layers, **kw):
        return Shape(name, hot, layers, style="sharp", **kw)

    S = [
        sh("default", tip, [Layer("rb", arrow)], spin=acen, handed=True, ridge=ridge,
           aliases=["left_ptr", "arrow", "top_left_arrow", "wayland-cursor", "draft_large", "draft_small", "dnd-none"]),
        sh("right_ptr", (U - tip[0], tip[1]), [Layer("rb", mirrored_x(arrow))], spin=(U - acen[0], acen[1]),
           handed=True, ridge=(U - ridge[0], ridge[1], U - ridge[2], ridge[3])),
        sh("center_ptr", (32, 3.5), [Layer("rb", up_arrow)], spin=(32, 36), ridge=(32, 3.5, 32, 59.5),
           aliases=["up_arrow"]),
        sh("context-menu", tip, [Layer("rb", small_arrow), Layer("dark", menu_plate),
                                 Layer("light", menu_lines, outline=False, min_size=28, anchor=(46.5, 46.0))],
           spin=scen, handed=True, ridge=sridge, aliases=["dnd-ask"]),
        sh("help", tip, badge(glyph_q, glyph_q_dot), spin=scen, handed=True, ridge=sridge,
           aliases=["question_arrow", "whats_this", "left_ptr_help", "5c6cd98b3f3ebcb1f9c7f1c204630408",
                    "d9ce0ab605698f320427677b458ad60b"]),
        sh("copy", tip, badge(glyph_plus), spin=scen, handed=True, ridge=sridge,
           aliases=["dnd-copy", "1081e37283d90000800003c07f3ef6bf", "6407b0e94181790501fd1e167b474872",
                    "b66166c04f8c3109214a4fbd64a50fc8"]),
        sh("alias", tip, badge(glyph_link, glyph_link_head), spin=scen, handed=True, ridge=sridge,
           aliases=["link", "dnd-link", "3085a0e285430894940527032f8b26df", "640fb0e74195791501fd1ed57b41487f",
                    "a2a266d0498c3104214a47bd64ab0fc8"]),
        sh("no-drop", tip, [Layer("rb", small_arrow), Layer("dark", badge_plate),
                            Layer("rb", badge_rim, outline=False),
                            Layer("light", glyph_forbid, outline=False, min_size=28, anchor=anc)],
           spin=scen, handed=True, ridge=sridge, aliases=["dnd-no-drop", "dnd_no_drop"]),
        sh("progress", tip, [Layer("rb", small_arrow),
                             Layer("track", lambda cr: poly(cr, ngon(46.0, 47.0, 13.2, 12, -90 + 15))),
                             Layer("spin", seg_ring(46.0, 47.0, 12.4, 6.4, 8, 9.0), outline=False)],
           spin=scen, handed=True, ridge=sridge, spinner=(46.0, 47.0, 12.4),
           aliases=["left_ptr_watch", "half-busy", "00000000000000020006000e7e9ffc3f",
                    "08e8e1c95fe2fc01f976f1e063a24ccd", "3ecb610c1bf2410f44200f48c40d3599"]),
        sh("wait", (32, 32), [Layer("track", lambda cr: ngon_ring(cr, 32, 32, 25.4, 11.2, 24, -90)),
                              Layer("spin", seg_ring(32, 32, 24.0, 12.6, 12, 7.0), outline=False)],
           spin=(32, 32), spinner=(32, 32, 24.0), aliases=["watch"]),
        sh("pointer", (25.8, 3.5), [Layer("rb", hand_point),
                                    Layer("dark", hand_point_detail, outline=False, min_size=40, stroke=1.3)],
           spin=(36, 40), handed=True, ridge=(25.8, 3.5, 25.8, 37.0),
           aliases=["hand", "hand1", "hand2", "pointing_hand", "e29285e634086352946a0e7090d73106",
                    "9d800788f1b08800ae810202380a0822"]),
        sh("grab", (33, 32), [Layer("rb", hand_open),
                              Layer("dark", hand_open_detail, outline=False, min_size=40, stroke=1.3)],
           spin=(33, 38), handed=True, aliases=["openhand", "5aca4d189052212118709018842178c0"]),
        sh("grabbing", (33, 36), [Layer("rb", hand_fist),
                                  Layer("dark", hand_fist_detail, outline=False, min_size=40, stroke=1.3)],
           spin=(33, 40), handed=True,
           aliases=["closedhand", "fcf21c00b30f7e3f83fe0dfd12e71cff", "208530c400c041818281048008011002"]),
        sh("text", (32, 32), [Layer("rb", ibeam)], fill="linear", linear_angle=90, ridge=(32, 6, 32, 58),
           aliases=["xterm", "ibeam"]),
        sh("vertical-text", (32, 32), [Layer("rb", rotated(90)(ibeam))], fill="linear", linear_angle=0,
           ridge=(6, 32, 58, 32)),
        sh("crosshair", (32, 32), [Layer("rb", crosshair)], spin=(32, 32), twist=0.0,
           aliases=["cross", "tcross", "cross_reverse", "diamond_cross"]),
        sh("cell", (32, 32), [Layer("rb", cell)], spin=(32, 32), twist=0.3, handed=True, aliases=["plus"]),
        sh("all-scroll", (32, 32), [Layer("rb", four_way)], spin=(32, 32), twist=0.3,
           aliases=["move", "fleur", "size_all", "all-resize", "pointer-move", "dnd-move",
                    "4498f0e0c1937ffe01fd06f973665830", "9081237383d90e509aa00f00170e968f"]),
        sh("not-allowed", (32, 32), [Layer("rb", not_allowed)], spin=(32, 32), twist=0.0, handed=True,
           aliases=["crossed_circle", "forbidden", "circle", "03b6e0fcb3499374a867c041f52298f0"]),
        sh("X_cursor", (32, 32), [Layer("rb", x_cross)], spin=(32, 32), twist=0.0, aliases=["x-cursor", "pirate"]),
    ]
    for nm, glyph, al in (("zoom-in", glyph_zoom_plus, ["zoom_in"]), ("zoom-out", glyph_zoom_minus, ["zoom_out"])):
        S.append(sh(nm, (26, 26), [Layer("track", lens_glass), Layer("rb", lens_ring),
                                   Layer("light", glyph, outline=False, anchor=(26, 26), stroke=3.4)],
                    spin=(32, 32), twist=0.2, handed=True, aliases=al))
    S += [
        sh("ew-resize", (32, 32), [Layer("rb", double_arrow_h)], fill="linear", linear_angle=0, ridge=(3, 32, 61, 32),
           aliases=["sb_h_double_arrow", "h_double_arrow", "size_hor", "size-hor", "028006030e0e7ebffc7f7070c0600140"]),
        sh("ns-resize", (32, 32), [Layer("rb", rotated(90)(double_arrow_h))], fill="linear", linear_angle=90,
           ridge=(32, 3, 32, 61),
           aliases=["sb_v_double_arrow", "v_double_arrow", "double_arrow", "size_ver", "size-ver",
                    "00008160000006810000408080010102"]),
        sh("nwse-resize", (32, 32), [Layer("rb", rotated(45)(double_arrow_diag))], fill="linear", linear_angle=45,
           ridge=(12, 12, 52, 52), aliases=["bd_double_arrow", "size_fdiag", "c7088f0f3e6c8088236ef8e1e3e70000"]),
        sh("nesw-resize", (32, 32), [Layer("rb", rotated(-45)(double_arrow_diag))], fill="linear", linear_angle=135,
           ridge=(52, 12, 12, 52), aliases=["fd_double_arrow", "size_bdiag", "fcf1c3c7cd4491d801f1e1c78f100000"]),
        sh("col-resize", (32, 32), [Layer("rb", split_h)], fill="linear", linear_angle=0, ridge=(3, 32, 61, 32),
           aliases=["split_h", "14fef782d02440884392942c11205230"]),
        sh("row-resize", (32, 32), [Layer("rb", rotated(90)(split_h))], fill="linear", linear_angle=90,
           ridge=(32, 3, 32, 61), aliases=["split_v", "2870a09082c103050810ffdffffe0204"]),
    ]
    for nm, deg, al in (("n-resize", 0, ["top_side", "top_tee", "sb_up_arrow", "up-arrow"]),
                        ("e-resize", 90, ["right_side", "right_tee", "sb_right_arrow", "right-arrow"]),
                        ("s-resize", 180, ["bottom_side", "bottom_tee", "sb_down_arrow", "down-arrow"]),
                        ("w-resize", 270, ["left_side", "left_tee", "sb_left_arrow", "left-arrow"])):
        r = rot_pts([(32, 14), (32, 58)], deg, 32, 32)
        S.append(sh(nm, (32, 32), [Layer("rb", rotated(deg)(edge_n))], fill="linear", linear_angle=90 + deg,
                    ridge=(r[0][0], r[0][1], r[1][0], r[1][1]), aliases=al))
    for nm, deg, al in (("ne-resize", 45, ["top_right_corner", "ur_angle"]),
                        ("se-resize", 135, ["bottom_right_corner", "lr_angle"]),
                        ("sw-resize", 225, ["bottom_left_corner", "ll_angle"]),
                        ("nw-resize", 315, ["top_left_corner", "ul_angle"])):
        r = rot_pts([(32, 13.5), (32, 56)], deg, 32, 32)
        S.append(sh(nm, (32, 32), [Layer("rb", rotated(deg)(corner_n_arrow)),
                                   Layer("rb", rotated(deg)(corner_n_bracket), stroke=5.4)],
                    fill="linear", linear_angle=90 + deg, ridge=(r[0][0], r[0][1], r[1][0], r[1][1]), aliases=al))
    S += [
        sh("pencil", (6.0, 58.0), [Layer("rb", pencil), Layer("light", pencil_tip),
                                   Layer("dark", pencil_lead, outline=False), Layer("light", pencil_cap)],
           spin=(34, 30), twist=0.2, handed=True, ridge=(50.0, 14.0, 17.0, 47.0), aliases=["draft"]),
        sh("color-picker", (7.5, 57.0), [Layer("rb", pipette), Layer("dark", pipette_bulb)], spin=(28, 36),
           twist=0.2, handed=True, ridge=(42.0, 22.0, 8.0, 56.5)),
    ]
    if goofy:
        S = [goofy_shape(x) for x in S]
    return S
