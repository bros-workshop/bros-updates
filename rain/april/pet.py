"""Little Bro in the April prank: a lanyard, a sign, and the button that works.

He is drawn by his own renderer, like on his page in Studio (bruddy/tools/stage.py), one frame for each request. This
file only acts. April draws the sign and the button, which it has from "sign" and "pill" in every reply.

A JSON line starts him: {"desk": [w, h], "height": 108, "density": 1.5, "deck": NAME, "lines": {...}}. His
first reply has the two sides of his sign, in his own pixel font.
{"dt": seconds, "pill": bool} asks for the next frame. {"now": "aside", "x": X} has him stand there, {"now": "press", "x": X,
"y": Y} sends him to click something, {"now": "leave"} sends him off, and {"now": "after"} is his last line. {"warm": the
first line} only gets the graphics ready.
"""
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bruddy/tools"), str(ROOT / "bruddy/src")]
import cairo
import bubble
import stage
import moves
from figure.motion import ease, evaluate, mix

PACE = 82           # rig units his feet cover in one cycle of the walk
QUICK = 1.25        # cycles a second


def bump(t, at, width):
    return ease((t-at+width)/width)*ease((at+width-t)/width) if abs(t-at) < width else 0


def ramp(t, a, b):
    return ease((t-a)/(b-a))


