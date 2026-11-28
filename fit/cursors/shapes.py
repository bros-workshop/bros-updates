"""HyprBro-Rainbow cursor shapes: original vector designs on a 64x64 design grid.

Every shape is a list of layers drawn with cairo. Layer kinds:
  rb     rainbow body (the animated conic/linear rainbow)
  dark   ink (badge discs, lens interiors) in the outline color
  light  white-ish glyphs on dark badges
  track  translucent dark (spinner track)
  spin   rainbow arc with a fading comet tail that turns around Shape.spinner (wait/progress)
Layers with outline=True get the dark outline + glow around them.
Hotspots are in design units; the renderer scales them per size.
"""
import math
from dataclasses import dataclass, field, replace
from typing import Callable, List, Optional, Tuple

U = 64.0  # design grid


# ---------------------------------------------------------------------------------------- path helpers
def rpoly(cr, pts, r=2.0):
    """Closed polygon with rounded corners (r scalar or per-vertex list)."""
    n = len(pts)
    rs = r if isinstance(r, (list, tuple)) else [r] * n
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        v1 = (p0[0] - p1[0], p0[1] - p1[1])
        v2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        ri = rs[i]
        if ri <= 0 or l1 == 0 or l2 == 0:
            (cr.move_to if i == 0 else cr.line_to)(*p1)
            continue
        u1 = (v1[0] / l1, v1[1] / l1)
        u2 = (v2[0] / l2, v2[1] / l2)
        cosang = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))
        ang = math.acos(cosang)
        if ang < 1e-3 or ang > math.pi - 1e-3:
            (cr.move_to if i == 0 else cr.line_to)(*p1)
            continue
        d = min(ri / math.tan(ang / 2), l1 * 0.45, l2 * 0.45)
        ri = d * math.tan(ang / 2)
        a = (p1[0] + u1[0] * d, p1[1] + u1[1] * d)
        b = (p1[0] + u2[0] * d, p1[1] + u2[1] * d)
        (cr.move_to if i == 0 else cr.line_to)(*a)
        # quadratic-ish corner via cubic with control points toward the vertex
        k = 0.55
        cr.curve_to(a[0] + (p1[0] - a[0]) * k * 1.2, a[1] + (p1[1] - a[1]) * k * 1.2,
                    b[0] + (p1[0] - b[0]) * k * 1.2, b[1] + (p1[1] - b[1]) * k * 1.2, b[0], b[1])
    cr.close_path()


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def circle(cr, cx, cy, r):
    cr.new_sub_path()
    cr.arc(cx, cy, r, 0, 2 * math.pi)
    cr.close_path()


def ring(cr, cx, cy, r_out, r_in):
    circle(cr, cx, cy, r_out)
    cr.new_sub_path()
    cr.arc_negative(cx, cy, r_in, 2 * math.pi, 0)
    cr.close_path()


def capsule(cr, x0, y0, x1, y1, w):
    dx, dy = x1 - x0, y1 - y0
    ang = math.atan2(dy, dx)
    r = w / 2
    cr.new_sub_path()
    cr.arc(x1, y1, r, ang - math.pi / 2, ang + math.pi / 2)
    cr.arc(x0, y0, r, ang + math.pi / 2, ang + 1.5 * math.pi)
    cr.close_path()


def rotated(deg, cx=32.0, cy=32.0):
    def wrap(fn):
        def draw(cr):
            cr.save()
            cr.translate(cx, cy)
            cr.rotate(math.radians(deg))
            cr.translate(-cx, -cy)
            fn(cr)
            cr.restore()
        return draw
    return wrap


def scaled(k, cx, cy, fn):
    def draw(cr):
        cr.save()
        cr.translate(cx, cy)
        cr.scale(k, k)
        cr.translate(-cx, -cy)
        fn(cr)
        cr.restore()
    return draw


