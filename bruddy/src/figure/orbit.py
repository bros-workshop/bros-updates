"""Little Bro's pocket space station, in the local coordinates of furnish.layer."""
from math import pi, sin

from . import furnish as f


def drift(c, t, v, dress):
    """Little Bro's own color against the dark porthole or a bright desktop."""
    from . import conjure
    x, y, light = dress["light_at"]
    color = conjure.dye(dress["head"], .26)
    conjure.glow(c, x, y, 14, conjure.INK, light)
    conjure.star(c, x, y, 8+.6*sin(t*.65), color, light, .2*sin(t*.25))


def rug(c, accent, slide):
    c.save()
    c.scale(.12+.88*slide, 1)
    # A saucer with a recessed landing circle and running lights.
    f.oval(c, 0, 8, 60, 8, "324473", 1.1)
    f.oval(c, 0, 10, 68, 8.6, f.shade(1, 11, "205ed3", "75ffff", "172554"), 1.25)
    f.oval(c, 0, 12, 66, 7.5, "adfaff", .9)
    f.oval(c, 0, 12, 59, 6.4, "172042")
    f.oval(c, 0, 12, 40, 5.6, accent)
    f.oval(c, 0, 12, 33, 4, "253562")
    for side in (-1, 1):
        for x in (44, 51):
            f.shape(c, [(side*x, 15), (side*(x+4), 12), (side*x, 9),
                        (side*(x+4), 9), (side*(x+8), 12), (side*(x+4), 15)], "ffbe30")
        for x, y in ((16, 3), (36, 4.2), (53, 6.1)):
            f.oval(c, side*x, y, 4, 1.45, "edffff", .7)
    c.restore()


def table(c, slide):
    # The pedestal fans open as it lands.
    f.oval(c, 0, 9, 5+8*slide, 2.6, "7897d3", 1.3)
    f.block(c, -4, 9, 8, 10, 2, "67ecff", 1)
    f.shape(c, [(-17, 23), (-12, 14), (12, 14), (17, 23)],
            f.shade(14, 23, "344578", "101437"), 1.45)
    for x, color in ((-9, "ff4951"), (-4, "ffbc32"), (1, "4cfff2")):
        f.oval(c, x, 18.3, 1.8, 1.8, color)
    f.block(c, 5, 17, 6, 2.5, 1, "96dafa")
    f.block(c, -18, 21.5, 36, 4, 2, f.shade(21, 25, "678de1", "ffffff"), 1.15)


def lunch(c, t):
    # One chocolate chip moon. The bite turns it into a crescent.
    f.oval(c, -5, 27, 11.8, 2, "8fafff", 1)
    c.save()
    c.translate(*f.burger_at(t))
    if t >= 21:
        c.move_to(-12, -4)
        c.curve_to(-8, -6, -4, -6, -3, -3)
        c.curve_to(1, -4, 3, -1, 2, 2)
        c.curve_to(6, 4, 5, 7, 3, 8)
        c.line_to(4, 12)
        c.line_to(12, 12)
        c.line_to(12, -12)
        c.line_to(-12, -12)
        c.close_path()
        c.clip()
    f.oval(c, 0, 0, 10, 10, "af4620", 1.1)
    f.oval(c, .4, 1, 9.3, 9, f.shade(-8, 9, "ff8423", "ffcc45", "fff5a2"))
    for x, y, r in ((-5, 4, 2), (1, 6, 1.5), (-2, 0, 1.6), (6, 2, 1.8),
                    (4, -4, 1.3), (-3, -6.5, 1.2)):
        f.oval(c, x, y, r, r, "702636")
    c.restore()
    if 21 <= t <= 24:
        fall = (t-21)/3
        f.oval(c, -24+6*fall, 42-24*fall**2, 1.4, 1, "ffbd41", .5)
        f.oval(c, -26+3*fall, 40-29*fall**2, 1, 1, "ffdc75", .4)
    # A rocket flask with a bent straw and two red fins.
    f.shape(c, [(10, 40), (10, 46), (15, 49), (16, 47), (12, 45), (12, 40)], "7bffed", .8)
    f.shape(c, [(4, 26), (5, 32), (11, 38), (17, 32), (18, 26), (11, 29)], "ff383e", 1)
    f.block(c, 6.5, 28, 9, 14, 4, "fcfbdf", 1)
    f.shape(c, [(6, 39), (11, 45), (16, 39)], "ff4925", .85)
    f.oval(c, 11, 35, 2.4, 2.4, "1ceeff", .9)