class Pet(stage.Stage):
    def arrive_with(self, request):
        cfg = {"height": request["height"], "talk": "stoic", "bubble_style": request.get("bubble", bubble.STYLES[0]),
               "speaker_name": False, "body": request.get("body", "house"), "head": request.get("head", "match"),
               "build": request.get("build", 50), "motion": "normal", "costume": "none", "hat": False}
        w, h = request["desk"]
        self.floor = h-6
        self.begin(dict(cfg=cfg, act="rest", density=request.get("density", 1.5), desk=[w, h], deck=request.get("deck"),
                        rail=[-400, w+400, self.floor], shelf=[0, 0, 0], home=0))
        self.look = (*self.look[:5], "lanyard", *self.look[6:])
        self.k = self.height/96
        self.lines = {line: line for line in request["lines"].values()}
        self.words = request["lines"]
        self.pill = bool(request.get("pill"))
        self.half = request.get("half", 90)     # of the button
        self.x, self.facing, self.held, self.flip, self.fall, self.carried = -60*self.k, 1, 1., 0., 0., None
        self.speech = self.shown = None
        self.home = w/2-self.half-52*self.k
        self.todo = [self.walk(self.home), self.tell("first"), self.tell("second"), self.turn(), self.choose()]
        self.began, self.now, self.events = 0., 0., []
        self.sides = [self.side(self.words[which], self.density) for which in ("front", "back")]

    @staticmethod
    def side(words, density):
        """One side of the sign: a white card with his letters on it."""
        w, h = 168, 38
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, math.ceil(w*density), math.ceil(h*density))
        c = cairo.Context(surface)
        c.scale(density, density)
        for inset, color in ((0, (.13, .10, .19)), (2, (1, .98, .93))):
            c.new_path()
            for x, y, turn in ((w-6, 6, -1), (w-6, h-6, 0), (6, h-6, 1), (6, 6, 2)):
                c.arc(x, y, 6-inset, turn*math.pi/2, (turn+1)*math.pi/2)
            c.set_source_rgb(*color)
            c.fill()
        c.set_source_rgb(.16, .10, .24)
        bubble._pixel_line(c, words, (w-bubble._pixels(words)+2)/2, (h-14)/2, density)
        return stage.png(surface)

    # ---- his body: a standing or walking rig, with the arm that holds the sign
    def rig(self, t, walking=0.):
        v = evaluate(t % 4, "stand", 0, 1)
        if walking:
            step = evaluate(t*QUICK, "walk", 0, 1)
            v[4:] = mix(v[4:], step[4:], walking)
        if self.held:
            i = 44
            x, y = v[i+12], v[i+13]
            sway = .8*bump(t % 2, 1, .9)
            hand, elbow = (x+15, y+3+sway, 13), (x+9.5, y-8+.5*sway, 9)
            for slot, value in zip((i+19, i+15, i+11), hand):
                v[slot] = mix(v[slot], value, self.held)
            for slot, value in zip((i+16, i+17, i+18), elbow):
                v[slot] = mix(v[slot], value, self.held)
        return v

    # ---- what he does. Each is (seconds, what to draw then, what is true afterwards).
    def walk(self, goal, carry=False):
        start = []

        def begin():
            start[:] = [self.x]
            self.facing = 1 if goal > self.x else -1
            return abs(goal-self.x)/(PACE*QUICK*self.k)

        def act(t, length):
            u = min(1, t/max(.01, length))
            self.x = start[0]+(goal-start[0])*u
            if carry:
                self.carried = max(0, self.home-self.x)
            return self.rig(t, min(1, t/.18, (length-t)/.22+.02)), max(.01, length-t)
        return begin, act, lambda: None

    def tell(self, which, look=None):
        def begin():
            self.speech = self.spoken([self.words[which]], hold=1.5)
            self.spoke = self.now
            return self.speech[1]+.1

        def act(t, length):
            v = self.rig(t)
            if look:
                look(v, t)
            return v, 0
        return begin, act, lambda: setattr(self, "speech", None)

    def turn(self):
        """He reads the sign, turns it around and holds up the other side."""
        def act(t, length):
            v = self.rig(t)
            at = ramp(t, 0, .3)-ramp(t, 1.5, 1.8)
            v[8] = mix(v[8], .5, at)
            v[10] = mix(v[10], .17, at)
            self.flip = ramp(t, .55, 1.05)
            return v, 0
        return lambda: 2., act, lambda: None

    @staticmethod
    def at_pill(v, t):
        """At the button, then at you, and a nod toward it."""
        there = ramp(t, 0, .25)-ramp(t, .85, 1.1)+.75*bump(t, 1.75, .45)
        v[8] = mix(v[8], .5, there)
        v[10] = mix(v[10], -.2, there)
        v[5] -= 4.2*bump(t, 1.75, .26)
        v[9] -= .12*bump(t, 1.75, .3)

    def choose(self):
        """By now the button that works is here, or he has to go and get it."""
        def begin():
            self.todo[1:1] = [self.nod()] if self.pill else self.fetch()
            return 0
        return begin, None, lambda: None

    def nod(self):
        def begin():
            self.speech = self.spoken([self.words["there"]], hold=1.7)
            self.spoke = self.now+.9
            return self.speech[1]+1
        return begin, lambda t, length: ((lambda v: (self.at_pill(v, t), (v, 0))[1])(self.rig(t))), lambda: setattr(self, "speech", None)

    def fetch(self):
        """No button yet. He goes off, pushes one in like a piece of furniture, and pats it once."""
        def away():
            self.events.append("pill")
            self.carried = self.home+90*self.k+2*self.half
            self.x = -self.half*2-60*self.k
            return 0

        def pat(t, length):
            v = self.rig(t)
            i = 24
            down = bump(t, .55, .2)
            reach = ramp(t, .05, .35)-ramp(t, .85, 1.1)
            for slot, value in zip((i+19, i+15, i+11), (33, 34-9*down, 12)):
                v[slot] = mix(v[slot], value, reach)
            for slot, value in zip((i+16, i+17, i+18), (20, 38, 10)):
                v[slot] = mix(v[slot], value, reach)
            v[8] = mix(v[8], .5, reach)
            v[10] = mix(v[10], -.2, reach)
            if t > .55 and not self.patted:
                self.patted = True
                self.events.append("pat")
            return v, 0
        self.patted = False

        def settled():
            self.carried = 0
            return 1.2
        return [self.walk(-60*self.k), (away, lambda t, length: (self.rig(t), 0), lambda: None),
                self.walk(self.home, carry=True), (settled, pat, lambda: None), self.tell("brought")]

    def aside(self, x):
        """Something needs the room. He finishes what he is at, and stands over there, turned to it."""
        if abs(x-self.x) > 4:
            begin, act, _ = self.walk(x)
            self.todo.append((begin, act, lambda: setattr(self, "facing", 1)))

    def press(self, x, y):
        """He sets his sign down and clicks it himself."""
        reach = 62*self.k

        def sign_down():
            return .5

        def lower(t, length):
            self.fall = ramp(t, .05, .45)
            self.held = 1-ramp(t, .2, .5)
            return self.rig(t), 0

        def point(t, length):
            v = self.rig(t)
            up = ramp(t, 0, .28)
            i = 44
            for slot, value in zip((i+19, i+15, i+11), (15, min(66, max(30, (self.floor-y)/self.k)), 14)):
                v[slot] = mix(v[slot], value, up)
            for slot, value in zip((i+16, i+17, i+18), (17, 48, 10)):
                v[slot] = mix(v[slot], value, up)
            v[8] = mix(v[8], .3, up)
            v[10] = mix(v[10], .3, up)
            if t > .42 and "press" not in self.said:
                self.said.add("press")
                self.events.append("press")
            return v, 0
        self.said = set()
        self.speech = None
        side = -14*self.k if x > self.x else 14*self.k
        self.take([(sign_down, lower, lambda: None), self.walk(x+side), (lambda: 1.4, point, lambda: None)])

    def leave(self, after=False):
        """Off to the nearer edge, with the lanyard on."""
        w = self.size[0]
        goal = -70*self.k if self.x < w/2 else w+70*self.k
        off = [self.walk(goal), (lambda: (self.events.append("gone"), 1e9)[1], None, lambda: None)]
        if after:
            self.held, self.fall = 0., self.fall or 1e-3
            off = [self.tell("after"), *off]
        self.speech = None
        self.take(off)

    def take(self, todo):
        self.todo, self.began, self.length = todo, None, 0

    # ---- one frame
    def encode(self, surface):
        """Only what is drawn. Most of the canvas is room for bigger moves than his here."""
        image = stage.pixels(surface)
        self.cut = image.getbbox() or (0, 0, 1, 1)
        return stage.encoded(image.crop(self.cut))

    def next(self, dt):
        self.now += max(0, min(.25, dt))
        if self.began == 0.:
            self.began = None
        while self.todo:
            begin, act, done = self.todo[0]
            if self.began is None:
                self.began, self.length = self.now, begin()
            if self.now-self.began < self.length:
                break
            if act and self.length < 1e8 and self.length:
                act(self.length, self.length)
            done()
            self.todo.pop(0)
            self.began = None
        t = self.now-(self.began or 0) if self.todo else self.now
        if self.todo and self.todo[0][1] is None:
            return self.reply(None, 0)
        v, travel = self.todo[0][1](t, self.length) if self.todo else (self.rig(self.now), 0)
        if self.fall and self.fall < 1 and not self.held:
            self.fall = min(1, self.fall+dt*2.2)
        return self.reply(v, travel)

    def reply(self, v, travel):
        # The desktop's own pace: 24 pictures a second while he moves, 12 while he stands or talks.
        calm = (not self.todo or self.speech) and not 0 < self.fall < 1
        out, self.events = {"events": self.events}, []
        if v is None:
            return out
        body = dict(moves.pose("neutral"), _camp=(v, 1))
        extra = dict(travel=travel) if travel else {}
        self.play = lambda t: stage.picture(body, (self.x, self.floor), self.facing, **extra)
        self.t = self.now
        out = self.frame(0) | out | {"wait": round(1000*(stage.STILL if calm else stage.ACT))}
        if not self.renderer.handle:
            raise RuntimeError("no 3D graphics")
        left, top, right, bottom = (edge/self.density for edge in self.cut)
        out.update(x=out["x"]+left, y=out["y"]+top, w=right-left, h=bottom-top)
        if self.sides:
            out["sides"], self.sides = self.sides, None
        self.renderer.moving = None
        k, hand = self.k, (v[63], v[59])
        out["sign"] = [round(self.x+self.facing*hand[0]*k, 1), round(self.floor-hand[1]*k, 1), round(self.flip, 3), round(self.fall, 3), self.facing]
        if self.carried is not None:
            out["pill"] = round(self.carried, 1)
        if self.speech:
            # The bubble hangs to his left: the sign is on the other side.
            size, self.size = self.size, (round(max(self.x+34*k, 340)), self.size[1])
            said = self.say((self.x, self.floor-14*k), max(0, self.now-self.spoke), *self.speech, repeat=False) if self.now >= self.spoke else None
            self.size = size
            if said and said.get("img"):
                out["say"] = {key: said[key] for key in ("img", "x", "y", "w", "h")}
                if said["img"] is self.shown:
                    del out["say"]["img"]       # It has that one.
                self.shown = said["img"]
        return out


def serve(source, sink):
    pet = Pet()
    try:
        for line in source:
            asked = json.loads(line)
            try:
                if "desk" in asked or "warm" in asked:
                    pet.arrive_with(asked.get("warm", asked))
                pet.pill = asked.get("pill", pet.pill)
                if asked.get("now") == "press":
                    pet.press(asked["x"], asked["y"])
                elif asked.get("now") == "aside":
                    pet.aside(asked["x"])
                elif asked.get("now"):
                    pet.leave(asked["now"] == "after")
                reply = pet.next(asked.get("dt", 0))
            except Exception as error:  # Without 3D graphics he stays home, and the button comes by itself.
                if os.getenv("HYPRBRO_BRUDDY_DEBUG") == "1":
                    raise
                reply = {"error": str(error)[:160], "events": []}
            print(json.dumps(reply, separators=(",", ":")), file=sink, flush=True)
    finally:
        pet.renderer.close()


if __name__ == "__main__":
    serve(sys.stdin, sys.stdout)