def mirrored_x(fn, axis=U / 2):
    def draw(cr):
        cr.save()
        cr.translate(2 * axis, 0)
        cr.scale(-1, 1)
        fn(cr)
        cr.restore()
    return draw


# ---------------------------------------------------------------------------------------- data model
@dataclass
class Layer:
    kind: str
    draw: Callable
    outline: bool = True
    evenodd: bool = False
    min_size: int = 0          # skip the layer below this pixel size (fine details)
    anchor: Optional[Tuple[float, float]] = None  # goofy stance: glyphs move to the mirrored anchor, unmirrored
    stroke: float = 0.0        # >0: the path is stroked (miter joins) with this width in design units, not filled


@dataclass
class Shape:
    name: str
    hotspot: Tuple[float, float]
    layers: List[Layer]
    fill: str = "conic"         # conic | linear
    spin: Optional[Tuple[float, float]] = None   # conic center (auto: centroid of rb coverage)
    linear_angle: float = 90.0  # degrees, for fill == linear (90 = top->bottom)
    twist: float = 0.55         # spiral amount for conic fills
    spinner: Optional[Tuple[float, float, float]] = None  # (cx, cy, r): rb alpha tail rotates around it
    aliases: List[str] = field(default_factory=list)
    handed: bool = False        # mirrored in the goofy stance (arrows, hands, tools); directional shapes are not
    style: str = "soft"         # soft (rounded, glossy) | sharp (faceted neon, see shapes_sharp.py)
    ridge: Optional[Tuple[float, float, float, float]] = None  # sharp: blade ridge line x0,y0,x1,y1 (facets)
    flipped: bool = False      # reflect the finished frame, including its lighting and animation


# ---------------------------------------------------------------------------------------- glyphs
ARROW_BASE = [(9, 5.5), (9, 50), (19.5, 40.2), (26.6, 55.6), (33.4, 52.6), (26.4, 37.6), (41.4, 37.6)]
ARROW_R = [1.0, 2.2, 1.6, 2.4, 2.4, 1.6, 2.2]
ARROW_TIP = (9.0, 5.5)
# pointing axis of the base design: tail midpoint -> tip, degrees off vertical (~23.4)
ARROW_BASE_AXIS = math.degrees(math.atan2(30.0 - 9.0, 54.1 - 5.5))
DEFAULT_LEAN = 32.0   # degrees off vertical the arrow family points (user: tilt away from 12 o'clock)


def lean_arrow(lean_deg=DEFAULT_LEAN):
    """Arrow polygon rotated about its tip so its axis leans lean_deg off vertical, rescaled to keep
    the height of the base design (tip stays put, so the hotspot does not move)."""
    phi = math.radians(lean_deg - ARROW_BASE_AXIS)
    tx, ty = ARROW_TIP
    pts = []
    for x, y in ARROW_BASE:
        dx, dy = x - tx, y - ty
        pts.append((tx + dx * math.cos(phi) + dy * math.sin(phi), ty - dx * math.sin(phi) + dy * math.cos(phi)))
    max_y = max(p[1] for p in pts)
    max_x = max(p[0] for p in pts)
    k = min((55.6 - ty) / (max_y - ty), (52.0 - tx) / (max_x - tx), 1.18)
    return [(tx + (x - tx) * k, ty + (y - ty) * k) for x, y in pts]


def poly_centroid(pts):
    a = cx = cy = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    a *= 0.5
    return cx / (6 * a), cy / (6 * a)


BADGE = (45.5, 46.5, 12.5)


def badge_disc(cr):
    circle(cr, *BADGE)


def badge_rim(cr):
    ring(cr, BADGE[0], BADGE[1], BADGE[2], BADGE[2] - 2.6)


def glyph_question(cr):
    cx, cy = BADGE[0], BADGE[1]
    cr.set_line_width(3.0)
    cr.set_line_cap(1)  # round
    cr.new_sub_path()
    cr.arc(cx, cy - 3.2, 4.0, math.radians(190), math.radians(390))
    cr.curve_to(cx + 3.4, cy + 0.6, cx, cy + 0.4, cx, cy + 3.0)
    _stroke_to_fill(cr)
    circle(cr, cx, cy + 7.2, 1.9)


