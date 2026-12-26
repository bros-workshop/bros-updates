"""Little Bro notices a hole in the screen: a place that is kept for an app that isn't back yet.

peaceout says which places are open, and until when, in kept-places.<desktop> while it brings the apps back. The worker
reads that when it changes, so nothing waits or asks here. He passes over most holes, or only looks up. Now and then he
goes: he leans in from the neighbor's edge, or sits down on it. He is out of there before the place fills or closes.
"""
from dataclasses import dataclass, replace
import math
import secrets
from types import SimpleNamespace

import edges
import terrain

LOOK = 2.6, 4.4      # seconds a place has been empty when he looks up
ROOM = 7             # seconds that must be left for a visit
AWAY = {"lean": 1.7, "sit": 3.4}  # he starts back this long before the place closes
REST = 600           # seconds between two visits
GOES = 3, 5          # out of five holes he goes to three. He looks up at one more
QUICK = .17


@dataclass(frozen=True)
class Spot:
    kind: str                # lean or sit
    contact: terrain.Contact
    hidden: tuple            # right behind it, where nobody sees him
    masks: tuple
    lip: edges.Lip | None    # the edge he looks over
    window: int = 0


def waiting(place, world, now):
    """The place is on his screen and nobody is in it."""
    x, y, w, h = place["box"]
    inside = x+w*.2, y+h*.2, w*.6, h*.6
    return (place["screen"] == world.monitor["id"] and place["until"] > now and
            w > world.canvas[0]*1.6 and h > world.canvas[1]*1.4 and
            not any(terrain.intersects(inside, win["box"]) for win in world.windows))


def spots(place, world, height):
    x, y, w, h = place["box"]
    cw, ch = world.canvas
    ox, oy, ow, _ = world.bounds
    found = []
    aim = x+w*(30+secrets.randbelow(41))/100, y+h*(38+secrets.randbelow(25))/100+ch/2
    for win in world.windows:
        rect = tuple(win["box"])
        others = [*world.shell, *(o["box"] for o in world.windows if o is not win)]
        for lip in edges.lips(rect, aim, world, height, None, others):
            u, v = lip.point
            beyond = {"peek_over": (u, rect[1]-ch*.4), "peek_under": (u, rect[1]+rect[3]+ch*.4),
                      "peek_around": (u+lip.facing*cw*.4, v-ch/2)}[lip.clip]
            if not (x < beyond[0] < x+w and y < beyond[1] < y+h):
                continue
            here = terrain.Contact(0, *lip.point, "overlay", lip.facing)
            found.append(Spot("lean", here, lip.hidden, (rect,), lip, win["id"]))
            if lip.clip == "peek_over":
                # The room above the window is empty, so he can sit down in it.
                seat = terrain.Contact(win["id"], u, rect[1], "top", 1 if u < x+w/2 else -1)
                if world.supports(seat):
                    found.append(Spot("sit", replace(seat, window=0), lip.hidden, (rect,), lip, win["id"]))
    # On the top edge of the place, legs in it, before the quiet stretch of the bar.
    bar = next((r for r in world.shell if r[1] <= oy+8 and r[3] < ch and r[2] > ow*.5 and 0 <= y-r[1]-r[3] <= 24), None)
    if bar:
        quiet = bar[0]+bar[2]*.3
        top, bottom = terrain.ledge_room(y, world.canvas, oy)
        room = quiet-cw/2, top, cw, bottom-top
        if (x+cw*.7 <= quiet <= x+w-cw*.7 and top >= oy and
                not any(terrain.intersects(room, r) for r in terrain.without_shelf(world.shell, bar))):
            seat = terrain.Contact(0, quiet, y, "top", 1 if quiet < x+w/2 else -1, shelf=bar)
            found.append(Spot("sit", seat, (quiet, oy), (), None))
    return found


def pick(place, world, height):
    """A seat as often as a lean, where there is a choice."""
    found = spots(place, world, height)
    kinds = sorted({spot.kind for spot in found})
    if not kinds:
        return None
    kind = secrets.choice(kinds)
    return secrets.choice([spot for spot in found if spot.kind == kind])


