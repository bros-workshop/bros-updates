"""His board goes where he goes: he sits on it, carries it, scoots along on it, and lays it over a gap to walk across.

A trip is a run of parts on one clock. Each part draws him and the board where they stand on the line, in his own units
from where he started, and the picture follows a point between them. The board is only ever where a hand, his seat, the
ground or his back has it.
"""
from functools import lru_cache
from math import acos, pi, sin

from . import dismount, rail, stance
from .dismount import BESIDE, CATCH, CAUGHT, HOLD, KICK, OVER, SET_OFF, TIPPED, TUCKED, UPRIGHT, Path, ramp
from .motion import ease, mix, pose, setlimb

NEAR = 21.              # how far in front of the board his shoes stand
INCH = 3.4              # how far it rolls under him while he sits
SEAT = 20.2             # his hips, on the deck
WALL = 66.              # how far from a wall he stops to lean it there
STEP_UP = 5.6           # what he comes closer once it is down
TOP = 19.3              # an ankle, on the deck
X = (4, 12, 16, *(i+k for i in (24, 44) for k in (0, 4, 8, 12, 16, 19)))
FRONTAL = .25, .93


def slide(v, dx):
    for i in X:
        v[i] += dx
    if v[67] == 1:
        v[70] += dx


def lay(v, x, theta=0., tail=False):
    dismount.show(v, *dismount.on_ground(x, theta, tail))


# On it ------------------------------------------------------------------------------------------------------------

def deck_sit(v, x=0., roll=0., up=0., feet=None):
    """Side on to us, a hand behind him and one on his knee. His shoes stay put while the board rolls. up lifts them."""
    at = x+roll
    lay(v, at)
    v[1], v[66] = 1, 0
    v[12:15] = at, SEAT, -1
    v[16:19] = at-3.2-.5*roll, SEAT+20.6, -2
    v[4:6] = at-1.6-.9*roll, SEAT+45.6
    v[8:12] = .24, -.03-.012*roll, -.05, 1
    v[82] = -.03*roll
    stood = feet or ((x-9.4, 4.6, NEAR-2), (x+18.6, 4.6, NEAR-1))
    for j, s in enumerate((-1, 1)):
        fx, fy, fz = stood[j]
        root = at+s*5.2, SEAT, 2.5
        knee = mix(((at+s*5.2+fx)*.5+1.4*s-1, 24.6-1.2*j, 13.8), (at+s*6.6+1.5, 21.6, 15.), up)
        foot = mix((fx, fy, fz), (at+s*7+5, 16.5, 24.), up)
        sh = v[16]+s*8.2, v[17]-1.6, -2-1.5*s
        hand = (knee[0]+1.4, knee[1]+7.4, knee[2]+3.) if j else (at-25., 18.8, -5.)
        elbow = (sh[0]+8.4, sh[1]-11, 7.) if j else (sh[0]-9.6, sh[1]-11.5, -5.)
        setlimb(v, j, root, knee, foot, .5*up, sh, elbow, hand)
        stance.point(v, j, mix((s*.3+.1, .95), (s*.2, .98), up))


def swing(v, phase):
    """An inch back and an inch forward with every breath, over whatever the breath does. It starts from rest."""
    still, rolled = v[:], v[:]
    deck_sit(still)
    deck_sit(rolled, 0., INCH*sin(2*pi*phase))
    for i in (*range(4, 64), 70, 82):
        v[i] += rolled[i]-still[i]


def rock(v, t, way):
    """What he sits on has just moved with him on it. The board runs on a little and he hangs on."""
    fade = ease(t/.08)*(1-ease((t-.7)/.9))
    still, rolled = v[:], v[:]
    deck_sit(still)
    deck_sit(rolled, 0., way*8*fade*sin(9.5*t))
    for i in (*range(4, 64), 70, 82):
        v[i] += rolled[i]-still[i]
    i = 44
    up = ease(t/.14)*(1-ease((t-.75)/.6))
    x, y, z = v[i+12], v[i+13], v[i+14]
    v[i+19], v[i+15], v[i+11] = mix((v[i+19], v[i+15], v[i+11]), (x+21, y+15+3*sin(9.5*t), 6), up)
    v[i+16:i+19] = mix(v[i+16:i+19], (x+13, y+2, 5), up)
    v[8] = mix(v[8], .42, up)
    v[10] -= .12*up