def _stroke_to_fill(cr):
    """Replace the current open path by a fillable outline of its stroke (cairo has no stroke-to-path)."""
    # cairo has no stroke-to-path; we emulate by drawing short capsules along the flattened path.
    flat = cr.copy_path_flat()
    lw = cr.get_line_width()
    cr.new_path()
    last = None
    for kind, pts in flat:
        if kind == 0:  # MOVE_TO
            last = pts
        elif kind == 1 and last is not None:  # LINE_TO
            capsule(cr, last[0], last[1], pts[0], pts[1], lw)
            last = pts
    return


def glyph_plus(cr, cx, cy, arm, w):
    rrect(cr, cx - arm, cy - w / 2, 2 * arm, w, w / 2)
    rrect(cr, cx - w / 2, cy - arm, w, 2 * arm, w / 2)


def glyph_minus(cr, cx, cy, arm, w):
    rrect(cr, cx - arm, cy - w / 2, 2 * arm, w, w / 2)


def glyph_link(cr):
    cx, cy = BADGE[0], BADGE[1]
    cr.set_line_width(2.8)
    cr.new_path()
    cr.arc(cx + 0.5, cy + 3.0, 5.2, math.radians(180), math.radians(290))
    _stroke_to_fill(cr)
    rpoly(cr, [(cx + 6.6, cy - 3.2), (cx + 1.0, cy - 7.6), (cx + 0.6, cy + 0.6)], 0.8)


def glyph_forbid(cr):
    cx, cy = BADGE[0], BADGE[1]
    ring(cr, cx, cy, 7.4, 4.8)
    capsule(cr, cx - 3.9, cy - 3.9, cx + 3.9, cy + 3.9, 2.8)


def menu_box(cr):
    rrect(cr, 35, 35, 23, 22, 4.5)


def menu_lines(cr):
    for i in range(3):
        rrect(cr, 39.5, 40.2 + i * 5.2, 14, 2.6, 1.3)


def hand_point(cr):
    rrect(cr, 21, 4.5, 9.6, 34, 4.8)          # index finger
    rrect(cr, 29.8, 21.5, 9.0, 19, 4.5)       # middle (folded)
    rrect(cr, 38.0, 24.5, 8.6, 18, 4.3)       # ring
    rrect(cr, 45.8, 28.5, 7.4, 16, 3.7)       # pinky
    rpoly(cr, [(21, 33), (53.2, 36), (52.6, 47), (47.5, 58.5), (26, 58.5), (20.5, 49)], 6.0)  # palm
    capsule(cr, 23.5, 47.5, 12.0, 35.0, 9.4)  # thumb


def hand_point_detail(cr):
    for x, y0, y1 in ((29.9, 25.0, 37.0), (38.1, 28.0, 39.5), (45.9, 32.0, 41.0)):
        capsule(cr, x, y0, x, y1, 1.3)


def hand_open(cr):
    capsule(cr, 24.5, 33, 20.5, 11.5, 8.2)
    capsule(cr, 31.5, 31, 31.0, 7.5, 8.4)
    capsule(cr, 38.5, 32, 41.0, 10.5, 8.2)
    capsule(cr, 45.0, 36, 49.5, 18.5, 7.2)
    capsule(cr, 21.0, 46.5, 9.5, 33.5, 8.6)
    rpoly(cr, [(18.5, 31), (50.5, 33), (50.5, 46), (45.5, 57.5), (25.0, 57.5), (18.0, 47)], 7.0)


def hand_open_detail(cr):
    for x0, y0, x1, y1 in ((28.0, 30.0, 27.4, 22.0), (35.0, 30.5, 35.6, 22.0), (42.0, 33.0, 43.4, 25.5)):
        capsule(cr, x0, y0, x1, y1, 1.3)


