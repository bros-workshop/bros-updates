"""The top hat and wand: where his pose puts them. wear[16] on, as magic.glsl reads it."""
from math import sqrt

from .motion import setlimb

WAND = 33.
RAKE = -.11, .02     # a little to one side, because he likes himself in it


def dress(v, act, gathered, folded=0., busy=False):
    """act is what a trick asks for. With nothing asked he wears the hat and lets the wand hang from his hand."""
    busy = busy or (v[67] and not act)
    act = act or {}
    hand = 24 if act.get("hand") == "left" else 44
    side = 1 if v[hand+19] >= v[16] else -1
    way = act.get("wand", (.50*side, .84, .22))
    size = sqrt(sum(a*a for a in way)) or 1.
    here = (1-gathered)*(1-v[65])*(not busy)      # up his sleeve while his hands have something else to do
    return [act.get("lift", 0.), max(act.get("crush", 0.), gathered, folded), *act.get("tip", RAKE),
            *act.get("off", (0., 0., 0., 0.)),
            v[hand+19], v[hand+15], v[hand+11], WAND*here*act.get("length", 1.),
            *(a/size for a in way), act.get("light", .55)*here*min(1., act.get("length", 1.)*4),
            *act.get("hold", (0., 0.)), act.get("inside", 0.), float(act.get("deep", 0.) > .5)]


def bow(v):
    """Wand out to the side, the other hand across him, and the hat goes with his head."""
    v[12:15], v[16:19] = (-3, 26.5, -3), (5, 41, 6)
    v[4:6], v[8:12] = (10, 59.5), (.14, -.24, -.28, 0)
    v[72] = 1
    setlimb(v, 0, (-8, 26.5, -3), (-12, 16, 0), (-13, 5, 0), 0, (-3, 41, 6), (-12, 33, 11), (5, 34, 17))
    setlimb(v, 1, (2, 26.5, 0), (7, 16, 3), (9, 5, 3), 0, (13, 40, 6), (24, 40, 6), (35, 45, 8))
    return {"wand": (.86, .50, .10), "tip": (-.13, .13), "light": .8}


def raise_wand(v):
    """The moment before something happens."""
    v[12:15], v[16:19] = (-2, 28, 0), (-1, 48, 0)
    v[4:6], v[8:12] = (-4, 73.5), (.42, .10, .10, 1)
    setlimb(v, 0, (-7, 28, 0), (-10, 16.4, 2), (-13, 5, 2), 0, (-10, 47, 3), (-21, 38, 6), (-28, 47, 11))
    setlimb(v, 1, (3, 28, 0), (7, 16.4, 3), (10, 5, 3), 0, (8, 47, 3), (22, 47, 7), (32, 57, 11))
    return {"wand": (.34, .94, .10), "light": 1.25}


KEYS = {"bow": bow, "raise the wand": raise_wand}
