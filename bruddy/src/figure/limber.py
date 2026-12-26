"""What he does with his body when nobody asked: stretches, a little yoga and push-ups."""
from math import inf, pi, sin

from .acts import Act, mirrored, stand
from .motion import ease, mix, setlimb
from .stretch import key


def begin(run, slow=1.):
    """Start from wherever he is, and get up first if he was sitting."""
    held = run.held and list(run.held)
    act = Act(held or stand(), dress={"length": 0.}, slow=slow)      # the wand goes up his sleeve
    act.low, act.home = run.low, run.home
    if act.low:
        act.to(key("crouch"), .42, .06)
        act.to(stand(), .52, .1)
    elif held:
        act.to(stand(), .34, .05)
    return act


def end(act):
    """Back to how he was, whether that was on his feet or on the floor."""
    if act.low:
        act.to(key("crouch"), .45, .05)
        act.to(act.home, .5, .05)
    else:
        act.to(act.home or stand(), .42, .25)
    return act


def closed(v, eyes=0., happy=None):
    v[11] = eyes
    if happy is not None:
        v[72] = happy
    return v


def either(run, v):
    return v if run.side() > 0 else mirrored(v)


# Stretches

def sides(act, run):
    """Over to one side, over to the other. The second one goes further than he meant."""
    first = run.side()
    far = run.maybe(.4)
    for n in (0, 1):
        v = key("side reach")
        v = v if (first > 0) == (n == 0) else mirrored(v)
        at = act.to(v, run.some(.62, .8), run.some(.7, 1.3), wind=.05, spring=.05)
        act.tremble(at+.1, .5, .35)
        if n and far:
            # One foot leaves the floor, he hops after his own balance and finds it.
            out = key("balance", tip=-1.)
            out = out if first < 0 else mirrored(out)
            at = act.to(out, .3, .06)
            act.lifted(at+.02, .3, 5., .13, .13)
            act.squash(at+.32, 3.5)
            act.to(key("spread"), .3, .28, spring=.1)
        else:
            act.to(stand(), .36, .04)


def back(act, run):
    """Palms in the small of his back and his face to the ceiling. Sometimes something goes."""
    v = either(run, key("lean back"))
    at = act.to(v, .85, 1.2, wind=.06)
    act.tremble(at+.35, .7, .45)
    if run.maybe(.5):
        # Click. He stays exactly there until he knows it was a good one.
        stuck = v[:]
        stuck[72], stuck[11] = 0, 1.35
        stuck[4] *= .8
        at = act.to(stuck, .06, .95)
        act.squash(at, 2.2)
        act.look(at+.3, .55, yaw=-.75 if v[4] < 0 else .75, gaze=-.2)
        act.blink(at+.62)
        half = mix(stuck, stand()[:], .5)
        half[11], half[72] = .5, 0
        act.to(half, .75, .15)
    act.to(stand(), .5, .1, spring=.05)


def toes(act, run):
    """Not quite. Not quite. There."""
    turn = run.side()

    def fold(reach):
        v = key("toes", reach=reach)
        return v if turn > 0 else mirrored(v)
    act.to(fold(.25), .72, .14, wind=.05)
    for n in range(run.rng.choice((2, 3))):
        act.to(fold(.62+.10*n), .16, .05)
        act.to(fold(.30+.10*n), .2, .08)
    act.blink(act.length-.05)
    # A look at how far it is, and one good one.
    act.to(fold(.15), .22, .22, wind=.04)
    there = fold(1.)
    there[72] = 1
    at = act.to(there, .2, run.some(.7, 1.1), spring=.04)
    act.add(at, .5, lambda v, u: v.__setitem__(39, v[39]+1.6*sin(6*pi*u)))
    act.to(stand(), .72, .1, spring=.07)


def head_off(act, run):
    """His neck is stiff. He lifts his head a little, gives it a turn and puts it back."""
    s = run.side()
    act.to(key("neck", lift=0.), .5, .18)
    at = act.to(key("neck", lift=6.5), .36, .12, spring=.06)
    act.to(key("neck", lift=6.5, roll=s), .26, .12)
    act.to(key("neck", lift=6.5, roll=-.8*s), .3, .12)
    act.to(key("neck", lift=6.), .2, .12)
    at = act.to(key("neck", lift=-1.), .12, .3)
    act.squash(at, 3.)
    act.blink(at+.02, at+.36)
    act.to(stand(), .42, .1)


def shake(act, run):
    s = run.side()
    at = act.length
    for n in range(run.rng.choice((4, 5, 6))):
        act.to(key("shake-out", side=s), .17, .02)
        s = -s
    act.squash(at+.1, 1.5)
    act.to(stand(), .32, .3, spring=.12)


