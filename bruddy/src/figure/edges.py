"""Poses for a lip, a side or an underside. WORLD.md defines the contacts.

The caller supplies the reveal, look and occluder. No local timer, wall or
menu imitation. Reversing reveal keeps the leading mitten on the same edge.
"""
from math import pi, sin
from .motion import ease, evaluate, mix, setlimb

PEEKS = {"peek_over", "peek_under", "peek_around"}
NAMES = PEEKS | {"edge_hands", "edge_pull_up", "edge_climb_down", "edge_drop", "edge_look", "hole_seat"}


def phase(u, a, b):
    return ease((u-a)/(b-a))


def peek(v, name, u, look):
    x, y = look
    # The first part exposes the crown and eyes. Wait, then make eye contact.
    lift = .86*phase(u, .12, .55)+.14*phase(u, .71, .96)
    see = phase(u, .72, .91)
    v[66] = 1
    v[81] = 1.38
    v[83] = .36
    v[11] = .8+.24*see
    v[8] = mix(-.18, .25*x, see)
    v[10] = .36+.065*y*see
    v[9] = -.05+.12*x*see
    v[4:6] = [2*x*see, 24+37*lift]
    if name == "peek_under":
        v[4:6] = [2*x*see, 109-19*lift]
        v[9] = pi-.14*x*see
        v[8] *= -1
        v[10] = .4-.075*y*see
    if name == "peek_around":
        v[4:6] = [-35+37*lift, 70+2*y*see]
        v[8] = .43+.045*x*see
        v[9] = -.23+.15*see
        v[10] = -.08+.17*y*see
    for j, side in enumerate((-1, 1)):
        grip = phase(u, .02+.17*j, .23+.15*j)
        if name == "peek_around":
            v[12:14], v[16:18] = (-34, 26), (-28, 43)
            hand = (-18+20*grip if j else -31, 43, 9)
            elbow = (-13 if j else -34, 32, 6)
        elif name == "peek_under":
            v[12:14], v[16:18] = (0, 116), (0, 107)
            hand = (side*25, 104-17*grip if j else 106, 10)
            elbow = (side*21, 100, 7)
        else:
            v[12:14], v[16:18] = (0, 16), (0, 36)
            hand = (side*25, 46+16*grip, 10)
            elbow = (side*20, 46, 7)
        hx, hy, cx, cy = v[12], v[13], v[16], v[17]
        setlimb(v, j, (hx, hy, 0), (hx+side*5, hy, 0), (hx+side*8, hy, 0), 0,
                (cx+side*8, cy, 2), elbow, hand)


def screen_lean(v, u, look, inset):
    """Plant both mittens on the bezel and tip the head into the clear margin."""
    x, y = look
    lean = phase(u, .09, .84)
    v[4:6] = (mix(-40, inset+27, lean), 67+3*y+3*sin(pi*lean))
    v[8:11] = (.25*x, -.39*lean+.15*y, .38*y)
    v[11] = 1.04
    chest = mix(-27, 13+inset*.54, lean)
    v[12:14], v[16:18] = (-17, 25), (chest, 48)
    v[66], v[81], v[83] = 1, 1.15, .18
    for j, side in enumerate((-1, 1)):
        grip = phase(u, .02+.12*j, .24+.14*j)
        hand = (mix(-15, 4, grip), 46+21*side, 9)
        elbow = (mix(-18, 8 if j else 21, lean), 46+16*side, 5)
        setlimb(v, j, (-17, 25, 0), (-29, 9, 0), (-30, 1, 0), 0,
                (chest-side*5, 48+side*3, -side*5), elbow, hand)


