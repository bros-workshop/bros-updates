"""Stretches, yoga, push-ups and tricks: a run of key poses, and everything that happens between them.

An act is written once, from a seed, when it starts. Hips lead, the head follows and the hands arrive last, so one
list of poses carries his weight and the follow-through. Nothing here runs until he plays one.
"""
from math import atan2, cos, exp, hypot, inf, pi, sin
from random import Random

from . import motion
from .motion import ease, mix

ARM = 27.
# What the hat and wand do when a pose doesn't say. magic.dress() reads the same names.
REST = dict(lift=0., crush=0., tip=(-.11, .02), off=(0., 0., 0., 0.), hold=(0., 0.), inside=0., deep=0.,
            wand=(.5, .84, .22), light=.55, length=1.)


def stand():
    v = motion.pose(0, 0, 0, 1)[:]
    v[0] = .65
    return v


def mirrored(v):
    """The same pose the other way round. Left and right limbs trade places."""
    v = v[:]
    v[24:44], v[44:64] = v[44:64], v[24:44]
    for i in (4, 8, 9, 12, 16, 82):
        v[i] = -v[i]
    for i in (24, 44):
        for k in (0, 3, 4, 8, 12, 16, 19):
            v[i+k] = -v[i+k]
    return v


def turned(way, side):
    """An angle from straight down, out to his side, over the top and a little past it."""
    a = atan2(side*way[0], -way[1])
    return a+2*pi if a < -2.2 else a


def swing(a, b, f, side):
    """Carry an arm round its shoulder. A straight line would shorten it on the way."""
    root = mix(a[:3], b[:3], f)
    if hypot(a[6]-b[6], a[7]-b[7]) < 3.:
        return root+mix(a[3:], b[3:], f)      # his hand is planted
    out, at, angle = root, root, 0.
    before = [0., 0.]
    for k in (3, 6):
        ways = [[p[k+n]-p[k+n-3] for n in range(3)] for p in (a, b)]
        angles = []
        for n, way in enumerate(ways):
            here = turned(way, side)
            if k == 6:
                here = (here-before[n]+pi) % (2*pi)-pi
            angles.append(here)
        angle += mix(*angles, f)
        reach = mix(*(hypot(*way[:2]) for way in ways), f)
        at = [at[0]+side*sin(angle)*reach, at[1]-cos(angle)*reach, at[2]+mix(ways[0][2], ways[1][2], f)]
        out = out+at
        before = angles
    return out


def reach(v, j, hand, bend=0.):
    """Put a hand somewhere and let the elbow fall where it would. bend above 0 lifts it."""
    i = 24+20*j
    side = 2*j-1
    root = [v[16]+side*8.4, v[17]-1.6, v[i+14]]
    x, y = hand[0]-root[0], hand[1]-root[1]
    far = max(.01, hypot(x, y))
    if far > ARM:
        x, y, far = x*ARM/far, y*ARM/far, ARM
    out = (max(0., 13.9**2-(far/2)**2))**.5
    # Of the two ways to bend, the one that hangs lower and further from his ribs.
    nx, ny = -y/far*out, x/far*out
    if ny-.6*side*nx > 0:
        nx, ny = -nx, -ny
    if bend:
        nx, ny = mix([nx, ny], [-nx, -ny], bend)
    z = hand[2] if len(hand) > 2 else 8.
    v[i+12:i+15] = root
    v[i+16:i+19] = root[0]+x/2+nx, root[1]+y/2+ny, (root[2]+z)/2
    v[i+19], v[i+15], v[i+11] = root[0]+x, root[1]+y, z


def _arm(v, i):
    return [*v[i+12:i+15], *v[i+16:i+19], v[i+19], v[i+15], v[i+11]]


