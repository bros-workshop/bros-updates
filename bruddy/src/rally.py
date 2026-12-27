"""One short game of keep-up. World units are logical pixels, y down.

Each leg has one deadline. Commit the contact against the last placement *before*
accepting a new pointer position, even on a late frame. Nothing reads input here.
"""
from math import sqrt
import random

from figure.motion import bag, ease, mix, sack

WIDTH, HEIGHT = 720, 408
HOME, FLOOR, UNIT = 120, 316, 1.75
RADIUS, PADDLE, HALF = 9.6*UNIT, 276, 54
LANES = (330, 470, 610)
KICKS = (.82, 1.86, 2.84, 1.86)
OUT = (1.23, 1.10, 1.16)
BACK = .91
G = 880


def foot(t):
    x, y = bag(t)
    return HOME+x*UNIT, FLOOR-y*UNIT


def arc(a, b, t, duration):
    x, y = mix(a, b, t/duration)
    return x, y - .5*G*t*(duration-t)


class Rally:
    def __init__(self, calm=False):
        self.calm = calm
        self.phase = "ready"
        self.t = self.score = 0
        self.paddle = None
        self.lanes = LANES

    @property
    def live(self):
        return self.phase in ("serve", "out", "back", "drop", "stall", "place")

    @property
    def running(self):
        return self.live and not self.calm

    @property
    def target(self):
        return self.lanes[min(self.score, 2)]

    @property
    def lined_up(self):
        return self.paddle is not None and abs(self.paddle-self.target) <= HALF

    def start(self):
        if self.live:
            return
        self.score = self.t = 0
        self.lanes = random.sample(LANES, 3)
        self.paddle = None
        self.phase = "place" if self.calm else "serve"

    def move(self, x):
        self.paddle = None if x is None else max(260, min(WIDTH-HALF-16, x))
        if self.phase == "place" and self.lined_up:
            self.score += 1
            if self.score == 3:
                self.t = 1.32
                self.phase = "won"

    def step(self, direction):
        x = self.paddle
        if x is None:
            self.move(LANES[0 if direction > 0 else -1])
        else:
            choices = LANES if direction > 0 else reversed(LANES)
            self.move(next((lane for lane in choices if (lane-x)*direction > HALF), x))

    def tick(self, dt):
        if not self.running:
            return
        self.t += max(0, dt)
        while self.running:
            length = {"serve": KICKS[0], "out": OUT[min(self.score, 2)], "back": BACK,
                      "drop": 1.48, "stall": 1.32}[self.phase]
            if self.t < length:
                return
            self.t -= length
            if self.phase == "serve":
                self.phase = "out"
            elif self.phase == "out":
                if self.lined_up:
                    self.score += 1
                    self.phase = "back"
                else:
                    self.phase = "drop"
            elif self.phase == "back":
                self.phase = "stall" if self.score == 3 else "out"
            else:
                self.phase = "won" if self.phase == "stall" else "miss"
                self.t = length

    def ball(self):
        n, t = self.score, self.t
        if self.phase in ("ready", "serve"):
            return foot(t)
        if self.phase == "place":
            return self.target, PADDLE-RADIUS
        if self.phase == "back":
            return arc((self.lanes[n-1], PADDLE-RADIUS), foot(KICKS[n]), t, BACK)
        if self.phase in ("stall", "won"):
            x, y = foot(KICKS[3])
            return x, y + self.dip()
        duration = OUT[n]
        a, b = foot(KICKS[n]), (self.target, PADDLE-RADIUS)
        if self.phase == "out":
            return arc(a, b, t, duration)
        # Continue the very same flight to the floor, then a soft dead bounce.
        vy = (b[1]-a[1])/duration + .5*G*duration
        impact = sqrt(vy*vy + 2*G*(FLOOR-PADDLE))
        fall = (impact-vy)/G
        if t < fall:
            return arc(a, b, duration+t, duration)
        flight = .38*impact/G
        x, y = arc(a, b, duration+fall, duration)
        u = min(1, (t-fall)/flight)
        return x+(b[0]-a[0])/duration*flight*.38*(u-.5*u*u), y-.5*G*flight**2*u*(1-u)

    def dip(self):
        return 7*(ease(self.t/.13)-ease((self.t-.13)/.28))

    def joints(self):
        """Borrow his solo windup, both kicks, follow-through and sheepish recovery."""
        n, t, phase = self.score, self.t, self.phase
        beat = 0
        if phase == "serve":
            beat = t
        elif phase == "out":
            beat = KICKS[n]+min(.5, t)
        elif phase == "back":
            beat = KICKS[n]-min(.5, BACK-t)
        elif phase in ("drop", "miss"):
            beat = min(5.74, 4.04+1.15*t)
        elif phase in ("stall", "won", "place"):
            beat = KICKS[n]
        v = sack(beat, 0, 1, 0)
        if phase == "drop" and t < .28:
            # Ease from his actual planted pose into the solo miss, which
            # otherwise starts with his other shoe still in the air.
            before = sack(KICKS[n]+.5, 0, 1, 0)
            v[:67] = mix(before[:67], v[:67], ease(t/.28))
        v[67:72] = [0]*5  # the sack travels outside his tile
        x, y = self.ball()
        gaze = max(-.22, min(.24, (FLOOR-y-80)/410))
        v[8:11] = [.32+.17*ease((x-HOME)/260), gaze*.8, gaze]
        if phase in ("stall", "won"):
            # Cushion the return on his instep. A little salute, then a wink.
            # The palm is packed into the fourth components of this arm's joints.
            dip = self.dip()/UNIT
            v[53] -= dip
            v[49] -= dip*.5
            lift = ease((t-.17)/.32)
            v[60:63] = mix(v[60:63], (21, 42, -9), lift)
            v[63], v[59] = mix(v[63], 29, lift), mix(v[59], 57+3*ease((t-.5)/.22), lift)
            v[8] *= 1-lift
            v[5] -= 4*(ease((t-.34)/.2)-ease((t-.55)/.28))
            v[72] = 3 if .57 <= t < .82 else ease((t-.85)/.28)
        return v
