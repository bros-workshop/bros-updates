"""His magic act, for whenever the hat is on.

He works hard at the parts that are only sleight of hand. The real magic he does without looking.
"""
from math import cos, exp, pi, sin
from random import Random

from . import conjure, limber
from .acts import Act, mirrored, reach, stand
from .conjure import dye
from .limber import get_up, shake
from .magic import bow as take_bow
from .motion import ease, mix
from .stretch import key

SLEEVE = {"length": 0.}
CROWN = 3.62                # upside down, turned a little so the opening shows
UP, OUT, ACROSS = (.30, .94, .10), (.86, .50, .10), (-.75, .60, .20)


def body(at=0., head=None, look=(.17, .03, 0.), eyes=1., happy=0., lean=0., low=0., left=None, right=None, feet=None,
         bend=(0., 0.)):
    """A standing pose from where his head, hands and feet are. low bends his knees."""
    v = stand()
    v[12:15] = at-.3*lean, 28.5-low, 0
    v[16:19] = at+.8+lean, 48.5-low, 0
    v[4:6] = head or (at+.8+1.5*lean, 74.4-low)
    v[8:12] = [*look, eyes]
    v[72] = happy
    for j, s in enumerate((-1, 1)):
        i = 24+20*j
        x = feet[j] if feet else at+s*10.4
        v[i:i+3] = v[12]+s*5.2, v[13], v[i+2]
        v[i+8] = x
        v[i+4:i+6] = mix(v[12]+s*7.6, x, .5)+s*.25*low, 16.4-.35*low
        hand = (left, right)[j] or (at+s*18.4+.4+lean, 24.5-.7*low, -s*7)
        reach(v, j, hand, bend[j])
    return v


def begin(run):
    """On his feet, and the wand slides out of his sleeve."""
    held = run.held and list(run.held)
    seat = SLEEVE if run.home and run.home[13] < 26 else {}
    act = Act(held or stand(), before=seat)
    act.seat = seat
    act.low, act.home = run.low, run.home
    if act.low:
        act.to(key("crouch"), .42, .06, SLEEVE)
        act.to(stand(), .5, .05, SLEEVE)
    elif held:
        act.to(stand(), .3, .03)
    s = run.rng.choice((0, 1, 2))
    if s == 0:          # a turn of the wand
        up = body(right=(31, 56, 11), look=(.40, .02, .10))
        act.to(up, .32, 0, {"wand": UP, "light": .9})
        for way in ((.90, -.35, .2), (-.35, -.90, .2), (-.75, .60, .2), UP):
            act.to(up, .085, 0, {"wand": way, "light": 1.})
        act.to(up, .05, .15, {"wand": UP, "light": 1.2})
    elif s == 1:        # a bow first
        v = stand()
        dress = take_bow(v)
        act.to(v, .45, .35, dress, wind=.05)
        act.to(stand(), .35, .05)
    else:               # up on his toes, to be sure he has your attention
        for n in range(2):
            v = body(low=-2.4, right=(29, 52, 11), look=(0, 0, .05), eyes=1.15)
            act.to(v, .16, .03, {"wand": UP, "light": .8+.3*n})
            act.to(body(low=1., right=(29, 50, 11), look=(0, 0, 0)), .14, .05, {"wand": UP})
    return act


def end(act, run, happy=True):
    """Back to work, with or without applause."""
    if happy:
        kind = run.rng.choice((0, 1, 2))
        if kind == 0:
            v = stand()
            dress = take_bow(v)
            act.to(v, .5, .6, dress, wind=.05, spring=.04)
        elif kind == 1:     # both hands out: nothing to it
            act.to(body(left=(-31, 47, 9), right=(31, 47, 9), happy=1, low=1, look=(.05, -.05, .04)), .36, .65,
                   {"wand": OUT, "light": .9}, spring=.08)
        else:               # the hat takes the bow for him
            at = act.to(body(look=(0, -.05, -.1), happy=1, right=(29, 50, 11)), .3, .75, {"wand": UP, "light": .8})
            act.prop(at, .7, lambda d, u, v: d.update(lift=11*sin(pi*u)**.7, tip=(-.11+.35*sin(2*pi*u), .02+.22*sin(pi*u))))
    act.blink(act.length+.1)
    if act.low:
        act.to(stand(), .36, .05, SLEEVE)
        act.to(key("crouch"), .42, .05, SLEEVE)
        act.to(act.home, .5, .05, SLEEVE)
    else:
        act.to(act.home or stand(), .42, .25, act.seat)
    return act


def tap(act, at, x, y):
    """The small light where his wand touches something."""
    def draw(ctx, t, v, dress):
        u = t/.34
        conjure.star(ctx, x, y, 9*(1-u)+3, dye(act.head, .7), 1-u, u)
    act.show(at, .34, draw)


# The hat on its own

def worn(v):
    """Where the hat sits on him, for it to leave from and land on."""
    side = 1.12*v[9]-.11
    return v[4]-15.6*sin(side), v[5]+15.4*cos(side), 0.


def fly(act, at, length, there, height=26., turns=0, hold=(0., CROWN), back=False):
    """Off his head and over to there, or back again. It turns over on the way."""
    def change(d, u, v):
        f = u
        head = worn(v)
        a, b = (there, head) if back else (head, there)
        own = 1.12*v[9]-.11, .26-.85*v[10]
        first, last = (hold, own) if back else (own, hold)
        x, y, z = mix(list(a), list(b), f)
        spin = 2*pi*turns*(-1 if back else 1)*ease(f)
        d.update(off=(x, y+4*height*f*(1-f), z+10*sin(pi*f), 1.),
                 hold=(mix(first[0], last[0], f), mix(first[1], last[1], ease(f))+spin))
    act.prop(at, length, change)
    if back:
        stay(act, at+length)


def stay(act, at, **more):
    """On his head, whatever the pose before it said."""
    act.prop(at, .4, lambda d, u, v: d.update(off=(0., 0., 0., 0.), **more))


def there(place, hold=(0., CROWN), **more):
    return {"off": (*place, 1.), "hold": hold, **more}


