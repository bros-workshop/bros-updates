"""What comes out of a trick: cards, silks, lines of light, and each Deck's own particles.

Drawn over his finished frame in his own units, y up, and only while a trick is showing them.
"""
from math import atan2, cos, hypot, pi, sin, sqrt
from random import Random

import cairo

from .motion import ease, mix

INK = .11, .034, .21
# Each head's two colors, as its rim has them.
DYE = {"fire": ((.04, .94, 1), (1, .25, .94)), "aurora": ((.10, 1, .74), (.60, .42, 1)),
       "ring": ((1, .72, .20), (.45, .80, 1)), "hellfire": ((1, .30, .03), (1, .80, .18)),
       "hackerman": ((0, .85, .20), (.62, 1, .70)), "vaporwave": ((1, .32, .66), (1, .74, .32)),
       "zalgo": ((0, .91, 1), (1, .09, .74)), "cats": ((1, .22, .52), (1, .66, .84)),
       "business": ((.74, .78, .86), (1, 1, 1)), "golden-era": ((1, .40, .45), (1, .78, .28)),
       "gamergirl": ((.92, .30, .56), (1, .72, .86)),
       "abracadabro": ((1, .42, .10), (.36, .52, 1)),
       "moonshine": ((1, .52, .10), (1, .86, .46))}


def dye(head, x):
    return mix(list(DYE.get(head, DYE["fire"])[0]), list(DYE.get(head, DYE["fire"])[1]), max(0., min(1., x)))


def paint(image, shows, v, dress, ox, oy, facing, scale):
    """Painters get a context that already stands where he does."""
    for behind in (True, False):
        for draw, t, under in shows:
            if under != behind:
                continue
            ctx = cairo.Context(image)
            ctx.translate(ox, oy)
            ctx.scale(facing*scale, -scale)
            ctx.set_line_cap(cairo.LINE_CAP_ROUND)
            ctx.set_line_join(cairo.LINE_JOIN_ROUND)
            ctx.push_group()
            draw(ctx, t, v, dress)
            fade(ctx, image.get_width(), image.get_height(), 7*scale)
            ctx.pop_group_to_source()
            if behind:
                ctx.set_operator(cairo.OPERATOR_DEST_OVER)
            ctx.paint()


def fade(ctx, w, h, soft):
    """Whatever flies off is gone before it reaches the edge of his tile. The floor may hide things, as floors do."""
    ctx.identity_matrix()
    ctx.set_operator(cairo.OPERATOR_DEST_OUT)
    for x, y, dx, dy in ((0, 0, soft, 0), (w, 0, -soft, 0), (0, 0, 0, soft)):
        edge = cairo.LinearGradient(x, y, x+dx, y+dy)
        edge.add_color_stop_rgba(0, 0, 0, 0, 1)
        edge.add_color_stop_rgba(.12, 0, 0, 0, 1)
        edge.add_color_stop_rgba(1, 0, 0, 0, 0)
        ctx.set_source(edge)
        ctx.rectangle(min(x, x+dx), y, abs(dx) or w, dy or h)
        ctx.fill()


def glow(ctx, x, y, r, color, a=1.):
    light = cairo.RadialGradient(x, y, 0, x, y, r)
    light.add_color_stop_rgba(0, *color, a)
    light.add_color_stop_rgba(.35, *color, .38*a)
    light.add_color_stop_rgba(1, *color, 0)
    ctx.set_source(light)
    ctx.arc(x, y, r, 0, 2*pi)
    ctx.fill()


def star(ctx, x, y, r, color, a=1., turn=0.):
    """The same four points as the light on his wand."""
    glow(ctx, x, y, 1.5*r, color, .55*a)
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(turn)
    for k in range(4):
        ctx.rotate(pi/2)
        ctx.line_to(r, 0)
        ctx.line_to(.21*r, .21*r)
    ctx.close_path()
    ctx.set_source_rgba(*mix(list(color), [1, 1, 1], .55), a)
    ctx.fill()
    ctx.restore()


# One of the Deck's own particles, with an age from 0 to 1. Its place comes from drift().