# On his feet ------------------------------------------------------------------------------------------------------

def ankles(v):
    return [tuple(v[i+8:i+11]) for i in (24, 44)]


def tread(was, steps, t):
    """Where his feet are: each step is (from, until, foot, place, how high), starting where they stood."""
    feet, tips = ankles(was), [0., 0.]
    for a, b, j, place, high in steps:
        u = min(1., max(0., (t-a)/(b-a)))
        # A big step goes up before it goes anywhere.
        x, _, z = mix(feet[j], place, ease((u-.24)/.76) if high > 15 else ease(u))
        low, to, e = feet[j][1], place[1], ease(u)
        # Up onto something it lifts first, and down from it it clears the end first.
        e = 1-(1-e)**3 if to > low+6 else e**4 if to < low-6 else e
        feet[j] = x, mix(low, to, e)+high*sin(pi*u), z
        if 0 < u < 1:
            tips[j] = -.32*sin(pi*u)*(1 if place[0] > x else -.6)
    return feet, tips


def afoot(v, x, feet, tips, *, hip=28.5, lean=1.2, look=(.45, 0, 0), arms=0., aside=0., toes=((1, 0), (1, 0)), turn=0.,
          hands=None):
    """Standing or stepping in profile. arms opens them for balance."""
    chest = hip+19.6
    near = mix((x+lean-9, chest-23, 15.), (x+lean-22, chest-6, 14.), arms)
    far = mix((x+lean+10, chest-23, -12.), (x+lean+23, chest-5, -12.), arms)
    dismount.stood(v, 0, x, hip, (lean, chest), (lean*1.4, chest+25.4), list(zip(feet, tips)), hands or [near, far],
                   list(look), toes, aside=aside, turn=turn, knees=((1, 0, .25), (1, 0, -.25)))
    v[1] = v[66] = 1


