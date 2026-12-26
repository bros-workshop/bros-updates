"""He feels the desktop cube turn.

The compositor puts him on the cube, tips him by its angle and walks him along his face, so this only draws what he
does about it: eyes to the corner, knees soft, a look round it when there is time for one, and one move across when the
switch is on. It runs from Kickflip's first frame to a moment after its last one. While it runs, placement waits; a
switch is never held up for him.
"""
from collections import namedtuple
from dataclasses import replace
import time

import terrain
import wander
from figure.motion import ease
from figure.turns import LOOK

RATE = 1/40
MOVES = {"flip": ("kickflip", .5), "step": ("step_over", .2), "hop": ("hop_over", .3)}
ROUND = .16         # seconds to come round when the corner is behind him
BACK = .3           # and to turn back to the page afterward
BRACED = .22
MEASURE = .1        # a page needs about three frames to say where it is quiet; then a ledge outside it will do
HOME = .31
SHUFFLE = .3        # one sidestep in figure/beats.py, whatever time it gets here

# One thing after another: what he does from `began` to `ends`, `clock` its own time, `side` the way he faces.
Act = namedtuple("Act", "began ends name clock side options", defaults=({},))


def mirrored(joints):
    """The same picture, for a drawing that faces the other way."""
    v = joints[:]
    for i in (4, 8, 9, 12, 16, *(i+k for i in (24, 44) for k in (0, 3, 4, 8, 12, 16, 19))):
        v[i] = -v[i]
    v[80], v[82] = 1-v[80], -v[82]     # the flame's side, and its sway
    return v


class SitDown:
    """Onto the ledge he landed on."""
    name = "sit"

    def __init__(self, height):
        self.height, self.duration = height, 1.84

    def frame(self, motion, elapsed):
        return wander.seat(motion.end, self.height, elapsed)


