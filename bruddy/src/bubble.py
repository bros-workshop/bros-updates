"""Speech plates for the PNG companion surface. Placement reserves all pages before the first frame.

The plugin-free visit can use only exposed wallpaper beside the app. The caller supplies
the output and excludes the entire app as an obstacle. The sampled worker checks every page
against the measured terrain and reserves their union while the bubble is up.
"""
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys

import cairo

from bruddy_settings import DESKTOP_PET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bruddy/rig"))
import pixfont

try:
    import gi
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo
except (ImportError, ValueError):     # no Pango: a plainer measure with Cairo's own text API
    Pango = PangoCairo = None

GUTTER = 180            # the free strip at the window's right edge, in logical pixels
INSET = 8               # keep this far inside the window and the output
GAP = 10                # between his head envelope and the bubble, as SPEECH-PLACEMENT asks
POINTER_GUARD = 24
MAX_LINES = 3
FONT_PX = 19
TAIL = 15
CANVAS_PAD = 5
STYLES = ("pocket-prism", "glass", "cartridge", "glass-cartridge")
PIXEL = ("cartridge", "glass-cartridge")

GUTTER_WIDTH = GUTTER-INSET-2*CANVAS_PAD
DESKTOP_WIDTH = 320-TAIL-2*CANVAS_PAD
DEFAULT_PALETTE = json.loads((ROOT / "longboard/decks/golden-era/deck.json").read_text())["palette"]

# Keep the long descenders from the finishing study local to speech.
DESCENDERS = {
    "g": (".....",".....",".####","#...#","#...#","#...#",".####","....#",".###."),
    "p": (".....",".....","####.","#...#","#...#","#...#","####.","#....","#...."),
    "q": (".....",".....",".####","#...#","#...#","#...#",".####","....#","....#"),
    "y": (".....",".....","#...#","#...#","#...#",".####","....#","...#.",".##.."),
    "j": ("..#..",".....",".##..","..#..","..#..","..#..","..#..","#.#..",".#..."),
}
ADVANCE = {".": 4, "i":4, "l":4, "'":4, "t":5, "r":5, " ":4}
GLYPHS = {**pixfont.ROWS, **DESCENDERS}
for char, rows in {
    "4":"#..#.|#..#.|#..#.|#####|...#.|...#.|...#.",
    "5":"#####|#....|#....|####.|....#|....#|####.",
    "6":".###.|#....|#....|####.|#...#|#...#|.###.",
    "7":"#####|....#|...#.|..#..|.#...|.#...|.#...",
    "8":".###.|#...#|#...#|.###.|#...#|#...#|.###.",
    "9":".###.|#...#|#...#|.####|....#|....#|.###.",
    "’":"..#..|..#..|.#...|.....|.....|.....|.....",
    "…":".....|.....|.....|.....|.....|.....|#.#.#",
}.items():
    GLYPHS[char] = rows.split("|")


@dataclass(frozen=True)
class Plate:
    text: str
    lines: int
    width: int
    height: int
    tab: tuple | None
    style: str
    left: int
    top: int
    rows: tuple
    pixel: bool
    layout: object

    @property
    def tail(self):
        # Keep the tip at the same safe distance from the head in every style.
        return TAIL-6 if self.style in PIXEL else TAIL


@dataclass(frozen=True)
class Placement:
    side: str                      # "above" | "below" | "left" | "right"
    canvas: tuple                  # x, y, w, h in global logical pixels: the union of every page
    plates: tuple                  # per page: (x, y) of the plate's top-left corner in global pixels
    target: tuple                  # where the tails point: his head envelope


def _layout(text, width, px, face="Inter"):
    if not PangoCairo:
        return None
    ctx = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    layout = PangoCairo.create_layout(ctx)
    font = Pango.FontDescription(face + " Medium")
    font.set_absolute_size(px*Pango.SCALE)
    font.set_variations("wght=550")
    layout.set_font_description(font)
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    if width:
        layout.set_width(int(width*Pango.SCALE))
    layout.set_text(text, -1)
    return layout


def _wrap(text, width, measure):
    rows, start = [], 0
    while start < len(text):
        end = start + 1
        while end < len(text) and measure(text[start:end+1]) <= width:
            end += 1
        if end < len(text) and (space := text.rfind(" ", start+1, end+1)) > start:
            end = space
        rows.append((start, text[start:end]))
        start = end + (text[end:end+1] == " ")
    return tuple(rows)


