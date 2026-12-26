"""How he gets off his board: a foot on the ground, the tail kicked down, the board caught and tucked under his arm.

Times are the ride's own clock. The board and he travel apart here, so each has its own path along the line. The
picture is centered between them. Heights and turns of the board are worked out on the ground it rolls on, then seen
from the same place as every other picture of it (fromAbove() in props.glsl).
"""
from functools import lru_cache
from math import acos, asin, atan2, cos, pi, sin, sqrt

from . import stance
from .motion import ease, mix, pose, setlimb

BRAKE, STEP = 5., 6.            # his foot goes down to the ground, then he steps off and lets the board roll out
KICK, TAP = 7.15, 7.26          # weight on the tail, and the tail on the ground
CATCH, LEVEL, TUCKED = 7.52, 7.95, 8.16      # in his hand, turned level, and up under his arm
SET_OFF, THERE = 8.85, 9.85     # after a beat he walks the last of the way with it
STOWED, DONE = 10.75, 10.95
OVER, BESIDE = -55., -69.       # him from the middle of the resting board: over its tail, then back out of its way
AXLE, DROP, WHEEL = 41., 5.3, 4.3
TIPPED = .638                   # the board's angle when its tail touches the ground
CAUGHT = 1.36
UPRIGHT = .75                   # his flame leans in over him there
HOLD = 15.2                     # the picture this far behind the resting board has all of it, and him at its tail
SEEN = stance.OVERLOOK, stance.SWING


def ramp(t, a, b):
    return ease((t-a)/(b-a))


# Turns, as three rows. The same right-handed ones as turnX, turnY and turnZ in props.glsl.
def about(axis, a):
    c, s = cos(a), sin(a)
    if axis == 0:
        return (1, 0, 0), (0, c, -s), (0, s, c)
    if axis == 1:
        return (c, 0, s), (0, 1, 0), (-s, 0, c)
    return (c, -s, 0), (s, c, 0), (0, 0, 1)


def times(a, b):
    (p, q, r), (s, t, u), (v, w, x) = b
    return tuple((i*p+j*s+k*v, i*q+j*t+k*w, i*r+j*u+k*x) for i, j, k in a)


def flip(a):
    return tuple(zip(*a))


def at(m, p):
    x, y, z = p
    return tuple(i*x+j*y+k*z for i, j, k in m)


def frame(x, y):
    """A turn from two of the board's own directions: its nose, and up out of the grip."""
    size = sqrt(sum(a*a for a in x))
    x = tuple(a/size for a in x)
    dot = sum(a*b for a, b in zip(x, y))
    y = tuple(b-dot*a for a, b in zip(x, y))
    size = sqrt(sum(a*a for a in y))
    y = tuple(a/size for a in y)
    z = x[1]*y[2]-x[2]*y[1], x[2]*y[0]-x[0]*y[2], x[0]*y[1]-x[1]*y[0]
    return tuple(zip(x, y, z))


def between(a, b, f):
    """The shortest turn from a to b, f of the way."""
    r = times(b, flip(a))
    angle = acos(max(-1., min(1., (r[0][0]+r[1][1]+r[2][2]-1)/2)))
    if angle < 1e-4:
        return a
    n = tuple(v/(2*sin(angle)) for v in (r[2][1]-r[1][2], r[0][2]-r[2][0], r[1][0]-r[0][1]))
    c, s, w = cos(angle*f), sin(angle*f), 1-cos(angle*f)
    x, y, z = n
    turn = ((c+x*x*w, x*y*w-z*s, x*z*w+y*s), (y*x*w+z*s, c+y*y*w, y*z*w-x*s), (z*x*w-y*s, z*y*w+x*s, c+z*z*w))
    return times(turn, a)


VIEW = times(about(0, SEEN[0]), about(1, SEEN[1]))