def hand_fist(cr):
    for i, x in enumerate((21.0, 29.0, 37.0, 45.0)):
        circle(cr, x, 25.5 + (1.0 if i in (0, 3) else 0), 5.6)
    rpoly(cr, [(15.5, 26), (50.5, 26), (50.5, 45), (45.0, 56.5), (23.0, 56.5), (15.5, 46)], 7.0)


def hand_fist_detail(cr):
    for x in (25.0, 33.0, 41.0):
        capsule(cr, x, 21.5, x, 29.0, 1.3)
    capsule(cr, 17.5, 40.0, 31.0, 37.5, 1.3)


def ibeam(cr):
    rrect(cr, 29.3, 11.0, 5.4, 42.0, 1.6)
    rpoly(cr, [(21.0, 7.5), (27.6, 7.5), (32, 10.6), (36.4, 7.5), (43.0, 7.5), (43.0, 12.6), (37.5, 12.6),
               (33.6, 15.0), (30.4, 15.0), (26.5, 12.6), (21.0, 12.6)], 1.4)
    rpoly(cr, [(21.0, 51.4), (26.5, 51.4), (30.4, 49.0), (33.6, 49.0), (37.5, 51.4), (43.0, 51.4), (43.0, 56.5),
               (36.4, 56.5), (32, 53.4), (27.6, 56.5), (21.0, 56.5)], 1.4)


def crosshair(cr):
    w = 5.0
    rrect(cr, 5, 32 - w / 2, 21, w, w / 2)
    rrect(cr, 38, 32 - w / 2, 21, w, w / 2)
    rrect(cr, 32 - w / 2, 5, w, 21, w / 2)
    rrect(cr, 32 - w / 2, 38, w, 21, w / 2)
    circle(cr, 32, 32, 3.0)


def cell(cr):
    rpoly(cr, [(25, 8), (39, 8), (39, 25), (56, 25), (56, 39), (39, 39), (39, 56), (25, 56), (25, 39), (8, 39),
               (8, 25), (25, 25)], [3, 3, 1.5, 3, 3, 1.5, 3, 3, 1.5, 3, 3, 1.5])


def four_way(cr):
    s = 3.4  # half shaft width
    h = 11.0  # head half width
    L = 27.0  # tip distance from center
    hl = 12.5  # head length
    c = 32
    pts = []
    for k in range(4):
        # build the up arm then rotate
        arm = [(c - s, c - s), (c - s, c - L + hl), (c - h, c - L + hl), (c, c - L), (c + h, c - L + hl),
               (c + s, c - L + hl), (c + s, c - s)]
        a = math.radians(90 * k)
        for (x, y) in arm[:-1] if k < 3 else arm[:-1]:
            dx, dy = x - c, y - c
            pts.append((c + dx * math.cos(a) - dy * math.sin(a), c + dx * math.sin(a) + dy * math.cos(a)))
    rpoly(cr, pts, 1.2)
    circle(cr, c, c, 6.0)


def double_arrow_h(cr, half=27.5):
    c = 32
    s, h, hl = 3.6, 12.0, 13.0
    rpoly(cr, [(c - half, c), (c - half + hl, c - h), (c - half + hl, c - s), (c + half - hl, c - s),
               (c + half - hl, c - h), (c + half, c), (c + half - hl, c + h), (c + half - hl, c + s),
               (c - half + hl, c + s), (c - half + hl, c + h)], [1.4, 1.8, 0.8, 0.8, 1.8, 1.4, 1.8, 0.8, 0.8, 1.8])


def double_arrow_diag(cr):
    double_arrow_h(cr, half=25.0)