def _pixels(text):
    return sum(ADVANCE.get(c, 6) for c in text)*2


def _measure(text, width, px, pixel=False, face="Inter"):
    if pixel:
        measure = _pixels
    elif layout := _layout(text, width, px, face):
        w, h = layout.get_pixel_size()
        return layout.get_line_count(), w, h, (), layout
    else:
        probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        probe.select_font_face(face)
        probe.set_font_size(px)
        measure = lambda line: math.ceil(probe.text_extents(line).x_advance)
    rows = _wrap(text, width, measure) if width else ((0, text),)
    h = 22*len(rows)-4 if pixel else math.ceil(len(rows)*px*1.25)
    return len(rows), max(measure(row) for _, row in rows), h, rows, None


def plan(text, name=DESKTOP_PET, *, max_width=GUTTER_WIDTH, style=STYLES[0], density=1):
    """Measure the finished page before choosing a berth. max_width includes the rails."""
    prism, cart = style == STYLES[0], style == "cartridge"
    compact = max_width < 200
    left = 14 if compact else {"glass": 22, "glass-cartridge": 24}.get(style, 19)
    available = max_width-2*left
    if not text or available <= 0 or style not in STYLES:
        return None
    pixel = style in PIXEL and float(2*density).is_integer() and all(c in GLYPHS for c in text)
    n, w, h, rows, layout = _measure(text, available, FONT_PX, pixel)
    if n > MAX_LINES or w > available:
        return None
    width = max(w+2*left, min(126, max_width))
    hybrid = style == "glass-cartridge"
    top = (31 if prism else 21 if cart else 22 if hybrid else 25) if name else (18 if hybrid else 14)
    tab = None
    if name:
        bitmap = cart and float(2*density).is_integer() and all(c in GLYPHS for c in name)
        _, tw, th, _, _ = _measure(name, 0, 13 if prism else 14, bitmap, "Inter" if prism else "Chakra Petch")
        tab = (tw+(0 if prism else 14 if cart else 22 if hybrid else 30), 0 if prism else 22 if cart or hybrid else 26)
        width = max(width, tab[0]+(2*left if prism else 26))
    if width > max_width:
        return None
    if prism:
        left = (width-max(w, tab[0] if tab else 0))//2
    elif pixel:
        left = (width-w)//2
    bottom = 15 if prism else 21 if hybrid else 18
    return Plate(text, n, width, top+h+bottom,
                 tab, style, left, top, rows, pixel, layout)


def _hit(a, b):
    return a[0] < b[0]+b[2] and b[0] < a[0]+a[2] and a[1] < b[1]+b[3] and b[1] < a[1]+a[3]


def _near(rect, point, guard):
    x, y, w, h = rect
    return x-guard <= point[0] <= x+w+guard and y-guard <= point[1] <= y+h+guard


def envelope(point, height):
    """His head and body footprint, with room for a prop, around the foot point he stands or sits on."""
    x, y = point
    return (x-height*.55, y-height*1.18, height*1.1, height*1.18+4)


def desktop_rank(rect, windows, focus, busy):
    """Prefer exposed wallpaper, then quiet cells of the existing 16 by 9 World map.

    An ordinary window may lend an outside strip, never its middle. The
    compositor supplies occupancy only. No colors or contents cross IPC.
    """
    rank = 0
    x, y, w, h = rect
    for window in windows:
        a, b, width, height = window["box"]
        if not _hit(rect, window["box"]):
            continue
        if window["id"] == focus and busy and a <= x and b <= y and x+w <= a+width and y+h <= b+height:
            cells = (j*16+i for j in range(9) for i in range(16)
                     if _hit(rect, (a+i*width/16, b+j*height/9, width/16, height/9)))
            if not any(busy[i] == "1" for i in cells):
                rank = max(rank, 1)
                continue
        # Reject even a partial overlap with the center of a small pane.
        dx, dy = min(180, width*.30), min(112, height*.22)
        if _hit(rect, (a+dx, b+dy, width-2*dx, height-2*dy)):
            return None
        rank = 2
    return rank


