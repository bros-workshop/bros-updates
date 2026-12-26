"""What he does when the cube turns under him. Local coordinates face the corner that is coming round.

`t` runs from 0 to 1 while he is in the air, whatever the cube needs, and then in seconds after the wheels touch
(1.1 is a tenth of a second later). The lean itself is not here: the compositor tips him by the cube's own angle.
"""
from math import cos, pi, sin

from . import dismount, edges, stance
from .motion import ease, mix, setlimb

NAMES = {"brace", "kickflip", "step_over", "hop_over", "look_back", "look_round", "draw_in"}
CORNER = 20         # the edge he looks round, from between his shoes; world-ride.hpp stands him there
LOOK = 2.5          # and how long he looks before he settles by it


def ramp(t, a, b):
    return ease((t-a)/(b-a))


def bell(t, a, b, c, d):
    return ramp(t, a, b)-ramp(t, c, d)


def upper(v, hip, lean=0, head=0, f=1):
    v[4:6] = mix(v[4:6], (lean*1.4+head, hip+45.9), f)
    v[12:14] = mix(v[12:14], (0, hip), f)
    v[16:18] = mix(v[16:18], (lean, hip+20), f)


def leg(v, j, hip, foot, angle=0, bend=5, f=1):
    side = 2*j-1
    x, y = foot
    i = 24+20*j
    setlimb(v, j, (v[12]+side*4, hip, -side*4), ((v[12]+side*4+x)/2+side*bend, (hip+y)/2+1, -side*6),
            (x, y, -side*5), angle, v[i+12:i+15], v[i+16:i+19], (v[i+19], v[i+15], v[i+11]), f)


def arm(v, j, hand, f=1):
    side = 2*j-1
    i = 24+20*j
    root = v[16]+side*8.3, v[17]-1.6, -side*5
    x, y = hand
    v[i+12:i+15] = mix(v[i+12:i+15], root, f)
    v[i+16:i+19] = mix(v[i+16:i+19], ((root[0]+x)/2+side*1.5, (root[1]+y)/2-2.5, -side*7), f)
    v[i+19] = mix(v[i+19], x, f)
    v[i+15] = mix(v[i+15], y, f)


def brace(v, t):
    """Eyes to the edge first, then both shoes: knees soft, weight low, the far heel just off the floor."""
    eyes, low = ramp(t, 0, .09), ramp(t, .05, .2)
    hip = 28.5-5.5*low
    upper(v, hip, 1.2*low, 1.5*low)
    v[8] = mix(v[8], .56, eyes)
    v[10] = mix(v[10], .05, eyes)
    leg(v, 0, hip, (-15, 7.6), -.36, 6, low)
    leg(v, 1, hip, (15, 5), 0, 7, low)
    arm(v, 0, (-24, hip+5), low)
    arm(v, 1, (23, hip+9), low)


def look_back(v, t):
    """Home again: the heel goes down, and the corner gets one short look out of the side of his eyes."""
    up = 1-ramp(t, .06, .3)
    brace(v, .2*up if up > .02 else 0)
    leg(v, 0, v[13], (-10.4-4.6*up, 5+2.6*(1-ramp(t, 0, .07))), -.36*(1-ramp(t, 0, .07)), 6, up)
    glance = bell(t, .04, .08, .16, .22)
    v[8] = .17+.4*glance
    v[10] = -.1*glance
    v[11] = 1-.35*glance


def look_round(v, t):
    """Eyes first, then his head, then his shoulders. The grip and the face are the menu peek's, moved to this edge.

    He reads down the next page and up again. After that he waits with one eye past the corner and nothing over it.
    """
    eyes, head, chest = ramp(t, 0, .1), ramp(t, .12, .46), ramp(t, .3, .7)
    grip = ramp(t, .06, .28)
    wait = ramp(t, LOOK-.5, LOOK)
    down, up = bell(t, .85, 1.02, 1.32, 1.45), bell(t, 1.36, 1.52, 1.84, 2)
    held = v[:]
    edges.peek(held, "peek_around", 1, (0, .6*up-.9*down))
    for i in (4, 12, 16, *(i+k for i in (24, 44) for k in (0, 4, 8, 12, 16, 19))):
        held[i] += CORNER
    out = head*(1-.78*wait)
    v[4:6] = mix(v[4:6], (held[4]+3, held[5]-1.5*down+1.5*up), out)
    v[8] = mix(v[8], .56-.15*out, eyes)
    v[9] = mix(v[9], held[9]-.16+.05*down-.04*up, out)
    v[10] = mix(v[10], held[10], eyes)
    v[11] = mix(v[11], held[11], head)
    v[66], v[81] = .8*grip, .3*head
    far = chest*(1-.75*wait)
    hip = 28.5-1.6*far
    v[12:14] = mix(v[12:14], (-3, hip), far)
    v[16:18] = mix(v[16:18], (5.5, 45.5), far)
    leg(v, 0, hip, (-14, 5+4*far), -.42*far, 4, chest)
    leg(v, 1, hip, (9.5, 5), 0, 7, chest)
    arm(v, 0, (-22-5*far, hip+1+8*far), chest)
    root = v[16]+8.3, v[17]-1.6, -5
    v[56:59] = mix(v[56:59], root, grip)
    v[60:63] = mix(v[60:63], ((root[0]+held[63])/2-1, 32, 6), grip)
    v[63] = mix(v[63], held[63]-1, grip)
    v[59] = mix(v[59], held[59]-6, grip)