def mantle(v, u):
    # The far heel gets over the lip first. Keep weight on both palms
    # until that heel is planted, then let the second foot swing through.
    lip = 48*(1-u)
    effort = sin(pi*u)
    push = phase(u, 0, .53)
    release = phase(u, .56, .94)
    hip = mix(16, 28.5, push)+6*effort
    chest = mix(34, 48.5, push)+5*effort
    v[12:14], v[16:18] = (5*effort, hip), (7*effort+.8, chest)
    v[4:6] = [9*effort+.8, chest+25-3*effort+.9*u]
    v[8:11] = [.17+.18*effort, .035-.21*effort, .17*(1-push)-.28*effort]
    v[66] = 1-release
    v[81] = .63*(1-release)
    for j, sign in enumerate((-1, 1)):
        lift = phase(u, .08+.19*(1-j), .55+.25*(1-j))
        foot = mix(5, lip+5, lift)+8*sin(pi*lift)
        sh = (v[16]+8.3*sign, chest-1.6, -sign*5)
        hand = (sign*18, mix(lip+1.7, chest-24, release), 8)
        elbow = (sign*(15+9*(1-release)), (hand[1]+sh[1])*.5-3*(1-release), 6)
        setlimb(v, j, (v[12]+5*sign, hip, -sign*4),
                (sign*(8+9*sin(pi*lift)), (foot+hip)/2+9*sin(pi*lift), 6),
                (10.4*sign, foot, -sign*4), .25*sin(pi*lift), sh, elbow, hand)


def seat(v, t, opt):
    """On the edge of an empty place, legs in it. The palms stay planted and the feet can come up out of the way."""
    v[4:67] = evaluate(t, "sit", v[2], v[3])[4:67]
    x, y = opt.get("look", (0, 0))
    down = max(0, -y)*phase(t, 1.5, 1.8)
    v[8] = mix(v[8], .16+.3*x, .8)
    v[10] = mix(v[10], .3*y, .8)
    v[9] -= .2*down
    v[4] += 6*down
    v[5] -= 3*down
    v[16] += 2.6*down
    up = opt.get("feet", 0)
    if up:
        for j, i in enumerate((24, 44)):
            v[i+4:i+6] = mix(v[i+4:i+6], (6+5*j, 17.5-2*j), up)
            v[i+8:i+10] = mix(v[i+8:i+10], (13+9*j, 5), up)
            v[i+3] = mix(v[i+3], 0, up)


def acting(v, opt):
    """What the head and shoulders say, wherever his hands are."""
    nod, shrug = opt.get("nod", 0), opt.get("shrug", 0)
    v[5] += -3.4*nod-1.6*shrug
    v[10] -= .3*nod
    v[9] += opt.get("tilt", 0)
    v[11] *= 1-opt.get("blink", 0)
    v[17] += 1.6*shrug
    for i in (24, 44):
        v[i+13] += 4.2*shrug
        v[i+17] += 2.6*shrug


def apply(v, name, opt):
    u = max(0, min(1, opt.get("reveal", 1)))
    if name == "duck":
        name = opt.get("edge", "peek_over")
    if name == "peek_around" and "inset" in opt:
        screen_lean(v, u, opt["look"], opt["inset"])
        acting(v, opt)
    elif name in PEEKS:
        peek(v, name, u, opt.get("look", (0, 0)))
        acting(v, opt)
    elif name == "hole_seat":
        seat(v, opt["time"], opt)
        acting(v, opt)
    elif name == "edge_look":
        if opt.get("held"):
            v[:] = opt["held"]
        lean = phase(u, .13, .46)-phase(u, .72, 1)
        v[10] = mix(v[10], -.39, phase(u, 0, .18)-phase(u, .78, 1))
        v[4] += 10*lean
        v[5] -= 5*lean
        v[16] += 5*lean
        v[9] -= .23*lean
    elif name in ("edge_pull_up", "edge_climb_down"):
        mantle(v, 1-u if name == "edge_climb_down" else u)
    else:
        mantle(v, 0)
        reach = phase(u, .05, .74) if name == "edge_hands" else 1-phase(u, .06, .4)
        for j, i in enumerate((24, 44)):
            v[i+15] = mix(29, 49.7, reach)
            v[i+19] += (1-2*j)*7*(1-reach)
        v[10] -= .37*(1-reach)
        v[5] -= 4*(1-reach)
