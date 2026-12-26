"""Stretches, a little yoga and push-ups: the shapes he passes through and holds."""
from . import motion
from .motion import setlimb


def _stand():
    v = motion.pose(0, 0, 0, 1)
    v[0] = .65
    return v


def _head(v, x, y, roll=0, yaw=.17, gaze=0, eyes=1):
    v[4:6], v[8:12] = (x, y), (yaw, roll, gaze, eyes)


def _trunk(v, hip, chest):
    v[12:15], v[16:19] = hip, chest


def lean_back(v):
    """Hips forward, both palms in the small of his back, face to the sky.

    Both elbows have to show. Side on, this is the outline of someone bending forward."""
    v[1] = .45
    _trunk(v, (14, 29.5, 4), (2, 48.5, -3))
    _head(v, -10, 70.8, .48, .26, .36, 0)
    v[72] = 1
    setlimb(v, 0, (8, 28.5, -3), (4, 16.5, -2), (-1, 5, -4), 0, (-5, 46.5, -5), (-24, 38, -8), (1, 31, -7))
    setlimb(v, 1, (18, 28.5, 4), (22, 16.5, 6), (18, 5, 6), 0, (10, 47, 5), (32, 37, -6), (21, 29, -10))


def side_reach(v):
    """One arm up and over, the other sliding down his leg."""
    _trunk(v, (-6, 27, 0), (3, 45, 0))
    _head(v, 17, 65, -.42, .2, .06, 0)
    v[72] = 1
    setlimb(v, 0, (-11, 27, -2), (-15, 16, 0), (-17, 5, -2), 0, (-5, 47, 1), (-10, 71, 7), (14, 91, 12))
    setlimb(v, 1, (-1, 27, 2), (8, 16, 4), (13, 5, 4), 0, (11, 41, 5), (23, 31, 9), (14, 19, 11))


def tree(v):
    """Balanced on one leg, palms together."""
    _trunk(v, (0, 29, 0), (0, 49, 0))
    _head(v, 0, 75, 0, 0, 0, 0)
    setlimb(v, 0, (-5, 28, 0), (-20, 22, 5), (-3, 17, 8), -.9, (-8.5, 47, 4), (-18, 38, 9), (-2.2, 44, 16))
    setlimb(v, 1, (3, 28, 0), (3, 16.5, 1), (2, 5, 2), 0, (8.5, 47, 4), (18, 38, 9), (2.2, 44, 16))


def warrior(v, sink=0.):
    """A long lunge with both arms level, eyes along the front hand. sink is what a smooth floor does to it."""
    s = 11*sink
    out = max(0., sink)
    _trunk(v, (-2, 20-s, 0), (-2, 39-s, 0))
    _head(v, -1, 65-s, 0, .47, 0, 1)
    setlimb(v, 0, (-7, 19-s, -2), (-19-5*out, 12.5-.55*s, -2), (-32-13*out, 5, -3), 0,
            (-11, 38-s, 0), (-24, 39-s, 0), (-38, 39-s, 2))
    setlimb(v, 1, (4, 19-s, 2), (19+3*out, 18-.8*s, 5), (19+13*out, 5, 5), 0, (8, 38-s, 3), (21, 39-s, 4), (35, 39-s, 5))


def lotus(v, lift=9.):
    """Legs crossed, hands on his knees, and a hand's width off the floor."""
    _trunk(v, (0, 15.5+lift, 0), (0, 35+lift, 0))
    _head(v, 0, 61+lift, 0, 0, 0, 0)
    v[66] = max(.1, min(1., lift/22))
    for j, s in enumerate((-1, 1)):
        setlimb(v, j, (s*5, 14.5+lift, 1), (s*21.5, 13+lift, 6), (-s*5.5, 3.5+lift, 15-6*j), s*.25,
                (s*9, 34+lift, 3), (s*19, 26+lift, 5), (s*25, 17.5+lift, 12))