def show(v, center, turn, *, hide=0., cut=0, short=0.):
    """Put the board in the picture: its middle, its turn, and what of it is behind him."""
    g = times(flip(VIEW), turn)
    pitch = asin(max(-1., min(1., g[1][0])))
    if abs(g[1][0]) < .99999:
        yaw, roll = atan2(-g[2][0], g[0][0]), atan2(-g[1][2], g[1][1])
    else:
        yaw, roll = atan2(g[0][2], g[2][2]), 0.
    x, y, z = center
    v[67] = 1
    v[69:72] = -cut if cut else hide, x, y-stance.DECK
    v[76] = short
    v[84:88] = yaw, pitch, roll, z


def on_ground(x, theta=0., tail=False):
    """The board rolling at x, or tipped back: about its rear wheels first, then about the end of its tail."""
    turn = about(2, theta)
    if tail:
        # The tail touches where the turn about the axle left it.
        c, s = cos(TIPPED), sin(TIPPED)
        dx, dy = at(turn, (54., 1., 0))[:2]
        px, py = -AXLE-13.*c-4.3*s, 0.
    else:
        dx, dy = at(turn, (AXLE, DROP, 0))[:2]
        px, py = -AXLE, WHEEL
    ox, oy, oz = at(VIEW, (px+dx, py+dy-DROP-WHEEL, 0))
    return (x+ox, stance.DECK+oy, oz), times(VIEW, turn)


def spot(board, p):
    """Where a point of the board is drawn, from its own axes."""
    center, turn = board
    return tuple(c+d for c, d in zip(center, at(turn, p)))


@lru_cache(32)
class Path:
    """How far the board and he have come, and where the picture is centered, for a ride of this length."""
    SLOW, ROLL = 170., KICK-STEP

    def __init__(self, length, girth=10.7, walk=None, still=False):
        """walk is how far he carries it after. Without one he goes to where it stopped. still: it only stands there."""
        self.length, self.fat = length, .5*max(0., girth-10.7)
        self.walk = self.fat-BESIDE if walk is None else walk
        self.there = SET_OFF+(THERE-SET_OFF)*self.walk/(self.fat-BESIDE)
        if still:
            self.gain, self.fast, self.slow = 0., 1e-6, 0.
            return
        early = 56*(BRAKE-.97)+49*(BRAKE-2.37)
        self.gain = (length-self.SLOW*(.5+self.ROLL/2))/(early+52.5)
        if 105*self.gain < self.SLOW:
            self.gain = length/(early+105+52.5*self.ROLL)
        self.fast = 105*self.gain
        self.slow = min(self.fast, self.SLOW)

    @staticmethod
    def push(c, a, b):
        u = min(1, max(0, (c-a)/(b-a)))
        return (b-a)*u**3*(1-.5*u)+max(0, c-b)

    def board(self, c):
        if not self.gain:
            return self.length
        x = self.gain*(56*self.push(c, .66, 1.28)+49*self.push(c, 2.13, 2.61))
        return x-(self.fast-self.slow)*self.push(c, BRAKE, STEP)-self.slow*self.push(c, STEP, KICK)

    def speed(self, c):
        """Of the board, against its own best."""
        slow = self.fast-(self.fast-self.slow)*ramp(c, BRAKE, STEP)-self.slow*ramp(c, STEP, KICK)
        return slow/self.fast

    def him(self, c):
        """The middle of him, on the ground under his hips."""
        rest = self.length+OVER
        if c < STEP:
            return self.board(c)+4*ramp(c, BRAKE-.2, BRAKE+.5)
        s = min(1., (c-STEP)/.62)
        x = mix(self.board(STEP)+4, rest, s*s*(3-2*s))+.62*self.slow*s*(1-s)**2
        return x+(BESIDE-self.fat-OVER)*ramp(c, KICK+.03, CATCH-.03)-(BESIDE-self.fat)*self.stride(c)

    def stride(self, c):
        """Whole steps of both feet, since he set off with it."""
        return min(self.there-SET_OFF, max(0., c-SET_OFF))/(THERE-SET_OFF)

    @staticmethod
    def apart(c):
        return ramp(c, STEP, STEP+.8)*(1-ramp(c, TAP, CATCH+.2))

    def middle(self, c):
        """The picture holds both of them while they are apart."""
        apart = self.apart(c)
        him = ramp(c, STEP, KICK) if c < KICK else 1.
        board, own = self.board(c), self.him(c)
        return mix(board, own, him)+apart*(board-HOLD-mix(board, own, him))