class Act:
    def __init__(self, first=None, dress=None, slow=1., before=None):
        """dress is for all of it, unless a pose says otherwise. before is how it was when he started."""
        self.usual = {**REST, **(dress or {})}
        self.keys = [(0., 0., first or stand(), {**REST, **(before or {})}, 0., 0.)]
        self.touches = []
        self.shows = []
        self.props = []
        self.second = None
        self.length = 0.
        self.slow = slow      # how long the hands trail behind the hips

    def to(self, v, travel, hold=0., dress=None, spring=0., wind=0.):
        """Go to a pose, and stay there. dress is what the hat and wand do on the way."""
        self.keys.append((self.length, travel, v, {**self.usual, **(dress or {})}, spring, wind))
        self.length += travel+hold
        return self.length-hold

    def add(self, at, length, change):
        """change(v, u) works on the finished pose while u runs from 0 to 1."""
        self.touches.append((at, length, change))

    def show(self, at, length, paint, behind=False):
        """Something that isn't him: paint(ctx, t, v, dress), in his own units, while t runs from 0 to length."""
        self.shows.append((at, length, paint, behind))

    def prop(self, at, length, change):
        """change(dress, u, v) moves the hat or wand on their own."""
        self.props.append((at, length, change))

    def blink(self, *times):
        for at in times:
            self.add(at, .17, lambda v, u: v.__setitem__(11, v[11]*(1-sin(pi*u)**.6)))

    def look(self, at, length, yaw=0., gaze=0., roll=0., quick=.12):
        def change(v, u):
            f = ease(u*length/quick)-ease((u-1)*length/quick+1)
            v[8] += yaw*f
            v[10] += gaze*f
            v[9] += roll*f
        self.add(at, length, change)

    def tremble(self, at, length, size=.8):
        def change(v, u):
            shake = size*sin(pi*u)**.5
            t = u*length
            for i in (5, 17, 37, 57, 33, 53):
                v[i] += shake*sin(71*t+i)
            v[4] += shake*.6*sin(57*t)
        self.add(at, length, change)

    def lifted(self, at, length, height, up=.35, down=.2):
        """Off the floor, all of him."""
        def change(v, u):
            t = u*length
            f = height(t) if callable(height) else height*(ease(t/up)-ease((t-length+down)/down))
            raise_all(v, f)
        self.add(at, length, change)

    def squash(self, at, size=5.):
        """What a landing does to him: down, and a small bounce back."""
        def change(v, u):
            f = size*exp(-4.2*u)*cos(2.6*pi*u)
            v[5] -= 1.35*f
            v[17] -= f
            v[13] -= .7*f
            for i in (24, 44):
                v[i+1] -= .7*f
                v[i+13] -= f
                # An elbow or a hand on the floor stays on it.
                v[i+17] = max(min(v[i+17], 5.), v[i+17]-f)
                v[i+15] = max(min(v[i+15], 3.6), v[i+15]-1.3*f)
        self.add(at, .62, change)

    def _at(self, t):
        """The key he is on the way to, the one before it, and how far along he is."""
        n = 0
        for n, key in enumerate(self.keys):
            if n+1 == len(self.keys) or t < self.keys[n+1][0]:
                break
        start, travel, *_, spring, wind = self.keys[n]
        x = (t-start)/travel if travel else 1.
        f = ease(x)
        if wind and 0 < x < 1:
            f -= wind*sin(pi*min(1., x/.45))*(x < .45)
        if spring and x > .82:
            f += spring*sin(9.5*(x-.82)*travel)*exp(-3.4*(x-.82)*travel)
        return self.keys[max(0, n-1)], self.keys[n], f

    def pose(self, t, plain=False):
        slow = self.slow
        a, b, f = self._at(t)
        a, b = a[2], b[2]
        v = mix(a[:], b[:], f)
        v[2:4], v[11] = [0, 1], max(0., v[11])
        v[72] = max(min(a[72], b[72]), min(max(a[72], b[72]), v[72]))      # a face doesn't overshoot
        for i in (67, 73, 75):
            v[i] = b[i]
        # His feet: one after the other, and picked up when they have somewhere to go.
        for j, i in enumerate((24, 44)):
            far = hypot(a[i+8]-b[i+8], a[i+10]-b[i+10])
            if far > 1.5 and max(a[i+9], b[i+9]) < 7 and not (a[66] or b[66]):
                first = (b[i+8]-b[12])*(1 if j else -1) > (a[i+8]-a[12])*(1 if j else -1)
                own = ease(min(1., max(0., f*1.7-(0 if first else .7))))
                v[i+8:i+11] = mix(a[i+8:i+11], b[i+8:i+11], own)
                v[i+9] += min(6.5, .5*far)*sin(pi*own)
                v[i+3] -= .02*min(12., far)*sin(pi*own)*(1 if j else -1)
                v[i+5] += min(4., .3*far)*sin(pi*own)
        a, b, f = self._at(t-.045*slow)
        v[16:20] = mix(a[2][16:20], b[2][16:20], f)
        a, b, f = self._at(t-.10*slow)
        v[4:6], v[8:11] = mix(a[2][4:6], b[2][4:6], f), mix(a[2][8:11], b[2][8:11], f)
        ghost = self._at(t-.17*slow)
        trail = mix(ghost[0][2][4], ghost[1][2][4], ghost[2])
        v[82] = mix(a[2][82], b[2][82], f)+max(-.4, min(.4, .035*(trail-v[4])))
        a, b, f = self._at(t-.09*slow)
        for side, i in ((-1, 24), (1, 44)):
            limb = swing(_arm(a[2], i), _arm(b[2], i), f, side)
            shoulder = [v[16]+mix(a[2][i+12]-a[2][16], b[2][i+12]-b[2][16], f),
                        v[17]+mix(a[2][i+13]-a[2][17], b[2][i+13]-b[2][17], f), limb[2]]
            planted = limb[7] < 7 and hypot(a[2][i+19]-b[2][i+19], a[2][i+15]-b[2][i+15]) < 3
            move = [0., 0.] if planted else [shoulder[0]-limb[0], shoulder[1]-limb[1]]
            v[i+12:i+15] = shoulder
            v[i+16:i+19] = limb[3]+move[0], limb[4]+move[1], limb[5]
            v[i+19], v[i+15], v[i+11] = limb[6]+move[0], limb[7]+move[1], limb[8]
        dress = {}
        for key, first in a[3].items():
            last = b[3][key]
            if isinstance(first, (tuple, list)):
                dress[key] = mix(list(first), list(last), f)
            elif isinstance(first, (int, float)):
                dress[key] = mix(first, last, f)
            else:
                dress[key] = last if f > .5 else first
        v[0] = t
        breathe(v, t)
        for at, length, change in self.touches:
            if at <= t < at+length:
                change(v, (t-at)/length if length < inf else t-at)
        for at, length, change in self.props:
            if at <= t < at+length:
                change(dress, (t-at)/length, v)
        if self.second:
            other, at, front = self.second
            if at <= t < at+other.length:
                dress["second"] = *other.pose(t-at), front <= t
        dress["show"] = [(paint, t-at, behind) for at, length, paint, behind in self.shows if at <= t < at+length]
        return v, dress