def push_up(v, down=0., pike=0., flat=0., hand=1., spare=0.):
    """down lowers his chest, pike sends his seat up instead, and flat is the end of the set.

    hand is the one that comes up to say so, spare the one he shows off."""
    mix = motion.mix
    v[1] = 1
    chest = mix(mix(mix(29, 13.5, down), 20, pike), 9.5, flat)
    hip = mix(mix(mix(20.5, 11.5, down), 34, pike), 8, flat)
    _trunk(v, (-13-5*pike, hip, 0), (6, chest, 0))
    _head(v, 29+2*down+3*flat, mix(mix(mix(38, 25, down), 29, pike), 23, flat), mix(mix(-.28, -.62, pike), -.34, flat),
          mix(mix(.55, .40, pike), .16, flat), -.16)
    v[82] = -.5     # the effect stands clear of his back
    for j, z in enumerate((-7, 7)):
        knee = mix(mix(hip*.5+6, hip*.5+6, pike), 6, flat)
        # Lowered, his elbows go back along his ribs. Piked, his arms are straight again.
        elbow = mix(mix(mix(3, -10, down), 8, pike), 9, flat), mix(mix(mix(chest-13, chest+8, down), 13, pike), 5, flat)
        setlimb(v, j, (-15-5*pike, hip-1, z*.6), (-30, knee, z*.7), (-46+5*pike, mix(12, 6, flat), z*.7),
                mix(-1.1, -2.7, flat), (6, chest-1, z), (*elbow, z*1.7), (mix(mix(5, 10, pike), 5, flat), 3.6, z*1.8))
    v[65] = .8*(1-flat)
    if spare:
        # Straight up, where nobody can miss it, and less so the lower he gets.
        up = 27-7*down
        setlimb(v, 1, v[44:47], v[48:51], v[52:55], v[47], (4, chest+1, 7), (-3-3*down, chest+.5*up, 13), (-5-7*down, chest+up, 14), spare)
        v[65] *= 1-spare
    if flat:
        # Enough. One hand comes up to say so.
        v[72] = flat*hand
        v[11] = 1-flat*hand
        setlimb(v, 1, v[44:47], v[48:51], v[52:55], v[47], (9, 12, 7), (5, 24, 13), (3, 38, 16), flat*hand)


def shake_out(v, side=1):
    """Everything loose at once, and one foot flicked off the floor."""
    s = side
    _trunk(v, (-3*s, 26.5, 0), (-1*s, 46, 0))
    _head(v, 4*s, 71, -.24*s, .1*s, 0, 0)
    v[72] = 1
    arms = ((-9, 44, 3), (-22, 42, 6), (-31, 32, 8)), ((9, 45, 3), (20, 50, 6), (32, 45, 8))
    if s < 0:
        arms = [[(-x, y, z) for x, y, z in arm] for arm in arms[::-1]]
    legs = [((-8, 26, 0), (-13, 15.5, 2), (-10, 5, 0)), ((3, 26, 2), (14, 19, 5), (22, 11, 6))]
    if s < 0:
        legs = [[(-x, y, z) for x, y, z in leg] for leg in legs[::-1]]
    kick = (0, .5) if s > 0 else (-.5, 0)
    for j in (0, 1):
        setlimb(v, j, *legs[j], kick[j], *arms[j])


def crouch(v, plant=1.):
    """Hands down in front of his shoes, on the way to the floor and back up."""
    mix = motion.mix
    v[1] = .8
    _trunk(v, (-9, 15, 0), (1, mix(33, 28, plant), 0))
    _head(v, 9, mix(56, 48, plant), -.16, .4, -.2)
    v[81] = .2
    for j, z in enumerate((-6, 6)):
        setlimb(v, j, (-10, 14, z*.7), (3+4*j, 16+2*j, z), (-7+7*j, 5, z*.8), 0,
                (3, mix(32, 27, plant), z), (12+3*j, mix(20, 15, plant), z*1.5),
                (mix(14, 5, plant), mix(14, 3.6, plant), z*1.8))