def limb(root, tip, bend, upper, lower, slack=1.):
    """The joint between two bones, bent toward `bend`."""
    d = [b-a for a, b in zip(root, tip)]
    size = max(.01, sqrt(sum(a*a for a in d)))
    dot = sum(a*b for a, b in zip(bend, d))/size
    way = [b-dot*a/size for a, b in zip(d, bend)]
    length = max(.01, sqrt(sum(a*a for a in way)))
    give = max(1., slack*size/(upper+lower))        # his arms reach a little further than their bones
    upper, lower = upper*give, lower*give
    along = min(upper, max(0., (upper*upper-lower*lower+size*size)/(2*size)))
    high = sqrt(max(0., upper*upper-along*along))
    return tuple(r+a/size*along+b/length*high for r, a, b in zip(root, d, way))


def on_toe(angle):
    """How far his ankle rises when the shoe tips forward and its toe stays on the ground. The same shoe as in pose()."""
    c, s = cos(angle), sin(angle)
    return sqrt((8.98*s)**2+(4.95*c)**2)-4.95+.05*(c-1)-3.65*s


def stood(v, near, x, hip, chest, head, feet, hands, look, toes, *, turn=0., knees=((1, 0, 0), (1, 0, 0)),
          elbows=((-1, -.6, .3), (-1, -.6, -.3)), wide=9., aside=0., slack=1.):
    """Pose him in profile, or partly turned to us. Pairs run near side first; near is the limb nearest to us."""
    cx, cy = chest
    v[12:15] = x, hip, aside
    v[16:19] = x+cx, cy, .4*aside
    v[4:6] = x+head[0], head[1]
    v[8:11] = look
    for n in (0, 1):
        j = near if n == 0 else 1-near
        out = 1-2*n
        # Turned to us, his near side is the rear one.
        root = x-out*3.4*turn, hip, out*mix(5.6, 2.6, turn)+aside
        sh = x+cx-out*wide*turn*.92, cy-1.5, out*mix(wide, 4.7, turn)+.4*aside
        foot, angle = feet[n]
        knee = limb(root, foot, knees[n], 11.6, 11.6)
        elbow = limb(sh, hands[n], elbows[n], 13.4, 13., slack if n == 0 else 1.)
        setlimb(v, j, root, knee, foot, angle, sh, elbow, hands[n])
        stance.point(v, j, toes[n])


def carried(x, girth, bob=0., rise=.20):
    """Under his near arm, the paint toward us: the upper rail in his armpit, the lower one a little out from his hip."""
    tip = .46
    nose = cos(rise), sin(rise), 0
    grip = 0, -sin(tip), -cos(tip)
    out = max(0., girth-10.7)
    return (x+5, 29.+bob-.5*min(out, 3), 15.+.72*out), frame(nose, grip)


def regrip(board, f, fat=0., way=1):
    """The near hand, from the rail it caught, out round the board and under its lower edge."""
    palm = .28*fat          # and how much bigger it is
    a, b, c = (-4, 3.2+palm, 15.4+1.2*palm), (-3, -18-2*palm, 14+4*palm), (-2, -2.4-.6*palm, -14.4-palm)
    x, y, z = ((1-f)**2*i+2*f*(1-f)*j+f*f*k for i, j, k in zip(a, b, c))
    return spot(board, (x, y, way*z))


