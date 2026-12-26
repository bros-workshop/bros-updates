"""The two painted sides of his longboard, drawn once and handed to the renderer as one picture.

It is a well-ridden drop-through, the same with every head, costume and Deck. Units are the board's own: x runs to the
nose, z to the right rail, and the middle of the deck is the origin. The grip is the picture's top half and the maple
the bottom half, both with the nose at the right and z running down. The marks are ours: BrOS's ring in the crest,
his own face in the round on the grip, and a skyline that is nowhere.
"""
from math import cos, hypot, pi, sin, sqrt
from random import Random

import cairo

LONG, WIDE = 110., 28.              # what each half of the picture covers
END, SHOULDER, NECK = 54., 31., 40.  # the same outline as plank() in props.glsl
WHEEL_BASE, AXLE_DROP, WHEEL_TRACK = 41., 5.3, 13.5
STRIPE = 5.5, 1.45                  # the bare wood on the grip: how far right of the middle, and half its width
EMBLEM = 24.6, 5.6, 4.4             # the round on it, by the front shoulder

MAPLE, PALE, GRIP, BLACK = (.835, .655, .465), (.90, .775, .60), (.216, .208, .188), (.105, .10, .098)
TURQUOISE, UMBER = (.27, .70, .79), (.25, .185, .14)


def half_width(x):
    """From the middle line to the rail."""
    x = abs(x)
    if x <= SHOULDER:
        return 12.2+1.3*(x/SHOULDER)**2
    if x < NECK:
        return 17.7-sqrt(max(0., 9.9**2-(x-NECK)**2))
    return 7.8-.014*(x-NECK)**2


def outline(inset=0., steps=64):
    """Points around the deck, starting at the nose."""
    side = []
    for i in range(steps+1):
        x = END*cos(pi*i/steps)
        x = max(-END+inset, min(END-inset, x))
        w = half_width(x)
        corner = max(0., abs(x)-END+2.6)
        side.append((x, w-2.6+sqrt(max(0., 2.6**2-corner**2))-inset))
    return side+[(x, -z) for x, z in reversed(side)]


def trace(c, points, close=True):
    c.move_to(*points[0])
    for p in points[1:]:
        c.line_to(*p)
    if close:
        c.close_path()


def rough(points, rng, amount):
    """The same line after a few years of curbs."""
    out, bite = [], 0.
    for (x, z), (xx, zz) in zip(points, points[1:]+points[:1]):
        n = max(1, int(hypot(xx-x, zz-z)/.5))
        for i in range(n):
            bite = .72*bite+rng.uniform(-amount, amount)
            f = i/n
            px, pz = x+(xx-x)*f, z+(zz-z)*f
            out.append((px*(1-abs(bite)/60), pz*(1-abs(bite)/13)))
    return out


def wood(c, rng, base):
    c.set_source_rgb(*base)
    c.paint()
    warm = cairo.LinearGradient(-END, 0, END, 0)
    for at, a in ((0, 0), (.3, .10), (.5, .34), (.68, .16), (1, 0)):
        warm.add_color_stop_rgba(at, .86, .54, .22, a)
    c.set_source(warm)
    c.paint()
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    for color, a, w in (((.55, .35, .19), .16, .12), ((.98, .86, .68), .16, .3), ((.55, .35, .19), .09, .34)):
        c.set_source_rgba(*color, a)
        c.set_line_width(w)
        for _ in range(55):
            x, z, n = rng.uniform(-58, 50), rng.uniform(-14, 14), rng.uniform(6, 34)
            c.move_to(x, z)
            c.curve_to(x+n*.3, z+rng.uniform(-.35, .35), x+n*.7, z+rng.uniform(-.35, .35), x+n, z+rng.uniform(-.3, .3))
        c.stroke()