def ease(t):
    t = min(1., max(0., t))
    return t*t*(3-2*t)


class Gaze:
    """Down into it, up, across, now and then at the person. The eyes rest in between."""
    def __init__(self, now):
        self.old = self.new = (0., 0.)
        self.began, self.until = now, now+.35
        self.left = []

    def at(self, now):
        if now >= self.until:
            if not self.left:
                self.left = [(.9, -.9), (.8, .8), (-.2, .1), (1., -.2)]
                secrets.SystemRandom().shuffle(self.left)
            self.old, self.new = self.new, self.left.pop()
            self.began, self.until = now, now+1.1+secrets.randbelow(14)/10
        return edges.mix(self.old, self.new, (now-self.began)/.3)

    def to(self, look, now):
        if self.new != look:
            self.old, self.new, self.began = self.at(now), look, now
        self.until = now+60

    def due(self, now):
        return now+1/24 if now-self.began < .3 else self.until


class Visit:
    """He looks up, goes there out of sight, has his look, and goes home. It takes the slot of a menu peek in the worker."""
    def __init__(self, session, place, spot, now):
        self.place, self.spot = place, spot
        self.phase, self.began = "look", now
        self.known = {win["id"] for win in session.world.windows}
        self.edge = next((win["box"] for win in session.world.windows if win["id"] == spot.window), None)
        self.home = session.contact
        _, (x, y), facing = session.last_picture
        self.start = replace(self.home, x=x, y=y, facing=facing, shelf=None)
        self.held = list(session.clips.joints)
        self.path = edges.Passage(self.start, replace(spot.contact, x=spot.hidden[0], y=spot.hidden[1]), session.world)
        self.gaze = Gaze(now)
        self.why = None      # what sends him away: here, alone or now
        self.reveal, self.turned, self.greeted = 1., False, False
        self.lost = None     # when peaceout stopped keeping the place

    # ---------------------------------------------------------------- what he hears
    def told(self, places, now):
        if self.lost is None and not any(p["place"] == self.place["place"] for p in places):
            self.lost = now

    def see(self, world, now):
        """A window that wasn't there before and touches the place is the app. The neighbor moving means it is closing."""
        fresh = [win["box"] for win in world.windows if win["id"] not in self.known]
        self.known |= {win["id"] for win in world.windows}
        edge = next((win["box"] for win in world.windows if win["id"] == self.spot.window), None)
        if any(terrain.intersects(self.place["box"], box) for box in fresh):
            self.leave("here", now)
        elif self.spot.window and (edge is None or max(abs(a-b) for a, b in zip(edge, self.edge)) > 3):
            self.leave("now", now)

    def leave(self, why, now):
        if self.why == "now" or self.why == why or self.why == "here" and why == "alone":
            return
        self.why = why
        if self.phase in ("look", "out", "hidden"):
            return
        if self.phase in ("greet", "greet_out"):
            if why == "now":
                self.go("duck", now)
        elif self.phase not in ("duck", "slip", "up", "wait"):
            seated = self.phase in ("hold", "sigh") and self.spot.kind == "sit"
            if why == "alone":
                self.go("sigh", now)
            elif seated and self.spot.contact.shelf and why == "here":
                self.go("feet", now)
            elif self.spot.kind == "sit":
                self.go("up" if self.spot.contact.shelf else "slip", now)
            else:
                self.go("duck", now)

    def go(self, phase, now):
        if self.phase == "rise":
            self.reveal = ease((now-self.began)/.43)
        self.phase, self.began, self.turned = phase, now, True

    # ---------------------------------------------------------------- what he does
    def frame(self, session, now):
        if session.quiet or session.renderer.failed:
            session.peek = None
            session.enter(session.world, now)
            return True
        if self.why is None and self.lost is not None and now-self.lost > .25:
            self.leave("now", now)
        if self.why is None and now > self.place["until"]-AWAY[self.spot.kind]:
            self.leave("alone", now)
        for _ in range(4):  # a phase that is over hands on at once
            phase = self.phase
            if getattr(self, phase)(session, now, now-self.began):
                return True
            if session.peek is not self:
                return True
        return True

    def draw(self, session, beat, t, point, facing, now, *, masks=(), next=1/24, sunk=0, **options):
        """One picture. The first moments of a phase grow out of the last picture."""
        from moves import pose
        joints = session.clips.joints
        if self.turned and joints:
            self.held, self.turned = list(joints), False
        blend = min(1., (now-self.began)/.13)
        if blend < 1 and self.phase not in ("look", "climb", "rise", "greet"):
            options.update(grown=self.held, blend=blend)
        body = pose("neutral")
        body["_beat"] = beat, t, options
        body["_behind"] = masks
        session.draw(body, point, "overlay", facing, sample=("mapped", 0, sunk))
        session.deadline = now+next

    def look(self, session, now, t):
        """The eyes first, then the head."""
        if t >= .95 or self.why in ("here", "now") and t > .3:
            if self.why:
                session.peek = None
                session.contact = self.home
                session.prepare_rest(now)
                return True
            self.go("out", now)
            return False
        x, _, w, _ = self.place["box"]
        side = (1 if x+w/2 > self.start.x else -1)*self.start.facing
        self.draw(session, "notice", t, self.start.point, self.start.facing, now, held=self.held, side=side, size="normal")
        return True

    def out(self, session, now, t):
        session.contact = terrain.Contact(0, *self.start.point, "overlay", self.start.facing)
        if t >= self.path.cross:
            self.phase = "hidden"
            return False
        body, point, facing = self.path.frame(SimpleNamespace(start=self.start, end=self.start), t)
        sample = ("mapped", 0, 0) if "_beat" in body else ("walk", t, 0)
        session.draw(body, point, "overlay", facing, sample=sample)
        session.deadline = now+1/24
        return True

    def hidden(self, session, now, t):
        if t < self.path.arrive and not self.why:
            session.deadline = self.began+self.path.arrive
            return True
        if self.why in ("alone", "now"):
            return self.back(session, now)
        session.contact = self.spot.contact
        self.go("wait" if self.why else "rise" if self.spot.kind == "lean" else "climb", now)
        return False

    # leaning in
    def lean(self, session, now, reveal, **options):
        lip = self.spot.lip
        next = options.pop("next", 1/24)
        point = edges.mix(lip.hidden, lip.point, reveal)
        if lip.clip == "peek_around":
            options["inset"] = 7  # both hands on the edge and well in: there is nothing to cover
            point = lip.point
        self.draw(session, lip.clip, now-self.began, point, lip.facing, now, masks=self.spot.masks, next=next,
                  edge=lip.clip, reveal=reveal, look=self.gaze.at(now), **options)
        return True

    def rise(self, session, now, t):
        if t >= .43:
            self.go("hold", now)
            return False
        return self.lean(session, now, ease(t/.43))

    def hold(self, session, now, t):
        if self.spot.kind == "sit":
            return self.seated(session, now, t)
        self.lean(session, now, 1.)
        # Nothing is drawn while he just looks.
        session.deadline = min(self.gaze.due(now), self.place["until"]-AWAY["lean"]+.01)
        return True

    def sigh(self, session, now, t):
        """Nobody is coming. A look at the person, shoulders up and down, and that was that."""
        if t >= 1.15:
            self.go("duck" if self.spot.kind == "lean" else "stand", now)
            return False
        self.gaze.to((0., 0.), now)
        shrug = ease((t-.25)/.2)-ease((t-.62)/.35)
        extra = dict(shrug=1.5*shrug, tilt=.24*shrug, blink=ease((t-.8)/.09)-ease((t-.95)/.12))
        return self.seated(session, now, t, **extra) if self.spot.kind == "sit" else self.lean(session, now, 1., **extra)

    def duck(self, session, now, t):
        for_app = self.why == "here"
        u = 1-t/(QUICK if for_app or self.why == "now" else .34)
        if u <= 0:
            if for_app and self.spot.lip and not self.greeted:
                self.go("wait", now)
                return False
            return self.back(session, now)
        return self.lean(session, now, ease(u)*self.reveal)

    # sitting on the edge
    def climb(self, session, now, t):
        here, shelf = self.spot.contact, self.spot.contact.shelf
        length = .42 if shelf else .62
        if t >= length:
            self.go("sit", now)
            return False
        u = t/length
        if shelf:  # down from the edge of the screen
            point = here.x, self.spot.hidden[1]+(here.y-self.spot.hidden[1])*u*u
            self.draw(session, "edge_drop", t, point, here.facing, now, reveal=u)
        else:
            self.draw(session, "edge_pull_up", t, edges.mix(self.spot.hidden, here.point, u), here.facing, now,
                      masks=self.spot.masks, reveal=ease(u))
        return True

    def seated(self, session, now, t, stand=None, **options):
        from moves import sample, seat_offset
        here = self.spot.contact
        clock = 1.84+t if stand is None else stand
        # The picture goes down with him, so that there is room in it for his feet.
        sunk = seat_offset(session.height)*sample("perch", min(1.24, clock*1.24/1.84))[1]
        self.draw(session, "hole_seat", clock, (here.x, here.y+sunk), here.facing, now, next=1/18, sunk=sunk,
                  look=self.gaze.at(now), **options)
        return True

    def sit(self, session, now, t):
        if t >= 1.5:
            self.go("hold", now)
            self.turned = False
            self.held = list(session.clips.joints)
            return False
        return self.seated(session, now, 0, stand=1.84*t/1.5)

    def feet(self, session, now, t):
        """The app slides in under him. He lifts his feet, watches it go by, and nods."""
        if t >= 2.3:
            self.go("stand", now)
            return False
        self.gaze.to((.8, -1.), now)
        up = ease(t/QUICK)-ease((t-.95)/.4)
        nod = math.sin(math.pi*min(1, max(0, (t-1.45)/.5)))**2
        return self.seated(session, now, t, feet=up, nod=nod)

    def stand(self, session, now, t):
        if t >= .85:
            self.go("up" if self.spot.contact.shelf else "slip", now)
            return False
        return self.seated(session, now, 0, stand=1.84*(1-t/.85))

    def slip(self, session, now, t):
        """Down behind the window he sat on."""
        length = .3 if self.why in ("here", "now") else .5
        if t >= length:
            if self.why == "here":
                self.go("wait", now)
                return False
            return self.back(session, now)
        u = t/length
        self.draw(session, "edge_climb_down", t, edges.mix(self.spot.contact.point, self.spot.hidden, u*u), self.spot.contact.facing,
                  now, masks=self.spot.masks if t > .1 else (), reveal=ease(u))
        return True

    def up(self, session, now, t):
        """Back over the edge of the screen."""
        here, length = self.spot.contact, .38
        if t >= length:
            return self.back(session, now)
        u = t/length
        point = here.x, here.y+(self.spot.hidden[1]-here.y)*ease(u)
        self.draw(session, "edge_hands", t, point, here.facing, now, reveal=u)
        return True

    # the app is here
    def wait(self, session, now, t):
        if t < .55 and self.spot.lip:
            session.deadline = self.began+.55
            return True
        if not self.spot.lip:
            return self.back(session, now)
        self.go("greet", now)
        return False

    def greet(self, session, now, t):
        """Out again for a look at who came in. One nod."""
        self.gaze.to((.9, .1), now)
        if t >= 1.75:
            self.greeted, self.why = True, "seen"
            self.go("duck", now)
            return False
        nod = math.sin(math.pi*min(1, max(0, (t-.85)/.5)))**2
        return self.lean(session, now, ease(t/.4), nod=nod)

    def back(self, session, now):
        """Nobody sees him. From here he goes home the way he always does."""
        session.peek = None
        world, home = session.world, self.home
        target = next((p for p in world.rails if p.support == home.support and math.dist(p.point, home.point) < 2),
                      world.rails[0] if world.rails else world.floor)
        if target and (target.gap or target.lean or target.home):
            session.enter(world, now, expand=target.camp)
        else:
            session.transfer(terrain.Contact(0, *self.spot.hidden, "overlay", self.spot.contact.facing), target, now, hidden=True)
        return True