class Trip:
    """The parts, one after another, and where the picture is centered at any moment."""

    def __init__(self, girth, side, calm):
        self.girth, self.side, self.calm = girth, side, calm
        self.fat = .5*max(0., girth-10.7)
        self.reach = self.fat-BESIDE        # from him to the middle of a board he picks up or puts down
        self.parts, self.length, self.x = [], 0., 0.

    def part(self, seconds, draw, eye, blend=.18):
        """draw(v, t, was) and eye(t) for so many seconds. was is the picture the part before it ended with."""
        self.parts.append((self.length, seconds, draw, eye, blend))
        self.length += seconds

    def find(self, t):
        n = 0
        while n+1 < len(self.parts) and t >= self.parts[n+1][0]:
            n += 1
        return n, min(self.parts[n][1], max(0., t-self.parts[n][0]))

    @lru_cache(64)
    def ending(self, n):
        v = pose(0, 0, 0, 1)
        self.draw(v, n, self.parts[n][1])
        return tuple(v)

    def draw(self, v, n, t):
        _, _, change, _, blend = self.parts[n]
        was = list(self.ending(n-1)) if n else None
        change(v, t, was)
        if was and t < blend:
            f = ease(t/blend)
            v[4:64] = mix(was[4:64], v[4:64], f)
            v[82] = mix(was[82], v[82], f)
            v[1], v[66] = mix(was[1], v[1], f), mix(was[66], v[66], f)
            shoes = [w[88:92] if any(w[88:92]) else list(stance.STANDING) for w in (was, v)]
            v[88:92] = mix(*shoes, f)

    def eye(self, t):
        n, t = self.find(t)
        return self.parts[n][3](t)

    def sample(self, v, t, eye):
        n, inside = self.find(t)
        self.draw(v, n, inside)
        slide(v, -eye)

    # The parts ----------------------------------------------------------------------------------------------------

    def off(self, path, begin, until, rate=1., blend=.18, eye=None):
        """A stretch of the dismount, forward or back."""
        way = 1 if until > begin else -1

        def clock(t):
            return begin+way*t*rate

        def draw(v, t, was):
            c = clock(t)
            dismount.off(v, c, path, 1, self.girth, self.calm)
            slide(v, path.middle(c))
        self.part(abs(until-begin)/rate, draw, eye or (lambda t: path.middle(clock(t))), blend)

    def holding(self, walk=0.):
        """He stands at self.x with it under his arm, and walks this far."""
        return Path(self.x+self.reach, self.girth, walk, still=True)

    def take_out(self):
        """From behind his back, the way it goes in."""
        path = self.holding()
        self.off(path, path.there+1.1, path.there+.05, blend=0)

    def put_away(self):
        path = self.holding()
        self.off(path, path.there+.05, path.there+1.1)

    def carry(self, walk):
        path = self.holding(walk)
        self.off(path, SET_OFF-.05, path.there)
        self.x += walk

    def rise(self):
        """Up off the deck and back to its tail, still looking at it. The board stands at self.x."""
        x, tail = self.x, self.x+OVER
        out = NEAR+1.6*self.fat
        steps = ((.30, .58, 0, (x-32, 4.6, out), 6), (.50, .80, 1, (x-15, 4.6, out), 6), (.74, 1.04, 0, (tail-5, 4.4, out), 6),
                 (.94, 1.3, 1, (tail+8, 25., -5.), 10))

        def draw(v, t, was):
            self.up(v, t, x, steps, tail)
            v[82] -= UPRIGHT*ease((t-.6)/.6)
        path = Path(x, self.girth, 0., still=True)
        self.part(1.3, draw, lambda t: mix(x, path.middle(KICK-.3), ease(t/1.3)), 0)
        self.off(path, KICK-.3, SET_OFF-.35, blend=.2)
        self.x = x-self.reach

    def up(self, v, t, x, steps, to, aside=11.):
        """Standing up from the deck at x and stepping away to `to`."""
        seat = v[:]
        deck_sit(seat, x)
        feet, tips = tread(seat, steps, t)
        stand = ease(t/.5)
        gone = ease((t-.34)/(steps[-1][1]-.34))
        afoot(v, mix(x+3, to, gone), feet, tips, hip=28.5-1.5*sin(pi*gone), lean=mix(4, 1.5, gone), arms=.35*sin(pi*gone),
              look=(.45, -.03, -.16*sin(pi*gone)), aside=(aside+2*self.fat)*(1-ease((gone-.75)/.25)))
        if stand < 1:
            # Forward over his shoes first, then up.
            v[4:64] = mix(seat[4:32]+list(feet[0])+seat[35:52]+list(feet[1])+seat[55:64], v[4:64], stand)
            for i in (4, 16, 36, 56):
                v[i] += 5*sin(pi*stand)
            for i in (5, 17):
                v[i] -= 4*sin(pi*stand)
        v[88:92] = mix(mix([*FRONTAL, *FRONTAL], [1, 0, 1, 0], ease((t-.3)/.4)), v[88:92], ease((t-.6)/.3))
        lay(v, x)

    def drop(self):
        """Out from under his arm, tail down, and it falls on its wheels in front of him."""
        path = self.holding()
        x, his = self.x+self.reach, self.x
        fall, down = .30, (TUCKED+.02-CATCH)/1.05
        near = path.middle(TUCKED)

        def eye(t):
            return mix(near, x-HOLD, ease((t+down-.33)/.6))
        self.off(path, TUCKED+.02, CATCH, rate=1.05, eye=lambda t: eye(t-down))

        def draw(v, t, was):
            dismount.off(v, CATCH, path, 1, self.girth, self.calm)
            slide(v, path.middle(CATCH))
            shoes = v[32], v[52]
            u = min(1., t/fall)
            theta = CAUGHT*(1-u**1.9)
            after = t-fall
            if after > 0 and not self.calm:
                theta = .055*abs(sin(pi*after/.13))*(1-ease(after/.26))
            lay(v, x, theta, theta > TIPPED)
            free = his+13, 27., 17.
            i = 24
            hand = mix((v[i+19], v[i+15], v[i+11]), free, ease(t/.2))
            v[i+16:i+19] = dismount.limb(v[i+12:i+15], hand, (-1, .1, .5), 13.4, 13.)
            v[i+19], v[i+15], v[i+11] = hand
            v[10] -= .2*ease(t/.2)
            # He steps up to it as it lands.
            slide(v, STEP_UP*ease(t/.34))
            v[70] = x if theta == 0 else v[70]-STEP_UP*ease(t/.34)
            for j, (at, far) in enumerate(((.18, .42), (.02, .24))):
                u = ease((t-at)/(far-at))
                v[32+20*j] = shoes[j]+STEP_UP*u
                v[33+20*j] += 3*sin(pi*u)
            v[5] -= 1.6*sin(pi*min(1, max(0, after/.2)))
            v[82] = mix(v[82], -UPRIGHT, ease(t/.3))
            over = ease(t/.28)      # he bends to it a little and watches it land
            for k, much in ((4, 4.4), (16, 2.6), (36, 2.6), (56, 2.6)):
                v[k] += much*over
        self.part(fall+.3, draw, eye, 0)
        self.x += STEP_UP

    def sit_down(self, board):
        """Round in front of it from wherever he stands, and down on the deck."""
        def way(was):
            """A foot that hovers over the tail goes round the end of it, and so does one that is behind the board."""
            from_, out, at = was[12]-board, NEAR+self.fat, 0.
            steps, stood = [], ankles(was)
            if max(f[1] for f in stood) < 12:
                return (.0, .36, 1, (board+.5*from_, 4.6, out), 19), (.26, .72, 0, (board-9.4, 4.6, NEAR-2), 27), (
                    .62, .96, 1, (board+18.6, 4.6, NEAR-1), 6)
            high = 0 if stood[0][1] > stood[1][1] else 1
            places = [(high, -49-1.4*self.fat, 13)]
            if stood[1-high][2] < 0:
                places.append((1-high, -65, 24))
            places += [(0, -28, 6), (1, -3, 6)] if high else [(0, -26, 6), (1, -3, 6)]
            for j, x, lift in (*places, (0, -9.4, 5), (1, 18.6, 6)):
                steps.append((at, at+.27, j, (board+x, 4.6, out if x < -10 else NEAR-2+j), lift))
                at += .2
            return steps

        def draw(v, t, was):
            from_ = was[12]
            steps = way(was)
            over = steps[-1][1]
            late = .26*(ankles(was)[1][2] < -12)      # that foot has to come round first
            feet, tips = tread(was, steps, t)
            gone = ease(t/over)
            t -= over-.96
            afoot(v, mix(from_, board+3, gone), feet, tips, hip=28.5-1.5*sin(pi*gone), lean=2.5, arms=.3*sin(pi*gone),
                  look=(.45-.2*ease((t-.7)/.3), -.02, -.14*sin(pi*gone)), aside=mix(was[14], 11+2*self.fat, ease((gone-late)/.4)))
            down = ease((t-.86)/.52)
            if down:
                seat = v[:]
                deck_sit(seat, board, feet=feet)
                v[4:64] = mix(v[4:64], seat[4:64], down)
                for i in (4, 16, 36, 56):
                    v[i] += 5*sin(pi*down)
                bounce = .9*sin(pi*min(1, max(0, (t-1.3)/.24)))*(not self.calm)
                for i in (5, 13, 17):
                    v[i] -= bounce
            v[88:92] = mix([1, 0, 1, 0], [-.2, .95, .4, .95], ease((t-.6)/.4))
            v[82] -= UPRIGHT*(1-ease((gone-.2)/.6))
            lay(v, board)
        at = self.eye(self.length)
        seconds = .64+way(self.ending(len(self.parts)-1))[-1][1]
        self.part(seconds, draw, lambda t: mix(at, board, ease(t/(seconds-.3))), .2)
        self.x = board

    def ride(self, length, walk, until):
        """The ride as ever, from where he stands or sits. After it he may carry the board some way."""
        path = Path(length, self.girth, walk)
        opt = dict(length=length, walk=walk, girth=self.girth, side=self.side, calm=self.calm)
        begun = rail.MOUNT if self.parts else 0.

        def draw(v, t, was):
            v[:] = rail.ride(begun+t, opt, v[2], v[3])
            slide(v, path.middle(max(0., begun+t-rail.MOUNT)))
        self.part(rail.MOUNT+until-begun, draw, lambda t: path.middle(max(0., begun+t-rail.MOUNT)), 0)
        self.x = length-self.reach+walk

    def step_on(self):
        """Up off the deck, and one foot back on it to ride away."""
        there = rail.ride(rail.MOUNT, dict(length=400, girth=self.girth, side=self.side), 0, 1)
        back, front = ankles(there)
        steps = (.34, .70, 1, front, 14), (.58, 1.0, 0, back, 5 if back[2] > 0 else 29)

        def draw(v, t, was):
            self.up(v, t, 0., steps, there[12])
            f = ease((t-.62)/.42)
            feet = ankles(v)
            v[4:64] = mix(v[4:64], there[4:64], f)
            v[88:92] = mix(v[88:92], there[88:92], f)
            for i, foot in zip((24, 44), feet):
                v[i+8:i+11] = foot
        self.part(1.06, draw, lambda t: 0., 0)

    def prop(self, wall):
        """Tail on the ground, nose against the wall. It stays, until he has let go of it and looks away."""
        path = self.holding()
        x, his = self.x+self.reach, self.x
        near = path.middle(TUCKED)
        middle = (his+wall)/2
        down = (TUCKED+.02-CATCH)/1.05
        self.off(path, TUCKED+.02, CATCH, rate=1.05, eye=lambda t: mix(near, middle, ease(t/down)))
        foot = dismount.spot(dismount.on_ground(x, CAUGHT, True), (-55.5, 1, 0))[0]

        def leaning(at):
            """Its tail there, its nose where the wall is."""
            theta = acos(min(1., max(0., (wall-at-1)/111.)))
            return dismount.on_ground(x+at-foot, theta, True)
        slip = 11.
        far = .95

        def draw(v, t, was):
            dismount.off(v, CATCH, path, 1, self.girth, self.calm)
            slide(v, path.middle(CATCH))
            upright = dismount.on_ground(x, CAUGHT, True)
            slid = slip*(ease((t-1.95)/.24)**1.6-ease((t-2.5)/.4))
            board = leaning(foot-slid)
            set_ = ease(t/.4)*(1-ease((t-far-3.05)/.4))
            board = mix(upright[0], board[0], set_), dismount.between(upright[1], board[1], set_)
            rail_ = dismount.regrip(board, 0, 2*self.fat)
            i = 24
            holds = 1-ease((t-.5)/.3)+ease((t-2.02)/.16)-ease((t-far-1.95)/.3)+ease((t-far-2.85)/.3)
            proud = ease((t-.8)/.3)*(1-ease((t-1.98)/.12))
            stay = ease((t-far-2.)/.3)*(1-ease((t-far-2.75)/.3))
            free = mix((his+10, 30., 17.), (his+20, 48., 16.), stay)
            hand = mix(free, rail_, min(1., max(0., holds)))
            v[i+16:i+19] = dismount.limb(v[i+12:i+15], hand, (-1, .1, .5), 13.4, 13.)
            v[i+19], v[i+15], v[i+11] = hand
            i = 44
            far_hand = mix((v[i+19], v[i+15], v[i+11]), (his+22, 45., -10.), stay)
            v[i+16:i+19] = mix(v[i+16:i+19], (his+13, 36., -11.), stay)
            v[i+19], v[i+15], v[i+11] = far_hand
            # He looks at us, pleased. Then he hears it.
            caught = ease((t-2.02)/.12)*(1-ease((t-2.9)/.3))
            v[8] = mix(v[8], .02, proud)
            v[10] += .10*proud-.16*caught
            v[9] += .10*proud
            v[72] = float(.95 < t < 1.9)
            v[5] -= 1.8*sin(pi*min(1., max(0., (t-1.05)/.4)))+2.4*caught
            back = 3.4*(proud+stay)-3.*caught
            for k in (4, 16, 36, 40, 56, 60):
                v[k] -= back*(.6 if k in (40, 60) else 1)
            v[82] = mix(v[82], -.3, ease(t/.3))
            v[32] -= 4*caught
            v[52] -= 4*caught
            dismount.show(v, *board)
        self.part(far+3.5, draw, lambda t: middle, 0)
        # And it comes along after all.
        self.off(path, CATCH, path.there+1.1, blend=0, eye=lambda t: mix(middle, path.middle(CATCH+t), ease((t-.1)/.6)))

    def scoot(self, length):
        """Like an office chair: he walks his feet along the ground, then lifts them and lets it roll."""
        beat, first = .5, .34
        count = max(2, round(length/58))
        pushing = count*beat
        far = .55*length
        fast = 1.3*far/pushing
        coast = 2*(length-far)/fast

        def where(t):
            t -= first
            if t <= 0:
                return 0.
            if t < pushing:
                u = t/pushing
                return far*(u**1.3-.42*sin(2*pi*count*u)/(2*pi*count)*min(1, 4*u, 4*(1-u)))
            t = min(coast, t-pushing)
            return far+fast*t-fast*t*t/(2*coast)
        off = -9.4, 18.6
        steps = []
        for k in range(count):
            a = first+k*beat
            steps.append((a-.42*beat, a, (k+1) % 2, (where(a+.5*beat)+off[(k+1) % 2]+5, 4.6, NEAR+3), 5))
        done = first+pushing
        end = done+coast
        steps += [(done, done+.2, j, (length+off[j], 4.6, NEAR-2+j), 0) for j in (0, 1)]
        rest = pose(0, 0, 0, 1)
        deck_sit(rest)

        def draw(v, t, was):
            x = where(t)
            feet, _ = tread(rest, steps, t)
            up = ease((t-done+.12)/.24)*(1-ease((t-end+.42)/.36))
            fun = ease((t-done)/.3)*(1-ease((t-end+.5)/.4))
            deck_sit(v, x, up=up, feet=feet)
            pull = where(t+.05)-2*x+where(t-.05)          # he hangs back as it goes, and tips forward as it stops
            tilt = max(-4.5, min(4.5, -5.5*pull))-3.4*fun
            for i, much in ((16, 1), (4, 1.7), (36, 1), (56, 1), (40, .7), (60, .7)):
                v[i] += tilt*much
            v[8] = mix(.24, .46, ease(t/.3))-.2*ease((t-end+.1)/.3)
            v[9] -= .02*tilt
            v[72] = float(fun > .5)
            v[82] -= .35*min(1., (x-where(t-.05))/6)
            i = 44
            wave = x+30, SEAT+36+2.5*sin(9*t), 9.
            v[i+19], v[i+15], v[i+11] = mix((v[i+19], v[i+15], v[i+11]), wave, fun)
            v[i+16:i+19] = mix(v[i+16:i+19], (x+21., SEAT+20., 9.), fun)
        self.part(end+.3, draw, where, 0)
        self.x = length

    def cross(self, board):
        """He laid it over the gap. One foot to try it, a careful look down in the middle, and over."""
        his = self.x
        tail = board-55.5
        feet = ((.12, .34, 1, (tail-8.5, TOP+.3, 0.), 5), (.42, .52, 1, (tail-12, TOP+6, 1.), 0), (.52, .60, 1, (tail-8.5, TOP+.3, 0.), 0),
                (.74, 1.10, 1, (board-27, TOP, -2.), 8), (1.10, 1.50, 0, (board-3, TOP, 4.), 7),
                (2.02, 2.40, 1, (board+17, TOP, -3.), 6), (2.40, 2.86, 0, (board+61+1.2*self.fat, 5., 5.), 12), (2.84, 3.16, 1, (board+67, 5., -5.), 9))
        end = board+62.

        def draw(v, t, was):
            at, tips = tread(was, feet, t)
            tested = ease((t-.1)/.2)*(1-ease((t-.66)/.2))
            x = his+3*tested
            for a, b, to in ((.74, 1.1, board-41), (1.1, 1.5, board-15), (2.02, 2.42, board+8), (2.4, 2.84, board+48), (2.84, 3.2, end)):
                x = mix(x, to, ease((t-a)/(b-a)))
            high = .5*(min(at[0][1], TOP)+min(at[1][1], TOP))-5
            on = ease((t-.8)/.4)*(1-ease((t-2.7)/.4))
            peek = ease((t-1.5)/.2)*(1-ease((t-1.98)/.18))
            rock = 0 if self.calm else on*sin(7.5*t)
            afoot(v, x, at, tips, hip=28.2+high-1.6*on-2.2*peek, lean=1.5+2.5*tested+3*peek+.9*rock-3*ease((t-2.8)/.35), arms=.9*on+.25*tested,
                  look=(.45-.12*peek, .05*rock, -.2*tested-.12*on-.32*peek))
            v[82] -= UPRIGHT*(1-ease((t-.7)/.6))
            i = 24
            v[i+15] += 3*rock
            v[i+35] -= 3*rock
            lay(v, board)
        begun = self.eye(self.length)

        def eye(t):
            return mix(begun, board+HOLD, ease((t-.7)/2.1))
        self.part(3.25, draw, eye, .15)
        self.x = end

    def take_along(self, board):
        """The end of it is right behind his hand. He lifts it by that and swings it up under his arm."""
        his = self.x
        goal = dismount.carried(his, self.girth)
        long = 1.3

        def draw(v, t, was):
            low = ease(t/.34)*(1-ease((t-.44)/.42))
            up = ease((t-.34)/.3)
            home = ease((t-.46)/.42)
            round_ = ramp(t, .74, 1.06)
            stand = dict(hip=28.5-7.5*low, lean=-1.5+2.7*home-3*low, look=(.45-.75*low, .04*low, -.28*low), aside=-5*sin(pi*min(1, t/long)))
            afoot(v, his, ankles(was), (0, 0), **stand)
            flat, turn = dismount.on_ground(board, .27*up)
            center = mix(flat, goal[0], home)
            out = ease((t-.3)/.24)*(1-ramp(t, .92, 1.2))
            held = (center[0], center[1]-(6-3*sin(pi*home))*out+4*sin(pi*home), center[2]+(12+.8*self.fat)*out), dismount.between(turn, goal[1], home)
            i = 24
            free = v[i+19], v[i+15], v[i+11]
            palm = .56*self.fat     # along its rail to where it ends up
            rail_ = ease(home/.3)
            grab = dismount.spot(held, (mix(56.5+1.4*palm, -4, home), mix(.5, 3.2+palm, rail_), mix(6, 15.4+1.2*palm, rail_)))
            under = dismount.regrip(held, round_, 2*self.fat)
            hand = mix(mix(free, grab, ease(t/.32)), under, ramp(home, .7, 1))
            v[i+16:i+19] = dismount.limb(v[i+12:i+15], hand, (-1, .4, .8), 13.4, 13., 1.1)
            v[i+19], v[i+15], v[i+11] = hand
            dismount.elbow_over(v, 0, held, round_, 2*self.fat)
            dismount.show(v, *held)
        begun = self.eye(self.length)
        self.part(long, draw, lambda t: mix(begun, his, ease((t-.45)/.6)), .15)