def heart(ctx, r):
    ctx.move_to(0, -r)
    ctx.curve_to(-1.7*r, .1*r, -.9*r, 1.25*r, 0, .45*r)
    ctx.curve_to(.9*r, 1.25*r, 1.7*r, .1*r, 0, -r)


def mote(ctx, head, seed, x, y, u, size=1.):
    rng = Random(seed)
    color = dye(head, rng.random())
    a = min(1., 9*u)*(1-ease((u-.62)/.38))
    spin = rng.uniform(-1, 1)
    r = size*rng.uniform(2.6, 4.)
    if a <= .01:
        return
    if head in ("fire", "ring"):
        star(ctx, x, y, r*(1.35-.6*u)*(.8+.3*sin(31*u+seed)), color, a, spin*.4)
        return
    ctx.save()
    ctx.translate(x, y)
    if head == "aurora":        # snow
        glow(ctx, 0, 0, 1.7*r, color, .4*a)
        ctx.rotate(spin*3*u)
        ctx.set_line_width(.9)
        ctx.set_source_rgba(.90, 1, 1, a)
        for _ in range(3):
            ctx.rotate(pi/3)
            ctx.move_to(-r, 0)
            ctx.line_to(r, 0)
        ctx.stroke()
    elif head == "hellfire":    # embers
        glow(ctx, 0, 0, 1.9*r, color, .8*a)
        ctx.set_source_rgba(1, .95, .62, a)
        ctx.arc(0, 0, .30*r*(1.2-u), 0, 2*pi)
        ctx.fill()
    elif head == "hackerman":   # one falling character, and where it was
        for k in range(3):
            ctx.set_source_rgba(*(mix(list(color), [1, 1, 1], .6) if not k else color), a*(1, .5, .22)[k])
            glyph = Random(seed*7+int(9*u)*(not k)+k)
            for i in range(6):
                if glyph.random() < .62:
                    ctx.rectangle((i % 2-1)*1.6, 5.4*k+(i//2-1.5)*1.6, 1.25, 1.25)
            ctx.fill()
    elif head == "vaporwave":   # shapes off a paper cup
        ctx.rotate(spin*4*u+seed)
        ctx.set_source_rgba(*color, a)
        if seed % 3 == 0:
            for k in range(3):
                ctx.line_to(r*cos(2.094*k), r*sin(2.094*k))
            ctx.close_path()
            ctx.fill()
        elif seed % 3 == 1:
            ctx.set_line_width(1.3)
            ctx.arc(0, 0, .72*r, 0, 2*pi)
            ctx.stroke()
        else:
            ctx.set_line_width(1.4)
            for k in range(4):
                ctx.line_to((k-1.5)*.7*r, (.4, -.4)[k % 2]*r)
            ctx.stroke()
    elif head == "zalgo":       # torn blocks, printed out of register
        jump = Random(seed*31+int(11*u))
        w, h = r*jump.uniform(.6, 1.9), jump.uniform(1.2, 2.6)
        dx = jump.uniform(-3, 3)
        for k, c in enumerate(DYE["zalgo"]):
            ctx.set_source_rgba(*c, .9*a)
            ctx.rectangle(dx-w/2+(k-.5)*1.7, -h/2, w, h)
            ctx.fill()
    elif head == "cats":
        glow(ctx, 0, 0, 1.6*r, color, .45*a)
        ctx.rotate(.3*sin(9*u+seed))
        heart(ctx, .9*r)
        ctx.set_source_rgba(*color, a)
        ctx.fill()
    elif head == "gamergirl":   # petals, turning over as they fall
        ctx.rotate(spin*2+5*u*spin)
        ctx.scale(1, .35+.65*abs(cos(7*u+seed)))
        ctx.move_to(-1.1*r, 0)
        ctx.curve_to(-.4*r, 1.1*r, .9*r, .8*r, 1.0*r, .12*r)
        ctx.line_to(.72*r, 0)
        ctx.line_to(1.0*r, -.12*r)
        ctx.curve_to(.9*r, -.8*r, -.4*r, -1.1*r, -1.1*r, 0)
        ctx.set_source_rgba(*color, a)
        ctx.fill()
    elif head == "moonshine":   # small moths of light, beating up out of the hat
        glow(ctx, 0, 0, 1.8*r, color, .5*a)
        ctx.rotate(.5*sin(4*u+seed))
        beat = .35+.65*abs(cos(17*u+seed))
        for side in (-1, 1):
            for x1, y1, x2, y2 in ((1.5, 1.5, 1.5, .1), (1.0, -.1, .7, -1.1)):
                ctx.move_to(0, 0)
                ctx.curve_to(.3*side*beat*r, y1*r, x1*side*beat*r, y1*r, x2*side*beat*r, y2*r*.6)
                ctx.close_path()
        ctx.set_source_rgba(*mix(list(color), [1, 1, .9], .35), a)
        ctx.fill()
    elif head == "business":    # paper planes, filed under miscellaneous
        ctx.rotate(.16*sin(5*u+seed))
        ctx.scale(1 if seed % 2 else -1, 1)
        for shade, tip in ((1., 1.2), (.70, -1.)):
            ctx.move_to(1.7*r, .1*r)
            ctx.line_to(-1.2*r, .9*r*max(0, tip)+.1*r)
            ctx.line_to(-.7*r, -.15*r)
            if tip < 0:
                ctx.line_to(-1.0*r, -.75*r)
            ctx.close_path()
            ctx.set_source_rgba(.95*shade, .96*shade, shade, a)
            ctx.fill()
    elif head == "abracadabro":   # the pointer's white stars, and now and then a heart or a spade
        if seed % 3:
            star(ctx, 0, 0, r*(1.4-.6*u)*(.8+.3*sin(31*u+seed)), mix(list(color), [1, 1, 1], .8), a, spin*.2)
        else:
            glow(ctx, 0, 0, 1.6*r, color, .4*a)
            ctx.rotate(.4*sin(7*u+seed))
            spade = seed % 2
            if spade:
                ctx.scale(1, -1)
            heart(ctx, .95*r)
            if spade:
                ctx.move_to(0, .1*r)
                ctx.line_to(.4*r, 1.25*r)
                ctx.line_to(-.4*r, 1.25*r)
                ctx.close_path()
            ctx.set_source_rgba(*color, a)
            ctx.fill()
    else:                       # golden-era: sequins
        ctx.rotate(spin*2)
        flip = abs(cos(13*u+seed))
        glow(ctx, 0, 0, 1.6*r, color, .35*a*flip)
        ctx.scale(1, .2+.8*flip)
        ctx.arc(0, 0, .66*r, 0, 2*pi)
        ctx.set_source_rgba(*mix(list(color), [1, 1, .9], .75*flip), a)
        ctx.fill()
    ctx.restore()


# How each Deck's particles travel: (pull up or down, sideways sway, how much of the push they keep)
FALL = {"fire": (-16, 3, .8), "ring": (-20, 2, .9), "aurora": (-17, 9, .6), "hellfire": (26, 6, .7),
        "hackerman": (-46, 0, .35), "vaporwave": (-24, 4, .9), "zalgo": (0, 0, 1.), "cats": (14, 6, .7),
        "business": (-9, 3, 1.5), "gamergirl": (-19, 10, .8), "golden-era": (-30, 5, .8), "abracadabro": (-9, 2, 1.),
        "moonshine": (15, 11, .6)}


def drift(head, seed, x, y, vx, vy, t):
    pull, sway, keep = FALL.get(head, FALL["fire"])
    if y < 12:
        pull = .5*abs(pull)      # off the floor, there is only up
    slow = (1-2.718**(-2.6*t))/2.6
    return x+keep*vx*slow+sway*sin(3.1*t+seed)*min(1., t), y+keep*vy*slow+pull*t*min(1., .5+t)*.8


def burst(head, seed, spots, count=14, push=52., life=1.7, size=1.):
    """Particles thrown out from the given spots."""
    rng = Random(seed)
    motes = []
    for n in range(count):
        x, y = spots[n % len(spots)]
        a = rng.uniform(0, 2*pi)
        p = push*rng.uniform(.35, 1.)
        motes.append((seed+n, x, y, p*cos(a), p*sin(a)+.25*push, rng.uniform(.7, 1.)*life))

    def draw(ctx, t, v, dress):
        for own, x, y, vx, vy, last in motes:
            if t < last:
                mote(ctx, head, own, *drift(head, own, x, y, vx, vy, t), t/last, size)
    return draw


# Cards

def box(ctx, w, h, r):
    for k, (x, y) in enumerate(((w, h), (-w, h), (-w, -h), (w, -h))):
        ctx.arc(x-r*(1 if x > 0 else -1), y-r*(1 if y > 0 else -1), r, k*pi/2, (k+1)*pi/2)
    ctx.close_path()


def card(ctx, head, x, y, turn, x_=0., flip=1., size=1., face=None, flat=1.):
    """flip runs from 1, its back, through 0, edge on, to -1, its face. flat below 1 lays it on the floor."""
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(1, flat)
    ctx.rotate(turn)
    ctx.scale(size*max(.08, abs(flip)), size)
    box(ctx, 5.3, 7.6, 1.5)
    ctx.set_source_rgb(*INK)
    ctx.fill()
    box(ctx, 4.6, 6.9, 1.1)
    ctx.set_source_rgb(1, .985, 1)
    ctx.fill()
    if flip > 0:
        box(ctx, 3.4, 5.7, .7)
        fill = cairo.LinearGradient(-3, -6, 3, 6)
        fill.add_color_stop_rgb(0, *dye(head, .1+x_))
        fill.add_color_stop_rgb(1, *dye(head, .75+x_))
        ctx.set_source(fill)
        ctx.fill()
        for r in (3.2,):
            ctx.move_to(0, r)
            ctx.line_to(.62*r, 0)
            ctx.line_to(0, -r)
            ctx.line_to(-.62*r, 0)
            ctx.close_path()
        ctx.set_source_rgba(1, 1, 1, .92)
        ctx.fill()
    elif face:
        face(ctx)
    else:
        heart(ctx, 2.6)
        ctx.set_source_rgb(*dye(head, .2))
        ctx.fill()
    ctx.restore()


def own_face(head, open_, look=0.):
    """The card he is on."""
    def draw(ctx):
        r = 3.7
        ctx.arc(0, 0, r+.7, 0, 2*pi)
        rim = cairo.LinearGradient(-r, -r, r, r)
        rim.add_color_stop_rgb(0, *dye(head, 0))
        rim.add_color_stop_rgb(1, *dye(head, 1))
        ctx.set_source(rim)
        ctx.fill()
        ctx.arc(0, 0, r, 0, 2*pi)
        ctx.set_source_rgb(.03, .015, .07)
        ctx.fill()
        ctx.set_source_rgb(1, 1, 1)
        for s in (-1, 1):
            ctx.save()
            ctx.translate(s*1.25+look, .2)
            ctx.scale(.62, .25+1.1*open_)
            ctx.arc(0, 0, 1, 0, 2*pi)
            ctx.restore()
            ctx.fill()
    return draw


# Lines of light

def trace(ctx, head, points, upto, width=1.7, a=1.):
    """The line his wand has drawn so far, brightest at the tip."""
    n = max(1, min(len(points)-1, int(upto*(len(points)-1)+.999)))
    last = upto*(len(points)-1)-(n-1)
    pts = points[:n]+[tuple(mix(list(points[n-1]), list(points[n]), max(0, min(1, last))))]
    for w, alpha in ((width*4.2, .20), (width*2.1, .42), (width, 1.)):
        for k in range(len(pts)-1):
            color = dye(head, k/(len(points)-1))
            if w == width:
                color = mix(color, [1, 1, 1], .62)
            ctx.set_source_rgba(*color, alpha*a)
            ctx.set_line_width(w)
            ctx.move_to(*pts[k])
            ctx.line_to(*pts[k+1])
            ctx.stroke()
    return pts[-1]


def puff(a, wide):
    """The edge of a cloud: the furthest of five round puffs that way, and a flat bottom."""
    c, s = cos(a), sin(a)
    far = 0.
    for x, y, r in ((0, 3.2, 8.6), (-7.4, .6, 7.6), (7.9, 1.2, 7.), (-13.2, -1.6, 5.4), (13.8, -1.4, 5.2)):
        along = c*x*wide+s*y
        inside = r*r-(x*wide)**2-y*y+along*along
        if inside > 0:
            far = max(far, along+sqrt(inside))
    return far*c, max(-6.5, far*s)


def loop(shape, n=40, wide=1.):
    """Points around one of the things he draws, from (0, 0), about 15 units each way."""
    points = []
    for k in range(n+1):
        u = k/n
        a = 2*pi*u
        if shape == "balloon":
            a -= pi/2
            x, y = 12.2*cos(a), 14.8*sin(a)
            x *= 1-.20*max(0, -sin(a))**2
        elif shape == "butterfly":
            r = 15*abs(sin(2*a))**.55*(1. if sin(a) > 0 else .72)
            x, y = r*cos(a)*1.05, r*sin(a)+1
        else:
            x, y = puff(a, wide)
        points.append((x, y))
    return points


def outline(ctx, points):
    ctx.move_to(*points[0])
    for point in points[1:]:
        ctx.line_to(*point)
    ctx.close_path()


def balloon(ctx, head, x, y, hand, squeeze=0.):
    """And the string down to his hand."""
    knot = x, y-16
    ctx.move_to(*knot)
    ctx.curve_to(knot[0]-3, knot[1]-9, hand[0]+4, hand[1]+10, *hand)
    ctx.set_line_width(2.2)
    ctx.set_source_rgba(*INK, .8)
    ctx.stroke_preserve()
    ctx.set_line_width(.9)
    ctx.set_source_rgb(1, .97, 1)
    ctx.stroke()
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(1+squeeze, 1-squeeze)
    glow(ctx, 0, 0, 24, dye(head, .5), .28)
    ctx.move_to(-2, -16.4)
    ctx.line_to(2, -16.4)
    ctx.line_to(0, -13)
    ctx.close_path()
    ctx.set_source_rgb(*dye(head, .15))
    ctx.fill()
    outline(ctx, loop("balloon"))
    ctx.set_source_rgb(*INK)
    ctx.set_line_width(1.5)
    ctx.stroke_preserve()
    skin = cairo.RadialGradient(-4, 5, 1, 0, 0, 17)
    skin.add_color_stop_rgb(0, *mix(dye(head, .9), [1, 1, 1], .45))
    skin.add_color_stop_rgb(.45, *dye(head, .7))
    skin.add_color_stop_rgb(1, *mix(dye(head, .1), list(INK), .18))
    ctx.set_source(skin)
    ctx.fill()
    ctx.save()
    ctx.translate(-4.6, 6.4)
    ctx.rotate(.6)
    ctx.scale(1.5, 3.1)
    ctx.arc(0, 0, 1, 0, 2*pi)
    ctx.restore()
    ctx.set_source_rgba(1, 1, 1, .85)
    ctx.fill()
    ctx.restore()


def butterfly(ctx, head, x, y, beat, size=1., tilt=0.):
    """beat: 1 with its wings flat open, 0 with them shut."""
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(tilt)
    ctx.scale(size, size)
    glow(ctx, 0, 0, 17, dye(head, .5), .35)
    for s in (-1, 1):
        ctx.save()
        ctx.scale(s*(.22+.78*beat), 1)
        for lower in (0, 1):
            ctx.move_to(0, 0)
            if lower:
                ctx.curve_to(6, -1, 12, -4, 9, -10)
                ctx.curve_to(6, -14, 1, -8, 0, -1)
            else:
                ctx.curve_to(4, 9, 11, 16, 15, 13)
                ctx.curve_to(18, 8, 11, 0, 0, 0)
            ctx.set_source_rgb(*INK)
            ctx.set_line_width(1.7)
            ctx.stroke_preserve()
            wing = cairo.LinearGradient(0, 0, 13, 12 if not lower else -12)
            wing.add_color_stop_rgb(0, *mix(dye(head, .1), [1, 1, 1], .30))
            wing.add_color_stop_rgb(1, *dye(head, .95 if not lower else .25))
            ctx.set_source(wing)
            ctx.fill()
        ctx.arc(10.6, 9.6, 1.9, 0, 2*pi)
        ctx.set_source_rgba(1, 1, 1, .85)
        ctx.fill()
        ctx.restore()
    ctx.set_source_rgb(*INK)
    ctx.set_line_width(2.4)
    ctx.move_to(0, 5)
    ctx.line_to(0, -7)
    ctx.stroke()
    ctx.set_line_width(.9)
    for s in (-1, 1):
        ctx.move_to(0, 5)
        ctx.curve_to(s, 9, s*3, 11, s*4, 11)
        ctx.stroke()
    ctx.restore()


def cloud(ctx, head, x, y, a=1., dark=0., size=1., wide=1.):
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(size, size)
    outline(ctx, loop("cloud", 160, wide))
    ctx.set_source_rgba(*INK, a)
    ctx.set_line_width(1.6)
    ctx.stroke_preserve()
    body = cairo.LinearGradient(0, 11, 0, -8)
    top = mix([1, 1, 1], [.62, .60, .74], dark)
    body.add_color_stop_rgba(0, *top, a)
    body.add_color_stop_rgba(1, *mix(dye(head, .3), [.34, .30, .50], .35+.5*dark), a)
    ctx.set_source(body)
    ctx.fill()
    ctx.restore()


def rain(ctx, head, x, y, floor, t, strength=1., brim=None):
    """Straight down, on him alone. It is water, whatever the Deck, and it splashes off his brim."""
    for n in range(int(22*strength)):
        rng = Random(n*17)
        u = (t*rng.uniform(1.5, 1.9)+n/22) % 1
        at = x+(n % 5-2)*11.5+rng.uniform(-2, 2)
        stop = brim if brim and n % 5 in (1, 2, 3) else floor
        top = y-8-(y-8-stop)*u*u
        if u < .86:
            for wide, color in ((3.6, (*INK, .55)), (2.1, (.70, .92, 1, .95))):
                ctx.set_line_width(wide)
                ctx.set_source_rgba(*color)
                ctx.move_to(at, top)
                ctx.line_to(at, max(stop, top-6))
                ctx.stroke()
        else:
            f = (u-.86)/.14
            for s in (-1, 1):
                ctx.arc(at+s*7*f, stop+5*sin(pi*f), 1.5*(1-.6*f), 0, 2*pi)
                ctx.set_source_rgba(.70, .92, 1, 1-.5*f)
                ctx.fill()


# Silks

SILK = (1, .26, .40), (1, .80, .20), (.28, .72, 1), (.66, .36, 1), (.20, .88, .56)


def silks(ctx, head, points, t=0., width=8.):
    """A string of them in every color he owns, tied corner to corner. What is left of each square hangs and swings."""
    for k in range(len(points)-1):
        (x, y), (xx, yy) = points[k], points[k+1]
        long = max(.01, hypot(xx-x, yy-y))
        nx, ny = -(yy-y)/long, (xx-x)/long
        if ny > 0 or (abs(ny) < .3 and nx < 0):
            nx, ny = -nx, -ny
        mx, my = mix(x, xx, .5), mix(y, yy, .5)
        swing = 2.2*sin(6*t+1.3*k)
        low = mx+1.55*width*nx+swing, max(min(my-1.5, 2.), my+1.55*width*ny-1.5)     # the floor stops it
        top = mx-.42*width*nx, my-.42*width*ny
        ctx.move_to(x, y)
        ctx.curve_to(mix(x, top[0], .6), mix(y, top[1], .9), mix(xx, top[0], .6), mix(yy, top[1], .9), xx, yy)
        ctx.curve_to(mix(xx, low[0], .25), mix(yy, low[1], .55), mix(xx, low[0], .75), mix(yy, low[1], .80), *low)
        ctx.curve_to(mix(x, low[0], .75), mix(y, low[1], .80), mix(x, low[0], .25), mix(y, low[1], .55), x, y)
        ctx.set_source_rgb(*INK)
        ctx.set_line_width(1.6)
        ctx.stroke_preserve()
        color = list(SILK[k % len(SILK)])
        fold = cairo.LinearGradient(*top, *low)
        fold.add_color_stop_rgb(0, *mix(color, [1, 1, 1], .45))
        fold.add_color_stop_rgb(.35, *color)
        fold.add_color_stop_rgb(1, *mix(color, list(INK), .32))
        ctx.set_source(fold)
        ctx.fill()
        # One crease, from the knot to the corner that hangs.
        ctx.move_to(mix(x, xx, .35), mix(y, yy, .35))
        ctx.curve_to(mix(mx, low[0], .4), mix(my, low[1], .4), mix(mx, low[0], .6), mix(my, low[1], .6), mix(mx, low[0], .8), mix(my, low[1], .8))
        ctx.set_source_rgba(*mix(color, list(INK), .45), .6)
        ctx.set_line_width(.9)
        ctx.stroke()
    for x, y in points[1:-1]:
        if y < 24:
            break       # the heap on the floor has no loose ends
        ctx.arc(x, y, 1.7, 0, 2*pi)
        ctx.set_source_rgb(*INK)
        ctx.fill()


# A hand of his that is somewhere else

def spare_hand(ctx, head, x, y, tip, open_=1.):
    """Out of a hole in the air at x, y, as far as tip. Inside, it is the same dark as the inside of his hat."""
    if open_ <= .02:
        return
    ctx.save()
    ctx.translate(x, y)

    def hole(r):
        ctx.save()
        ctx.scale(.56, 1)
        ctx.arc(0, 0, r*open_, 0, 2*pi)
        ctx.restore()
    glow(ctx, 0, 0, 25*open_, dye(head, .5), .60*open_)
    hole(14)
    deep = cairo.RadialGradient(0, 0, 2, 0, 0, 14)
    deep.add_color_stop_rgb(0, *INK)
    deep.add_color_stop_rgb(1, *mix(dye(head, .2), list(INK), .45))
    ctx.set_source(deep)
    ctx.fill()
    for r, w, color, a in ((14.6, 5.6, dye(head, .9), .35), (14, 3.8, INK, 1.), (14, 2.2, mix(dye(head, .9), [1, 1, 1], .45), 1.)):
        hole(r)
        ctx.set_source_rgba(*color, a)
        ctx.set_line_width(w*min(1., 1.5*open_))
        ctx.stroke()
    way = tip[0]-x, tip[1]-y
    far = hypot(*way)
    if far > 1.5:
        # A forearm from further in, wide and dark at the back, with his own round hand at this end.
        ctx.rotate(atan2(way[1], way[0]))
        for grow in (1., 0):
            shade = cairo.LinearGradient(0, 0, 12, 0)
            shade.add_color_stop_rgb(0, *INK)
            shade.add_color_stop_rgb(.55, *mix([.80, .72, .95], dye(head, .5), .35))
            shade.add_color_stop_rgb(1, 1, .99, 1)
            ctx.set_source_rgb(*INK) if grow else ctx.set_source(shade)
            ctx.move_to(-1, 5.6+grow)
            ctx.curve_to(.4*far, 4.3+grow, .7*far, 3.3+grow, far, 3.4+grow)
            ctx.line_to(far, -3.4-grow)
            ctx.curve_to(.7*far, -3.3-grow, .4*far, -4.3-grow, -1, -5.6-grow)
            ctx.close_path()
            ctx.fill()
            ctx.save()
            ctx.translate(far+1.5, 0)
            ctx.scale(1.12, 1)
            ctx.arc(0, 0, 6.2+grow, 0, 2*pi)
            ctx.restore()
            ctx.fill()
    ctx.restore()
