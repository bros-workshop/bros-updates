"""Temporary occluders and contacts in logical desktop coordinates."""
from dataclasses import dataclass
import math

import terrain


def behind(image, origin, density, rectangles):
    """Cut the complete frame, including glow and props, at nearer edges."""
    import cairo
    ctx = cairo.Context(image)
    ctx.set_operator(cairo.OPERATOR_CLEAR)
    ctx.set_antialias(cairo.ANTIALIAS_NONE)
    for x, y, w, h in rectangles:
        left, top = math.floor((x-origin[0])*density), math.floor((y-origin[1])*density)
        right, bottom = math.ceil((x+w-origin[0])*density), math.ceil((y+h-origin[1])*density)
        ctx.rectangle(left, top, right-left, bottom-top)
    ctx.fill()


def gap_frame(image, gap, height, density):
    """Center the eyes of peek_over in a short layer entirely below the app."""
    import cairo
    strip = cairo.ImageSurface(cairo.FORMAT_ARGB32, image.get_width(), gap*density)
    ctx = cairo.Context(strip)
    eyes = image.get_height()-round(.75*height*density)
    ctx.set_source_surface(image, 0, strip.get_height()//2-eyes)
    ctx.paint()
    return strip


def menu_cue(message, snapshot):
    """Only the focused window's current popup tree may cover his camp."""
    if (len(message) >= 9 and message[0] == "menu" and (len(message)-5) % 4 == 0 and
            message[1:3] == [str(snapshot["monitor"]), str(snapshot["focus"])]):
        values = list(map(int, message[5:]))
        rects = tuple(tuple(values[i:i+4]) for i in range(0, len(values), 4))
        x, y, _, _ = rects[0]
        return rects, (x+int(message[3])*24, y+int(message[4])*24)
    return (), None


def mix(a, b, t):
    t = min(1., max(0., t))
    return tuple(x+(y-x)*t*t*(3-2*t) for x, y in zip(a, b))


def gaze(point, facing, pointer, height):
    dx = (pointer[0]-point[0])*facing
    dy = point[1]-.7*height-pointer[1]
    distance = max(height*.5, math.hypot(dx, dy))
    return dx/distance, dy/distance


class Lean:
    """A screen-edge grip. Gaze changes never restart the duck or the return."""
    def __init__(self, now):
        self.began = now
        self.current = self.retreat = None
        self.reveal = 0.

    def frame(self, session, now):
        from moves import pose
        target = session.contact
        if self.current and self.current.point != target.point and self.reveal > 0:
            self.retreat = self.current, self.reveal
            self.began = now+.62
        self.current = target
        elapsed = now-self.began
        if elapsed < 0:
            grip, initial = self.retreat
            self.reveal = 0.
            u = 0. if session.quiet else max(0., initial-(elapsed+.62)/.16)
            session.deadline = now+1/24 if u else self.began
        else:
            grip = target
            u = self.reveal = 1. if session.quiet else min(1., elapsed/.38)
            session.deadline = now+1/24 if u < 1 else None
        inset, look = grip.lean
        if session.quiet:
            look = (0, 0)
        # The old drawing uses the same entry and clipping as the joint rig.
        offset = inset*96/session.height
        body = pose("neutral")
        body.update(root_x=-42+(offset+66)*u, root_y=18, head=-20, gaze_x=look[0], gaze_y=look[1],
                    _margin=math.floor(inset+session.height*2/3),
                    _beat=("peek_around", u*.38, dict(reveal=u, look=look, inset=offset)))
        if session.sleeping:
            body["eyes"] = "sleep"
        if not u:
            body["opacity"] = 0
        session.draw(body, grip.point, "overlay", grip.facing, ("lean", grip.lean, u, session.sleeping),
                     sample=("mapped", 0, 0))


@dataclass(frozen=True)
class Lip:
    clip: str
    facing: int
    point: tuple
    hidden: tuple


def lips(rect, origin, world, height, pointer, blockers):
    x, y, w, h = rect
    ox, oy, ow, oh = world.bounds
    cw, ch = world.canvas
    # Keep the entire tile inside the other two sides on the way out.
    if w < cw or h < ch:
        return []
    u = max(x+cw/2, min(x+w-cw/2, origin[0]))
    v = max(y+ch-3, min(y+h-3, origin[1]))
    candidates = [
        (y-oy, Lip("peek_over", 1, (u, y+height*60/96-1), (u, y+ch-3))),
        (x-ox, Lip("peek_around", -1, (x, v), (x+cw/2, v))),
        (ox+ow-x-w, Lip("peek_around", 1, (x+w, v), (x+w-cw/2, v))),
        (oy+oh-y-h, Lip("peek_under", 1, (u, y+h+height*88/96-1), (u, y+h-3))),
    ]
    result = []
    for space, lip in candidates:
        tile = terrain.box(lip.point, cw, ch)
        if not terrain.clear(lip.point, world.canvas, world.bounds, blockers):
            continue
        if pointer and terrain.intersects(tile, (pointer[0]-16, pointer[1]-16, 32, 32)):
            continue
        result.append((space, lip))
    return [lip for _, lip in sorted(result, key=lambda pair: -pair[0])]


class Peek:
    """Keep the current grip through gaze changes. Release it before switching sides."""
    def __init__(self, rect, picture, now):
        self.rect = rect
        self.home = picture
        self.lip = None
        self.phase = "wait"
        self.began = now
        self.reveal = 0

    def frame(self, session, now):
        from moves import pose
        world, height = session.world, session.height
        menu, pointer = session.menu
        body, home, facing = self.home
        if self.rect not in menu:
            if self.phase != "caught":
                self.phase, self.began = "caught", now
                self.caught, self.source, self.side = session.last_picture
                if session.last_beat:
                    self.caught = dict(self.caught, _beat=session.last_beat)
            t = (now-self.began-.26)/.42
            if t >= 1:
                return False
            session.draw(self.caught if t <= 0 else pose("float"), mix(self.source, home, t),
                         "overlay", self.side)
            session.deadline = self.began+.26 if t < 0 else now+1/24
            return True

        blockers = [*world.shell, *(r for r in menu if r != self.rect)]
        choices = lips(self.rect, home, world, height, pointer, blockers)
        if self.phase == "caught":
            self.phase, self.began = "wait", now
        if self.phase == "rise" and self.lip not in choices:
            self.phase, self.began, self.initial = "duck", now, self.reveal
        if self.phase == "duck":
            self.reveal = max(0, self.initial-(now-self.began)/.18)
            if not self.reveal:
                self.phase, self.began = "wait", now
        if self.phase == "wait":
            x, y, w, h = self.rect
            cw, ch = world.canvas
            t = (now-self.began)/.27
            # A partly covered actor scoots to the exposed side.
            radius = height*.36
            covered = x <= home[0]-radius and home[0]+radius <= x+w and y <= home[1]-height and home[1] <= y+h
            if w < cw or h < ch or not covered:
                sides = sorted(((x-cw/2, home[1]), (x+w+cw/2, home[1]), (home[0], y-3),
                                (home[0], y+h+ch-3)), key=lambda p: math.dist(p, home))
                target = next((p for p in sides if terrain.clear(p, world.canvas, world.bounds, blockers)), None)
                if target:
                    session.draw(body, mix(home, target, t), "overlay", facing)
                    session.deadline = now+1/24 if t < 1 else None
                    return True
            if t < 1 or not choices or session.quiet:
                if self.lip:
                    point = self.lip.hidden
                else:
                    point = mix(home, (x+w/2, y+h/2+ch/2-3), t)
                session.draw(body, point, "overlay", facing)
                session.deadline = now+1/24 if t < 1 else None
                return True
            self.lip, self.phase, self.began = choices[0], "rise", now
        if self.phase == "rise":
            self.reveal = min(1., (now-self.began)/.38)
        lip = self.lip
        point = mix(lip.hidden, lip.point, self.reveal)
        look = gaze(point, lip.facing, pointer, height)
        body = pose("neutral")
        clip = "duck" if self.phase == "duck" else lip.clip
        body.update(gaze_x=look[0], gaze_y=look[1],
                    _beat=(clip, now-self.began, dict(edge=lip.clip, reveal=self.reveal, look=look)))
        session.draw(body, point, "overlay", lip.facing, sample=("mapped", 0, 0))
        session.deadline = None if self.phase == "rise" and self.reveal == 1 else now+1/24
        return True


@dataclass(frozen=True)
class Exit:
    point: tuple
    masks: tuple = ()


def exit_at(contact, world):
    """A fully hidden point behind a real edge, close to the visible contact."""
    x, y = contact.point
    ox, oy, width, height = world.bounds
    cw, ch = world.canvas
    choices = [Exit((x, oy+height+ch)), Exit((ox-cw/2, y)), Exit((ox+width+cw/2, y))]
    for win in reversed(world.windows):
        rect = tuple(win["box"])
        a, b, w, h = rect
        if w < cw or h < ch:
            continue
        if contact.window == win["id"]:
            if contact.plane == "top" and a+cw/2 <= x <= a+w-cw/2:
                return Exit((x, b+ch-3), (rect,))
            continue
        if b <= y-ch+3 and y+3 <= b+h:
            if a+cw/2 <= x <= a+w-cw/2:
                return Exit((x, y), (rect,))
            choices.append(Exit((a+cw/2 if x < a+w/2 else a+w-cw/2, y), (rect,)))
    return min(choices, key=lambda edge: math.dist(edge.point, contact.point))


class Passage:
    """Both endpoints are entirely behind a window or offscreen during the crossing."""
    def __init__(self, start, end, world, *, hidden=False):
        self.out = exit_at(start, world)
        self.into = exit_at(end, world) if end else None
        self.cross = 0 if hidden else min(.62, max(.16, math.dist(start.point, self.out.point)/360))
        self.arrive = self.cross + (min(1.75, math.dist(start.point, end.point)/475) if end else 0)
        self.duration = self.arrive + (min(.82, max(.43, math.dist(end.point, self.into.point)/280)) if end else 0)

    def hidden(self, elapsed):
        return self.cross <= elapsed < self.arrive

    def frame(self, motion, elapsed):
        from moves import pose
        leaving = elapsed < self.arrive or self.into is None
        edge = self.out if leaving else self.into
        contact = motion.start if leaving else motion.end
        t = (min(1, elapsed/max(.001, self.cross)) if leaving else
             (self.duration-elapsed)/(self.duration-self.arrive))
        point = mix(contact.point, edge.point, t)
        body = pose("neutral")
        body["_behind"] = edge.masks
        if edge.point[1] > contact.y:
            name = "edge_climb_down" if leaving else "edge_pull_up"
            body["_beat"] = name, elapsed, dict(reveal=t if leaving else 1-t)
        elif edge.point != contact.point:
            # Walk sideways past the rim. Put the entire actor behind the edge
            # before changing the exit, including his trailing arm and flame.
            facing = 1 if edge.point[0] > contact.x else -1
            return body, point, facing if leaving else -facing
        return body, point, contact.facing


class Climb:
    """Approach from the clear right margin. Keep the control in front even on release."""
    def __init__(self, start, end, height):
        self.up = bool(end.ledge)
        self.rect = end.ledge or start.ledge
        self.height = height
        self.approach = max(.12, (start.x-self.rect[0]-self.rect[2]-height*.65)/115) if self.up else 0
        self.duration = self.approach+1.21 if self.up else .56

    def frame(self, motion, elapsed):
        from moves import pose
        start, end = motion.start.point, motion.end.point
        body = pose("neutral")
        body["_behind"] = (self.rect,)
        x, y, w, h = self.rect
        if self.up:
            side = x+w+self.height*.65, start[1]
            grip = end[0], end[1]+self.height*.5-1
            t = elapsed-self.approach
            if t < 0:
                return body, mix(start, side, elapsed/self.approach), -1
            if t < .51:
                u = t/.51
                point = mix(side, grip, u)
                point = point[0], point[1]-self.height*.2*math.sin(math.pi*u)
                beat = "edge_hands", t, dict(reveal=u)
            else:
                u = (t-.51)/.7
                point = mix(grip, end, u)
                beat = "edge_pull_up", t-.51, dict(reveal=u*u*(3-2*u))
        else:
            u = elapsed/self.duration
            point = mix(start, end, u)
            point = point[0], start[1]+(end[1]-start[1])*u*u
            beat = "edge_drop", elapsed, dict(reveal=u)
        body["_beat"] = beat
        return body, point, -1 if self.up else 1


class Inspection:
    """Go behind the adjoining pane, lean back into view, then retrace the steps."""
    duration = 4.2

    def __init__(self, lip, rect):
        self.lip, self.rect = lip, rect

    def frame(self, motion, elapsed):
        from moves import pose
        lip = self.lip
        t = min(elapsed, self.duration-elapsed)
        body = pose("neutral")
        body["_behind"] = (self.rect,)
        if t <= .68:
            point = mix(motion.start.point, lip.hidden, t/.68)
            return body, point, -lip.facing if elapsed < 1 else lip.facing
        reveal = min(1., (t-.68)/.43)
        point = mix(lip.hidden, lip.point, reveal)
        clip = lip.clip if elapsed < self.duration-1.11 else "duck"
        body["_beat"] = clip, elapsed, dict(edge=lip.clip, reveal=reveal, look=(.6, -.4))
        return body, point, lip.facing


def beside(contact, world, height):
    for window in world.windows:
        if window["id"] == contact.window:
            continue
        rect = tuple(window["box"])
        for lip in lips(rect, contact.point, world, height, None, world.shell):
            delta = contact.x-lip.point[0]
            if (lip.clip == "peek_around" and 0 < lip.facing*delta <= height*1.4 and
                    abs(lip.point[1]-contact.y) < height*.4):
                return Inspection(lip, rect)
    return None