def catch(act, at, place, hold=(0., CROWN), size=2.5):
    """Whatever it lands on gives a little."""
    act.prop(at, .4, lambda d, u, v: d.update(
        off=(place[0], place[1]-size*exp(-4*u)*sin(3*pi*u+.4), place[2], 1.), hold=hold))


# Cards

def astray(rng, count):
    """Where each card ends up when nobody catches it: how far along, after how long, and at what angle."""
    return [(rng.uniform(-56, 56), rng.uniform(.6, 1.1), rng.uniform(-1, 1)) for _ in range(count)]


def spring(head, a, b, high, length, count=15, seed=0, miss=False):
    """A pack going from hand to hand, one card after another."""
    rng = Random(seed)
    lost = astray(rng, count)

    def draw(ctx, t, v, dress):
        go = .42*length
        for n in range(count-1, -1, -1):
            u, flat = (t-n*(length-go)/(count-1))/go, 1.
            if u < 0:
                x, y, turn = *a, -.3
                if n % 4:
                    continue
            elif u < 1 or not miss:
                u = min(1., u)
                x, y = mix(a[0], b[0], u), mix(a[1], b[1], u)+4*high*u*(1-u)
                turn = (1 if b[0] < a[0] else -1)*(.5+2.3*u)
                if u == 1. and n % 4 and n != count-1:
                    continue
            else:           # past his hand, and down wherever it likes
                over, last, sway = lost[n]
                w = (u-1)*go
                down = (20+(400+380*last*(b[1]-3))**.5)/(190*last)     # when it meets the floor
                w = min(w, down)
                x = over+(b[0]-over)*(1-w/down)**2+4*sin(5*w+n)*(1-w/down)
                y = max(3., b[1]+20*w-95*w*w*last)
                turn = 1.4*sway-3*(down-w)*sway
                flat = 1-.55*ease((w-down+.12)/.12)
            conjure.card(ctx, head, x, y, turn, x_=.03*n, flip=1. if not (0 < u < 1) else cos(9*u+n*.4) or .1, flat=flat)
    return draw


def cards(act, run):
    head = run.deck
    right, left = (28, 45, 13), (-28, 45, 13)
    # One out of nowhere, and then it is a fan.
    v = body(right=(34, 50, 14), left=(-20, 40, 10), look=(.46, -.05, .02))
    at = act.to(v, .34, .95, SLEEVE, wind=.05)
    count = run.rng.choice((5, 6, 7))
    tap(act, at-.08, 35, 56)

    def fan(ctx, t, v, dress):
        x, y = v[63], v[59]
        f = ease((t-.24)/.26)*(1-ease((t-.86)/.16))
        for n in range(count):
            a = (count-1-2*n)*.20*f-.08
            up = 11+1.6*f
            conjure.card(ctx, head, x-up*sin(a), y+up*cos(a), a, x_=.08*n, size=min(1., t/.10))
    act.show(at-.02, 1.05, fan)
    ready = body(right=right, left=left, look=(.42, 0, 0), low=1.)
    at = act.to(ready, .22, 1.05, SLEEVE)
    act.show(at, 1.27, spring(head, right[:2], left[:2], 15, 1.0, seed=run.turn))
    act.add(at+.1, 1., lambda v, u: v.__setitem__(8, mix(.42, -.42, ease(u*1.2))))
    kind = run.turn//5 % 3
    look = body(right=right, left=left, look=(-.42, 0, 0), low=1.)
    act.to(look, .06, .1, SLEEVE)
    over = body(right=(33, 49, 13), left=(-33, 49, 13), look=(0, 0, .22), low=-1)
    at = act.to(over, .12, 1.25 if kind != 2 else 1.0, SLEEVE)
    began = at
    act.show(at, 1.3 if kind != 2 else 9., spring(head, (-33, 49), (33, 49), 76, 1.25, 17, run.turn, miss=kind == 2))
    if kind != 2:
        act.show(at+1.3, .25, lambda ctx, t, v, d: conjure.card(ctx, head, v[63]+1, v[59]+4, -.1))
    act.add(at+.1, 1.1, lambda v, u: v.__setitem__(8, mix(-.35, .4, ease(u))))
    if kind == 0:
        # The whole pack, up, and it is not a pack any more.
        act.to(body(right=(23, 38, 14), low=5, look=(.2, 0, .0)), .22, .04, SLEEVE)
        at = act.to(body(right=(21, 71, 10), left=(-29, 60, 8), low=-1.5, look=(.10, .05, .24), happy=0), .16, 1.5, SLEEVE)
        n = 9
        rng = Random(run.turn+4)
        paths = [(rng.uniform(-46, 40), rng.uniform(26, 48), rng.uniform(-5, 5)) for _ in range(n)]

        def scatter(ctx, t, v, dress):
            for k, (x, y, spin) in enumerate(paths):
                u = t/(.42+.02*k)
                if u < 1:
                    f = 1-(1-u)**2
                    conjure.card(ctx, head, 21+(x-21)*f, 72+y*f, spin*f, x_=.05*k, flip=cos(8*u+k) or .1)
        act.show(at-.05, .7, scatter)
        spots = [(x, 72+y) for x, y, _ in paths]
        act.show(at+.40, 2.4, conjure.burst(head, run.turn*13+5, spots, 30, 34, 2.3))
        act.add(at+.5, 1.1, lambda v, u: v.__setitem__(72, float(u < .97)))
        return True
    if kind == 1:
        # One card for you. It's him, and he is home.
        v = body(right=(31, 54, 16), left=(-19, 38, 10), look=(.02, 0, .02))
        at = act.to(v, .34, 2.3, SLEEVE)

        def shown(ctx, t, v, dress):
            grow = ease(t/.3)
            flip = cos(pi*ease((t-.5)/.26))
            open_ = 1.
            for wink in (1.25, 1.62):
                open_ *= 1-exp(-((t-wink)/.055)**2)
            look = .8*(ease((t-.95)/.12)-ease((t-1.45)/.12))
            conjure.card(ctx, head, v[63]+1, v[59]+9, .10*sin(3*t), flip=flip, size=1+1.05*grow,
                         face=conjure.own_face(head, open_, -look))
        act.show(at-.3, 2.75, shown)
        act.look(at+.62, 1.5, yaw=.42, gaze=.06, roll=-.10)
        act.add(at+1.15, .5, lambda v, u: v.__setitem__(11, 1.35))
        act.blink(at+1.75)
        # He keeps that one under his hat.
        up = body(right=(20, 71, 14), look=(.1, -.14, .05), happy=0)
        at2 = act.to(up, .3, .45, SLEEVE)
        act.prop(at2-.1, .5, lambda d, u, v: d.update(lift=6*sin(pi*u)))
        act.show(at2-.18, .4, lambda ctx, t, v, dress: conjure.card(
            ctx, head, mix(v[63], 9, ease(t/.32)), mix(v[59]+8, 92, ease(t/.32)), .5*t, flip=-1, size=1.85*(1-.7*ease(t/.36)),
            face=conjure.own_face(head, 0)))
        act.to(body(look=(.05, 0, .02), happy=1), .3, .3, SLEEVE)
        return True
    # He was looking up, so most of them landed on the floor and one of them landed on him.
    act.to(body(right=(28, 50, 13), left=(-28, 50, 13), look=(0, 0, .1), eyes=1.3), .12, .55, SLEEVE)
    at = act.length

    def stuck(ctx, t, v, dress):
        u = ease((t-.95)/.16)
        fall = ease(t/.13)
        x = mix(mix(v[4]+14, v[4]+1.5, fall), v[63]+1, u)
        y = mix(mix(v[5]+44, v[5]+1, fall), v[59]+8, u)
        conjure.card(ctx, head, x, y, mix(.16, -.1, u), size=1.75, flip=1.)
    act.show(at-.1, 1.95, stuck)
    act.squash(at+.02, 2.)
    act.to(body(right=(29, 47, 13), left=(-29, 47, 13), look=(.02, .06, .04), low=0), .1, .4, SLEEVE)
    at = act.to(body(right=(16, 66, 18), left=(-20, 26, 6), look=(.02, 0, .04)), .28, .08, SLEEVE)
    act.to(body(right=(28, 52, 14), look=(.40, .05, -.05)), .24, .62, SLEEVE)
    act.to(body(right=(31, 45, 10), left=(-31, 45, 10), look=(.0, -.08, .02), happy=1, low=1.5), .3, .6, SLEEVE, spring=.08)
    # A stamp of one foot, and there is nothing to tidy up.
    act.to(body(right=(24, 34, 8), left=(-24, 34, 8), look=(.1, 0, -.12), low=3), .16, .30, SLEEVE)
    act.shows = [(a, act.length-.26-a if a == began else b, c, d) for a, b, c, d in act.shows]
    act.squash(act.length-.28, 3.)
    lost = astray(Random(run.turn), 17)
    act.show(act.length-.28, 2., conjure.burst(head, run.turn*11, [(x, 4) for x, _, _ in lost], 26, 44, 1.6))
    return False