def split_h(cr):
    c = 32
    rrect(cr, 27.0, 11, 4.0, 42, 1.5)
    rrect(cr, 33.0, 11, 4.0, 42, 1.5)
    s, h, hl = 3.4, 11.0, 11.5
    rpoly(cr, [(4.5, c), (4.5 + hl, c - h), (4.5 + hl, c - s), (23.5, c - s), (23.5, c + s), (4.5 + hl, c + s),
               (4.5 + hl, c + h)], [1.4, 1.8, 0.8, 1.0, 1.0, 0.8, 1.8])
    rpoly(cr, [(59.5, c), (59.5 - hl, c + h), (59.5 - hl, c + s), (40.5, c + s), (40.5, c - s), (59.5 - hl, c - s),
               (59.5 - hl, c - h)], [1.4, 1.8, 0.8, 1.0, 1.0, 0.8, 1.8])


def edge_n(cr):
    c = 32
    rrect(cr, 15, 5.5, 34, 5.6, 2.8)
    s, h, hl = 3.6, 12.5, 13.0
    tip = 15.0
    rpoly(cr, [(c, tip), (c + h, tip + hl), (c + s, tip + hl), (c + s, 56), (c - s, 56), (c - s, tip + hl),
               (c - h, tip + hl)], [1.4, 1.8, 0.8, 1.6, 1.6, 0.8, 1.8])


def corner_n(cr):
    """Corner glyph drawn pointing 'up' (rotate by +-45 for the corners): chevron bracket + arrow."""
    c = 32
    apex = 5.0
    capsule(cr, c, apex + 1.5, c - 15.0, apex + 16.5, 5.4)
    capsule(cr, c, apex + 1.5, c + 15.0, apex + 16.5, 5.4)
    s, h, hl = 3.6, 11.5, 12.0
    tip = 13.5
    rpoly(cr, [(c, tip), (c + h, tip + hl), (c + s, tip + hl), (c + s, 54), (c - s, 54), (c - s, tip + hl),
               (c - h, tip + hl)], [1.4, 1.8, 0.8, 1.6, 1.6, 0.8, 1.8])


def not_allowed(cr):
    ring(cr, 32, 32, 22.5, 15.0)
    d = 15.2 / math.sqrt(2)
    capsule(cr, 32 - d, 32 - d, 32 + d, 32 + d, 7.6)


def spinner_ring(cx, cy, ro, ri):
    def draw(cr):
        ring(cr, cx, cy, ro, ri)
    return draw


def lens_ring(cr):
    ring(cr, 26, 26, 18.0, 11.5)
    capsule(cr, 39.5, 39.5, 55.0, 55.0, 9.6)


def lens_glass(cr):
    circle(cr, 26, 26, 12.2)


def pencil(cr):
    # body from top-right to bottom-left
    rpoly(cr, [(45.0, 9.5), (54.5, 19.0), (22.0, 51.5), (12.5, 42.0)], 1.6)


def pencil_tip(cr):
    rpoly(cr, [(12.5, 42.0), (22.0, 51.5), (7.0, 57.0)], [1.0, 1.0, 0.8])


def pencil_lead(cr):
    rpoly(cr, [(9.6, 49.2), (14.8, 54.4), (7.0, 57.0)], 0.6)


def pencil_cap(cr):
    rpoly(cr, [(45.0, 9.5), (49.0, 5.5), (58.5, 15.0), (54.5, 19.0)], [1.0, 3.0, 3.0, 1.0])


def pipette(cr):
    rpoly(cr, [(36.5, 17.5), (46.5, 27.5), (18.0, 56.0), (10.5, 57.5), (8.0, 55.0), (9.5, 47.5)], [1, 1, 2, 1.2, 1.2, 2])


def pipette_bulb(cr):
    capsule(cr, 43.0, 21.0, 53.0, 11.0, 13.0)
    capsule(cr, 33.0, 22.5, 41.5, 31.0, 6.0)


def x_cross(cr):
    capsule(cr, 14, 14, 50, 50, 9.0)
    capsule(cr, 50, 14, 14, 50, 9.0)