def stretch(run):
    act = begin(run)
    order = [(sides, back), (toes, sides), (back, head_off), (head_off, toes), (sides, head_off), (toes, back)]
    for part in order[run.turn % len(order)]:
        part(act, run)
    if run.maybe(.7):
        shake(act, run)
    act.blink(.2, act.length+.1)
    return end(act)


# Yoga

def tree(act, run):
    """Perfect stillness, up to a point."""
    s = run.side()
    way = (lambda v: v) if s > 0 else mirrored
    act.to(way(key("tree")), 1., .1, spring=.04)
    kind = run.turn//3 % 3
    if kind == 0:       # a wobble, a rescue, and stillness again as if nothing had happened
        at = act.to(way(key("tree")), .1, 1.3)
        act.add(at+.2, 1.3, lambda v, u: v.__setitem__(4, v[4]+2.4*u*u*sin(17*u)))
        for tip in (.7, -.9, .55, -.3):
            at = act.to(way(key("balance", tip=tip)), .2, .03)
        act.lifted(at-.42, .22, 3.5, .1, .1)
        act.to(way(key("tree")), .55, 1.3, spring=.05)
    elif kind == 1:     # one eye, to see how it is going over
        at = act.to(way(key("tree")), .1, 3.1)
        act.add(at+1.1, 1.15, lambda v, u: peek(v, u, s))
        # Seen. Both eyes shut, very still, and a little taller.
        act.add(at+2.22, .5, lambda v, u: v.__setitem__(5, v[5]+2.2*sin(pi*u)))
    else:               # so calm that the floor stops mattering
        at = act.to(way(key("tree")), .1, 3.12)
        act.to(key("spread"), .14, .34, spring=.08)
        act.lifted(at+.4, 3.1, lambda t: 13*ease(t/1.9)*(1-ease((t-2.9)/.16)), 0, 0)
        # Then he looks where the floor was.
        act.add(at+2.55, 1.2, lambda v, u: v.__setitem__(slice(10, 12), [-.42*(u < .6), 1.45*ease(u*9)*(1-ease((u-.8)/.2))]))
        act.squash(at+3.46, 6.)
    act.to(stand(), .55, .15)


def peek(v, u, s):
    """One eye, to see how it is going over."""
    f = ease(u/.12)-ease((u-.86)/.14)
    v[72] = 3 if s < 0 else 2
    v[11] = max(v[11], 1.35*f)
    v[8] += .16*s*f
    v[9] += .17*s*f


def warrior(act, run):
    """A long, noble lunge that keeps getting longer."""
    s = run.side()
    way = (lambda v: v) if s > 0 else mirrored
    act.to(way(key("warrior")), .85, run.some(.8, 1.3), wind=.05, spring=.05)
    if run.turn//3 % 2 == 0:
        low = key("warrior", sink=1.)
        at = act.to(way(low), 2.2, .7)
        act.look(at-.9, 1.4, yaw=-.5*s, gaze=-.32)
        act.tremble(at-.3, 1., .7)
        at = act.to(way(key("warrior", sink=-.35)), .24)
        act.lifted(at-.1, .42, 9., .18, .18)
        at = act.to(key("spread"), .24, .3, spring=.08)
        act.squash(at+.06, 5.)
    else:
        at = act.to(mirrored(way(key("warrior"))), .75, run.some(.8, 1.2), spring=.05)
        act.blink(at+.5)
    act.to(stand(), .5, .15)


def lotus(act, run):
    """He hops, crosses his legs on the way up, and doesn't come down."""
    act.to(key("crouch", plant=.2), .32, .05)
    up = key("spread", up=3.)
    act.to(up, .2)
    at = act.length
    v = key("lotus", lift=20.)
    act.to(v, .42, 3.6, spring=.16)
    act.add(at+.1, 3.9, lambda v, u: raise_soft(v, 1.9*sin(5.2*u*pi)))
    if run.maybe(.6):
        s = run.side()
        act.add(at+run.some(1.5, 2.), 1.1, lambda v, u: peek(v, u, s))
    if run.maybe(.5):
        act.add(at+2.7, 1.1, lambda v, u: v.__setitem__(9, v[9]+.11*sin(2*pi*u)))
    down = key("spread")
    at = act.to(down, .24, .3)
    act.squash(at-.02, 6.)
    act.blink(at+.1)
    act.to(stand(), .4, .2)


def raise_soft(v, dy):
    from .acts import raise_all
    air = v[66]
    raise_all(v, dy)
    v[66] = air