class Turn:
    def __init__(self, session, tell, now):
        self.s, self.tell = session, tell
        self.latest = None          # the newest placement, for when he is back on his feet
        self.side = 0
        self.landing = None
        self.here = None            # where he stands since he stepped round to the next page
        self.walk = None            # the way back to his own spot: how far, from when, until when, steps
        self.acts = []
        self.over = False
        self.until = None
        s = session
        self.page = s.world.snapshot.get("workspace") if s.world else None
        if s.speech:
            s.speech.clear("turn")
        s.camp.cancel()
        self.phase = "watch" if self.able() else "carried"  # carried: the picture he has goes round with the page
        if self.phase == "watch":
            s.catch_up(now)
            self.at = s.contact
            _, (_, y), self.facing = s.last_picture
            self.held = s.clips.joints[:] if s.clips.joints else None
            if self.held:
                from figure.beats import shift_body
                shift_body(self.held, (self.at.y-y)*96/s.height)    # a seat hangs below its ledge
            s.animation = s.held_clip = s.held_base = s.after_stand = None
        s.deadline = s.action = s.breath_at = s.breath = None

    def able(self):
        s, c = self.s, self.s.contact
        return bool(c and s.child and s.last_picture and s.world and not s.renderer.failed
                    and not (c.gap or c.lean or c.ledge or c.gutter or s.lean or s.peek or s.menu[0])
                    and not (s.suppressed or s.sleeping or s.waiting_for_camp or s.pending_world)
                    and s.action not in {"pickup", "held", "release", "wake", "grip"}
                    and (not s.animation or s.animation.name in s.clips.stationary))

    # What the cube says -----------------------------------------------------------------------------------------

    def event(self, words, now):
        what = words[0]
        if what in ("side", "go") and self.phase == "air" and self.landing and now >= self.lands:
            # Turned again before the last one was over: the page he landed on is the one he stands on now.
            self.at, self.landing, self.phase, self.side = self.landing, None, "watch", 0
            self.acts = []
            self.page = self.s.world.snapshot.get("workspace")
        if what == "side" and self.phase in ("watch", "home"):
            self.look(int(words[1]), now)
        elif what in ("peek", "lean", "in", "round") and self.phase in ("watch", "home") and not self.s.quiet:
            getattr(self, {"in": "retreat", "round": "step_round"}.get(what, what))(*map(float, words[1:]), now)
        elif what == "go":
            self.go(words[1], int(words[2]), float(words[3]), float(words[4]), now, *map(int, words[5:]))
        elif what == "back" and self.phase == "watch":
            self.phase = "home"
        elif what == "away":
            self.leave()
        elif what == "over":
            self.over = True
            if words[1] == "aborted" or self.phase in ("watch", "carried", "gone") or (self.phase == "air" and not self.landing):
                self.finish(now)
            elif self.phase == "home" and self.s.quiet:
                self.finish(now)
            elif self.phase == "home":
                began = max(now, self.walk[2]) if self.walk else now
                self.perform([*(a for a in self.acts if a.name == "sidestep" and now < a.ends),
                              Act(began, began+HOME, "look_back", lambda n: min(HOME, n-began), self.side)], now)
        if what != "back":          # home again, but the cube still has a little way to go
            self.tick(now)

    def perform(self, acts, now):
        """From the picture he is in now, whatever it is."""
        first = acts[0]
        if self.until is not None and self.s.clips.joints and not (self.acts and self.acts[0] is first):
            self.held = self.s.clips.joints[:]
        self.acts, self.until = acts, acts[-1].ends
        self.face(first.side)

    def face(self, side):
        if side != self.facing:
            self.facing = side
            self.held = mirrored(self.held) if self.held else None

    def brace(self, side, now):
        return Act(now, now+BRACED, "brace", lambda n: n-now, side)

    def look(self, side, now):
        if side == self.side:
            return
        self.side, self.phase = side, "watch"
        self.tell(("round " if self.here else "stand ")+self.place(self.here or self.at))
        if self.s.quiet:
            return                  # reduced motion: the one step across is all he does
        acts = []
        if self.facing != side:
            acts.append(Act(now, now+ROUND, "turn", lambda n: .55*min(1, (n-now)/ROUND), -side))
        self.perform([*acts, self.brace(side, now+ROUND*len(acts))], now)

    def shuffle(self, dx, starts, arrives, steps):
        steps = int(steps)
        if not steps:
            return []
        stride = dx*self.side*96/self.s.height/steps
        return [Act(starts, arrives, "sidestep", lambda n: SHUFFLE*steps*min(1, (n-starts)/(arrives-starts)), self.side,
                    dict(direction=-1, stride=stride))]

    def peek(self, side, dx, starts, arrives, steps, now):
        """There is time: over to the corner, and a look at what is coming."""
        self.walk = None
        before = [act for act in self.acts if act.began < starts] or [self.brace(self.side, now)]
        self.perform([*before, *self.shuffle(dx, starts, arrives, steps),
                      Act(arrives, arrives+LOOK, "look_round", lambda n: n-arrives, self.side)], now)

    def lean(self, side, now):
        self.perform([self.brace(self.side, now)], now)

    def retreat(self, dx, starts, arrives, steps, now):
        self.walk = (dx, starts, arrives, steps) if steps else None
        self.perform([Act(now, starts, "draw_in", lambda n: n-now, self.side), *self.shuffle(dx, starts, arrives, steps),
                      self.brace(self.side, arrives)], now)

    def step_round(self, side, x, starts, arrives, now):
        """One stride over the edge, still under the fingers. From here he stands on the next page."""
        self.walk = None
        self.here = None if self.here else terrain.Contact(0, self.s.world.bounds[0]+x, self.at.y, self.at.plane, int(side))
        self.tell(("round " if self.here else "stand ")+self.place(self.here or self.at))
        after = arrives+MOVES["step"][1]
        self.perform([Act(starts, after, "step_over",
                          lambda n: (n-starts)/(arrives-starts) if n < arrives else 1+n-arrives, self.side),
                      Act(after, after+1.1, "notice", lambda n: n-after, self.side)], now)

    def go(self, move, side, began, lands, now, page=1):
        if self.phase not in ("watch", "home"):
            self.leave()
            return
        self.phase, self.move = "air", move
        self.began, self.lands, self.measured = began, lands, now+MEASURE
        self.age = now
        if self.until is not None and self.s.clips.joints:
            self.held = self.s.clips.joints[:]
        self.until = lands+MOVES[move][1]
        self.face(side)
        self.side, self.acts = side, []
        if not self.s.renderer.failed:
            self.tell("stand "+self.place(self.here or self.at))
        if not page:                # back to the page he came from, where his own spot is
            self.here = None
            if self.tell("land "+self.place(self.at)) == "ok":
                self.landing = self.at
            else:
                self.leave()

    def leave(self):
        """No spot, or no time: he goes round the corner with the page he is on and comes back the ordinary way."""
        if self.phase == "gone":
            return
        self.tell("stay")
        s = self.s
        s.turn = None
        s.stop()
        s.turn = self
        self.phase, self.landing, self.here, self.until = "gone", None, None, None
        self.acts = []

    def finish(self, now):
        s = self.s
        if self.here and s.child:
            self.arrive(now)
            return
        c = s.contact
        facing = self.side or self.facing if self.phase in ("home", "air") else 0
        if c and s.child and facing == -c.facing and not s.quiet:
            self.phase, self.began, self.until = "round", now, now+BACK
            self.held = None
            self.tick(now)
            return
        s.turn = None
        latest = self.latest
        if self.phase in ("home", "air", "round") and c and s.child:
            if c.home and not s.quiet:
                from desktop import Motion
                sit = SitDown(s.height)
                s.animation = Motion("wander", c, c, now, sit.duration, "overlay", passage=sit)
                s.action, s.deadline = "motion", now
            elif c.camp and not s.quiet and not s.clips.on_floor(s):
                s.start("settle", c, c, now, sit=True)
            else:
                s.clips.reset()
                s.prepare_rest(now)
        elif self.phase in ("watch", "carried") and s.contact and not s.animation:
            s.prepare_rest(now)
        if latest:
            s.follow(*latest[0], **latest[1])

    def arrive(self, now):
        """He walked round with the cube, so he is already on the page. From the corner he goes on foot."""
        s = self.s
        s.turn = None
        _, points, _, _, snapshot, *_ = self.latest[0] if self.latest else (None, (), None, None, {})
        s.contact = self.here
        if points and points[0].camp:
            s.contact = replace(self.here, camp=True, window=points[0].window, home=points[0].home)
        s.clips.reset()
        if self.latest and snapshot.get("workspace") != self.page:
            s.follow(*self.latest[0], **self.latest[1])
        else:
            s.prepare_rest(now)

    # Where he comes down ----------------------------------------------------------------------------------------

    def follow(self, args, options, now):
        self.latest = args, options
        if self.phase == "air" and not self.landing:
            self.land(now)

    def land(self, now):
        """The page that is arriving has its own clear spot, from the same map as always."""
        if not self.latest:
            return
        from actor import bounds as canvas_size
        monitor, points, shell, bounds, snapshot, _, cfg, *rest = self.latest[0]
        s = self.s
        if snapshot.get("workspace") == self.page:
            return                  # still the page he is leaving
        ground = s.ground(bounds, self.latest[1].get("floor") or (rest[1] if len(rest) > 1 else None))
        spot = points[0] if points else ground
        if snapshot.get("windows") and cfg.get("interactivity", "edges") != "edges" and not (spot and spot.camp) and now < self.measured:
            return
        if (shell is None or not spot or spot.gap or spot.lean or spot.ledge or spot.gutter
                or monitor["id"] != s.world.monitor["id"] or bounds != s.world.bounds):
            self.leave()
            return
        before = s.world, s.contact
        world = terrain.World(monitor, points, shell, bounds, snapshot, canvas_size(s.height), ground)
        world.observe(None, now)
        s.world, s.contact = world, replace(spot, route="")
        if self.tell("land "+self.place(spot)) != "ok":
            s.world, s.contact = before
            self.leave()
            return
        self.landing, self.here = spot, None

    def place(self, contact):
        x, y = self.s.mount(contact.point, contact.plane)
        ox, oy = self.s.world.bounds[:2]
        return f"{contact.x:.2f} {contact.y:.2f} {ox+x:.2f} {oy+y:.2f}"

    # What he looks like -----------------------------------------------------------------------------------------

    def tick(self, now):
        s = self.s
        if s.turn is not self:
            return
        s.deadline = None
        if self.phase == "round":
            if now < self.until:
                self.draw("turn", .55*(now-self.began)/BACK, -s.contact.facing)
                s.deadline = now+RATE
                return
            s.clips.joints = mirrored(s.clips.joints) if s.clips.joints else None
            self.finish(now)
        elif self.phase == "air":
            if not self.landing:
                if now > self.lands-RATE:
                    self.leave()
                    return
                if now >= self.measured:
                    self.land(now)
                    if self.phase != "air":
                        return
            self.draw_air(now)
            if self.over and now >= self.until:
                self.finish(now)
                return
            s.deadline = now+RATE if now < self.until else None if self.landing else self.lands
        elif self.acts and self.phase in ("watch", "home"):
            while len(self.acts) > 1 and now >= self.acts[1].began:
                self.acts.pop(0)
                self.held = s.clips.joints[:] if s.clips.joints else None
                self.face(self.acts[0].side)
            act = self.acts[0]
            self.draw(act.name, max(0, act.clock(now)), act.side, age=now-act.began, held=self.held, **act.options)
            if self.phase == "home" and self.over and now >= self.until:
                self.finish(now)
                return
            s.deadline = now+RATE if now < self.until else None     # fingers still: he is still

    def draw_air(self, now):
        name, after = MOVES[self.move]
        # The surface shows a drawing a frame after it is made, so draw for the frame that will show it.
        now += RATE/2
        if now < self.lands:
            t = max(0, (now-self.began)/max(.001, self.lands-self.began))
        else:
            t = 1+min(after, now-self.lands)
        self.draw(name, t, self.side, age=now-self.age, held=self.held)

    def draw(self, name, t, facing, **options):
        from moves import pose
        body = pose("neutral")
        body["_beat"] = name, t, options
        contact = self.landing or self.here or self.at
        self.s.draw(body, (contact.x+self.astray(), contact.y), contact.plane, facing)

    def astray(self):
        """The cube can be home before he is. Then his own surface walks the rest."""
        if not (self.over and self.walk and self.phase == "home"):
            return 0
        dx, starts, arrives, steps = self.walk
        step, part = divmod(min(1, max(0, (time.monotonic()-starts)/(arrives-starts)))*steps, 1)
        return -dx*(1-(step+ease((part-.14)/.66))/steps)