def place(plates, point, height, box, shell, bounds, pointer, facing=-1, *, desktop=None, density=1):
    """A berth for every page at once, or None. `box` is the T3 window (x, y, w, h) in global pixels.

    The union of all pages is reserved first, so a second page is never shown where the first could not have been."""
    bx, by, bw, bh = box
    gutter = (bx+bw-GUTTER, by+INSET, GUTTER-INSET, bh-2*INSET)
    ox, oy, ow, oh = bounds
    area = (max(gutter[0], ox+INSET), max(gutter[1], oy+INSET),
            min(gutter[0]+gutter[2], ox+ow-INSET), min(gutter[1]+gutter[3], oy+oh-INSET))   # left, top, right, bottom
    if desktop is not None:
        area = (ox+INSET, oy+INSET, ox+ow-INSET, oy+oh-INSET)
    best, best_rank = None, 3
    env = envelope(point, height)
    if not (env[0] < area[2] and env[0]+env[2] > area[0]):
        return None            # he is not at the gutter, so there is no gutter berth beside him
    head = (point[0], env[1]+height*.26)
    gap = GAP + (1 if density == 1.5 else 0)
    sides = ("left", "right") if facing < 0 else ("right", "left")
    for side in (*sides, "above", "below"):
        spots = []
        for plate in plates:
            w, h = plate.width, plate.height
            top_extra = (plate.tab[1]//2+1) if plate.tab and plate.tab[1] else 0
            if side == "left":
                x, y = env[0]-gap-plate.tail-w, head[1]-h/2
            elif side == "right":
                x, y = env[0]+env[2]+gap+plate.tail, head[1]-h/2
            else:
                x = min(max(point[0]-w/2, area[0]+CANVAS_PAD), area[2]-w-CANVAS_PAD)
                y = env[1]-gap-plate.tail-h if side == "above" else env[1]+env[3]+gap+plate.tail+top_extra
            spots.append((round(x), round(y)))
        rects = []
        for p, (x, y) in zip(plates, spots):
            x0, y0 = x-CANVAS_PAD, y-(p.tab[1]//2+1 if p.tab and p.tab[1] else 0)-CANVAS_PAD
            x1, y1 = x+p.width+CANVAS_PAD, y+p.height+CANVAS_PAD
            # the tail reaches toward him, so the footprint does too
            x0, x1 = x0-(p.tail if side == "right" else 0), x1+(p.tail if side == "left" else 0)
            y0, y1 = y0-(p.tail if side == "below" else 0), y1+(p.tail if side == "above" else 0)
            rects.append((x0, y0, x1-x0, y1-y0))
        left = min(r[0] for r in rects)
        top = min(r[1] for r in rects)
        right = max(r[0]+r[2] for r in rects)
        bottom = max(r[1]+r[3] for r in rects)
        # A two-logical-pixel grid maps exactly to three device pixels at 1.5x.
        # Count the padding in every guard, including the output-local margins.
        if density == 1.5:
            left -= (left-ox) % 2
            top -= (top-oy) % 2
            right += (right-ox) % 2
            bottom += (bottom-oy) % 2
            rects = [(left, top, right-left, bottom-top)]
        union = (left, top, right-left, bottom-top)
        if union[2] > 320 or union[3] > 320:
            continue
        if left < area[0] or top < area[1] or right > area[2] or bottom > area[3]:
            continue
        # the whole footprint, tail included, stays off his envelope, the shell and the pointer
        reach = union
        if any(_hit(rect, (env[0]-GAP/2, env[1]-GAP/2, env[2]+GAP, env[3]+GAP)) for rect in rects):
            continue
        if any(_hit(reach, tuple(o)) for o in shell or ()):
            continue
        if pointer is not None and any(_near(rect, pointer, POINTER_GUARD) for rect in rects):
            continue
        if desktop is not None:
            if caret := desktop.get("caret"):
                a, b, w, h = caret
                if _hit(reach, (a-100, b-48, w+200, h+96)):
                    continue
            rank = desktop_rank(reach, desktop["windows"], desktop["focus"], desktop.get("busy"))
            if rank is None or rank >= best_rank:
                continue
            best_rank = rank
        best = Placement(side, tuple(round(v) for v in union), tuple(spots), (point[0], head[1]))
        if desktop is None or best_rank == 0:
            break
    return best


def _mix(a, b, t):
    return tuple(x+(y-x)*t for x, y in zip(a, b))


def _rgb(value):
    return tuple(int(value[i:i+2], 16)/255 for i in (1, 3, 5))


def _path(c, points):
    c.new_path()
    for point in points:
        c.line_to(*point)
    c.close_path()


def _cut(w, h, a, b):
    return [(a, 0), (w-b, 0), (w, b), (w, h-a), (w-a, h), (b, h), (0, h-b), (0, a)]


def _contour(p, side, target):
    """Splice the tail into the facing edge. Never mirror the light or type."""
    w, h = p.width, p.height
    cart = p.style == "cartridge"
    cuts = {"glass": (13, 13), "glass-cartridge": (9, 9), "cartridge": (8, 8)}
    points = _cut(w, h, *cuts.get(p.style, (16, 6)))
    edge = {"below": 0, "left": 2, "above": 4, "right": 6}[side]
    out = []
    for i, (x, y) in enumerate(points):
        out.append((x, y))
        a, b = points[(i+1) % len(points)]
        if cart and i % 2:
            out.extend([((a+x)/2, y), ((a+x)/2, (b+y)/2), (a, (b+y)/2)] if i in (1, 5)
                       else [(x, (b+y)/2), ((a+x)/2, (b+y)/2), ((a+x)/2, b)])
        if i != edge:
            continue
        length = math.hypot(a-x, b-y)
        dx, dy = (a-x)/length, (b-y)/length
        aim = (target[0]-x)*dx+(target[1]-y)*dy
        half = 12 if p.style == "pocket-prism" else 7
        mid = min(length-half-1, max(half+1, aim))
        depth = p.tail
        if side == "below" and p.tab and p.tab[1]:
            # The tab covers the root of an upward tail on short plates.
            depth += p.tab[1]//2
        tip = min(length, max(0, aim))
        if cart:
            tail = [(-7, 0), (-7, depth-6), (-5, depth-6), (-5, depth-3), (-3, depth-3), (-3, depth),
                    (3, depth), (3, depth-3), (5, depth-3), (5, depth-6), (7, depth-6), (7, 0)]
        else:
            tail = [(-half, 0), (tip-mid, depth), (half, 0)]
        out.extend((x+(mid+u)*dx+v*dy, y+(mid+u)*dy-v*dx) for u, v in tail)
    return out


def _stroke(c, color, width=1):
    c.set_source_rgba(*color)
    c.set_line_width(width)
    c.stroke_preserve()


def _trace(c, points, progress):
    """Two lights leave the large cut and meet at the opposite facet."""
    c.new_path()
    for arc in (points, [points[0], *reversed(points[1:])]):
        remaining = sum(math.dist(a, b) for a, b in zip(arc, arc[1:]))*.5*progress
        c.move_to(*arc[0])
        for a, b in zip(arc, arc[1:]):
            length = math.dist(a, b)
            if remaining < length:
                c.line_to(*_mix(a, b, remaining/length))
                break
            c.line_to(*b)
            remaining -= length


def _pane(c, p, side, target, pal, progress):
    w, h = p.width, p.height
    bg, accent, second, fg = (_rgb(pal[k]) for k in ("bg", "accent", "accent2", "fg"))
    points = _contour(p, side, target)
    prism = p.style == "pocket-prism"
    cart = p.style == "cartridge"
    c.set_line_join(cairo.LINE_JOIN_ROUND if not cart else cairo.LINE_JOIN_MITER)
    if cart:
        points = [(round(x), round(y)) for x, y in points]
        c.set_antialias(cairo.ANTIALIAS_NONE)
    c.save()
    c.translate(0, 3)
    _path(c, points)
    _stroke(c, (0, 0, .04, 1 if cart else .26), 2 if cart else 3)
    c.restore()
    _path(c, points)
    _stroke(c, (.025, .025, .055, 1 if cart else .8), 2 if cart else 3)
    tint = _mix(bg, _rgb("#20273c"), .43 if cart else .12)
    if p.style == "glass-cartridge":
        tint = _mix(tint, _mix(accent, fg, .55), .30)
    c.set_source_rgba(*tint, 1 if cart else .94)
    c.fill_preserve()
    if not cart:
        gradient = cairo.LinearGradient(0, 0, w, h*.45)
        colors = pal.get("rainbow") or [pal["accent"], pal["accent2"]]
        for i, color in enumerate(colors):
            hue = _rgb(color)
            if not prism:
                hue = _mix(_mix(accent, fg, .55), hue, .46)
            gradient.add_color_stop_rgb(i/max(1, len(colors)-1), *hue)
    if prism:
        if progress < 1:
            _trace(c, points, progress)
        c.set_source(gradient)
        for width, opacity in ((10, .055), (7, .09), (4, .21), (2, .75)):
            c.push_group()
            c.set_line_width(width)
            c.stroke_preserve()
            c.pop_group_to_source()
            c.paint_with_alpha(opacity)
            c.set_source(gradient)
        light = cairo.LinearGradient(0, 0, w*.45, h)
        light.add_color_stop_rgba(0, 1, 1, 1, 1)
        light.add_color_stop_rgba(1, 1, 1, 1, .24)
        c.set_source(light)
        c.set_line_width(1.25)
        c.stroke()
        return
    if cart:
        c.save()
        c.clip_preserve()
        _stroke(c, _mix(bg, accent, .33), 12)
        _stroke(c, _mix(accent, fg, .36), 8)
        _stroke(c, _rgb("#10101d"), 4)
        c.restore()
        c.new_path()
        c.set_source_rgb(*_mix(bg, accent, .58))
        for x in (9, w-12):
            for y in (9, h-12):
                c.rectangle(x, y, 3, 3)
        c.fill()
        c.set_antialias(cairo.ANTIALIAS_DEFAULT)
        return
    c.set_source(gradient)
    c.set_line_width(1.35)
    c.stroke()
    glass = p.style == "glass"
    if glass:
        _path(c, [(x+4, y+4) for x, y in _cut(w-8, h-8, 11, 11)])
        _stroke(c, _mix(bg, accent, .30))
        c.new_path()
    shine = cairo.LinearGradient(0, 4, 0, 22)
    shine.add_color_stop_rgba(0, *accent, .20)
    shine.add_color_stop_rgba(1, *accent, 0)
    c.set_source(shine)
    c.rectangle(16, 5, w-32, 17)
    c.fill()
    if not glass:
        top = 14 if p.tab else 7
        _path(c, [(x+6, y+top) for x, y in _cut(w-12, h-top-6, 5, 5)])
        c.set_source_rgb(*_mix(bg, _rgb("#040711"), .6))
        c.fill_preserve()
        _stroke(c, _mix(bg, second, .45))
        c.new_path()


def _pixel_line(c, text, x, y, density):
    c.save()
    c.set_antialias(cairo.ANTIALIAS_NONE)
    x, y = (round(v*density)/density for v in (x, y))
    for ch in text:
        for j, row in enumerate(GLYPHS[ch]):
            for i, bit in enumerate(row):
                if bit == "#":
                    c.rectangle(x+i*2, y+j*2, 2, 2)
        x += ADVANCE.get(ch, 6)*2
    c.fill()
    c.restore()


def _name(c, p, name, pal, density):
    tw, th = p.tab
    accent, fg, bg = (_rgb(pal[k]) for k in ("accent", "fg", "bg"))
    cart, prism = p.style == "cartridge", not th
    hybrid = p.style == "glass-cartridge"
    if not prism:
        c.save()
        if cart:
            c.set_antialias(cairo.ANTIALIAS_NONE)
        c.translate(12, -th/2)
        _path(c, _cut(tw, th, 0 if cart else 6, 0 if cart else 6))
        tint = _mix(bg, accent, .08 if cart else .16)
        c.set_source_rgb(*(_mix(fg, accent, .25) if hybrid else tint))
        c.fill_preserve()
        _stroke(c, _mix(accent, fg, .3))
        c.new_path()
        if not cart and not hybrid:
            c.rectangle(8, th-4, tw-16, 1)
            c.set_source_rgb(*_mix(bg, accent, .36))
            c.fill()
        c.restore()
    c.set_source_rgb(*(bg if hybrid else _mix(fg, accent, .25 if not prism else 0)))
    if cart and float(density*2).is_integer() and all(ch in GLYPHS for ch in name):
        _pixel_line(c, name, 19, -7, density)
        return
    px = 13 if prism else 14
    x = p.left if prism else 23 if hybrid else 27
    layout = _layout(name, 0, px, "Inter" if prism else "Chakra Petch")
    if layout:
        c.move_to(x, 12 if prism else -layout.get_pixel_size()[1]/2)
        PangoCairo.show_layout(c, layout)
    else:
        c.set_font_size(px)
        c.move_to(x, 21 if prism else 5)
        c.show_text(name)


def _body(c, p, visible, density):
    if p.layout:
        # Keep line breaks and glyph positions fixed, even for a partial word.
        attrs = Pango.AttrList()
        if visible < len(p.text):
            hidden = Pango.attr_foreground_alpha_new(1)
            hidden.start_index = len(p.text[:visible].encode())
            attrs.insert(hidden)
        p.layout.set_attributes(attrs)
        c.move_to(p.left, p.top)
        PangoCairo.show_layout(c, p.layout)
    else:
        for i, (start, row) in enumerate(p.rows):
            part = row[:max(0, visible-start)]
            if p.pixel:
                _pixel_line(c, part, p.left, p.top+i*22, density)
            else:
                c.set_font_size(FONT_PX)
                c.move_to(p.left, p.top+FONT_PX*(1+1.25*i))
                c.show_text(part)


def _marker(c, p, pal):
    accent = _rgb(pal["warn" if p.style == "cartridge" else "accent"])
    c.set_source_rgb(*_mix(accent, _rgb(pal["fg"]), .16))
    for i in range(2):
        x, y = p.width-24-i*15, p.height-(15 if p.style == "glass-cartridge" else 11)
        if p.style == "glass":
            c.move_to(x-5, y)
            c.line_to(x, y+5)
            c.line_to(x+5, y)
            c.set_line_width(2)
            c.stroke()
        else:
            for j, width in enumerate((12, 8, 4)):
                c.rectangle(x-width/2, y+2*j, width, 2)
            c.fill()


def render(placement, plates, index, alpha=1., density=1, name=DESKTOP_PET, *,
           palette=None, visible=None, progress=1.):
    cx, cy, cw, ch = placement.canvas
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, math.ceil(cw*density), math.ceil(ch*density))
    if alpha <= 0 or index is None:
        return surface
    p = plates[index]
    x, y = placement.plates[index]
    c = cairo.Context(surface)
    if density == 1.5 and p.style == "cartridge":
        # Rasterize the complete pixel plate at 3x. Sample whole device
        # pixels at 150%, with no interpolation of the extrusion or tail.
        source = render(placement, plates, index, alpha, 3, name, palette=palette,
                        visible=visible, progress=progress)
        c.scale(.5, .5)
        c.set_source_surface(source)
        c.get_source().set_filter(cairo.FILTER_NEAREST)
        c.paint()
        return surface
    c.scale(density, density)
    c.translate(x-cx, y-cy)
    pal = {**DEFAULT_PALETTE, **palette} if palette else DEFAULT_PALETTE
    _pane(c, p, placement.side, (placement.target[0]-x, placement.target[1]-y), pal, progress)
    if p.tab and name and progress >= 1:
        _name(c, p, name, pal, density)
    visible = len(p.text) if visible is None else visible
    if visible:
        c.set_source_rgb(*_rgb(pal["fg"]))
        _body(c, p, visible, density)
    if index+1 < len(plates) and visible == len(p.text) and progress >= 1:
        _marker(c, p, pal)
    if alpha < 1:
        c.set_operator(cairo.OPERATOR_DEST_IN)
        c.set_source_rgba(0, 0, 0, alpha)
        c.paint()
    return surface


def entry(placement, plates, index, at, visible, density, name, palette, reduced=False):
    progress = 1. if reduced or at >= .15 else (at+.02)/.17
    alpha = 1. if reduced else min(1., (at+.04)/.19)
    return render(placement, plates, index, alpha, density, name, palette=palette,
                  visible=visible, progress=progress)


def fade(frame, alpha):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, frame.get_width(), frame.get_height())
    c = cairo.Context(surface)
    c.set_source_surface(frame)
    c.paint_with_alpha(alpha)
    return surface
