"""What he wears: one slot, set by the Deck and free to change. Cloth points are solved in the world."""
import ctypes as C
from math import hypot, pi, sin
from typing import NamedTuple

POINTS = 15


class Costume(NamedTuple):
    number: int       # the choice in costume.glsl
    strands: tuple    # (points, segment length) of each part that hangs free
    air: float        # how much the cloth catches


COSTUMES = {
    "scarf": Costume(1, ((6, 3.7), (6, 4.9)), 11.),
    "hoodie": Costume(2, ((4, 2.1), (4, 2.1), (2, 4.8)), 3.2),
    "tie": Costume(3, ((6, 3.9),), 4.6),
}
# Worn for one occasion. Nobody can pick it, so it is no choice in the settings.
WORN = COSTUMES | {"lanyard": Costume(4, ((3, 4.4),), 3.)}
DECK_COSTUMES = {"hyperborea": "scarf", "zalgo": "hoodie", "business": "tie"}


def resolve(choice, deck):
    """match wears the Deck's own costume. Any unknown or empty choice wears nothing."""
    if choice == "match":
        name = deck.get("name")
        return DECK_COSTUMES.get(name) if isinstance(name, str) else None
    return choice if isinstance(choice, str) and choice in COSTUMES else None


def hat(choice, deck):
    """A Deck can bring his top hat and wand. Once somebody puts it on him or takes it off, that goes for every Deck."""
    if choice in ("on", "off"):
        return choice == "on"
    own = deck.get("bruddy")
    return isinstance(own, dict) and own.get("hat") is True


def gathered(v):
    """0 while he wears it, 1 once his chest has folded into the ball and taken it along."""
    near = hypot(v[4]-v[16], v[5]-v[17])/max(1., v[6])
    return max(0., min(1., (.86-near)/.4))


class Scene(C.Structure):
    _fields_ = [("anchor", C.c_float*3*3), ("hip", C.c_float*3), ("chest", C.c_float*3),
                ("hip_radius", C.c_float), ("chest_radius", C.c_float),
                ("ball", C.c_float*3), ("ball_radius", C.c_float), ("floor", C.c_float)]


Points = C.c_float*3*POINTS


def scene(v, name):
    """Read the finished pose: where the cloth is pinned and what it can rest on."""
    dx, dz = v[56]-v[36], v[58]-v[38]
    size = max(.01, hypot(dx, dz))
    dx, dz = dx/size, dz/size
    toe = v[90:92]
    if not any(toe):        # on his board his chest goes where his toes do, as in torso.glsl
        dx, dz = max(.72, dx), max(-.58, min(.58, dz))
    size = hypot(dx, dz)
    side, front = (dx/size, dz/size), (-dz/size, dx/size)
    if front[0]*toe[0]+front[1]*toe[1] < 0:
        front = -front[0], -front[1]
    chest = v[16:19]

    def on(forward, across, up):
        return (chest[0]+forward*front[0]+across*side[0], chest[1]+up, chest[2]+forward*front[1]+across*side[1])

    # The tie hangs a little toward the viewer, so a side view keeps it.
    size = hypot(front[0], front[1]+.7*(front[1] >= 0))
    toward = front[0]/size, (front[1]+.7*(front[1] >= 0))/size
    fuller = max(0., v[15]-10.7)
    broad = 2.6 if v[73] else 0     # Skater's chest stands further forward
    s = Scene()
    pins = {"scarf": (on(10.4, -4.2, .8), on(-10.6, -4.8, 2.4)),
            "hoodie": (on(11.4+broad, -2.7, 1.), on(11.4+broad, 2.7, 1.), on(-12.5, 0, 4.4)),
            "lanyard": ((chest[0]+(9.6+broad)*toward[0], chest[1]-2.6, chest[2]+(9.6+broad)*toward[1]),),
            "tie": ((chest[0]+(8.9+broad)*toward[0], chest[1]+1.4, chest[2]+(8.9+broad)*toward[1]),)}[name]
    for i, pin in enumerate(pins):
        s.anchor[i][:] = pin
    s.hip[:] = v[12], v[13]+5, v[14]
    s.chest[:] = chest[0], chest[1]+2, chest[2]
    pad = {"scarf": 1.5, "hoodie": 2.1, "tie": 1.1, "lanyard": 1.1}[name]
    s.hip_radius = v[15]+pad+.35*fuller
    s.chest_radius = 8+pad+broad+.45*fuller
    s.ball[:] = v[4], v[5], 0
    s.ball_radius = v[6]*(.98 if name == "scarf" else .7)
    s.floor = 1.6
    return s


def place(s, x, y, facing):
    """The same scene on the desktop, in rig units with y up."""
    out = Scene()
    for name in ("hip", "chest", "ball"):
        a = getattr(s, name)
        getattr(out, name)[:] = x+facing*a[0], y+a[1], a[2]
    for i in range(3):
        a = s.anchor[i]
        out.anchor[i][:] = x+facing*a[0], y+a[1], a[2]
    out.hip_radius, out.chest_radius, out.ball_radius = s.hip_radius, s.chest_radius, s.ball_radius
    out.floor = y+s.floor
    return out


class Cloth:
    """Solve only while he moves. A resting pose always settles to the same shape, so its drawing can be kept."""

    def __init__(self, solve):
        self.solve = solve
        self.name = self.last = None

    def step(self, s, start, seconds, steps, damping, wind=0., clock=0.):
        _, strands, air = WORN[self.name]
        counts = (C.c_int*3)(*(n for n, _ in strands))
        lengths = (C.c_float*3)(*(length for _, length in strands))
        self.solve(self.now, self.before, counts, lengths, start, s, seconds, steps, damping, wind,
                   air, clock)

    def settle(self, s, facing, breath):
        points, first = Points(), 0
        for strand, (count, length) in enumerate(WORN[self.name].strands):
            x, y, z = s.anchor[strand]
            out = 1 if z > s.chest[2] else -1
            for i in range(count):
                points[first+i][:] = x, y-length*i, z+.4*out
            first += count
        self.now, self.before = points, Points.from_buffer_copy(points)
        sway = 0. if breath is None else 46*sin(2*pi*breath-.7)
        self.step(s, s, 1.2, 48, .85, facing*sway)

    def points(self, v, name, facing, world, breath):
        """world is (x, y, now, seconds left) in rig units while he moves, or None at rest."""
        self.name = name
        local = scene(v, name)
        x, y = world[:2] if world else (0., 0.)
        here = place(local, x, y, facing)
        last, self.last = self.last, None
        live = (world and last and last[0] == name and 0 <= world[2]-last[2] < .3
                and hypot(x-last[3], y-last[4]) < 90)
        if live:
            self.now, self.before = last[5], last[6]
            seconds = world[2]-last[2]
            if seconds:
                self.step(here, last[1], seconds, max(1, round(seconds*160)), 1., clock=last[2] % 1000)
            moving = self.now, self.before
            left = world[3]
            if left < .4:
                # Come to rest with him. The kept drawing takes over without a jump.
                self.settle(here, facing, None)
                f = max(0., 1-left/.4)
                f = f*f*(3-2*f)
                shown = Points()
                for a, b, c in zip(shown, moving[0], self.now):
                    a[:] = tuple(p+(q-p)*f for p, q in zip(b, c))
                self.now, self.before = moving
            else:
                shown = moving[0]
        else:
            self.settle(here, facing, breath)
            shown = self.now
        if world:
            self.last = name, here, world[2], x, y, self.now, self.before
        return [(facing*(p[0]-x), p[1]-y, p[2]) for p in shown]
