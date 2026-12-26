"""Trips between measured contacts. Unmeasured space stays behind the app."""
from math import exp
import secrets

from figure import camp, evening, hangout, rail
from figure.motion import ease, mix
from moves import pose


def delay(level, on_ac):
    base = 42+secrets.randbelow(49) if level == "lot" else 180+secrets.randbelow(181)
    return base if on_ac else base*3


LINES = "rail", "bar"       # the homes where he has a line under him, clear for a whole tile either way
# What he has just done with his board, for a line that follows it. SPEECH-LINES.md says what each one looks like.
MOMENTS = {"bridge": "board_bridge", "scooter": "board_scoot", "surf": "board_surf", "carry": "board_carry"}
SPOKEN = frozenset({*MOMENTS.values(), "board_sit", "board_slip"})


def moment(passage):
    """The name of what a trip that has just ended was, or None. Most trips are nothing he would mention."""
    name = getattr(passage, "name", None)
    if name == "climb_box" and any(step[1] == "lean_on" for step in getattr(passage, "steps", ())):
        return "board_slip"
    if name in ("carry", "cruise") and getattr(passage, "board", 0):
        return "board_sit"
    return MOMENTS.get(name)


def room_to_sit(end, height):
    """On a line, with no break in it near where his wheels would be."""
    return end.home in LINES and not (end.feature and abs(end.x-end.feature) < .8*height)


def with_board(start, end, height, previous, board):
    """The ways along a line with his board. On the deck already, he sets off from there, the way he sits (1 or -1)."""
    length = abs(start.x-end.x)*96/height
    way = 1 if end.x > start.x else -1
    # Standing up off it he comes down at its tail, behind where he sat.
    behind = not board or end.span[0] <= start.x-way*.73*height <= end.span[1]
    if end.home not in LINES or start.home not in LINES or board == -way:
        return []
    if end.route == "gap":
        fits = min(abs(start.x-end.feature), abs(end.x-end.feature)) >= .82*height
        return ["bridge"]*2 if behind and fits else []
    names = ["cruise"]*(6 if length >= 288 else 0)
    if 100 <= length:
        names += ["carry"]*2*behind
    if board and 90 <= length <= 420:
        names += ["scooter"]*4
    return [name for name in names if name != previous]


def choose(start, end, height, previous, board=0):
    if not start or start.window != end.window or not start.home:
        return "hide"
    if start.home == end.home == "column" and end.route == "float":
        return "float"
    span = abs(start.x-end.x)/height
    if end.route in ("ride", "fold"):
        return end.route
    if end.route == "fall" and end.y > start.y and span <= 1.5:
        return "line_hop"
    if end.route in ("slide","climb_box"):
        top, bottom = (start,end) if end.route=="slide" else (end,start)
        if top.x < end.feature < bottom.x and bottom.y-top.y>=height:
            return end.route
    if end.route == "gap" and min(start.x,end.x)<end.feature<max(start.x,end.x) and start.y==end.y:
        ways = with_board(start, end, height, previous, board)
        if span >= 3 and previous != "longboard" and not board:
            ways.append("longboard")
        return secrets.choice(ways) if ways else "line_hop"
    if end.route == "run" and start.y == end.y and end.span[0] <= start.x <= end.span[1]:
        ways = with_board(start, end, height, previous, board)
        if board and ways:
            return secrets.choice(ways)
        choices = ["balance"]+["stroll"]*5+ways
        if end.home == "rail":
            choices += ["balance"]*4
        if span >= 3:
            choices += ["longboard"]*8+["bounce"]
        if span <= 5 and end.home != "room":
            choices += ["crawl"]
        return secrets.choice([name for name in choices if name != previous])
    if end.route == "drop" and end.y > start.y and span <= 1.5:
        return "umbrella" if end.y-start.y>height*2.3 and previous!="umbrella" and secrets.randbelow(3) else "line_hop"
    return "hide"


def seat(contact, height, elapsed=1.84, board=0):
    """board: he sits on his longboard, its nose this way (1 or -1)."""
    body = pose("camp_sit")
    drop = 0
    if board:
        body["_beat"] = "deck_sit", 0., {}
    elif contact.home in ("room", "column"):
        body["_beat"] = "floor_sit", min(1.5, elapsed), {"variant": 1}
    else:
        drop = round(height*.25*min(1, elapsed/1.2))
        body["_beat"] = "rail_sit", elapsed, {}
    body["_drop"] = drop
    return body, (contact.x, contact.y+drop), board or contact.facing


