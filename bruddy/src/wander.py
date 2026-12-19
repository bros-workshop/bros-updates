"""Trips between measured contacts. Unmeasured space stays behind the app."""
import secrets

from figure import camp, rail
from figure.motion import ease, mix
from moves import pose


def delay(level, on_ac):
    base = 42+secrets.randbelow(49) if level == "lot" else 180+secrets.randbelow(181)
    return base if on_ac else base*3


def choose(start, end, height, previous):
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
        return "longboard" if span>=3 and previous!="longboard" else "line_hop"
    if end.route == "run" and start.y == end.y and end.span[0] <= start.x <= end.span[1]:
        choices = ["balance"]+["stroll"]*5
        if end.home == "rail":
            choices += ["balance"]*4
        if span >= 3:
            choices += ["longboard"]*12+["bounce"]
        if span <= 5 and end.home != "room":
            choices += ["crawl"]
        return secrets.choice([name for name in choices if name != previous])
    if end.route == "drop" and end.y > start.y and span <= 1.5:
        return "umbrella" if end.y-start.y>height*2.3 and previous!="umbrella" and secrets.randbelow(3) else "line_hop"
    return "hide"


def seat(contact, height, elapsed=1.84):
    body = pose("camp_sit")
    drop = 0
    if contact.home in ("room", "column"):
        body["_beat"] = "floor_sit", min(1.5, elapsed), {"variant": 1}
    else:
        drop = round(height*.25*min(1, elapsed/1.2))
        body["_beat"] = "rail_sit", elapsed, {}
    body["_drop"] = drop
    return body, (contact.x, contact.y+drop), contact.facing


class Trip:
    def __init__(self, start, end, height, name):
        self.height, self.name = height, name
        if name in ("ride", "fold"):
            self.duration = .62 if name == "ride" else .95+1.84
            return
        self.falling = end.route == "fall" and name == "line_hop"
        self.rise = .22 if self.falling else 1.84 if start and start.home else 0
        self.facing = end.facing
        self.duration = self.rise+1.84
        self.steps = []
        self.cross = 3.25 if self.rise else 1.55
        if name == "float":
            self.cross = 1.8+abs(end.y-start.y)/(2.5*height)
        elif name != "hide":
            self.facing = 1 if end.x>start.x else -1
            self.cross = 0
            def add(move, a, b, direction):
                if a==b:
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
                add("stroll",start.point,a,1 if a[0]>start.x else -1)
                add(name,a,b,-1)
                add("stroll",b,end.point,1 if end.x>b[0] else -1)
            else:
                add(name,start.point,end.point,self.facing)
        # Compress only the windup, keeping the authored flight and landing.
        if self.falling:
            self.cross -= .71
        self.duration += self.cross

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
            body, point, facing = seat(end, self.height)
            body["_idle"] = idle_pose("lookout", 5+5*elapsed/self.duration)
            return body, point, facing
        t = elapsed-self.rise
        if t<0:
            return seat(start, self.height, -t*1.84/self.rise)
        if t>=self.cross:
            return seat(end, self.height, t-self.cross)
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
            if t<=duration:
                x,y = rail.position(move,t,options,a,b,self.height)
                body["_beat"] = move,t,options
                drop = rail.hang_drop(move,t,options,self.height)
                body["_drop"] = drop
                return body,(x,y+drop),facing
            t -= duration
        return seat(end,self.height,0)