# A line of light that turns into the thing it drew

def draws(act, run):
    head = run.deck
    shape = ("balloon", "butterfly", "cloud")[run.turn//5 % 3]
    mid = (41., 75.) if shape != "cloud" else (38., 80.)
    size = {"balloon": .8, "butterfly": .9, "cloud": .9}[shape]
    points = [(mid[0]+size*x, mid[1]+size*y) for x, y in conjure.loop(shape, 48)]
    first = points[0]
    start = body(at=-6, right=(21, 52, 14), look=(.46, -.02, .02), left=(-27, 32, 4))
    act.to(start, .4, .08, {"wand": (first[0]-21, first[1]-52, 4), "light": 1.3})
    at, long = act.length, 1.5
    act.to(start, .02, long, {"light": 1.3})

    def along(t):
        return ease(t/long)

    def follow(v, u):
        n = along(u*long)*(len(points)-1)
        k = min(len(points)-2, int(n))
        x, y = mix(list(points[k]), list(points[k+1]), n-k)
        hand = 21+.5*(x-mid[0]), 58+.5*(y-mid[1])
        f = ease(u*12)*(1-ease((u-.94)/.06))
        old = v[:]
        reach(v, 1, (*hand, 14))
        v[44:64] = mix(old[44:64], v[44:64], f)
        v[8] = mix(v[8], .30+.006*(x-mid[0]), f)
        v[10] = mix(v[10], .05+.010*(y-mid[1]), f)
        v[4] += .05*(x-mid[0])*f

    def point(d, u, v):
        n = along(u*long)*(len(points)-1)
        k = min(len(points)-2, int(n))
        x, y = mix(list(points[k]), list(points[k+1]), n-k)
        # Long enough to touch what it draws.
        way = x-v[63], y-v[59]
        far = max(1., (way[0]**2+way[1]**2)**.5)
        d.update(wand=(*way, .001), length=far/(.70*33.), light=1.4)
    act.add(at, long, follow)
    act.prop(at, long, point)
    act.show(at, long+.30, lambda ctx, t, v, d: conjure.trace(ctx, head, points, min(1., along(t)), a=1-ease((t-long)/.3)))
    done = at+long
    tap(act, done, *mid)
    {"balloon": balloon, "butterfly": butterfly, "cloud": cloud}[shape](act, run, done, mid, size)
    return shape != "cloud"


def balloon(act, run, at, mid, size):
    """It is a very good balloon."""
    head = run.deck
    hold = body(at=-6, right=(17, 58, 14), look=(.40, 0, .16), left=(-27, 32, 4))
    act.to(hold, .3, .35, SLEEVE)
    up = body(at=-6, right=(14, 70, 12), left=(-28, 47, 6), look=(.18, .05, .10), low=-1)
    for i in (24, 44):
        up[i+3], up[i+9] = -.5, 4.2
    act.to(up, .5, 2.2, SLEEVE)
    act.lifted(at+.8, 2.35, lambda t: 14*ease(t/1.25)*(1-ease((t-2.2)/.15))+1.5*sin(2.6*t)*ease(t)*(t < 2.2), 0, 0)
    act.add(at+.8, 2.2, lambda v, u: swing_legs(v, 3.4*sin(6.6*u)*sin(pi*u)))
    act.look(at+1.5, .8, gaze=-.32, roll=-.05)
    pop = at+3.0

    def draw(ctx, t, v, d):
        f = ease(t/.34)
        hand = v[63], v[59]+2
        x = mix(mid[0], hand[0]+13+2.4*sin(1.9*t), ease((t-.25)/.6))
        y = mix(mid[1], hand[1]+33, ease((t-.25)/.6))
        y = min(y, 119-13*size)
        conjure.balloon(ctx, head, x, y, hand if t > .3 else (x, y-26), .10*sin(17*t)*exp(-5*t))
        if f < 1:
            conjure.glow(ctx, x, y, 22*(1-f)+4, dye(head, .5), 1-f)
    act.show(at, 3.0, draw)
    act.show(pop, 1.5, conjure.burst(head, run.turn*7, [(24, 104), (20, 100), (28, 108)], 18, 62, 1.4))
    act.add(pop, .3, lambda v, u: v.__setitem__(11, 1.4))
    act.to(key("spread"), .16, .42, SLEEVE)
    act.squash(pop+.16, 6.)
    act.blink(pop+.5, pop+.75)


def swing_legs(v, dx):
    for i, k in ((24, 1.), (44, .8)):
        v[i+4] += .5*dx*k
        v[i+8] += dx*k
        v[i+3] -= .02*dx


def butterfly(act, run, at, mid, size):
    """It takes one turn round him and sits down on his hat."""
    head = run.deck
    act.to(body(at=-3, right=(27, 42, 11), look=(.42, 0, .10)), .3, .1, {"light": .6})
    act.to(body(right=(20, 32, 9), look=(.2, 0, .1)), .4, 1.3)
    still = body(right=(19, 27, 9), look=(.12, .05, .34))
    act.to(still, .3, 1.5)
    act.add(at+2.3, 1.3, lambda v, u: v.__setitem__(72, ease(u*7)*(1-ease((u-.9)/.1))))
    stops = ((*mid, 0.), (44, 100, .55), (4, 118, 1.05), (-45, 92, 1.5), (-30, 58, 1.85), (22, 104, 2.3), (13, 111, 2.55))

    def where(t):
        for a, b in zip(stops, stops[1:]):
            if t < b[2]:
                u = ease((t-a[2])/(b[2]-a[2]))
                return mix(a[0], b[0], u), mix(a[1], b[1], u)
        return stops[-1][:2]

    def draw(ctx, t, v, d):
        x, y = where(t)
        beat = abs(sin(15*t)) if t < 2.55 else .55+.45*sin(3.2*t)
        if t >= 2.55:
            hat = worn(v)
            x, y = hat[0]+9, hat[1]+25+d["lift"]
        if t > 3.75:
            u = t-3.75
            x, y, beat = x+34*u, y+22*u, abs(sin(17*t))
        if t < 4.25:
            conjure.butterfly(ctx, head, x, y+1.5*sin(11*t)*(t < 2.5), beat, size*(.5+.5*ease(t/.3))*(1-ease((t-4.)/.25)*.6),
                              .3*sin(2.6*t)*(t < 2.5))
    act.show(at, 4.3, draw)
    act.show(at+4.1, 1.4, conjure.burst(head, run.turn*7, [(24, 119)], 9, 34, 1.2, .8))

    def watch(v, u):
        x, y = where(u*2.5)
        f = 1-ease((u-.92)/.08)
        v[8] = mix(v[8], max(-.5, min(.5, (x-v[4])/80)), f)
        v[10] = mix(v[10], max(-.2, min(.33, (y-v[5])/110)), f)
    act.add(at, 2.5, watch)


def cloud(act, run, at, mid, size):
    """It is also a very good cloud."""
    head = run.deck
    over = 1.5, 121.
    act.to(body(at=-4, right=(27, 44, 11), look=(.38, 0, .12), happy=0), .3, .5, {"light": .6})
    act.to(body(look=(.05, 0, .30), low=4), .4, .35)
    wet = body(look=(.03, 0, 0), eyes=.45, low=7.5, left=(-14, 22, 10), right=(14, 22, 10))
    began = act.to(wet, .3, 1.9, SLEEVE)

    def draw(ctx, t, v, d):
        f = ease((t-.3)/.7)
        x, y = mix(mid[0], over[0], f), mix(mid[1], over[1], ease(t/.6))
        gone = ease((t-3.5)/.35)
        dark = ease((t-1.0)/.5)
        if t > 1.35 and gone < 1:
            conjure.rain(ctx, head, x, y, 1., t, 1-gone, v[5]+v[6]*.72+4)
        conjure.cloud(ctx, head, x+(.6*sin(40*t) if 1.1 < t < 1.4 else 0), y, 1-gone, dark, size*(.45+.23*ease(t/.25)), 1+.75*f)
    act.show(at, 3.9, draw)
    # What he wears on his head doesn't care for it.
    act.add(at+1.5, 2.4, lambda v, u: v.__setitem__(83, .55*ease(u*3)*(1-ease((u-.86)/.14))))
    act.blink(began+.5, began+1.2)
    act.look(began+1.1, .55, gaze=.3, quick=.1)
    # Quite enough of that. One tap, without looking.
    at = act.to(body(look=(.03, 0, .02), eyes=.6, right=(22, 70, 10), low=0), .3, .3, {"wand": (-.2, 1, .1), "light": 1.3})
    tap(act, at-.03, 8, 104)
    act.show(at, 1.6, conjure.burst(head, run.turn*7, [(-8, 116), (4, 120), (14, 116)], 16, 30, 1.5))
    shake(act, run)


# Something in the hat

def from_hat(act, run):
    return (longboard, own_hand, scarves)[run.turn//5 % 3](act, run)


def longboard(act, run):
    """It has to come from somewhere."""
    head = run.deck
    floor = 25., 26.2, 21.
    down = there(floor, inside=.5)
    at = act.to(body(right=(20, 70, 10), look=(.1, 0, .1), at=-4), .3, .06, {"wand": (-.35, .93, .1), "light": 1.2})
    tap(act, at-.06, 14, 88)
    here = body(at=-19, look=(.44, 0, -.05), low=1)
    fly(act, at, .56, floor, 24)
    act.to(here, .5, .12, down)
    catch(act, at+.56, floor, size=3.5)
    begun = act.length
    pulls = 5
    lift = []

    def raised(t):
        got = 0.
        for a, b in lift:
            got += ease((t-a)/(b-a))
        return got*97/pulls

    def grab(j, high):
        hand = (7.6, 45+24*high, 23)
        other = (7.6, 45+24*(1-high), 23)
        v = body(at=-17, lean=5+2*high, low=3*(1-high), look=(.46, -.08, -.10+.22*high),
                 left=(other, hand)[1-j], right=(hand, other)[1-j])
        for i in (36, 40):
            v[i] += 5
        reach(v, 0, (other, hand)[1-j])
        return v
    act.to(grab(1, 0.), .34, .1, {**down, "inside": 1., "deep": 1, "length": 0.})
    for n in range(pulls):
        a = act.length
        act.to(grab((n+1) % 2, 1.), .27-.02*n, .0, {**down, "inside": 1., "deep": 1, "length": 0.})
        lift.append((a+.07, act.length+.07))
        act.to(grab(n % 2, 0.), .08, .0, {**down, "inside": 1., "deep": 1, "length": 0.})
    showing = {**down, "inside": .8, "deep": 1, "length": 0.}
    proud = body(at=-19, left=(-46, 52, 8), right=(5, 57, 12), happy=1, look=(-.05, .06, .05), low=0)
    shown = act.to(proud, .32, 1.35, showing, spring=.08)
    drop = shown+.95

    def board(v, u):
        t = begun+u*long
        up = raised(t)
        if t > drop:
            up = 97*(1-ease((t-drop)/.42)**2)
        turn = -1.30+.12*sin(3*t)*min(1., up/60)-.45*max(0., 1-up/97)      # wheels to the front
        v[67:72] = [6, floor[0], floor[1]-54.5+up, 0, 0]
        v[84:88] = [turn, pi/2+.02*sin(7*t)*up/97, 0, 1. if up > .4 else 0.]
        if up > .4:         # however hard he pulls, a mitten stays on its edge, and lets the wheels by
            for i in (24, 44):
                wheel = max(exp(-((v[i+15]-v[69]-at)/8)**2) for at in (-41, 41))
                v[i+19] = min(v[i+19], 10.2-7.5*wheel)
    long = drop+.45-begun
    act.add(begun, long, board)
    # He looks round to admire it.
    act.prop(drop+.40, .5, lambda d, u, v: d.update(off=(floor[0], floor[1]+5*sin(pi*min(1, u*2))*(1-u), floor[2], 1.)))
    act.show(drop+.42, 1., conjure.burst(head, run.turn*3, [(floor[0], 27)], 9, 40, .9, .8))
    act.to(body(at=-19, left=(-37, 40, 8), right=(3, 44, 12), look=(.48, 0, .02), eyes=1.35), .16, .75, {**down, "length": 0.})
    peer = body(at=-15, lean=9, head=(5, 62), look=(.44, -.42, -.28), left=(-31, 40, 6), right=(4, 30, 14), low=2.5)
    at = act.to(peer, .4, .85, {**down, "length": 0., "inside": .9})
    act.blink(at+.35)
    act.to(body(look=(.1, 0, .05), happy=1), .5, .1, there(floor, inside=.2))
    put_back(act, floor)
    return True


def put_back(act, place, hold=(0., CROWN), height=34., turns=0):
    """The hat sees itself home."""
    at = act.length
    act.to(body(look=(.15, 0, .22)), .10, .56, SLEEVE)
    fly(act, at, .5, place, height, hold=hold, back=True, turns=turns)
    act.squash(at+.5, 3.)
    act.blink(at+.51)


def own_hand(act, run):
    """He goes looking for something at the bottom, and something finds him."""
    head = run.deck
    place = -28., 50., 10.
    inside = there(place, (.12, CROWN), inside=.9)
    at = act.to(body(right=(20, 70, 10), look=(.1, 0, .1)), .3, .06, {"wand": (-.35, .93, .1), "light": 1.2})
    tap(act, at-.06, 12, 88)
    fly(act, at, .5, place, 26, hold=(.12, CROWN))
    hold = (-24, 34, 18)        # one arm round it
    act.to(body(left=hold, look=(-.42, 0, -.02)), .46, .1, {**inside, "length": 1.})
    catch(act, at+.5, place, (.12, CROWN))
    dig = {**inside, "length": 0.}
    deep = body(left=hold, right=(-22, 46, 10), lean=-4, look=(-.44, .10, -.24))
    act.to(deep, .5, .1, dig)
    began = act.length

    def rummage(v, u):
        t = u*length
        dx = 1.6*sin(12*t)*busy(t)
        for i in (63, 60):
            v[i] += dx
        v[59] += 1.6*sin(17*t)*busy(t)

    def busy(t):
        """He keeps digging except while he is looking round."""
        return 1-ease((t-1.0)/.08)*(1-ease((t-1.75)/.1))-ease((t-2.62)/.06)

    length = 4.7
    act.to(deep, .05, 4.65, dig)
    act.add(began, length, rummage)
    ring = 51., 61.

    def spare(ctx, t, v, d):
        out = ease((t-.35)/.22)*(1-ease((t-1.02)/.10))+ease((t-1.95)/.2)*(1-ease((t-4.35)/.14))
        open_ = ease((t-.2)/.2)*(1-ease((t-1.14)/.14))+ease((t-1.82)/.18)*(1-ease((t-4.5)/.16))
        touch = v[4]+v[6]+7.5, v[5]-5
        tap_ = 0.
        for hit in (.62, .82, 2.22, 2.42):
            tap_ += exp(-((t-hit)/.05)**2)
        caught = ease((t-2.62)/.08)
        wave = caught*ease((t-3.0)/.1)*(1-ease((t-4.2)/.1))
        x = mix(ring[0], mix(touch[0]+6, touch[0], tap_), out)
        y = mix(ring[1], mix(touch[1], touch[1]+7+7*sin(13*t)*wave, caught), out)
        conjure.spare_hand(ctx, head, *ring, (x, y), open_)
    act.show(began, 4.75, spare)

    def notice(v, u):
        t = u*length
        first = ease((t-1.0)/.12)*(1-ease((t-1.7)/.15))
        second = ease((t-2.6)/.08)
        v[8] = mix(v[8], .50, max(first, second))
        v[9] = mix(v[9], -.05, max(first, second))
        v[10] = mix(v[10], .0, max(first, second))
        v[11] = mix(v[11], 1.4, second*(1-ease((t-3.5)/.1)))
        # He tries a wiggle, to be sure whose it is.
        wave = ease((t-3.0)/.1)*(1-ease((t-4.2)/.1))
        v[59] += 4*sin(13*t)*wave
        v[72] = float(t > 3.7)
    act.add(began, length, notice)
    act.to(body(left=hold, right=(18, 50, 13), look=(-.1, 0, .05), happy=1), .3, .3, {**inside, "length": 0., "inside": .3})
    put_back(act, place, (.12, CROWN), 30)
    return True


def scarves(act, run):
    """There are more of them than he packed."""
    head = run.deck
    place = -28., 50., 10.
    inside = there(place, (.12, CROWN), inside=.6, length=0.)
    at = act.to(body(right=(20, 70, 10), look=(.1, 0, .1)), .3, .06, {"wand": (-.35, .93, .1), "light": 1.2})
    tap(act, at-.06, 12, 88)
    fly(act, at, .5, place, 26, hold=(.12, CROWN))
    hold = (-24, 34, 18)
    act.to(body(left=hold, look=(-.42, 0, -.02)), .46, .06, {**inside, "length": 1.})
    catch(act, at+.5, place, (.12, CROWN))
    begun = act.length+.24
    dip = body(left=hold, right=(-20, 50, 10), lean=-3, look=(-.44, .05, -.10))
    away = body(left=hold, right=(30, 60, 16), lean=2, look=(.10, -.04, .02))
    pace = [.42, .36, .30, .25, .22, .20][:run.rng.choice((5, 6))]
    got = [(begun, 0.)]
    act.to(dip, .24, 0, inside)
    for n, long in enumerate(pace):
        act.to(away, long, .02, inside)
        got.append((act.length, 27.*(n+1)))
        act.to(dip, .8*long, 0, inside)
        got.append((act.length, 27.*(n+1)))
    # And one that won't come.
    stuck = act.length
    pull = body(left=(-20, 34, 16), right=(20, 56, 18), lean=5, low=3, look=(-.35, -.10, -.02))
    pull[72] = -1
    at = act.to(pull, .24, .85, inside)
    act.tremble(at, .85, 1.1)
    out = at+.85
    total = got[-1][1]+22
    got += [(stuck+.24, total), (out, total+3)]

    def length_at(t):
        for (a, x), (b, y) in zip(got, got[1:]):
            if t < b:
                return mix(x, y, ease((t-a)/max(.01, b-a)))
        return total

    pile = [(38, 26), (44, 6), (33, 4), (47, 9), (31, 11), (45, 14), (34, 17), (43, 20), (35, 22)]

    def draw(ctx, t, v, d):
        mouth = place[0]+3, place[1]+2
        hand = v[63], v[59]
        dx = max(0., hand[0]-mouth[0])
        apex = max(hand[0], 3), max(hand[1]-6*(dx < 25), 50)
        sway = 2.5*sin(5*t)
        line = [mouth, (mix(mouth[0], apex[0], .5), max(mouth[1], apex[1])+4), apex, (pile[0][0]+sway, pile[0][1]), *pile[1:]]
        far = length_at(begun+t)
        # Knots every so often along the way it hangs, counted back from the end that came out first.
        spots, walked, k = [], 0., 0
        marks = sorted({max(0., far-19.*n) for n in range(60) if far-19.*n > -19.})
        for a, b in zip(line, line[1:]):
            seg = max(.01, ((b[0]-a[0])**2+(b[1]-a[1])**2)**.5)
            while k < len(marks) and marks[k] <= walked+seg:
                spots.append(tuple(mix(list(a), list(b), (marks[k]-walked)/seg)))
                k += 1
            walked += seg
        if len(spots) > 1:
            conjure.silks(ctx, head, spots, t)
    act.show(begun, out-begun, draw)
    act.show(out, 2.1, conjure.burst(head, run.turn*5, [(38, 12), (30, 40), (44, 24), (8, 62), (22, 60)], 30, 58, 2.))
    # Out it comes, and over he goes. The hat comes down on its own time.
    sit = body(lean=-3, low=17, look=(.10, .10, .20), eyes=1.4, left=(-30, 12, 6), right=(24, 40, 10), feet=(16, 26))
    for j, i in enumerate((24, 44)):
        sit[i+4:i+6] = 13+6*j, 16
        sit[i+8:i+10] = 24+8*j, 7
        sit[i+3] = .5
    sit[12:14] = -7, 8.5
    sit[16:18] = -10, 28
    sit[4:6] = -9, 54
    reach(sit, 0, (-32, 6, 6))
    reach(sit, 1, (13, 24, 12))
    high = -11., 106., 8.
    sky = there(high, (.2, CROWN+2*pi), length=0.)
    act.to(sit, .22, .60, sky)
    act.squash(out+.2, 5.)
    act.prop(out, .30, lambda d, u, v: d.update(
        off=(mix(place[0], high[0], u), mix(place[1], high[1], ease(u)), mix(place[2], 8, u), 1.),
        hold=(.12+.08*u, CROWN+2*pi*u)))
    # Upside down. He gives it a moment, in case it was going to do something else.
    low = sit[:]
    low[8:12] = .05, 0, .16, 1.
    top = -8.5, 99., 2.
    wrong = there(top, (-.05, CROWN-.25), length=0.)
    at = act.length
    act.prop(at-.02, .16, lambda d, u, v: d.update(off=mix(list(high), list(top), u*u)+[1.], hold=(.2-.25*u, CROWN-.25*u)))
    act.to(low, .1, .95, wrong)
    catch(act, at+.14, top, (-.05, CROWN-.25), 3.)
    act.squash(at+.12, 4.)
    act.blink(at+.5, at+.72)
    # One push from underneath.
    peek = sit[:]
    peek[8:12] = .10, .05, .12, 0
    peek[72] = 1
    reach(peek, 1, (12, 48, 16))
    t = act.length
    act.to(peek, .2, .95, {"length": 0.}, spring=.1)
    fly(act, t+.10, .42, top, 12, hold=(-.05, CROWN-.25), back=True)
    act.squash(t+.52, 3.)
    get_up(act)
    return False


# Two of him

def aside(v, dx):
    for i in (4, 12, 16, 24, 28, 32, 36, 40, 43, 44, 48, 52, 56, 60, 63):
        v[i] += dx


def twin(act, run):
    """He asks for one of everything he needs. There was only ever one thing he needed."""
    head = run.deck
    act.head = head
    at = act.to(body(right=(20, 70, 10), look=(.08, 0, .16)), .34, .1, {"wand": (-.35, .93, .1), "light": 1.3})
    tap(act, at-.04, 14, 90)
    act.show(at, 1.5, conjure.burst(head, run.turn, [(0, 112), (12, 104), (-12, 104)], 14, 38, 1.3))
    # Nothing, by the look of it. He checks the wand.
    act.to(body(look=(0, 0, .05), left=(-28, 44, 8), right=(28, 44, 8), low=.5), .3, .55, {"wand": OUT, "light": .3})
    side = -27.
    check = body(at=side, right=(-3, 54, 14), left=(-43, 30, 6), look=(.40, -.05, -.12))
    came = act.to(check, .5, .9, {"wand": (.14, .98, .1), "light": .1}) - .5
    act.prop(came+.75, .5, lambda d, u, v: d.update(wand=(.14+.3*sin(26*u), .95, .1), light=.1+.4*(sin(26*u) > .6)))
    other = Act(body(at=-1.), dress={"length": 1.})
    other.keys[0] = (0., 0., body(at=0.), {**other.usual, "length": 0.}, 0., 0.)
    other.to(body(at=27, look=(-.42, 0, .02), feet=(17, 37)), .62, .42, {"length": 0.})
    # Tap, tap.
    for n in range(2):
        other.to(body(at=27, lean=-3, left=(-4, 50, 20), look=(-.44, 0, -.02), feet=(17, 37)), .16, .05, {"length": 0.})
        other.to(body(at=27, lean=-2, left=(4, 54, 18), look=(-.44, 0, 0), feet=(17, 37)), .13, .03, {"length": 0.})
    act.second = other, came+.10, came+.95     # clear of him by then, so his hand can go in front
    met = came+.10+other.length
    act.to(check, .05, max(.05, met-act.length-.1), {"wand": (.14, .98, .1), "light": .3})
    # Oh. Hello.
    jump = body(at=side-3, look=(.50, 0, .02), eyes=1.45, left=(-50, 50, 8), right=(-7, 52, 12))
    at = act.to(jump, .13, .62, {"wand": UP, "light": .5})
    act.lifted(at-.08, .24, 4., .1, .1)
    other.to(body(at=30, look=(-.50, 0, .02), eyes=1.45, left=(11, 52, 12), right=(52, 50, 8), feet=(18, 39)), .13, .60)
    other.lifted(met+.06-came-.10, .24, 4., .1, .1)
    # Manners first. Both of them, at exactly the same moment.
    a = body(at=side, lean=5, head=(-21.6, 61), look=(.34, -.24, -.18), happy=1, left=(-43, 40, 6), right=(-14, 32, 10))
    b = body(at=-side, lean=-5, head=(21.6, 61), look=(-.34, .24, -.18), happy=1, left=(14, 32, 10), right=(43, 40, 6))
    t = act.length
    act.to(a, .24, .10, {"length": 0., "tip": (-.12, .10)})
    other.to(b, .24, .10, {"length": 0., "tip": (-.12, .10)})
    hit = t+.27
    for one, when, way in ((act, hit, -1), (other, hit-came-.10, 1)):
        one.add(when, .5, lambda v, u, way=way: v.__setitem__(4, v[4]+way*7*sin(pi*min(1., 1.6*u))*exp(-1.5*u)))
        one.add(when, .55, lambda v, u: v.__setitem__(72, -1.))
        one.prop(when, .45, lambda d, u, v: d.update(lift=5*sin(pi*u), tip=(-.11-.3*sin(2*pi*u), .02)))
    act.show(hit-.03, .4, lambda ctx, t, v, d: conjure.star(ctx, 0, 66, 15*(1-t/.4)+3, dye(head, .8), 1-t/.4, t))
    act.to(body(at=side-2, look=(.30, .06, .02), left=(-42, 30, 6), right=(-14, 62, 14)), .24, .5, {"length": 0.})
    other.to(body(at=2-side, look=(-.30, -.06, .02), left=(14, 62, 14), right=(42, 30, 6)), .24, .5, {"length": 0.})
    act.to(body(at=side, look=(.42, 0, 0), happy=0), .3, .1)
    other.to(body(at=-side, look=(-.42, 0, 0)), .3, .1, {"length": 0.})
    if run.turn//5 % 2:
        # The spare one takes over from here.
        act.to(body(at=side, look=(.40, 0, 0), left=(-43, 30, 6), right=(-6, 48, 14)), .26, .25, {"wand": (.7, .6, .1), "light": 1.2})
        other.to(body(at=-side, look=(-.42, 0, 0), left=(8, 48, 14)), .26, .25, {"length": 0.})
        act.to(body(at=-4, look=(0, 0, 0)), .5, .05, SLEEVE)
        other.to(body(at=0, look=(0, 0, .03)), .5, .05, {"length": 0.})
    else:
        # One step back in, and nobody can say which of them it was.
        act.to(body(at=0, look=(.05, 0, .02)), .5, .1)
        other.to(body(at=0, look=(-.1, 0, .02)), .48, 0, {"length": 0.})
    other.length -= .36         # one of them is gone before their feet meet
    act.show(act.length-.48, 1.2, conjure.burst(head, run.turn+3, [(9, 60), (9, 85), (9, 35)], 16, 60, 1.))
    if head == "cats":          # room for the headsets
        for one, s in ((act, -1), (other, 1)):
            for v in {id(k[2]): k[2] for k in one.keys if s*k[2][4] > 15}.values():
                aside(v, 4.5*s)
    act.to(body(look=(-.38, 0, .02)), .2, .28)
    act.to(body(look=(.40, 0, .02)), .2, .28)
    return True


# Up

def levitate(act, run):
    """The hat, the floor, and a great deal of concentration."""
    head = run.deck
    floor = 31., 7., 8.
    flat = (0., .26)
    at = act.to(body(right=(20, 70, 10), look=(.1, 0, .1), at=-4), .3, .06, {"wand": (-.35, .93, .1), "light": 1.2})
    tap(act, at-.06, 14, 88)
    fly(act, at, .55, floor, 20, hold=flat, turns=1)
    down = there(floor, flat)
    here = body(at=-17, right=(5, 52, 13), left=(-39, 46, 8), look=(.46, -.05, -.10), low=1.5)
    act.to(here, .5, .15, {**down, "wand": (.80, -.55, .1), "light": .8})
    catch(act, at+.55, floor, flat, 2.)
    # Up. ... Up!
    for n in range(2):
        act.to(body(at=-17, right=(4, 45, 13), left=(-39, 40, 8), look=(.46, -.05, -.20), low=3), .2, .05,
               {**down, "wand": (.85, -.50, .1), "light": .8})
        act.to(body(at=-17, right=(6, 60, 13), left=(-40, 58, 8), look=(.46, -.02, -.06), low=-1), .16, .42,
               {**down, "wand": (.92, -.10, .1), "light": 1.3})
    act.prop(act.length-.4, .3, lambda d, u, v: d.update(off=(floor[0]+.7*sin(50*u), floor[1]+1.5*sin(pi*u), floor[2], 1.)))
    begun = act.length
    strain = body(at=-17, right=(6, 50, 14), left=(-38, 50, 14), look=(.40, 0, -.05), eyes=0., low=1)
    strain[72] = -1
    act.to(strain, .3, 2.5, {**down, "wand": (.85, -.35, .1), "light": 1.6})
    act.tremble(begun+.3, 2.0, .7)
    high = 27.
    act.lifted(begun+.5, 3.35, lambda t: high*ease(t/1.9)*(1-ease((t-3.15)/.18))+1.3*sin(3*t)*ease(t/2)*(t < 3.1), 0, 0)
    # One eye. The hat has gone down in the world.
    look = body(at=-17, right=(8, 48, 12), left=(-41, 48, 10), look=(.44, -.10, -.36), eyes=1.3)
    at = act.to(look, .14, .38, {**down, "wand": (.6, -.8, .1), "light": .6})
    act.look(at+.22, .4, yaw=-.40, gaze=-.05)
    land = key("spread")
    aside(land, -17)
    act.to(land, .2, .40, {**down, "length": 0.})
    act.squash(begun+.5+3.33, 6.5)
    act.blink(act.length-.3)
    # He turns away from it, so it comes along.
    turned = body(at=-10, look=(-.46, 0, -.12), left=(-31, 34, 6), right=(8, 32, 6), eyes=.8)
    at = act.to(turned, .5, 1.25, {**down, "length": 0.})

    def rise(d, u, v):
        f = ease(u/.72)
        own = worn(v)
        x, y = mix(floor[0], own[0], ease((u-.35)/.5)), mix(floor[1], own[1]+12, f)
        y = mix(y, own[1], ease((u-.86)/.14))
        d.update(off=(x, y, floor[2], 1.), hold=(.10*sin(9*u), .26+.2*sin(pi*u)))
    act.prop(at-.1, 1.30, rise)
    stay(act, at+1.2)
    act.show(at-.1, 1.2, trail(head, floor))
    act.to(body(at=-8, look=(-.30, 0, .0), eyes=1.25), .08, .28, {"length": 0.})
    act.squash(at+1.2, 3.)
    act.look(act.length-.2, .5, gaze=.34)
    act.to(body(look=(.1, 0, .02), happy=1), .4, .5, spring=.05)
    return False


def trail(head, floor):
    """The light that carries things when he isn't trying."""
    def draw(ctx, t, v, d):
        x, y = d["off"][:2]
        for n in range(4):
            conjure.star(ctx, x+15*sin(5*t+1.6*n), y-3-3.5*n % 9, 3.4-.5*n, dye(head, .25*n), .8*min(1, 5*t), t+n)
    return draw


TRICKS = (cards, draws, from_hat, twin, levitate)
TURNS = 5*3


def bare(run):
    """Asked for magic without his hat. He takes it off with a flourish anyway."""
    act = limber.begin(run)
    s = run.side()

    def to(travel, hold, spring=0., **pose):
        v = body(**pose)
        return act.to(v if s > 0 else mirrored(v), travel, hold, spring=spring)
    to(.26, .04, right=(21, 42, 14), look=(.05, 0, 0), eyes=1.05, low=1.)
    to(.32, .20, .05, right=(28, 65, 25), bend=(0., .5), head=(3.5, 71.), look=(.12, .04, -.20), happy=1)      # by the brim
    to(.16, 0, right=(34, 56, 20), head=(5.5, 71.), look=(.16, 0, -.24), happy=1)
    # The bow is a good one. It has everything but the hat.
    to(.24, .60, .06, right=(35, 34, 20), left=(-25, 40, -6), lean=5, low=3.5, head=(12, 62), look=(.26, -.12, -.34), happy=1)
    at = to(.12, .45, right=(35, 35, 20), left=(-25, 38, -6), lean=4, low=3., head=(11, 63.5), look=(.52, -.34, -.30), eyes=1.35)
    act.blink(at+.30)
    to(.34, .40, right=(27, 47, 18), lean=1, look=(.48, -.30, .02), eyes=1.2)       # he turns the hand over
    at = to(.26, run.some(.5, .8), right=(26, 42, 14), look=(.06, .52, -.06), eyes=1.3)      # and nothing up there
    act.blink(at+.35)
    at = act.to(body(left=(-29, 45, 10), right=(29, 45, 10), low=-1.2, look=(0, .02, .15*s)), .28, .7, spring=.1)
    act.squash(at, 1.6)
    act.blink(at+.4)
    return limber.end(act)


def magic_trick(run):
    if not run.hat:
        return bare(run)
    act = begin(run)
    act.head = run.deck
    return end(act, run, TRICKS[run.turn % len(TRICKS)](act, run))