def elbow_over(v, near, board, f, fat, way=1):
    """While the hand goes round, his elbow goes over the upper rail and not through it."""
    if f:
        i = 24+20*near
        over = spot(board, mix((-10, -1-.3*fat, way*(21+.6*fat)), (-4, -9.5-.5*fat, way*2.5), f))
        v[i+16:i+19] = mix(v[i+16:i+19], over, ramp(f, 0, .2))


def around(x, girth, u):
    """From under his arm, round his back and in behind it. It ends at his spine, so nothing comes out the other side."""
    center, turn = carried(x, girth, rise=.20*(1-ramp(u, .1, .4)))
    swing = pi*ramp(u, .12, .78)
    slide = 66*ramp(u, .58, 1)
    wide = mix(center[2], 20.5+max(0., girth-10.7)*1.05, ramp(u, .1, .35))
    turn = times(about(1, -swing), turn)
    nose = [row[0] for row in turn]
    lift = 6*ramp(u, .4, .9)-5*ramp(u, 0, .16)*(1-ramp(u, .3, .55))
    return tuple(a+b for a, b in zip((x+5*cos(swing)-wide*sin(swing), center[1]+lift, wide*cos(swing)),
                                     (-slide*nose[0], 0, 0))), turn


def spine(x, away, start=0., way=1):
    """The quick way: out from under his feet, up on end and up his back, out of sight behind his head. Backward, it is
    how he gets it out. away runs from 0, under him at start, to 1, hidden behind the middle of him at x."""
    level = 1-ramp(away, .12, .5)
    stand = pi/2*ramp(away, .22, .64)
    turn = times(times(about(0, SEEN[0]*level), about(1, SEEN[1]*level+(0 if way > 0 else pi))), about(2, stand))
    y = stance.DECK+45*sin(stand)+74*ramp(away, .56, 1)
    return (mix(start, x-3*way, ramp(away, .1, .6)), y, -39*ramp(away, 0, .4)), turn


def placed(v):
    """The board in a finished pose, back from what the shader is told."""
    if v[67] == 3:              # flat under him, or tipped and swung about its rear wheels
        turn = times(times(times(VIEW, about(1, atan2(-v[85], v[84]))), about(2, v[86])), about(0, v[69]))
        return (0., stance.DECK+AXLE*sin(v[86])+3*(1-cos(v[69])), 0.), turn
    return ((v[70], v[71]+stance.DECK, v[87]),
            times(times(times(VIEW, about(1, v[84])), about(2, v[85])), about(0, v[86])))


UP = 3                          # it is cut off at his head, not at his spine


def put_by(v, near, board, x, s, fat, under=1., way=1):
    """The arm that takes it round: back up to the rail it was caught by, and in behind him with it."""
    i = 24+20*near
    f = under*(1-ramp(s, 0, .26))
    hand = regrip(board, f, fat, way)
    hand = mix(hand, spot(board, (14, 5+.28*fat, way*6)), ramp(s, .3, .55))
    hand = mix(hand, (x-7*way, 33, -12-.9*fat), ramp(s, .5, .75))
    v[i+16:i+19] = limb(v[i+12:i+15], hand, (-way, -.3, 0), 13.4, 13.)
    v[i+19], v[i+15], v[i+11] = hand
    elbow_over(v, near, board, f, fat, way)


def turned(board, x=0.):
    """The same board seen in a mirror at x: its other rail comes to the front, because the board itself never flips."""
    (a, y, z), turn = board
    return (2*x-a, y, z), tuple(tuple(b*(1 if r else -1)*(-1 if c == 2 else 1) for c, b in enumerate(row))
                                for r, row in enumerate(turn))