def chair(c, pat):
    # A bucket seat with swept wings and a squishy orange flight cushion.
    f.oval(c, 0, 6, 13, 3, "7cb6e6", 1.1)
    f.block(c, -6, 6, 12, 9, 2, "27345e", 1)
    f.shape(c, [(-13, 9), (-20, 34), (-14, 39), (-9, 46), (9, 46),
                (14, 39), (20, 34), (13, 9)], f.shade(9, 46, "4867a9", "e2feff"), 1.35)
    f.block(c, -13, 14, 26, 29, 6, "30224e", 1)
    c.save()
    c.translate(-3, 26-2*pat)
    c.scale(1+.1*pat, 1-.25*pat)
    f.block(c, -10, -8, 20, 18, 6, f.shade(-8, 10, "bf1947", "ff6028", "ffce53"), 1)
    f.shape(c, [(-5, -2), (0, 5), (5, -2), (0, 0)], "fff7bb")
    c.restore()
    f.block(c, -15, 9, 30, 10, 5, f.shade(9, 19, "b21a52", "ff8524"), 1.3)
    for side in (-1, 1):
        c.save()
        c.scale(side, 1)
        f.shape(c, [(11, 10), (12, 27), (20, 31), (18, 13)],
                f.shade(10, 31, "394d99", "abf5ff", "ffffff"), 1.2)
        f.oval(c, 15.7, 20, 2.1, 3.1, "15fff8", 1)
        c.restore()


def lamp(c, t):
    # The pull switch powers a little radar scope.
    f.block(c, 9, 24, 5, 37, 2, "799ad3", 1.1)
    pull = 49-6*f.pulse(t, 24, .9)
    f.block(c, -6.5, pull, 2, 56-pull, 1, "9ceeff", .7)
    f.oval(c, -5.5, pull, 2.7, 2.7, "ff5033", .9)
    f.block(c, -12, 51, 29, 20, 6, f.shade(51, 71, "465ea2", "dbfaff"), 1.5)
    on = t >= 24
    f.block(c, -10, 53, 21, 16, 5, "043e50" if on else "1b2344", 1)
    for y in (58, 64):
        f.oval(c, 14, y, 1.6, 1.6, "ffb72e" if on else "495580", .45)
    if on:
        f.oval(c, 0, 61, 6.5, 6.5, "20ffd4")
        f.oval(c, 0, 61, 5.3, 5.3, "016260")
        c.move_to(0, 61)
        c.arc(0, 61, 6, .45, 1.45)
        f.fill(c, "72ffb9")
        f.oval(c, -3, 59, 1.4, 1.4, "fffeb0")


def window(c):
    # A pressure hatch. Its bottom latch gives him a handle to straighten.
    f.block(c, -11, -5, 22, 9, 3, "6c84ca", 1.2)
    f.block(c, -8, -3, 16, 4, 2, "ff7129", .8)
    c.save()
    c.translate(0, 21)
    f.oval(c, 0, 0, 20.5, 20.5, f.shade(-20, 20, "526ec0", "99deff", "f2ffff"), 1.45)
    for x in (-13, 13):
        for y in (-13, 13):
            f.oval(c, x, y, 1.25, 1.25, "233360")
    f.oval(c, 0, 0, 16.7, 16.7, "39eeff", 1)
    f.oval(c, 0, 0, 15.5, 15.5, f.shade(-15, 15, "6714bc", "200e61", "090f31"))
    for x, y, r in ((-9, 8, 1.45), (4, 11, .9), (10, -7, 1.1), (-3, -12, .8)):
        f.oval(c, x, y, r, r, "dcffff")
    # The far arc disappears behind the globe. The near arc casts a shadow.
    c.rotate(.44)
    f.oval(c, 0, 0, 14.6, 4.6, "ffda69")
    f.oval(c, 0, 0, 11.8, 2.4, "201051")
    f.oval(c, 0, 0, 8.6, 8.6, f.shade(-9, 9, "b01460", "ff4831", "ffad27", "ffef88"))
    c.move_to(-14.6, 0)
    c.curve_to(-13, -7, 13, -7, 14.6, 0)
    c.curve_to(11, -4, -11, -4, -14.6, 0)
    f.fill(c, "a82a57")
    c.move_to(-14.6, 0)
    c.curve_to(-13, -6, 13, -6, 14.6, 0)
    c.curve_to(10, -2, -10, -2, -14.6, 0)
    f.fill(c, "fff9aa")
    c.restore()