def carry(length, girth, side, calm, begin, end):
    """From one spot on a line to another with the board under his arm."""
    trip = Trip(girth, side, calm)
    if begin == "deck":
        trip.rise()
    else:
        trip.take_out()
    return finish(trip, length, end)


def finish(trip, length, end):
    """The rest of the way with it under his arm, and then he sits on it or puts it away."""
    if end == "deck":
        trip.carry(length-trip.reach-trip.x)
        trip.drop()
        trip.sit_down(length)
    else:
        trip.carry(length-trip.x)
        trip.put_away()
    return trip


def cruise(length, girth, side, calm, begin, end, share=1.):
    """A ride. With a share under 1 he gets off early and carries the board the rest."""
    trip = Trip(girth, side, calm)
    if begin == "deck":
        trip.step_on()
    rolled = length*share
    if end == "deck" and share == 1:
        trip.ride(rolled, 0., KICK-.25)
        trip.sit_down(length)
        return trip
    walk = length-rolled+(0 if end == "deck" else trip.reach)
    path = Path(rolled, girth, walk)
    trip.ride(rolled, walk, path.there+(0 if end == "deck" else 1.1))
    if end == "deck":
        trip.drop()
        trip.sit_down(length)
    return trip


def scoot(length, girth, side, calm):
    trip = Trip(girth, side, calm)
    trip.scoot(length)
    return trip