class Trip:
    def __init__(self, start, end, height, name, board=0):
        """board: he starts out sitting on it, facing 1 or -1. self.board: he ends up sitting on it."""
        self.height, self.name = height, name
        self.board, self.holds = board if name == "ride" else 0, bool(board)
        if name in ("ride", "fold"):
            self.holds = bool(self.board)
            self.duration = (1.7 if board else .62) if name == "ride" else .95+1.84
            return
        self.falling = end.route == "fall" and name == "line_hop"
        self.rise = .22 if self.falling else 1.84 if start and start.home else 0
        self.facing = end.facing
        self.steps, self.away = [], None
        journey = name in hangout.JOURNEYS
        leans = None
        if name == "climb_box":
            # Up a wall he has just walked to with his board, he may lean it there first.
            spot = end.feature+hangout.WALL*height/96
            fits = start.home in LINES and start.x-spot >= .5*height and (
                not board or board < 0 and start.x+.73*height <= start.span[1])
            if fits and secrets.randbelow(5) < 2:
                leans = spot
        if board and (journey or leans):
            self.rise = 0
        elif board:
            # Whatever comes next needs his hands. He gets off and puts it away, if there is room behind him.
            self.holds = (not self.falling and bool(start.span)
                          and start.span[0] <= start.x-board*.73*height <= start.span[1])
            if self.holds:
                opts = dict(length=0., more=("deck", "away"))
                self.rise = hangout.of("carry", opts, True).length
                self.away = opts, board
        if journey:
            # After a bridge he needs the room to set it down again too.
            room = room_to_sit(end, height) and (name != "bridge" or abs(end.x-end.feature)*96 >= 142*height)
            if room and (name == "scooter" or secrets.randbelow(10) < 7):
                self.board = 1 if end.x > start.x else -1
        self.last = 0 if self.board else 1.84
        self.duration = self.rise+self.last
        self.cross = 3.25 if self.rise else 1.55
        if name == "float":
            self.cross = 1.8+abs(end.y-start.y)/(2.5*height)
        elif name != "hide":
            self.facing = 1 if end.x>start.x else -1
            self.cross = 0
            def add(move, a, b, direction):
                if a==b:
                    return
                if move in hangout.JOURNEYS:
                    opts = self.journey(move, start, end, board)
                    self.steps.append((hangout.of(move, opts, True).length, move, a, b, opts, direction))
                    self.cross += self.steps[-1][0]
                    return
                duration, opts = rail.plan(move,a,b,height)
                if end.route=="gap" and move=="longboard":
                    opts["gap"] = abs(end.feature-a[0])/abs(b[0]-a[0])
                self.steps.append((duration,move,a,b,opts,direction))
                self.cross += duration
            if name in ("slide","climb_box"):
                down = name=="slide"
                top, bottom = (start,end) if down else (end,start)
                wall = end.feature
                high, low = (wall-height/3,top.y), (wall+height/3,bottom.y)
                a,b = (high,low) if down else (low,high)
                begin = start.point
                if leans:
                    begin = leans, start.y
                    add("lean_on",start.point,begin,-1)
                add("stroll",begin,a,1 if a[0]>begin[0] else -1)
                add(name,a,b,-1)
                add("stroll",b,end.point,1 if end.x>b[0] else -1)
            else:
                add(name,start.point,end.point,self.facing)
        # Compress only the windup, keeping the authored flight and landing.
        if self.falling:
            self.cross -= .71
        self.duration += self.cross

    def journey(self, name, start, end, board):
        there = end.x if name != "lean_on" else end.feature+hangout.WALL*self.height/96
        length = abs(there-start.x)*96/self.height
        begin, ending = "deck" if board else "hop", "deck" if self.board else "away"
        more = () if name == "scooter" else (begin,) if name == "lean_on" else (begin, ending)
        if name == "cruise" and (length >= 430 or ending == "away"):
            # He gets off early and carries it the rest of the way.
            more += ((62+secrets.randbelow(14))/100 if length >= 430 else 1.,)
        if name == "bridge":
            more += (abs(end.feature-start.x)*96/self.height,)
        return dict(length=length, more=more)

    def along(self, name, t, opts, at, way):
        body = pose("neutral")
        body["_beat"] = name, t, opts
        return body, (at[0]+way*hangout.eye(name, opts, t)*self.height/96, at[1]), way

    def frame(self, motion, elapsed):
        start, end = motion.start, motion.end
        if self.name == "fold":
            if elapsed >= .95:
                return seat(end, self.height, elapsed-.95)
            at = start if elapsed < .45 else end
            body = pose("neutral")
            body["_beat"] = "tuck", elapsed, dict(fold=.45, duration=.95, direction=1)
            return body, at.point, at.facing
        if self.name == "ride":
            from figure.beats import idle_pose
            body, point, facing = seat(end, self.height, board=self.board)
            if self.board:
                body["_beat"] = "deck_sit", elapsed, dict(rocked=1 if end.x >= start.x else -1)
                return body, point, facing
            body["_idle"] = idle_pose("lookout", 5+5*elapsed/self.duration)
            return body, point, facing
        t = elapsed-self.rise
        if t<0 and self.away:
            return self.along("carry", elapsed, self.away[0], start.point, self.away[1])
        if t<0:
            return seat(start, self.height, -t*1.84/self.rise)
        if t>=self.cross:
            return seat(end, self.height, t-self.cross, self.board)
        body = pose("neutral")
        if self.name == "float":
            # Lead with his eyes. The hands paddle and the feet trail
            # behind, then find their weight again before he sits.
            u = t/self.cross
            body["_beat"] = "floor_sit", 0., {"variant": 1}
            v = camp.support("feet")
            camp.hover(v, u, "aside")
            v[10] += (.28 if end.y < start.y else -.28)*ease(t/.22)*ease((self.cross-t)/.65)
            v[66] = 1
            body["_camp"] = v, ease(t/.54)*ease((self.cross-t)/.54)
            travel = ease((t-.32)/(self.cross-.64))
            return body, tuple(mix(start.point, end.point, travel)), end.facing
        if self.name == "hide":
            # Use the supporting edge as a mask. The middle of the crossing
            # is behind the app and never paints a path through a paragraph.
            leaving = self.rise and t<1.55
            at = start if leaving else end
            u = max(0,min(1,1-t/1.55 if leaving else 1-(self.cross-t)/1.55))
            if at.home in ("room", "column"):
                phase = .45*(1-u) if leaving else .45*(1+u)
                body["_beat"] = "tuck", phase, dict(fold=.45,duration=.9,direction=1)
                if u==0:
                    body["opacity"]=0
                return body,at.point,at.facing
            body["_behind"] = ((at.x-self.height,at.y,2*self.height,2*self.height),)
            body["_beat"] = "surface", u, {}
            return body,at.point,at.facing
        if self.falling:
            t += .71*min(1, t/.24)
        for duration,move,a,b,options,facing in self.steps:
            if t<=duration and move in hangout.JOURNEYS:
                return self.along(move, t, options, a, facing)
            if t<=duration:
                x,y = rail.position(move,t,options,a,b,self.height)
                body["_beat"] = move,t,options
                drop = rail.hang_drop(move,t,options,self.height)
                body["_drop"] = drop
                return body,(x,y+drop),facing
            t -= duration
        return seat(end,self.height,0,self.board)


