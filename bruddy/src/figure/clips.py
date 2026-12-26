"""Worker adapter for shared character clips. Placement owns contact selection."""
from dataclasses import replace
from math import inf
import secrets
import time

import terrain

from . import beats, repertoire


class DesktopClips:
    stationary = beats.DURATION.keys() - beats.TRAVEL

    def __init__(self):
        self.noticed = self.played = self.busy_until = -inf
        self.light = 0
        self.seam = None
        self.try_seam = False
        self.next_ride = self.next_shoe = None
        self.repertoire = repertoire.Repertoire()
        self.reset()

    def reset(self):
        self.joints = None
        self.sitting = self.ducked = False
        self.variant = 1

    @staticmethod
    def on_floor(s):
        c = s.contact
        _, y, _, h = s.world.bounds
        return c and c.plane != "top" and 0 <= y+h-c.y <= s.height*.43

    def start(self, s, motion_type, name, source, target, now, velocity_y, options):
        if name in {"walk", "board", "camp_walk"} and not s.quiet:
            direction = 1 if target.x > source.x else -1
            if self.sitting:
                s.start("get_up", source, source, now, following=(name, target))
                return True
            if source.facing != direction:
                s.start("turn", source, replace(source, facing=direction), now, following=(name, target))
                return True
        if name == "open" and s.last_picture and not s.quiet:
            if now-self.noticed < 20:
                s.prepare_rest(now)
                return True
            name = "notice"
            self.noticed = now
            options["side"] = s.look_side*source.facing
        if name not in beats.DURATION:
            return False
        if name in beats.pastimes.LENGTH:
            if s.quiet or s.suppressed or not s.events_allowed:
                if name == "dim":
                    self.light = 2/3
                return True
            self.played = now
            if name == "kickturn":
                options.setdefault("length", 160*s.height/96)
            if name == "dim":
                self.light = 2/3
                s.renderer.dimming = self.light
        if name == "floor_sit":
            self.variant = secrets.randbelow(10)
        if name in beats.ACTS:
            options.update(sit=self.sitting, seed=secrets.randbits(32), turn=self.repertoire.version(name, now),
                           deck=s.look[1], hat=s.look[6], landed=s.contact.plane == "top")
        options.update(dim=self.light, held=self.joints, variant=self.variant, facing=source.facing, target=target.facing,
                       direction=source.facing*(1 if target.x > source.x else -1), speed=velocity_y)
        if name == "tuck":
            previous = s.animation
            if previous and previous.name == "tuck" and not s.quiet:
                # A route change during travel starts at the light, not the
                # tile's foot anchor. There is no second gather or full body.
                opt = previous.clip
                t = (now-previous.began)*opt["duration"]/previous.duration
                if opt["fold"] <= t < opt["duration"]-.5:
                    progress = beats.ramp(t, opt["fold"], opt["duration"]-.5)
                    options["bead"] = beats.along(opt["path"], progress*opt["distance"], previous.end.point)
            if self.joints and self.joints[67]:
                options["quick"] = True
            options["rim"] = s.world.bounds[1]+s.world.bounds[3]-3
        if name == "plunge":
            options["variant"] = secrets.randbelow(4) if s.idle_enabled else 1
        duration = beats.plan(name, source.point, target.point, s.height, options)
        if s.quiet:
            duration = .12
        plane = source.plane
        if name in beats.TRAVEL:
            plane = "overlay" if "overlay" in (source.plane, target.plane) else "top"
            s.contact = None
        touchdown = options.get("impact") if not s.quiet else None
        s.animation = motion_type(name, source, target, now, duration, plane, clip=options,
                                  touchdown=touchdown, velocity_y=velocity_y)
        s.action, s.deadline = "motion", now
        return True

    def scene(self, s, motion, elapsed):
        from moves import pose
        name, opt = motion.name, motion.clip
        body = pose("camp_sit" if self.sitting else "neutral")
        t = elapsed*opt["duration"]/motion.duration
        if s.quiet and name in beats.TRAVEL:
            body["opacity"] = abs(2*elapsed/motion.duration-1)
            c = motion.start if elapsed < motion.duration/2 else motion.end
            return body, c.point, c.facing
        body["_beat"] = (name, t, opt)
        point, facing = beats.place(name, t, opt, motion.start.point, motion.end.point,
                                    s.height, s.world.bounds, body)
        return body, point, facing

    def interrupt(self, s, now, reason):
        """Soft finishes locally. Quick folds the last shown pose. Gone draws nothing."""
        motion = s.animation
        if reason == "gone":
            s.stop()
            return
        if not motion or motion.clip is None:
            return
        if motion.name == "plunge" and reason == "soft":
            return  # gravity continues until contact
        at = motion.start
        if s.last_picture:
            _, (x, y), facing = s.last_picture
            at = replace(at, x=x, y=y, facing=facing)
        s.after_stand = None
        if reason == "quick":
            s.start("tuck", at, motion.end, now, quick=True)
        else:
            sit = self.sitting and motion.name != "get_up"
            if motion.name == "floor_sit":
                sit = now-motion.began >= .7
            s.contact = at
            s.start("settle", at, at, now, sit=sit)

    def preflight(self, s, now):
        m = s.animation
        if not m.clip or m.name == "settle":
            return
        if s.quiet and m.duration > .12:
            self.interrupt(s, now, "soft")
        elif m.name == "last_inch" and "wall" in m.clip and self.split(s) != m.clip["wall"]:
            self.interrupt(s, now, "quick")
        elif m.name == "kickturn" and not self.lane_clear(s, m.clip["length"]):
            self.interrupt(s, now, "quick")

    def finished(self, s, motion, now):
        if motion.clip is None:
            if motion.base is None:
                self.sitting = False
            return False
        name, opt = motion.name, motion.clip
        if name == "duck":
            self.ducked = True
            s.start("peek", s.contact, s.contact, now)
            return True
        if name == "rise":
            self.ducked = False
        if name != "notice":
            self.sitting = name in ("floor_sit", "scoot") or bool(opt.get("sit"))
            s.seated = False
        if name in beats.ACTS:
            if s.speech:
                s.speech.performed(repertoire.moment(name, opt), now)
            if s.contact.plane == "top":
                return False    # he sits back down where he was
        if opt.get("pastime") and self.can_play(s, now):
            if self.play(s, opt["pastime"], now):
                return True
        if opt.get("following") and not s.quiet:
            action, target = opt["following"]
            if (action not in {"idle", "sack"} or s.on_ac) and s.world.route_ok(action, s.contact, target, s.height):
                s.start(action, s.contact, target, now)
                return True
        s.prepare_rest(now, initial=bool(opt.get("lost_support")))
        return True

    def rest(self, s):
        from moves import pose
        c = s.contact
        if s.action in {"pickup", "held", "release"}:
            return False
        if s.sleeping or s.held_clip or not self.on_floor(s):
            return False
        if self.ducked:
            name, t = "peek", 1.85
        elif self.sitting:
            if (s.action == "floor_event" and self.split(s) != self.seam):
                self.schedule(s, time.monotonic())
            name, t = "floor_sit", 1.5
        else:
            return False
        body = pose("camp_sit")
        body["_beat"] = (name, t, {"variant": self.variant, "dim": self.light})
        s.draw(body, c.point, c.plane, c.facing, (name, self.variant, self.light))
        return True

    def prepare(self, s, now):
        if not self.on_floor(s) or s.sleeping or s.doze_pending or s.held_clip:
            return False
        if s.quiet and s.contact.plane == "bottom":
            # Bare desktop retains its static pickup-ready pose.
            self.sitting = False
            return False
        if not self.sitting and not self.ducked:
            if s.on_ac and s.idle_enabled and not s.quiet:
                s.start("floor_sit", s.contact, s.contact, now)
                return True
            self.sitting = True
        if not self.ducked:
            self.schedule(s, now)
        s.rest()
        return True

    @staticmethod
    def split(s):
        """Only use the short stretch from an adjacent corner to a split."""
        c = s.contact
        if c.camp:
            return None  # a sampled camp grants only the named spot
        panels = sorted(w["box"] for w in s.world.windows if w["box"][3] >= s.world.bounds[3]*.72)
        for (x, y, w, h), (right, top, _, height) in zip(panels, panels[1:]):
            if 0 <= right-x-w <= 24 and abs(y+h-top-height) < 12:
                wall = right if c.x < right else x+w
                if .32*s.height < abs(wall-c.x) <= 1.65*s.height:
                    return wall

    def can_play(self, s, now):
        return (s.on_ac and not s.quiet and s.idle_enabled and not s.suppressed and s.events_allowed
                and now-self.played >= 600 and now >= self.busy_until and not (s.menu[0] or s.peek)
                and not (s.speech and s.speech.active))

    def schedule(self, s, now):
        # The next floor event has its own deadline, independent of breathing.
        # A hidden surface cancels both.
        clock = time.localtime()
        hour = clock.tm_hour
        night = hour >= 23 or hour < 7
        change = ((7 if night else 23)-hour) % 24
        delay = change*3600-clock.tm_min*60-clock.tm_sec
        if not night:
            self.light = 0
        elif (not s.on_ac or s.quiet or not s.idle_enabled or not s.events_allowed):
            self.light = 2/3
        s.renderer.dimming = self.light
        if self.next_ride is None:
            self.next_ride = now+600+secrets.randbelow(86400)
        if self.next_shoe is None:
            self.next_shoe = now+600+secrets.randbelow(604800)
        wall = self.split(s)
        if wall != self.seam:
            self.seam = wall
            self.try_seam = wall is not None and secrets.randbelow(3) == 0
        if s.on_ac and s.idle_enabled and not s.quiet and s.events_allowed:
            wait = max(self.played+600-now, self.busy_until-now, 1.2)
            if night and not self.light:
                delay = min(delay, wait)
            elif not night:
                due = min(self.next_shoe, self.next_ride)-now
                delay = min(delay, max(wait, 1.2 if self.try_seam else due))
        s.action, s.deadline = "floor_event", now+max(1, delay)

    @staticmethod
    def lane_clear(s, length):
        c = s.contact
        if not c or c.camp:
            return False
        end = c.x+c.facing*length
        size = (s.world.canvas[0]+length, s.world.canvas[1])
        return terrain.clear(((c.x+end)/2, c.y), size, s.world.bounds, s.world.obstacles(c))

    def play(self, s, name, now):
        c = s.contact
        options = {}
        if name == "last_inch":
            wall = self.split(s)
            if wall is None or wall != self.seam:
                return False
            side = 1 if wall > c.x else -1
            x = wall-side*30*s.height/96
            options.update(destination=x, wall=wall, side=side)
            obstacles = [*s.world.shell, *(w["box"] for w in s.world.windows
                         if w["box"][3] < s.world.bounds[3]*.72)]
            size = (abs(x-c.x)+s.world.canvas[0], s.world.canvas[1])
            if not terrain.clear(((c.x+x)/2, c.y), size, s.world.bounds, obstacles):
                return False
        if name == "kickturn":
            length = 160*s.height/96
            # A sampled seat has no permission to ride through neighboring
            # cells. A bare floor can prove the entire lane clear by geometry.
            if not self.lane_clear(s, length):
                return False
            options["length"] = length
        if self.sitting:
            s.start("get_up", c, c, now, pastime=name)
        else:
            s.start(name, c, c, now, **options)
        return True

    def tick(self, s, now):
        if s.action != "floor_event":
            return False
        s.action = s.deadline = None
        if not s.contact or s.suppressed:
            return True
        hour = time.localtime().tm_hour
        night = hour >= 23 or hour < 7
        name = None
        if night and not self.light:
            name = "dim"
        elif not night:
            if self.try_seam:
                self.try_seam = False
                name = "last_inch"
            elif now >= self.next_shoe:
                self.next_shoe = now+604800
                name = "shoe"
            elif now >= self.next_ride:
                self.next_ride = now+86400
                name = "kickturn"
        if not (name and self.can_play(s, now) and self.play(s, name, now)):
            self.schedule(s, now)
            s.rest()
        return True