def bridge(length, girth, side, calm, begin, end, gap):
    trip = Trip(girth, side, calm)
    if begin == "deck":
        trip.rise()
    else:
        trip.take_out()
    trip.carry(gap-trip.reach-trip.x)
    trip.drop()
    trip.cross(gap)
    trip.take_along(gap)
    return finish(trip, length, end)


def lean_on(length, girth, side, calm, begin):
    """He walks up to a wall with it and leans it there. The wall is WALL past where he stops."""
    trip = Trip(girth, side, calm)
    if begin == "deck":
        trip.rise()
    else:
        trip.take_out()
    trip.carry(length-trip.x)
    trip.prop(length+WALL)
    return trip


JOURNEYS = {"carry": carry, "cruise": cruise, "scooter": scoot, "bridge": bridge, "lean_on": lean_on}
NAMES = {"deck_sit", "surf", *JOURNEYS}
OFF = 6.05              # on the clock of the ride, where he steps down
SURF = (dismount.STOWED+.2-OFF)/1.12     # from there until his hands are empty


def surf(v, t, opt):
    """What he sat on slides away under him. Up, onto the board, and he rides it out until it stops, at opt["over"].

    opt["lean"] is how hard it is going, from -1 to 1."""
    still = dict(length=0., still=True, girth=opt.get("girth", 10.7), side=opt.get("side", 1))
    over = opt.get("over")
    v[:] = rail.ride(min(t, rail.MOUNT+.3), still, v[2], v[3])
    v[0] = t
    on = ease((t-.7*rail.MOUNT)/.4)
    low, lean, sway = .55+.45*abs(opt["lean"]), opt["lean"]+.10*sin(5.3*t), sin(7.1*t)
    for i in (5, 13, 17, 25, 37, 41, 45, 57, 61):
        v[i] -= on*3.4*low
    v[4] += on*13*lean
    v[9] -= on*.30*lean
    v[10] -= .10*on
    v[12] -= on*6*lean
    v[16] += on*8*lean
    v[82] += on*.34*lean
    v[72] = float(on == 1 and abs(opt["lean"]) > .55)
    for i, way in ((24, -1), (44, 1)):
        v[i] -= on*6*lean
        v[i+4] -= on*3*lean
        v[i+12] += on*8*lean
        shoulder = v[i+12], v[i+13]
        v[i+16:i+19] = mix(v[i+16:i+19], (shoulder[0]+way*13, shoulder[1]-1-way*8*lean, way*5), on)
        hand = shoulder[0]+way*25, shoulder[1]+2-way*(16*lean+2*sway), way*7
        v[i+19], v[i+15], v[i+11] = mix((v[i+19], v[i+15], v[i+11]), hand, on)
    if opt.get("held") and t < .34:
        f = ease(t/.34)
        v[4:64] = mix(opt["held"][4:64], v[4:64], f)
    if over is not None and t > over:
        was, c = v[:], OFF+(t-over)*1.12
        v[:] = pose(c, 1, v[2], v[3])
        dismount.off(v, c, Path(0., still["girth"], still=True), still["side"], still["girth"], opt.get("calm", False))
        f = ease((t-over)/.3)
        if f < 1:
            v[4:64] = mix(was[4:64], v[4:64], f)
            v[82] = mix(was[82], v[82], f)
            v[88:92] = mix(was[88:92], v[88:92], f)