def yoga(run):
    act = begin(run, 1.35)
    act.blink(.25)
    (tree, warrior, lotus)[run.turn % 3](act, run)
    return end(act)


# Push-ups

def to_plank(act):
    act.to(key("crouch"), .5, .08, wind=.04)
    at = act.to(key("push-up, up"), .3, .24, spring=.05)
    act.squash(at, 2.2)


def rep(act, down=.32, up=.36, rest=.06, depth=1.):
    act.to(key("push-up, down", down=depth), down, .05)
    return act.to(key("push-up, up"), up, rest)


def get_up(act):
    act.to(key("crouch"), .5, .1)
    act.to(stand(), .6, .1, spring=.05)


def enough(act, run):
    """Fewer each time, then a different exercise altogether, then the floor."""
    for n in range(run.rng.choice((2, 3))):
        rep(act, .3+.05*n, .34+.12*n, .05+.08*n)
    at = act.to(key("push-up, down"), .42, .15)
    act.tremble(at-.1, 1.7, .9)
    half = key("push-up, down", down=.6)
    act.to(half, .9, .15)
    at = act.to(key("push-up, cheating"), .5, .25, wind=.05)
    for n in range(run.rng.choice((2, 3))):     # his seat does the rest of the set
        act.to(key("push-up, cheating", down=.75, pike=.35), .19, .02)
        act.to(key("push-up, cheating"), .19, .03)
    at = act.to(key("push-up, down"), .3, .3)
    at = act.to(key("push-up, done"), .3, run.some(1.3, 1.9))
    act.squash(at-.12, 3.)


def no_floor(act, run):
    """He pushes so well that the floor falls behind. Nobody tells him."""
    rep(act)
    rep(act, .28, .3)
    at = act.length
    for n in range(4):
        rep(act, .27, .3, .03)
    down = act.length
    rise = down-at

    def height(t):
        return 29*ease(t/(rise*.9))*(1-ease((t-rise-.95)/.16))

    act.lifted(at+.25, rise+1.2, height)
    # He looks at the floor, then straight ahead, then at the floor.
    up = key("push-up, up")
    act.to(up, .1, 1.15)
    act.look(down+.1, .42, gaze=-.42, roll=-.1)
    act.add(down+.52, .5, lambda v, u: v.__setitem__(11, 1.45))
    flat = key("push-up, done", hand=0.)
    at = act.to(flat, .14, .75)
    act.squash(at, 6.)
    act.blink(at+.12, at+.42)


def one_hand(act, run):
    """Two proper ones, then one hand behind his back."""
    for n in range(run.rng.choice((2, 3))):
        rep(act, .3, .32)
    one = key("push-up, up", spare=1.)
    at = act.to(one, .45, .3)
    act.look(at, .6, yaw=-.5)
    low = key("push-up, down", spare=1.)
    act.to(low, .45, .06)
    at = act.to(key("push-up, down", down=.35, spare=1.), .8, .1)
    act.tremble(at-.7, .95, 1.)
    at = act.to(key("push-up, done", hand=0.), .2, .5)
    act.squash(at-.04, 6.)
    act.to(key("push-up, done"), .3, run.some(.8, 1.3))


def tiny(act, run):
    """The deep ones are hard. The small ones add up faster."""
    rep(act, .4, .45, .15)
    at = rep(act, .46, .62, .62)
    act.look(at+.12, .5, yaw=-.5, gaze=.1)       # is anyone counting?
    at = act.length
    n = run.rng.choice((9, 11, 13))
    for _ in range(n):
        rep(act, .10, .11, 0., .6)
    act.look(at+.5, .26*n-.4, yaw=-.4, gaze=.1)
    act.add(at+.62, .26*n-.6, lambda v, u: v.__setitem__(72, 1))
    act.to(key("push-up, up"), .1, .3)
    get_up(act)
    act.proud = True


def pushups(run):
    act = begin(run, .8)
    act.proud = False
    if run.maybe(.5):
        shake(act, run)
    to_plank(act)
    (enough, no_floor, one_hand, tiny)[run.turn % 4](act, run)
    if not act.proud:
        get_up(act)
    if act.proud or run.maybe(.35):
        # He earned a look at the arm.
        act.to(key("flex", up=0.), .4, .05)
        for n in range(2):
            at = act.to(key("flex"), .2, .28, spring=.1)
        act.to(stand(), .4, .1)
    act.blink(act.length-.2)
    return end(act)


ACTS = {"stretch": stretch, "yoga": yoga, "push_ups": pushups}