def touch_toes(v, reach=1.):
    """Folded over from the hips. The hands hang in front of his head, where they show, and come nearly all the way."""
    short = 1-reach
    v[1] = .5
    _trunk(v, (-15, 29, 0), (4, 34+4*short, 0))
    _head(v, 23-2*short, 38+8*short, -.10, .34, -.34, 1)
    for j, z in enumerate((-6, 6)):
        setlimb(v, j, (-15, 28, z*.6), (-13+4*j, 16.5, z*.7), (-13+7*j, 5, z*.8), 0,
                (5+2*j, 32+4*short, 6+z), (4+5*j, 20+5*short, 22+z), (1+7*j, 7+9*short, 24+z))


def neck(v, lift=0., roll=0.):
    """Both hands on his head, to lift it a little and set it straight."""
    _trunk(v, (0, 28, 0), (0, 48, 0))
    _head(v, 1.5*roll, 72.5+lift, .42*roll, 0, .02, 1)
    for j, s in enumerate((-1, 1)):
        setlimb(v, j, (s*5, 28, 0), (s*8, 16.4, 2), (s*10.4, 5, 2), 0,
                (s*8.5, 47+.3*lift, 3), (s*25, 53+.4*lift, 9), (s*20.5+1.5*roll, 68+lift+s*4*roll, 13))


def flex(v, up=1.):
    """One arm, shown off, and a look along it."""
    _trunk(v, (-2, 28, 0), (-2, 49, 0))
    _head(v, -4, 75, .12, .52, .1, 1)
    v[72] = up
    v[11] = 1-up
    setlimb(v, 0, (-7, 28, 0), (-10, 16.4, 2), (-13, 5, 2), 0, (-10, 47, 2), (-22, 38, -3), (-12, 30, 4))
    setlimb(v, 1, (3, 28, 0), (8, 16.4, 3), (11, 5, 3), 0, (8, 48, 3), (23, 48, 5), (26, 48+13*up, 9))


def hands_out(v, tip=0.):
    """Arms wide on one leg, looking for his balance. tip leans him, + to the left."""
    _trunk(v, (2*tip, 28.5, 0), (-6*tip, 48, 0))
    _head(v, -12*tip, 73.5-2*abs(tip), .34*tip, .1, -.12, 1.25)
    setlimb(v, 0, (-5, 28, 0), (-15, 20-3*tip, 5), (-13-5*tip, 12+4*tip, 7), -.5,
            (-9-6*tip, 47-2*tip, 2), (-22-4*tip, 47-9*tip, 4), (-34-2*tip, 50-17*tip, 6))
    setlimb(v, 1, (5, 28, 0), (4, 16.5, 1), (2, 5, 2), 0,
            (9-6*tip, 47+2*tip, 2), (22-4*tip, 47+9*tip, 4), (34-5*tip, 50+15*tip, 6))


def spread(v, up=0.):
    """Coming down. Everything he has goes out sideways."""
    _trunk(v, (0, 27, 0), (0, 47, 0))
    _head(v, 0, 73, 0, 0, .1, 1.3)
    for j, s in enumerate((-1, 1)):
        setlimb(v, j, (s*5, 27, 0), (s*14, 17+up, 3), (s*15, 5+up, 2), s*.2,
                (s*9, 46, 2), (s*23, 50, 4), (s*33, 58, 6))


KEYS = {
    "lean back": (lean_back, {}), "side reach": (side_reach, {}),
    "tree": (tree, {}), "warrior": (warrior, {}), "lotus": (lotus, {}),
    "push-up, up": (push_up, {}), "push-up, down": (push_up, {"down": 1.}),
    "crouch": (crouch, {}), "toes": (touch_toes, {}), "neck": (neck, {"lift": 5.}), "flex": (flex, {}),
    "balance": (hands_out, {"tip": .5}), "spread": (spread, {}),
    "push-up, cheating": (push_up, {"down": 1., "pike": 1.}), "push-up, done": (push_up, {"down": 1., "flat": 1.}),
    "shake-out": (shake_out, {}), "shake-out, back": (shake_out, {"side": -1}),
}


def key(name, **options):
    draw, usual = KEYS[name]
    v = _stand()
    draw(v, **{**usual, **options})
    return v