def mirrored(held):
    """The same picture, for a drawing that faces the other way. The board is still the same board."""
    v = held[:]
    for i in (4, 8, 9, 12, 16, *(i+k for i in (24, 44) for k in (0, 3, 4, 8, 12, 16, 19)), 88, 90):
        v[i] = -v[i]
    v[80], v[82] = 1-v[80], -v[82]
    show(v, *turned(placed(held)))
    return v


WHISK = .5


def out(held):
    """Whether he has it out in this picture."""
    return bool(held) and held[67] in (1, 3)


def raised(held, y):
    v = held[:]
    for i in (5, 13, 17, 71, *(i+k for i in (24, 44) for k in (1, 5, 9, 13, 15, 17))):
        v[i] += y
    return v


def whisk(v, held, u, girth=10.7, folding=False):
    """Something interrupted him. From wherever it is, the board goes behind him in one move."""
    if u >= 1 or not out(held):
        return
    center, turn = placed(held)
    x, fat = v[16], max(0., girth-10.7)
    away = ramp(u, 0, .16)

    def off_by(place):
        there, other = place
        return sum([(a-b)**2 for a, b in zip(there, center)])+900*sum([(a[0]-b[0])**2 for a, b in zip(other, turn)])

    if held[67] == 3 or abs(turn[2][2]) > .75:
        # Under him, or tipped up off its tail: both feet up first, then it goes. It may be on its way already.
        way = 1 if turn[0][0] >= 0 else -1
        begun = min((k/20 for k in range(20)), key=lambda k: off_by(spine(held[16], k, 0., way)))
        going = begun > .1 and off_by(spine(held[16], begun, 0., way)) < 160
        up = away*(1-ramp(u, .4, .8))*(1-(begun > .4)*going)
        v[14] *= 1-ramp(u, .1, .26)
        for i in (24, 44):
            v[i+9] = mix(v[i+9], max(v[i+9], 29+fat*.3), up)
            v[i+5] = max(v[i+5], v[i+9]+3*up)
            for k in (2, 6, 10, 11, 14, 18):
                v[i+k] *= 1-.8*ramp(u, .1, .26)
        for k in (5, 13, 17, 37, 57, 41, 61):
            v[k] += 7*up
        if going:
            there, other = spine(x, begun+(1-begun)*u, 0., way)
            f = ramp(u, 0, .3)
            show(v, mix(center, there, f), between(turn, other, f), cut=UP, short=1.)
            return
        goal, f = spine(x, max(0, (u-.1)/.9), center[0], way), ramp(u, .1, .45)
        high = max(0., center[1]-stance.DECK)*(1-f)
        show(v, (goal[0][0], goal[0][1]+high, goal[0][2]+center[2]*(1-ramp(u, 0, .3))), between(turn, goal[1], f), cut=UP, short=1.)
        return

    # In his hands: the same way as ever, from wherever along it he already is, or its mirror image.
    def goal(s, way):
        return around(x, girth, s) if way > 0 else turned(around(x, girth, s), x)
    begun, way = min(((k/20, w) for k in range(20) for w in (1, -1)), key=lambda at: off_by(goal(*at)))
    s, f = begun+(1-begun)*u, ramp(u, 0, .4)
    to = goal(s, way)
    clear = 9*sin(pi*f)*(begun == 0)
    board = tuple(a+b for a, b in zip(mix(center, to[0], f), (.6*clear*way, 0, clear))), between(turn, to[1], f)
    near = 0 if held[38] > held[58] else 1
    for j in (0, 1):            # a foot in the middle of a step comes down out of its way
        i, down = 24+20*j, away*(1-ramp(u, .4, .7))
        v[i+9] = mix(v[i+9], min(v[i+9], 5.5), down)
        v[i+8] = mix(v[i+8], x+max(-9, min(9, v[i+8]-x)), down)
        if j != near:
            for k in (2, 6, 10, 11, 14, 18):
                v[i+k] *= 1-.7*away
    i = 24+20*near
    hand = held[i+19], held[i+15], held[i+11]
    low, high = (sum((a-b)**2 for a, b in zip(hand, regrip((center, turn), f, fat, way))) for f in (1, 0))
    alone = v[i:i+20]
    put_by(v, near, board, x, s, fat, float(low < high), way)
    if folding:
        v[i:i+20] = mix(v[i:i+20], alone, ramp(u, .3, .55))
    show(v, *board, cut=1 if way > 0 else 2, short=1.)