class Evening:
    """A while on his board, where he sits. He is still on it when it is over."""
    name, holds = "evening", True

    def __init__(self, board, head):
        self.board, self.head, self.duration = board, head, evening.LENGTH

    def frame(self, motion, elapsed):
        body = pose("neutral")
        body["_beat"] = "evening", elapsed, dict(dress=evening.dress(elapsed, self.head))
        return body, motion.start.point, self.board


class Settle:
    """Everything goes away at once, and he sits there as if nothing had been out."""
    name, holds, board, duration = "settle", False, 0, 1.84

    def __init__(self, height):
        self.height = height

    def frame(self, motion, elapsed):
        return seat(motion.end, self.height, elapsed)


class Surf:
    """The window he sits on is being dragged. He rides it on his board until it lies still."""
    name, holds, board = "surf", False, 0

    def __init__(self, held, height, now):
        self.held, self.height = held, height
        self.speed = self.lean = 0.
        self.moved = self.drawn = now
        self.over = None

    def push(self, dx, now):
        took = min(.2, max(.008, now-self.moved))
        self.speed = mix(self.speed, dx/took, min(1., took/.06))
        self.moved = now

    def frame(self, motion, elapsed):
        now, facing = motion.began+elapsed, motion.start.facing
        idle, step = now-self.moved, max(0., now-self.drawn)
        self.drawn = max(self.drawn, now)
        speed = self.speed*exp(-idle/.12)
        # He is left behind a little by whatever it does.
        self.lean = mix(self.lean, max(-1., min(1., -facing*speed*72/(900*self.height))), 1-exp(-step/.09))
        if self.over is None and idle > .5 and elapsed > rail.MOUNT+.7:
            self.over = elapsed
            motion.duration = elapsed+hangout.SURF
        body = pose("neutral")
        body["_beat"] = "surf", elapsed, dict(held=self.held, lean=self.lean, over=self.over)
        return body, (motion.start.x+facing*hangout.surf_eye(elapsed, self.over)*self.height/96, motion.start.y), facing