def draw_in(v, t):
    """Back behind it, with the same short look out of the side of his eyes."""
    glance = bell(t, 0, .05, .14, .22)
    v[8] = .17+.4*ramp(t, 0, .05)
    v[10] = -.1*glance
    v[11] = 1-.35*glance


def kickflip(v, t, away=1):
    u, after = min(t, 1), max(0, t-1)
    on = ramp(u, 0, .1)
    tuck = bell(u, .12, .32, .7, .95)
    flick = bell(u, .15, .24, .3, .46)
    down = ramp(after, 0, .04)-ramp(after, .08, .24)
    off = ramp(after, .14, .34)
    hop = bell(after, .06, .14, .18, .32)
    pitch = .32*bell(u, .12, .2, .24, .4)
    ride = on*(1-off)
    hip = mix(28.5, 37.5, ride)+36*pitch+7*tuck-10*down+7*hop
    lean = -2*tuck+4*down
    upper(v, hip, lean, 1.5*ride, max(ride, off))
    v[8] = mix(.17, .42-.2*tuck+.16*(away < 0)*ride, 1-off)
    v[10] = -.3*tuck-.2*down      # he watches the board come round
    v[9] = .06*flick-.05*down
    # Both soles follow the deck as the tail goes down, and leave it once it spins.
    for j, along in enumerate((stance.BACK, stance.FRONT)):
        (x, y, z), way = stance.planted(along, 1.42-.2*j, away, (1, 0), pitch)
        x = mix(10.4*(2*j-1), x, ride)+7*flick*j
        y = mix(5, y, ride)+15*tuck+4*flick*j+9*hop
        leg(v, j, hip, (x, y), pitch*(1-tuck)+(.3*flick if j else -.12*tuck), 5+6*tuck, max(ride, off))
        i = 24+20*j
        for k, near in ((2, 1.5-3*j), (6, 6.), (10, z*away), (14, 3.4-6.8*j)):
            v[i+k] = mix(v[i+k], away*near, ride)
        stance.point(v, j, mix(stance.STANDING[2*j:2*j+2], way, ride) if ride else (0, 0))
    wide = ride*(1-.2*tuck)
    arm(v, 0, (mix(-18, -29, wide), hip+mix(-3, 4+20*tuck+9*down, ride)), max(ride, off))
    arm(v, 1, (mix(18, 28, wide), hip+mix(-3, 7+15*tuck+12*down, ride)), max(ride, off))
    v[66:70] = [ride, 3, 80*t, 2*pi*ramp(u, .17, .72)]
    v[84:88] = [1, 0, pitch, 1]
    # It comes down his back as he jumps on, and goes up it again as he hops off.
    if u < .13:
        dismount.show(v, *dismount.spine(0, 1-u/.13), cut=dismount.UP, short=1.)
    elif after > .1:
        dismount.show(v, *dismount.spine(0, min(1, (after-.1)/.36)), cut=dismount.UP, short=1.)
        if after >= .46:
            v[67] = 0


def step_over(v, t):
    """One stride over the corner. The front shoe reaches, the other follows it down."""
    u, after = min(t, 1), max(0, t-1)
    open_ = sin(pi*min(1, u*.8+.1)) if u < 1 else 0
    open_ = max(open_, .588*(1-ramp(after, 0, .16)))
    lift = sin(pi*u)
    give = bell(after, 0, .03, .05, .18)
    hip = 28.5+2*lift-4*give
    f = ramp(u, 0, .12)
    upper(v, hip, 3.5*open_, 1.5*open_, f)
    v[8] = mix(.17, .4, open_)
    leg(v, 0, hip, (-9-15*open_, 5+7*lift*open_), -.55*open_, 4, f)
    leg(v, 1, hip, (10+13*open_, 5+9*lift), .32*open_, 7, f)
    arm(v, 0, (-18-8*open_, hip-3+12*open_), f)
    arm(v, 1, (18+7*open_, hip-3+17*open_), f)
    v[66] = .8*lift


def hop_over(v, t):
    """Nobody warned him. Both feet up, then one arm out until he trusts the floor."""
    u, after = min(t, 1), max(0, t-1)
    jump = bell(u, 0, .2, .66, 1)
    give = bell(after, 0, .035, .07, .22)
    steady = 1-ramp(after, .1, .27) if t >= 1 else ramp(u, .7, 1)
    hip = 28.5+6*jump-8*give
    f = ramp(u, 0, .1)
    upper(v, hip, 2*give-1.5*jump, 0, f)
    v[8] = .17+.28*jump
    v[10] = -.18*give
    v[11] = 1+.34*jump
    leg(v, 0, hip, (-10.4-3*jump, 5+15*jump), -.3*jump, 6+6*jump, f)
    leg(v, 1, hip, (10.4+4*jump, 5+17*jump), .12*jump, 6+7*jump, f)
    arm(v, 0, (-18-9*jump, hip-3+31*jump), f)
    arm(v, 1, (18+10*jump+15*steady*(1-jump), hip-3+29*jump+21*steady*(1-jump)), f)
    v[66] = .9*jump


def apply(v, name, t, side=1):
    if name == "brace":
        brace(v, t)
    elif name == "look_back":
        look_back(v, t)
    elif name == "kickflip":
        kickflip(v, t, side)
    elif name == "step_over":
        step_over(v, t)
    elif name == "hop_over":
        hop_over(v, t)
    elif name == "look_round":
        look_round(v, t)
    elif name == "draw_in":
        draw_in(v, t)
