"""Little Bro's sunroom. The wicker, fruit and glass share his usual unpacking beats."""
from math import pi

import cairo

from . import furnish as f


def _leaf(c, x, y, dx, dy, width):
    """Two planes of a folded leaf, from stem to point."""
    k = width / (dx*dx + dy*dy)**.5
    a, b = x+.43*dx, y+.43*dy
    c.move_to(x, y)
    c.curve_to(a-dy*k, b+dx*k, x+dx-dy*k*.6, y+dy+dx*k*.6, x+dx, y+dy)
    c.curve_to(a+dy*k, b-dx*k, x+dy*k*.6, y-dx*k*.6, x, y)
    f.fill(c, "089769", .95)
    c.move_to(x, y)
    c.curve_to(a-dy*k, b+dx*k, x+dx-dy*k*.6, y+dy+dx*k*.6, x+dx, y+dy)
    f.fill(c, "b4fa53")


def saucer(c, t, v, dress):
    """The little shelf stays behind his hand, attached to the arm of the chair."""
    x = dress["tray_x"]
    c.rectangle(-1, 0, 48, 96)
    c.clip()
    f.shape(c, [(x-18, 20), (x, 25), (x, 28), (x-18, 26)], "cc642e", 1.2)
    f.oval(c, x, 27, 10, 2.6, "199178", 1.2)
    f.oval(c, x, 28, 9, 1.5, "a6ffdf")


def sprout(c, t, v, dress):
    """A solid clay pot on the fitted palm, then back on its sliding saucer."""
    x = dress["tray_x"]
    c.rectangle(-1, 0, 48, 96)
    c.clip()
    c.translate(v[63] if dress["held"] else x, v[59]+3 if dress["held"] else 29)
    f.shape(c, [(-6, 0), (6, 0), (8, 11), (-8, 11)], "da4924", 1.6)
    f.shape(c, [(-4, 2), (-2, 2), (-3, 9), (-5, 9)], "ff8652")
    f.block(c, -9, 9, 18, 4, 1, "ff843a", 1.4)
    f.oval(c, 0, 13, 7, 1.6, "5a241d")
    growth = dress["growth"]
    if growth:
        c.translate(0, 13)
        c.scale(growth, growth)
        f.block(c, -1.4, 0, 2.8, 16, 1.3, "7ae949", .8)
        _leaf(c, 0, 5, -9, 9, 5)
        _leaf(c, 0, 3, 9, 8, 5)
        bud = f.ramp(t, 24, 30)
        if bud:
            c.translate(0, 16)
            c.scale(bud, bud)
            for i in range(5):
                c.rotate(2*pi/5)
                f.oval(c, 0, 4, 3.5, 4, "ff377a", .8)
            f.oval(c, 0, 0, 3.5, 3.5, "fff584", .6)


def rug(c, accent, slide):
    c.save()
    c.scale(.12+.88*slide, 1)
    # Overlapping rushes, bound with a single bright thread along the front.
    f.oval(c, 0, 9, 67, 8, "08423d", 1.3)
    for side in (-1, 1):
        c.save()
        c.scale(side, 1)
        for x in (68, 55, 42, 29, 16):
            f.shape(c, [(x-20, 3), (x-7, 5), (x, 12), (x-9, 17), (x-24, 11)],
                    f.shade(3, 17, "086449", "17cd83", "c0ef59"), 1)
            f.shape(c, [(x-17, 5), (x-5, 12), (x-15, 9)], "11705a")
        c.restore()
    f.oval(c, 0, 11, 36, 4, (0, .1, .12, .56))
    c.move_to(-63, 7)
    c.curve_to(-40, 1, 40, 1, 63, 7)
    c.set_line_width(2)
    c.set_source_rgb(*accent)
    c.stroke()
    c.restore()


def table(c, slide):
    # A fluted pedestal opens into three roots under a glazed round tray.
    for side in (-1, 1):
        foot = side*(4+10*slide)
        f.shape(c, [(0, 19), (foot, 10), (foot, 8), (0, 11)], "ef9249", 1.3)
    f.shape(c, [(-7, 8), (-3, 14), (-8, 22), (8, 22), (3, 14), (7, 8)],
            f.shade(8, 22, "ffb659", "cc5134", "763044"), 1.2)
    f.oval(c, 0, 22, 16, 4, "0b655d", 1.4)
    f.oval(c, 0, 24, 17, 2.7, "72ffcc", 1)
    f.oval(c, 0, 24, 14, 1.6, "117478")


def lunch(c, t):
    # He leaves the seedling on the stand and takes a bite of the apple.
    _leaf(c, 11, 34, 7, 11, 5)
    _leaf(c, 11, 35, -6, 6, 4)
    f.shape(c, [(6, 35), (8, 26), (15, 26), (17, 35)],
            f.shade(26, 35, "aa362c", "ff924c"), 1)
    f.block(c, 5, 33, 13, 3, 1, "ffca71", 1)
    f.oval(c, -6, 27, 11, 2, "ffdb8b", 1)
    c.save()
    c.translate(*f.burger_at(t))
    f.shape(c, [(-1, 6), (0, 12), (2, 13), (1, 6)], "9f5a28", .7)
    _leaf(c, 0, 10, 7, 4, 3.5)
    c.move_to(0, 8)
    c.curve_to(12, 14, 12, -6, 4, -10)
    c.line_to(-3, -10)
    if t >= 21:
        c.curve_to(-7, -9, -8, -6, -9, -4)
        c.curve_to(-5, -5, -3, -3, -4, 0)
        c.curve_to(0, 1, -1, 6, -5, 6)
    else:
        c.curve_to(-12, -8, -13, 12, -4, 9)
    c.close_path()
    f.fill(c, f.shade(-10, 9, "a00742", "ff1740", "ff7555"), 1.15)
    if t >= 21:
        f.shape(c, [(-8, -4), (-3, -3), (-4, 0), (-1, 2), (-4, 6),
                    (0, 4), (1, 0), (-2, -5)], "fff3c9")
    f.oval(c, 5, 4, 1.5, 2.4, "ffdfb4")
    c.restore()