def raise_all(v, dy):
    for i in (5, 13, 17, 25, 29, 33, 37, 39, 41, 45, 49, 53, 57, 59, 61):
        v[i] += dy
    v[66] = max(v[66], min(1., dy/9.))


def breathe(v, t):
    """He breathes through all of it. Planted hands and feet stay where they are."""
    lift = 1.2*sin(2*pi*t/3.1)
    v[17] += lift
    v[5] += 1.1*lift
    for i in (24, 44):
        v[i+13] += lift
        v[i+17] += .7*lift
        if v[i+15] > 8:
            v[i+15] += .5*lift


class Run:
    """What makes this time different from the last: a seed for the small things and a turn for the big one."""
    def __init__(self, options):
        self.rng = Random(options.get("seed", 1))
        self.turn = options.get("turn", 0)
        self.held = options.get("held")
        # What he goes back to. On the floor he gets up first and sits down again after. A landing is just a landing.
        self.home = None if options.get("landed") else self.held and list(self.held)
        self.low = bool(self.home) and self.home[13] < 20
        self.deck = options.get("deck", "house")
        self.hat = bool(options.get("hat"))

    def some(self, a, b):
        return self.rng.uniform(a, b)

    def maybe(self, odds):
        return self.rng.random() < odds

    def side(self):
        return self.rng.choice((-1, 1))