def scuffs(c, rng, count, box, color, long=(1., 5.), width=(.08, .32), alpha=.45, lean=.5):
    """Scratches in one color, drawn together: a stroke each would be most of the time this file takes."""
    x0, z0, x1, z1 = box
    c.set_line_cap(cairo.LINE_CAP_BUTT)
    for part in range(3):
        c.set_source_rgba(*color, alpha*(.5+.5*part))
        c.set_line_width(width[0]+(width[1]-width[0])*part/2)
        for _ in range(count//3):
            x, z, n, a = rng.uniform(x0, x1), rng.uniform(z0, z1), rng.uniform(*long), rng.gauss(0, lean)
            c.move_to(x, z)
            c.line_to(x+n*cos(a), z+n*sin(a))
        c.stroke()


def chips():
    rng = Random(5)
    for _ in range(9):
        turn = rng.uniform(0, 6)
        reach = [rng.uniform(.45, 1.3) for _ in range(5)]
        yield [(1.5*d*cos(turn+1.257*i), d*sin(turn+1.257*i)) for i, d in enumerate(reach)]


CHIPS = list(chips())


def flecks(c, rng, count, box, color, size=(.08, .3), alpha=.7, near=None):
    """Chips and dust: small broken shapes, thickest around `near` when there is one."""
    c.set_source_rgba(*color, alpha)
    some, move, line, close = rng.random, c.move_to, c.line_to, c.close_path
    small, more = size[0], size[1]-size[0]
    if not near:
        x0, z0, wide, high = box[0], box[1], box[2]-box[0], box[3]-box[1]
    for n in range(count):
        if near:
            x, z = rng.gauss(near[0], near[2]), rng.gauss(near[1], near[2])
        else:
            x, z = x0+wide*some(), z0+high*some()
        r = small+more*some()**3
        first, *rest = CHIPS[n % 9]
        move(x+r*first[0], z+r*first[1])
        for a, b in rest:
            line(x+r*a, z+r*b)
        close()
    c.fill()


def slots(c, rim=.16):
    """The two ends of the opening each truck drops through, past its plate."""
    for s in (-1, 1):
        for a, b in ((46.4, 48.4), (33.2, 35.2)):
            c.set_line_cap(cairo.LINE_CAP_ROUND)
            for color, w in ((PALE, 4.2+2*rim), ((.13, .085, .06), 4.2)):
                c.set_source_rgb(*color)
                c.set_line_width(w)
                c.move_to(s*a, 0)
                c.line_to(s*b, 0)
                c.stroke()


def grip(c):
    """The side he stands on: worn charcoal, one bare stripe off to the right, and the wood showing at the edges."""
    rng = Random(37)
    wood(c, rng, PALE)
    flecks(c, rng, 160, (-54, -14, 54, 14), (.45, .33, .24), (.04, .22), .4)
    at, half = STRIPE
    c.save()
    trace(c, rough(outline(.85), rng, .16))
    c.clip()
    c.set_source_rgb(*GRIP)
    c.rectangle(-55, -14, 110, 14+at-half)
    # Past the stripe there is grip only between the shoulders. The necks are bare on that side.
    c.rectangle(-33.5, at+half, 67.5, 14)
    c.fill()
    # Where his shoes go it is rubbed smooth, and everywhere it has dust in it.
    for x, z, r, a in ((14, -2, 17, .10), (-14, -1, 18, .12), (-38, 0, 13, .06), (0, 3, 30, .05)):
        g = cairo.RadialGradient(x, z, 0, x, z, r)
        g.add_color_stop_rgba(0, .62, .58, .50, a)
        g.add_color_stop_rgba(1, .62, .58, .50, 0)
        c.set_source(g)
        c.paint()
    flecks(c, rng, 380, (-54, -14, 54, 14), (.62, .59, .53), (.03, .16), .42)
    scuffs(c, rng, 27, (-50, -13, 50, 13), (.60, .57, .50), (.4, 2.6), (.04, .12), .3, 1.2)
    c.restore()
    c.set_source_rgba(*UMBER, .55)
    c.set_line_width(.14)
    for z in (at-half, at+half):
        c.move_to(-50, z)
        c.line_to(50, z)
        c.stroke()
    # The stripe keeps the wood's own color, darker where a front foot has lived on it.
    c.rectangle(-50, at-half+.07, 101, 2*half-.14)
    c.save()
    c.clip()
    wood(c, rng, (.80, .665, .50))
    scuffs(c, rng, 70, (-50, at-half, 50, at+half), (.40, .29, .20), (1, 7), (.05, .16), .4, .05)
    c.restore()
    emblem(c, rng)
    chewed(c, rng, 26, .75)
    slots(c)


def emblem(c, rng):
    """His own round face with the fire blown back, in the paint's turquoise. The middle has worn through to wood."""
    x, z, r = EMBLEM
    c.save()
    c.translate(x, z)
    c.rotate(pi/2)              # upright when the nose points up
    def flame(grow):
        """One lick up and to the side, and the short end of the other."""
        c.new_path()
        c.move_to(1.6-grow, -3.1)
        c.curve_to(2.6, -4.6-grow, 4.6, -6.4-grow, 7.3+grow, -5.9-grow)
        c.curve_to(7.2+grow, -4.3+grow, 5.2, -2.9+grow, 3.4, -1.4+grow)
        c.close_path()
        c.move_to(-3.4, -.9-grow)
        c.line_to(-6.5-grow, -1.0-grow)
        c.line_to(-6.0-grow, .55+grow)
        c.line_to(-3.6, .5+grow)
        c.close_path()
    c.set_source_rgb(.80, .665, .50)
    flame(.45)
    c.fill()
    c.arc(0, 0, r+.55, 0, 2*pi)
    c.fill()
    c.set_source_rgb(*TURQUOISE)
    flame(0)
    c.fill()
    c.set_line_width(.7)
    for a, b in ((-.3, 1.2), (1.45, 3.0), (3.25, 5.8)):    # worn through in three places
        c.arc(0, 0, r-.3, a, b)
        c.stroke()
    c.set_source_rgb(.80, .665, .50)
    c.save()
    c.translate(4.9, -4.3)
    c.rotate(-.55)
    c.scale(1.7, .55)
    c.arc(0, 0, 1, 0, 2*pi)
    c.restore()
    c.fill()
    worn = cairo.RadialGradient(-.4, .6, .5, -.4, .6, 3.6)
    worn.add_color_stop_rgba(0, .50, .36, .23, .95)
    worn.add_color_stop_rgba(.75, .55, .41, .27, .8)
    worn.add_color_stop_rgba(1, .62, .48, .33, 0)
    c.set_source(worn)
    c.arc(0, 0, r-.7, 0, 2*pi)
    c.fill()
    for side in (-1, 1):
        c.save()
        c.translate(.55+1.25*side, -.55)
        c.scale(.56, 1.05)
        c.arc(0, 0, 1, 0, 2*pi)
        c.restore()
        c.set_source_rgba(*TURQUOISE, .85)
        c.fill()
    c.save()
    c.arc(0, 0, r, 0, 2*pi)
    c.clip()
    flecks(c, rng, 60, (-4, -4, 4, 4), (.82, .69, .52), (.05, .34), .8)
    c.restore()
    c.restore()


def chewed(c, rng, chips, width):
    """Pale wood all round, with bites out of it."""
    edge = outline(.12)
    c.set_source_rgba(*PALE, .8)
    c.set_line_width(width)
    trace(c, rough(edge, rng, .06))
    c.stroke()
    ends = [p for p in edge if abs(p[0]) > 47 or 29 < abs(p[0]) < 34]
    for color in ((.62, .47, .33), PALE, (.96, .88, .74)):
        for _ in range(chips):
            x, z = rng.choice(ends)
            flecks(c, rng, 3, None, color, (.1, .85), .8, near=(x*.992, z*.975, .45))


def drip(c, points, width, soft=1.1):
    """A run of paint with rounded corners. It swells a little where it stopped."""
    c.set_line_width(width)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.move_to(*points[0])
    for a, b, d in zip(points, points[1:], points[2:]):
        n, m = hypot(b[0]-a[0], b[1]-a[1]), hypot(d[0]-b[0], d[1]-b[1])
        f, g = min(.5, soft/n), min(.5, soft/m)
        c.line_to(b[0]+(a[0]-b[0])*f, b[1]+(a[1]-b[1])*f)
        c.curve_to(*b, *b, b[0]+(d[0]-b[0])*g, b[1]+(d[1]-b[1])*g)
    c.line_to(*points[-1])
    c.stroke()
    x, z = points[-1]
    back = points[-2]
    n = hypot(x-back[0], z-back[1])
    c.set_line_width(width*(1.5 if width < .7 else 1.25))
    c.move_to(x, z)
    c.line_to(x-(x-back[0])/n*min(1.3, n/3), z-(z-back[1])/n*min(1.3, n/3))
    c.stroke()


def paint_lines(c):
    c.set_source_rgb(*TURQUOISE)
    for points, width in (
            # Two long runs down the right, one heavy one down the left that breaks up as it goes.
            (((-54, 4.6), (-9, 4.6)), .62), (((-36, 6.5), (-3.5, 6.5)), 1.25), (((-33, 8.4), (-15, 8.4)), .42), (((-12, 6.9), (10, 6.9)), .5),
            (((-34, 3.2), (-24, 3.2)), .4), (((2, 5.3), (45, 5.3)), .55), (((-3, 8.6), (33, 8.6)), .8), (((6, 3.4), (30, 3.4)), .4),
            (((-54, -4.6), (-38, -4.6), (-35, -8.9), (-8, -8.9)), 1.35), (((-37, -10.4), (-13, -10.4)), .7), (((-22, -9.6), (-3.5, -9.6)), .8),
            (((-14, -8.2), (-1.5, -8.2)), .45), (((-10, -10.5), (-5, -11.6), (1, -11.6)), .4),
            # The knots: square turns near the tail, loops near the nose.
            (((-27, -8.6), (-27, -4.3), (-21.4, -4.3), (-21.4, -6.0), (-24.4, -6.0)), .8), (((-19.5, -8.6), (-19.5, -5.0), (-16.6, -5.0)), .55),
            (((-31, 4.6), (-31, .4), (-28.4, .4)), .6),
            (((12, 5.3), (12, 1.6), (16.5, 1.6), (16.5, 8.6)), .5), (((19.5, 3.4), (19.5, 11.2), (24.5, 11.2)), .55),
            (((21.5, 5.3), (21.5, .9), (27, .9), (27, 5.3)), .55), (((23, 8.6), (23, 10.0), (30, 10.0)), .45), (((13.5, .2), (19, .2)), .4)):
        drip(c, points, width)
    for x, z, r, w, a, b in ((11.5, 6.2, 3.5, .55, 2.2, 6.6), (11.5, 6.2, 2.6, .4, 2.2, 6.6), (25.5, 3.1, 1.5, .55, 0, 6.3), (-31.5, 2.0, 2.4, .6, 1.2, 5.0),
                             (29.0, 7.0, 1.3, .45, .3, 5.0)):
        c.set_line_width(w)
        c.new_sub_path()
        c.arc(x, z, r, a, b)
        c.stroke()


def stencils(c, rng):
    """Black blocks at both ends, cut on the slant at the tail and rounded at the nose."""
    c.set_source_rgb(*BLACK)
    for x, z, w, h, cut in ((-53.4, -5.4, 3.9, 4.4, 1), (-53.4, -.4, 3.9, 2.2, -1), (-53.4, 2.5, 3.9, 3.7, 1),
                            (-48.6, -6.3, 12.2, 4.6, 0), (-48.6, -.7, 12.2, 5.2, 0), (-47, 5.2, 3.6, 2.2, 1), (-40.8, 5.2, 4.4, 2.6, -1),
                            (-35.4, -12.4, 5.6, 5.3, 2), (-35.4, -6.3, 7.1, 4.3, 0), (-35.4, -1.1, 7.1, 1.9, -1), (-35.4, 1.5, 7.1, 4.4, 0),
                            (-35.4, 6.9, 4.4, 1.7, 1)):
        if cut == 2:
            trace(c, [(x, z+4.2), (x+w, z), (x+w, z+h), (x+1.2, z+h)])
        else:
            trace(c, [(x, z), (x+w, z), (x+w, z+h), (x, z+h)])
        c.fill()
        if cut in (1, -1):      # a sliver of wood through it
            c.save()
            c.set_source_rgb(*MAPLE)
            c.set_line_width(.75)
            c.rectangle(x-.1, z-.1, w+.2, h+.2)
            c.clip()
            a, b = (z, z+h) if cut > 0 else (z+h, z)
            c.move_to(x-.5, a)
            c.line_to(x+w+.5, b)
            c.stroke()
            c.restore()
    # At the nose: rounded blocks, each missing a bite.
    for x, z, w, h, turn in ((30.2, -4.8, 6.4, 5.0, 0), (30.2, 1.3, 6.4, 5.0, 1), (38.0, -6.6, 6.6, 5.4, 1), (38.0, .8, 6.6, 5.6, 0),
                             (46.2, -5.8, 5.6, 5.0, 0), (46.2, .6, 5.6, 5.0, 1)):
        r = 2.3
        c.new_path()
        if turn:
            c.arc(x+r, z+r, r, pi, 1.5*pi)
            c.line_to(x+w, z)
            c.arc(x+w-r, z+h-r, r, 0, .5*pi)
            c.line_to(x, z+h)
        else:
            c.move_to(x, z)
            c.arc(x+w-r, z+r, r, 1.5*pi, 0)
            c.line_to(x+w, z+h)
            c.arc(x+r, z+h-r, r, .5*pi, pi)
        c.close_path()
        c.fill()
        c.set_source_rgb(*MAPLE)
        c.set_line_width(.7)
        c.move_to(x+1.2, z+h*(.38 if turn else .62))
        c.line_to(x+w+.2, z+h*(.62 if turn else .38))
        c.stroke()
        c.set_source_rgb(*BLACK)
    for x, z, r in ((30.6, 10.6, 1.5), (30.4, 7.9, 1.2)):
        c.arc(x, z, r, 0, 2*pi)
        c.fill()


def scroll(c, x, z, size, turn, flip=1, curl=1.6):
    """One leaf of the ornament: a tapering spiral with two short leaves off its back."""
    c.save()
    c.translate(x, z)
    c.rotate(turn)
    c.scale(size, size*flip)
    n = 22
    outer, inner = [], []
    for i in range(n+1):
        f = i/n
        a, r = curl*2*pi*f*.62, 1-.80*f
        w = .30*(1-f)**.7+.05
        px, pz = r*sin(a), 1-r*cos(a)-(1-r)*.55
        outer.append((px*(1+w*.55), pz-w*.5*cos(a)))
        inner.append((px*(1-w*.55), pz+w*.5*cos(a)))
    trace(c, outer+inner[::-1])
    c.fill()
    c.arc(*[(a+b)/2 for a, b in zip(outer[-1], inner[-1])], .17, 0, 2*pi)
    c.fill()
    for at, lean, long in ((5, -.5, .72), (9, .35, .6)):
        px, pz = outer[at]
        c.save()
        c.translate(px, pz)
        c.rotate(lean)
        c.move_to(-.1, -.12)
        c.curve_to(.25, -.42, long*.8, -.34, long, .02)
        c.curve_to(long*.7, .12, .25, .22, -.1, .14)
        c.close_path()
        c.restore()
        c.fill()
    c.restore()


def crest(c):
    """The ornament down the middle, with BrOS's ring where a maker's name would go."""
    leaves = ((4.9, 3.2, 3.0, -.35, 1, 1.5), (8.4, 4.2, 2.8, -.75, 1, 1.45), (11.3, 1.9, 2.6, .1, 1, 1.5), (12.0, -2.0, 2.2, .5, -1, 1.45),
              (1.9, 5.9, 2.1, -.4, 1, 1.35), (6.6, 1.1, 2.2, .1, 1, 1.4))

    def ornament(grow):
        for side in (-1, 1):
            for x, z, size, turn, flip, curl in leaves:
                c.save()
                c.scale(side, 1)
                scroll(c, x, z, size+grow, turn, flip, curl)
                c.restore()

    wood_ = .84, .64, .43
    c.save()
    c.translate(-.6, -1.6)
    c.scale(.93, 1)
    c.set_source_rgb(*BLACK)
    ornament(.62)
    # The heavy half: bars with the weight of lettering and nothing to read.
    bars = ((5.9, -2.0, 2.0, 5.6), (8.5, -1.7, 1.8, 4.8), (10.9, -1.3, 1.5, 3.8))
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_line_width(.9)
    for side in (-1, 1):
        for x, z, w, h in bars:
            c.rectangle(side*x-w/2, z-h/2, w, h)
        c.move_to(side*4, -5.0)
        c.curve_to(side*9, -6.2, side*13.4, -4.4, side*13.2, -.4)
    c.fill_preserve()
    c.stroke()
    c.set_source_rgb(*wood_)
    ornament(-.62)
    c.set_line_width(.24)
    for side in (-1, 1):
        for x, z, w, h in bars:
            for k in (-.2, .2):
                c.move_to(side*x+k*w*1.3, z-h*.40)
                c.line_to(side*x+k*w*1.3, z+h*.40)
        c.move_to(side*4.6, -1.7)
        c.line_to(side*12.2, -1.3)
        c.move_to(side*4.4, -4.6)
        c.curve_to(side*9, -5.7, side*12.7, -4.1, side*12.6, -.9)
    c.stroke()
    c.set_source_rgb(*BLACK)
    c.arc(0, 0, 5.5, 0, 2*pi)
    c.fill()
    c.set_source_rgb(*wood_)
    c.set_line_width(.8)
    c.arc(0, 0, 3.3, 0, 2*pi)
    c.stroke()
    # Its glow, cut as short rays.
    c.set_line_width(.24)
    for i in range(30):
        a = 2*pi*i/30
        c.move_to(4.15*cos(a), 4.15*sin(a))
        c.line_to((4.75+.4*(i%2))*cos(a), (4.75+.4*(i%2))*sin(a))
    c.stroke()
    c.restore()


def skyline(c, rng):
    """Mountains over a city that is nowhere in particular, black on a white-edged sticker."""
    c.save()
    c.translate(-27.4, 3.9)
    c.rotate(-pi/2)              # it was stuck on across the board, peaks toward the tail
    peaks = [(-7.4, .3), (-6.5, -.8), (-5.6, -.5), (-4.6, -2.3), (-3.8, -1.5), (-2.9, -2.9), (-1.7, -1.6), (-.9, -2.2), (.2, -3.3),
             (1.4, -1.8), (2.3, -2.5), (3.4, -1.3), (4.4, -2.4), (5.5, -.9), (6.4, -1.2), (7.5, .3)]
    towers = [(7.2, 1.2), (6.9, 2.0), (6.0, 2.0), (6.0, 3.1), (5.5, 3.9), (5.0, 3.1), (5.0, 2.0), (4.1, 2.0), (4.1, 3.4), (2.7, 3.4), (2.7, 1.9),
              (1.9, 1.9), (1.9, 2.6), (.5, 2.6), (.5, 1.8), (-.4, 1.8), (-.4, 3.0), (-1.5, 3.0), (-1.5, 1.9), (-2.6, 1.9), (-2.6, 2.4), (-3.9, 2.4),
              (-3.9, 1.7), (-5.0, 1.7), (-5.0, 2.8), (-5.6, 2.8), (-5.6, 1.5), (-7.0, 1.2)]
    trace(c, peaks+towers)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_source_rgb(.95, .95, .93)
    c.set_line_width(1.0)
    c.stroke_preserve()
    c.set_source_rgb(.10, .10, .11)
    c.fill()
    c.set_source_rgb(.95, .95, .93)
    trace(c, [(x, y+.12) for x, y in peaks]+[(6.9, .55), (-6.9, .55)])
    c.fill()
    c.set_source_rgb(.10, .10, .11)
    for (x, y), (a, b), (xx, yy) in zip(peaks, peaks[1:], peaks[2:]):
        if b < y and b < yy:     # the shaded side of each peak
            trace(c, [(a, b+.15), (a+.9*(xx-a), yy-.1), (a+.35*(xx-a), .5), (a+.05*(xx-a), b+.55*(.5-b)), (a+.3*(xx-a), b+.35*(.5-b))])
            c.fill()
    c.set_source_rgb(.95, .95, .93)
    c.set_line_width(.16)
    for x, top, bottom in ((6.6, 1.4, 1.9), (5.5, 1.4, 3.0), (4.6, 1.3, 1.9), (3.7, 1.4, 3.2), (3.2, 1.4, 3.2), (1.4, 1.4, 2.4), (1.0, 1.4, 2.4),
                           (-.8, 1.4, 2.8), (-1.2, 1.4, 2.8), (-3.0, 1.3, 2.2), (-3.5, 1.3, 2.2), (-5.3, 1.3, 2.6)):
        c.move_to(x, top)
        c.line_to(x, bottom)
        c.stroke()
    c.set_source_rgba(.10, .10, .11, .8)
    flecks(c, rng, 40, (-7, -2, 7, 3), (.35, .30, .26), (.04, .2), .55)
    c.restore()


def maple(c):
    """The side he shows off."""
    rng = Random(91)
    wood(c, rng, MAPLE)
    paint_lines(c)
    stencils(c, rng)
    for z in (-10.3, 10.3):     # two rounds at the waist
        c.arc(-.6, z, 1.6, 0, 2*pi)
        c.set_source_rgb(*UMBER)
        c.fill()
    c.arc(-30.6, 11.0, 1.9, 0, 2*pi)
    c.set_source_rgb(*BLACK)
    c.fill()
    crest(c)
    skyline(c, rng)
    # The big one near the nose has seen most of the curbs.
    c.save()
    c.arc(22.6, -5.9, 5.7, 0, 2*pi)
    c.clip()
    c.set_source_rgb(.20, .145, .115)
    c.paint()
    flecks(c, rng, 90, None, MAPLE, (.08, .8), .85, near=(19.6, -8.8, 1.7))
    flecks(c, rng, 170, (16, -12, 29, 0), MAPLE, (.04, .34), .7)
    scuffs(c, rng, 45, (16, -12, 28, 0), MAPLE, (.3, 2.2), (.05, .2), .6, .5)
    c.restore()
    # Rubbed through in the middle, gouged at the shoulders and the necks.
    flecks(c, rng, 420, None, (.23, .18, .15), (.04, .42), .62, near=(23, 8.6, 2.9))
    for x, z, spread, n in ((30, 11, 1.6, 90), (30, -11, 1.8, 90), (-31, 11, 1.6, 70), (-31, -11, 1.8, 70), (52, 0, 2.6, 90), (-52, 0, 2.6, 90)):
        flecks(c, rng, n, None, MAPLE, (.05, .62), .85, near=(x, z, spread))
    scuffs(c, rng, 60, (26, -14, 34, 14), MAPLE, (.4, 2.4), (.05, .22), .7, 1.)
    scuffs(c, rng, 60, (-37, -14, -27, 14), MAPLE, (.4, 2.4), (.05, .22), .7, 1.)
    flecks(c, rng, 260, (-54, -14, 54, 14), MAPLE, (.03, .30), .8)
    scuffs(c, rng, 66, (-50, -13, 50, 13), (.36, .25, .17), (1, 9), (.04, .12), .4, .06)
    chewed(c, rng, 40, .55)
    slots(c)


def picture(width=512):
    """Both sides, grip above maple. The renderer shrinks it smoothly, so the fine lines fade instead of flickering."""
    high = round(width*WIDE/LONG)
    image = cairo.ImageSurface(cairo.FORMAT_RGB24, width, 2*high)
    for i, side in enumerate((grip, maple)):
        c = cairo.Context(image)
        c.rectangle(0, i*high, width, high)
        c.clip()
        c.translate(width/2, (i+.5)*high)
        c.scale(width/LONG, high/WIDE)
        side(c)
    image.flush()
    return image