def up_arrow(cr):
    rpoly(cr, [(32, 5.0), (53.0, 34.0), (38.0, 29.0), (38.0, 58.0), (26.0, 58.0), (26.0, 29.0), (11.0, 34.0)],
          [1.0, 2.2, 1.0, 2.0, 2.0, 1.0, 2.2])


# ---------------------------------------------------------------------------------------- the set
def translated(dx, dy, fn):
    def draw(cr):
        cr.save()
        cr.translate(dx, dy)
        fn(cr)
        cr.restore()
    return draw


def make_shapes(lean=DEFAULT_LEAN, goofy=False):
    """The full set. lean: degrees off vertical for the arrow family. goofy: left-handed stance (arrow and
    hands point up-right; badge glyphs stay readable; directional shapes are never mirrored)."""
    apts = lean_arrow(lean)
    tip = ARROW_TIP

    def arrow(cr):
        rpoly(cr, apts, ARROW_R)

    def small_arrow(cr):
        scaled(0.80, tip[0], tip[1], arrow)(cr)

    acen = poly_centroid(apts)
    scen = (tip[0] + (acen[0] - tip[0]) * 0.8, tip[1] + (acen[1] - tip[1]) * 0.8)
    bx = BADGE[0]

    def badge_layers(glyph):
        return [
            Layer("rb", small_arrow),
            Layer("dark", badge_disc),
            Layer("rb", badge_rim, outline=False),
            Layer("light", glyph, outline=False, min_size=28, anchor=(bx, BADGE[1])),
        ]

    S = []
    S.append(Shape("default", tip, [Layer("rb", arrow)], spin=acen, handed=True,
                   aliases=["left_ptr", "arrow", "top_left_arrow", "wayland-cursor", "draft_large", "draft_small",
                            "dnd-none"]))
    S.append(Shape("right_ptr", (U - tip[0], tip[1]), [Layer("rb", mirrored_x(arrow))], spin=(U - acen[0], acen[1]),
                   handed=True))
    S.append(Shape("center_ptr", (32, 5.0), [Layer("rb", up_arrow)], spin=(32, 34), aliases=["up_arrow"]))
    S.append(Shape("context-menu", tip, [
        Layer("rb", small_arrow), Layer("dark", menu_box),
        Layer("light", menu_lines, outline=False, min_size=28, anchor=(46.5, 46.0))],
        spin=scen, handed=True, aliases=["dnd-ask"]))
    S.append(Shape("help", tip, badge_layers(glyph_question), spin=scen, handed=True,
                   aliases=["question_arrow", "whats_this", "left_ptr_help", "5c6cd98b3f3ebcb1f9c7f1c204630408",
                            "d9ce0ab605698f320427677b458ad60b"]))
    S.append(Shape("copy", tip, badge_layers(lambda cr: glyph_plus(cr, BADGE[0], BADGE[1], 6.4, 3.2)),
                   spin=scen, handed=True,
                   aliases=["dnd-copy", "1081e37283d90000800003c07f3ef6bf", "6407b0e94181790501fd1e167b474872",
                            "b66166c04f8c3109214a4fbd64a50fc8"]))
    S.append(Shape("alias", tip, badge_layers(glyph_link), spin=scen, handed=True,
                   aliases=["link", "dnd-link", "3085a0e285430894940527032f8b26df", "640fb0e74195791501fd1ed57b41487f",
                            "a2a266d0498c3104214a47bd64ab0fc8"]))
    S.append(Shape("no-drop", tip, badge_layers(glyph_forbid), spin=scen, handed=True,
                   aliases=["dnd-no-drop", "dnd_no_drop"]))
    S.append(Shape("progress", tip, [
        Layer("rb", small_arrow),
        Layer("track", spinner_ring(45.5, 46.5, 12.0, 6.0)),
        Layer("spin", spinner_ring(45.5, 46.5, 12.0, 6.0), outline=False)], spin=scen, handed=True,
        spinner=(45.5, 46.5, 12.0),
        aliases=["left_ptr_watch", "half-busy", "00000000000000020006000e7e9ffc3f",
                 "08e8e1c95fe2fc01f976f1e063a24ccd", "3ecb610c1bf2410f44200f48c40d3599"]))
    S.append(Shape("wait", (32, 32), [
        Layer("track", spinner_ring(32, 32, 22.0, 12.0)),
        Layer("spin", spinner_ring(32, 32, 22.0, 12.0), outline=False)], spin=(32, 32), spinner=(32, 32, 22.0),
        aliases=["watch"]))
    S.append(Shape("pointer", (25.8, 4.8), [Layer("rb", hand_point),
                                            Layer("dark", hand_point_detail, outline=False, min_size=40)],
                   spin=(36, 40), handed=True,
                   aliases=["hand", "hand1", "hand2", "pointing_hand", "e29285e634086352946a0e7090d73106",
                            "9d800788f1b08800ae810202380a0822"]))
    S.append(Shape("grab", (33, 32), [Layer("rb", hand_open),
                                      Layer("dark", hand_open_detail, outline=False, min_size=40)],
                   spin=(33, 38), handed=True, aliases=["openhand", "5aca4d189052212118709018842178c0"]))
    S.append(Shape("grabbing", (33, 36), [Layer("rb", hand_fist),
                                          Layer("dark", hand_fist_detail, outline=False, min_size=40)],
                   spin=(33, 40), handed=True,
                   aliases=["closedhand", "fcf21c00b30f7e3f83fe0dfd12e71cff", "208530c400c041818281048008011002"]))
    S.append(Shape("text", (32, 32), [Layer("rb", ibeam)], fill="linear", linear_angle=90,
                   aliases=["xterm", "ibeam"]))
    S.append(Shape("vertical-text", (32, 32), [Layer("rb", rotated(90)(ibeam))], fill="linear", linear_angle=0))
    S.append(Shape("crosshair", (32, 32), [Layer("rb", crosshair)], spin=(32, 32), twist=0.0,
                   aliases=["cross", "tcross", "cross_reverse", "diamond_cross"]))
    S.append(Shape("cell", (32, 32), [Layer("rb", cell)], spin=(32, 32), twist=0.3, handed=True, aliases=["plus"]))
    S.append(Shape("all-scroll", (32, 32), [Layer("rb", four_way)], spin=(32, 32), twist=0.3,
                   aliases=["move", "fleur", "size_all", "all-resize", "pointer-move", "dnd-move",
                            "4498f0e0c1937ffe01fd06f973665830", "9081237383d90e509aa00f00170e968f"]))
    S.append(Shape("not-allowed", (32, 32), [Layer("rb", not_allowed)], spin=(32, 32), twist=0.0, handed=True,
                   aliases=["crossed_circle", "forbidden", "circle", "03b6e0fcb3499374a867c041f52298f0"]))
    S.append(Shape("X_cursor", (32, 32), [Layer("rb", x_cross)], spin=(32, 32), twist=0.0,
                   aliases=["x-cursor", "pirate"]))
    for nm, glyph, al in (("zoom-in", lambda cr: glyph_plus(cr, 26, 26, 7.0, 3.6), ["zoom_in"]),
                          ("zoom-out", lambda cr: glyph_minus(cr, 26, 26, 7.0, 3.6), ["zoom_out"])):
        S.append(Shape(nm, (26, 26), [
            Layer("track", lens_glass), Layer("rb", lens_ring),
            Layer("light", glyph, outline=False, anchor=(26, 26))], spin=(32, 32), twist=0.2, handed=True,
            aliases=al))
    S.append(Shape("ew-resize", (32, 32), [Layer("rb", double_arrow_h)], fill="linear", linear_angle=0,
                   aliases=["sb_h_double_arrow", "h_double_arrow", "size_hor", "size-hor",
                            "028006030e0e7ebffc7f7070c0600140"]))
    S.append(Shape("ns-resize", (32, 32), [Layer("rb", rotated(90)(double_arrow_h))], fill="linear", linear_angle=90,
                   aliases=["sb_v_double_arrow", "v_double_arrow", "double_arrow", "size_ver", "size-ver",
                            "00008160000006810000408080010102"]))
    S.append(Shape("nwse-resize", (32, 32), [Layer("rb", rotated(45)(double_arrow_diag))], fill="linear",
                   linear_angle=45, aliases=["bd_double_arrow", "size_fdiag", "c7088f0f3e6c8088236ef8e1e3e70000"]))
    S.append(Shape("nesw-resize", (32, 32), [Layer("rb", rotated(-45)(double_arrow_diag))], fill="linear",
                   linear_angle=135, aliases=["fd_double_arrow", "size_bdiag", "fcf1c3c7cd4491d801f1e1c78f100000"]))
    S.append(Shape("col-resize", (32, 32), [Layer("rb", split_h)], fill="linear", linear_angle=0,
                   aliases=["split_h", "14fef782d02440884392942c11205230"]))
    S.append(Shape("row-resize", (32, 32), [Layer("rb", rotated(90)(split_h))], fill="linear", linear_angle=90,
                   aliases=["split_v", "2870a09082c103050810ffdffffe0204"]))
    for nm, deg, al in (("n-resize", 0, ["top_side", "top_tee", "sb_up_arrow", "up-arrow"]),
                        ("e-resize", 90, ["right_side", "right_tee", "sb_right_arrow", "right-arrow"]),
                        ("s-resize", 180, ["bottom_side", "bottom_tee", "sb_down_arrow", "down-arrow"]),
                        ("w-resize", 270, ["left_side", "left_tee", "sb_left_arrow", "left-arrow"])):
        S.append(Shape(nm, (32, 32), [Layer("rb", rotated(deg)(edge_n))], fill="linear", linear_angle=90 + deg,
                       aliases=al))
    for nm, deg, al in (("ne-resize", 45, ["top_right_corner", "ur_angle"]),
                        ("se-resize", 135, ["bottom_right_corner", "lr_angle"]),
                        ("sw-resize", 225, ["bottom_left_corner", "ll_angle"]),
                        ("nw-resize", 315, ["top_left_corner", "ul_angle"])):
        S.append(Shape(nm, (32, 32), [Layer("rb", rotated(deg)(corner_n))], fill="linear", linear_angle=90 + deg,
                       aliases=al))
    S.append(Shape("pencil", (7.0, 57.0), [Layer("rb", pencil), Layer("light", pencil_tip),
                                           Layer("dark", pencil_lead, outline=False),
                                           Layer("light", pencil_cap)], spin=(34, 30), twist=0.2, handed=True,
                   aliases=["draft"]))
    S.append(Shape("color-picker", (8.0, 56.5), [Layer("rb", pipette), Layer("dark", pipette_bulb)],
                   spin=(28, 36), twist=0.2, handed=True))
    if goofy:
        S = [goofy_shape(sh) for sh in S]
    return S


def goofy_shape(sh):
    """Pre-reflect anchored glyphs so they read normally after the whole frame is reflected."""
    if not sh.handed:
        return sh
    layers = [
        replace(layer, draw=mirrored_x(layer.draw, layer.anchor[0])) if layer.anchor else layer
        for layer in sh.layers
    ]
    return replace(sh, layers=layers, flipped=True)


SHAPES = make_shapes()

STYLES = ("sharp", "soft")


def make_set(style="sharp", lean=DEFAULT_LEAN, goofy=False):
    """The cursor set in a house style: sharp (default since round 2) or soft (the round-1 set)."""
    if style == "soft":
        return make_shapes(lean, goofy)
    import shapes_sharp
    return shapes_sharp.make_shapes(lean, goofy)


def by_name(shapes=None):
    return {s.name: s for s in (shapes or SHAPES)}