def off(v, c, path, side, girth=10.7, calm=False):
    """From the foot brake to standing at ease with nothing in his hands. v holds the ride when it starts."""
    riding = v[:]
    there, stowed = path.there, path.there+STOWED-THERE
    mid = path.middle(c)
    if calm and c > KICK:       # with less motion the board comes up slower, and nothing bounces
        c = max(c-.35, min(c, KICK+(c-KICK)*.7)) if c < SET_OFF else c
    lively = 0. if calm else 1.
    board_x, his = path.board(c), path.him(c)
    x = his-mid
    near = 0 if side > 0 else 1
    if c >= CATCH:
        near = 0                # both feet are down and he is in profile, so the pair can swap unseen
    away = side < 0
    fat = max(0., girth-10.7)

    # The board.
    if c < KICK:
        board = on_ground(board_x-mid)
    elif c < TAP:
        board = on_ground(board_x-mid, TIPPED*((c-KICK)/(TAP-KICK))**1.6)
    else:
        u = min(1., (c-TAP)/(CATCH-TAP))
        give = .07*lively*sin(pi*min(1, max(0, (c-CATCH)/.16)))
        board = on_ground(board_x-mid, TIPPED+(CAUGHT-TIPPED)*(1-(1-u)**1.8)+give, True)
    tuck = ramp(c, CATCH+.04, LEVEL)
    under = ramp(c, LEVEL-.02, TUCKED)
    settle = lively*sin(pi*min(1, max(0, (c-TUCKED+.08)/.34)))
    walk = ramp(c, SET_OFF-.05, SET_OFF+.2)-ramp(c, there-.15, there+.1)
    phase = path.stride(c)
    bob = -1.6*settle+walk*1.1*cos(4*pi*phase)
    if tuck:
        goal = carried(x, girth, bob, .20+.05*settle)
        center = mix(board[0], goal[0], tuck)
        # It comes level a little low and away from him, then goes up under his arm.
        out = ramp(tuck, 0, .4)*(1-under)
        rise = 6*sin(pi*min(1., 2*tuck))-5*ramp(tuck, .5, 1)*(1-under)
        board = (center[0]+5*out, center[1]+rise, center[2]+(5+.4*fat+5*sin(pi*tuck))*out), between(board[1], goal[1], tuck)
    cut = 0
    stow = (c-(there+.05))/(stowed-there-.05)
    if stow > 0:
        board = around(x, girth, min(1, stow))
        cut = 1

    # His feet. One drags on the point of its toe, heel up, and rolls down flat when he steps off. The other goes from
    # the deck to the tail.
    down = ramp(c, BRAKE-.12, BRAKE+.16)
    drag_z = 21. if not away else -28.     # any further and he is not drawn
    point = -1.02*ramp(c, BRAKE-.06, BRAKE+.18)*(1-ramp(c, STEP+.04, STEP+.36))
    ground = (4.4 if not away else 5.4)+on_toe(point)
    chatter = .35*lively*sin(71*c)*ramp(c, BRAKE+.12, BRAKE+.3)*(1-ramp(c, STEP-.1, STEP+.15))
    lag = -10*ramp(c, BRAKE, BRAKE+.3)+3.4*point
    planted = path.length+OVER-5
    foot = mix(his+lag, planted, ramp(c, STEP+.05, STEP+.45))
    foot = mix(foot, path.length+BESIDE-path.fat-9, ramp(c, TAP-.03, TAP+.15))
    drag = foot-mid, ground+chatter, drag_z
    if c < BRAKE+.16:
        i = 24
        start = riding[i+8:i+11]
        lift = 5*sin(pi*down)
        swing = ramp(c, BRAKE-.12, BRAKE+.02)
        drag = mix(start[0], drag[0], down), mix(start[1], drag[1], down*down)+lift, mix(start[2], drag[2], swing)
    inward = ramp(c, TAP+.08, CATCH+.04)
    drag = drag[0], mix(drag[1], 5, inward), mix(drag[2], -6. if away else 6., inward)
    on_deck, way = stance.planted(stance.FRONT, .5+.76*(1-ramp(c, BRAKE-.1, BRAKE+.3)), side)
    front = on_deck[0]+board_x-mid, *on_deck[1:]
    front_z = 5. if away else -5.
    hover = x+8, 25., front_z
    raise_ = ramp(c, STEP+.02, STEP+.3)
    kick = mix(front, hover, raise_)
    pitch = 0.
    tail = ramp(c, KICK-.16, KICK)
    if c > KICK-.16:
        toe = spot(board if c < TAP else on_ground(board_x-mid, TIPPED), (-55.5, 1, 0))
        angle = 0 if c < KICK else TIPPED*min(1., (c-KICK)/(TAP-KICK))
        landed = toe[0]-3.65-1.5*sin(angle), toe[1]+6.2+1.6*angle, mix(toe[2], front_z, .3)
        kick = mix(kick, landed, tail)
        pitch = angle
    back = ramp(c, TAP+.02, TAP+.16)
    kick = mix(kick, (x-2, 5, front_z), back)
    kick = kick[0], kick[1]+3*sin(pi*back), kick[2]
    pitch *= 1-back
    toes = [[1, 0], [1, 0]]
    toes[1 if not away else 0] = mix(way, (1, 0), ramp(c, STEP, STEP+.3))
    feet = [(drag, point), (kick, pitch)]
    if away:
        feet.reverse()
    if c >= CATCH:              # near and far change limbs here
        feet = [((x-9, 5, 6.), 0.), ((x-2, 5, -5.), 0.)] if not away else [((x-2, 5, 5.), 0.), ((x-9, 5, -6.), 0.)]

    # His weight: low and forward over the front knee, up on the planted leg, down on the tail, back as it comes up.
    low = ramp(c, BRAKE-.1, BRAKE+.35)*(1-ramp(c, STEP-.05, STEP+.4))
    stamp = ramp(c, KICK-.12, KICK+.02)-ramp(c, TAP-.02, TAP+.16)
    lean_back = ramp(c, TAP-.04, CATCH)-ramp(c, CATCH+.1, TUCKED)
    recoil = lively*sin(pi*min(1, max(0, (c-CATCH)/.22)))
    up = ramp(c, STEP+.1, STEP+.5)*(1-ramp(c, TAP, TAP+.2))
    hip = 28.5-1.2*low+(3+.4*fat)*up-1.6*stamp-1.2*settle
    reach = ramp(c, STEP+.3, KICK)*(1-ramp(c, TAP, CATCH))
    chest = 1.2+4.5*low+3.5*reach+2*stamp-2.5*lean_back-1.8*recoil-1.2*tuck*(1-ramp(c, there, stowed))
    high = hip+19.6-1.2*low-1.5*settle
    head = chest*1.35+1.*low, high+25.4-1.*low
    # He watches it come up, then has a moment with it: a look at us, and a nod.
    ease_ = ramp(c, TUCKED-.04, TUCKED+.18)-ramp(c, SET_OFF-.1, SET_OFF+.2)
    nod = lively*sin(pi*min(1, max(0, (c-TUCKED-.2)/.3)))
    back = ramp(c, there+.1, there+.35)-ramp(c, stowed-.3, stowed)
    look = [.45+.05*low-.24*ease_-.52*back, -.02*low+.03*reach-.05*lean_back+.05*ease_+.05*back,
            -.10*low-.16*reach-.22*stamp+.12*lean_back+.03*ease_-.17*nod-.12*back]
    head = head[0]+1.2*ease_, head[1]-1.8*nod

    # Hands. The near one waits for the rail, catches it, then slides down round the board to its lower edge.
    float_ = 2*sin(4.2*c)
    near_free = x+chest-15, 31+9*low+2*reach, 15.
    far_free = x+chest+14+3*low, 33+7*low+float_, -13.
    rail = regrip(board, 0, fat)
    grab = ramp(c, KICK+.1, CATCH)
    near_hand = mix((x+chest+9+4*reach, 33+float_*.4, 16.) if c > KICK else mix(near_free, (x+chest+9, 33, 16.), reach), rail, grab)
    if c > CATCH:
        near_hand = regrip(board, ramp(c, LEVEL-.12, TUCKED-.02), fat)
    far_hand = mix(far_free, (x+chest+4+4*lean_back, 25+9*lean_back, -13.), ramp(c, KICK, CATCH+.2))
    hands = [near_hand, far_hand]

    v[1] = 1
    v[66] = 1
    # Knee and elbow stay out of the board's way.
    beside = down*(1-inward)
    knees = [(1, 0, .9*beside if not away else 0), (1, 0, -1.6*beside if away else 0)]
    hold = ramp(c, CATCH, CATCH+.25)
    stood(v, near, x, hip, (chest, high), head, feet, hands, look, toes, knees=knees,
          elbows=((-1+.6*hold, -.6+.9*hold, .3+.7*hold), (-1, -.6, -.3)), aside=(-16 if away else 6)*beside,
          slack=1+.1*hold)
    elbow_over(v, near, board, ramp(c, LEVEL-.12, TUCKED-.02), fat)
    if walk:
        # The same walk as any other of his, with the board where his arm would swing.
        step = pose(phase, 1, v[2], v[3])
        for j in (0, 1):
            i = 24+20*j
            for k in (0, 1, 2, 4, 5, 6, 8, 9, 10):
                v[i+k] = mix(v[i+k], step[i+k]*(.85 if k == 8 else 1)+(x if k % 4 == 0 else 0), walk)
            v[i+3] = mix(v[i+3], step[i+3], walk)
        v[13] = mix(v[13], step[13], walk)
        i = 44
        for k in (11, 16, 17, 18, 15, 19):
            v[i+k] = mix(v[i+k], step[i+k]+(x if k in (16, 19) else 0), .8*walk)
        v[5] += walk*.9*cos(4*pi*phase)
        v[17] += walk*.6*cos(4*pi*phase)
    if stow > 0:
        put_by(v, 0, board, x, min(1, stow), fat)
    v[82] -= UPRIGHT*path.apart(c)
    show(v, *board, cut=cut)
    if stow >= 1:
        v[67] = 0
    # Then he is himself again.
    home = ramp(c, stowed-.46, stowed+DONE-STOWED)
    if home:
        neutral = pose(0, 0, v[2], v[3])
        v[4:64] = mix(v[4:64], neutral[4:64], home)
        v[1] = v[66] = 1-home
        v[88:92] = mix(v[88:92], stance.STANDING, home) if home < 1 else [0]*4
    # He gathers out of the ride's own stance.
    start = ramp(c, BRAKE-.12, BRAKE+.22)
    if start < 1:
        board_row = v[67:88]
        v[4:64] = mix(riding[4:64], v[4:64], start)
        v[88:92] = mix(riding[88:92], v[88:92], start)
        v[32:35] = drag
        v[67:88] = board_row
    # What the wheels leave behind shortens as they slow.
    speed = path.speed(c)
    v[77] = min(1., 2.2*speed) if c < KICK else 0.
    v[76] = 1-speed
    v[78] = 0.
    v[79] = 0.
    v[68] = board_x