def chair(c, pat):
    # A cane fan with open shoulders. The seat gives under his two pats.
    for side in (-1, 1):
        x = side*12
        f.shape(c, [(x-2, 4), (x+2, 4), (x+1, 13), (x-1, 13)], "fcb65e", 1)
    c.move_to(-11, 11)
    c.curve_to(-20, 28, -22, 42, 0, 46)
    c.curve_to(22, 42, 20, 28, 11, 11)
    c.close_path()
    f.fill(c, f.shade(11, 46, "643045", "a64428", "ffb74b"), 1.4)
    for x, y in ((-15, 32), (-12, 38), (-7, 41), (0, 44), (7, 41), (12, 38), (15, 32)):
        f.shape(c, [(0, 13), (x-1, y), (x+1, y)], "ffe190")
    for y in (26, 32):
        c.move_to(-15, y)
        c.curve_to(-5, y-7, 5, y-7, 15, y)
        c.set_line_width(1.5)
        c.set_source_rgb(*f.rgb("793624"))
        c.stroke()
    f.oval(c, 0, 12, 17, 5, "ce6a32", 1.1)
    f.oval(c, 0, 16-pat, 16, 6-pat, f.shade(10, 22, "07555e", "32ffb5"), 1.1)
    for x in (-14, 14):
        f.oval(c, x, 19-pat, 4, 9-pat, "ae532c", 1)
        for y in (16, 20):
            f.oval(c, x, y-pat, 4, 1, "ef9850")
        f.oval(c, x, 25-2*pat, 4.6, 3, "ffce73", 1)


def lamp(c, t):
    # Goose-neck stem and a fuchsia bell. Its dangling stamen is the switch.
    c.move_to(12, 23)
    c.curve_to(9, 43, 21, 73, -3, 68)
    for width, color in ((6, f.INK), (3.4, "66de65")):
        c.set_source_rgb(*f.rgb(color))
        c.set_line_width(width)
        c.stroke_preserve()
    c.new_path()
    _leaf(c, 12, 46, 7, 12, 5)
    on = t >= 24
    pull = 49-6*f.pulse(t, 24, .9)
    f.block(c, -6, pull, 1.5, 11+49-pull, .6, "ffde82", .6)
    f.oval(c, -5.25, pull, 2.3, 2.4, "ffb142", .8)
    if on:
        g = cairo.RadialGradient(-4, 56, 0, -4, 56, 17)
        g.add_color_stop_rgba(0, 1, .77, .14, .8)
        g.add_color_stop_rgba(1, 1, .36, .02, 0)
        f.oval(c, -4, 56, 17, 17, g)
    f.oval(c, -4, 56, 6, 5, "ffffb0" if on else "bd6d68", 1)
    c.move_to(-17, 56)
    c.curve_to(-10, 59, -14, 69, -4, 69)
    c.curve_to(6, 69, 3, 60, 9, 56)
    c.line_to(1, 58)
    c.line_to(-4, 55)
    c.line_to(-10, 58)
    c.close_path()
    f.fill(c, f.shade(55, 69, "fff684", "ff4948", "e00975") if on else "ad285c", 1.3)
    f.shape(c, [(-9, 59), (-4, 68), (-6, 60)], "ffbca0")


def window(c):
    # The glass roof catches daylight above a bank of distant foliage.
    frame = [(-18, 0), (-18, 31), (0, 50), (18, 31), (18, 0)]
    f.shape(c, frame, f.shade(0, 50, "086e8c", "40ebff", "1478da"), 1.6)
    f.oval(c, -7, 23, 6, 6, "ffffbb")
    f.shape(c, [(-17, 1), (-17, 15), (-11, 10), (-5, 14), (1, 6),
                (7, 17), (10, 12), (17, 22), (17, 1)], "078e78")
    f.shape(c, [(-17, 1), (-17, 10), (-9, 5), (-4, 8), (3, 3),
                (12, 10), (17, 7), (17, 1)], "064758")
    f.shape(c, [(-15, 30), (0, 46), (15, 30)], "95fff4")
    f.shape(c, [(0, 46), (6, 30), (15, 30)], "32b1db")
    f.shape(c, [(1, 15), (9, 28), (14, 28), (1, 7)], (1, 1, 1, .48))
    for x in (-17, 0, 17):
        f.block(c, x-1, 1, 2, 46 if x == 0 else 29, .8, "b1ffdf", .8)
    f.block(c, -18, 29, 36, 2.3, 1, "d2ffef", .9)
    f.block(c, -19, -2, 38, 4.5, 1, f.shade(-2, 3, "14656f", "a6ffe1"), 1.2)