def surf_eye(t, over):
    """How far the picture is from where he was sitting."""
    return Path(0., still=True).middle(OFF+(t-over)*1.12)*ease((t-over)/.3) if over is not None and t > over else 0.


@lru_cache(12)
def journey(name, length, girth, side, calm, more):
    return JOURNEYS[name](length, girth, side, calm, *more)


def of(name, opt, plain=False):
    """plain is the same for every body, so how long it takes and where the picture is don't depend on who draws it."""
    return journey(name, opt["length"], 10.7 if plain else opt.get("girth", 10.7), 1 if plain else opt.get("side", 1),
                   False if plain else opt.get("calm", False), opt["more"])


def eye(name, opt, t):
    """How far along the line the picture is, from where he set off."""
    return of(name, opt, True).eye(t)


def sample(v, name, t, opt):
    if name == "deck_sit":
        deck_sit(v)
        if "rocked" in opt:
            rock(v, t, opt["rocked"])
        return
    if name == "surf":
        surf(v, t, opt)
        slide(v, Path(0., still=True).middle(OFF+(t-opt["over"])*1.12)*(1-ease((t-opt["over"])/.3))
              if opt.get("over") is not None and t > opt["over"] else 0.)
        return
    trip, plain = of(name, opt), of(name, opt, True)
    trip.sample(v, t*trip.length/plain.length, plain.eye(t))
