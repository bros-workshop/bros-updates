"""Act out one Little Bro setting at a time for the Studio stage.

Studio draws the desktop. This worker draws him with the desktop worker's own
renderer, seats, trips, hobbies and speech plates, and answers one request at a
time. It owns no clock: a frame is drawn only when Studio asks for one, so a
hidden window costs nothing.

Requests are JSON lines. {"act": key, ...} starts an act and {"dt": seconds}
asks for the next frame. Positions are logical desktop pixels.
"""
import base64
from collections import OrderedDict
import io
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import actor
import edges
import moves
import terrain
import wander
from bruddy_settings import DESKTOP_PET, note_drawing, paths, read
from figure import Renderer, camp, costume, furnish, stance
from figure.beats import BREATH_FRAMES, BREATH_SECONDS, DURATION, act, idle_pose, ramp
from figure.heads import DECK_HEADS, resolve
from figure.repertoire import Repertoire

ACT = 1/24          # the desktop's own frame rate for movement
STILL = 1/12        # and for gestures in place
NO_3D = "no 3D graphics"   # LittleBro.qml reads this
TILES = 160         # finished frames kept for loops that repeat exactly

# Authored lines that suit any hour. Nothing here counts against his quota.
LINES = {"chatty": ("window_open/06", "idle/13", "doze_wake/08"),
         "quippy": ("idle/18", "idle/08"), "stoic": ("kindness/13",)}
HOBBIES = (("sack", "play", "Kicks a sack around"), ("handheld", "play", "Plays a little game"),
           ("hover", "play", "Floats for a moment"), ("snack", "play", "Has a snack"),
           ("read", "play", "Reads a page"), ("phone", "play", "Checks his phone"),
           ("tune", "play", "Plays a tune"), ("stretch_out", "play", "Stretches out"),
           ("ponder", "play", "Thinks it over"))
ON_HIS_FEET = {"stretch": "Stretches", "yoga": "Does some yoga", "push_ups": "Does push-ups",
               "magic_trick": "Does a magic trick"}


def pixels(surface):
    from PIL import Image
    surface.flush()
    return Image.frombuffer("RGBa", (surface.get_width(), surface.get_height()), bytes(surface.get_data()),
                            "raw", "BGRa", surface.get_stride(), 1)


def png(surface):
    """Encode quickly. These frames live for a few milliseconds."""
    return encoded(pixels(surface))


def encoded(image):
    image = image.convert("RGBA")
    data = io.BytesIO()
    image.save(data, "PNG", compress_level=1)
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()


def named(label):
    entry = actor.POSES[label]
    return actor.rig.full_pose({**actor.rig.POSES["stand"], **actor.POSES["standing"], **entry})


class Picture(SimpleNamespace):
    """One frame: who he is, where his feet are, and what else is on the desktop."""


def picture(body, point, facing=1, sample=("mapped", .65, 0), wait=ACT, key=None, **extra):
    return Picture(body=body, point=point, facing=facing, sample=sample, wait=wait, key=key, extra=extra)


def gone(**extra):
    return Picture(body=None, point=(0, 0), facing=1, sample=None, wait=None, key=None, extra=extra)


class Stage:
    def __init__(self):
        self.renderer = Renderer()
        self.tiles = OrderedDict()
        self.deck = {}
        self.repertoire, self.joints = Repertoire(), None
        self.lines = None

    # The scene, as Studio laid it out.
    def begin(self, request):
        cfg = self.cfg = request["cfg"]
        self.act, self.value = request.get("act", "rest"), request.get("value")
        self.height = int(cfg["height"])
        self.density = max(1, min(request["density"], 1000/(self.height*1.5)))
        self.size = request["desk"]
        self.still = bool(request.get("still"))
        self.reduced = cfg.get("motion") == "reduced"
        self.rail, self.shelf, self.home = request["rail"], request["shelf"], request["home"]
        self.t = 0
        name = request.get("deck")
        deck = read(Path(os.getenv("HYPRBRO_DECK", paths()[1]/"deck.json")))
        if not deck or (name and deck.get("name") != name):
            deck = {"name": name, "palette": actor.heads.palette(name if name in DECK_HEADS else "golden-era")}
        if deck != self.deck:
            self.tiles.clear()
        self.deck = deck
        self.look = (cfg.get("body", "house"), resolve(cfg.get("head", "fire"), deck),
                     cfg.get("more_skater") in (True, "on"), cfg.get("build", 50), self.reduced,
                     costume.resolve(cfg.get("costume", "match"), deck), cfg.get("hat") in (True, "on"),
                     stance.goofy(deck))
        self.play = getattr(self, "act_"+self.act.replace("-", "_"), self.act_rest)()
        self.speech = self.plates = self.joints = None

    def spot(self, x, home="rail", y=None, **extra):
        left, right, level = self.rail
        return terrain.Contact(1, max(left, min(right, x)), level if y is None else y, "overlay",
                               camp=True, home=home, span=(left, right), **extra)

    def seat(self, contact, t, *, idle=False, breathe=True):
        """His resting loop, on the desktop's own breath."""
        body, point, facing = wander.seat(contact, self.height)
        if self.reduced or not breathe or self.still:
            return picture(body, point, facing, ("mapped", 0, 1+body["_drop"]), None, ("seat", contact.x, facing))
        cycle = t/BREATH_SECONDS[0]
        step = int(cycle*BREATH_FRAMES) % BREATH_FRAMES
        turn = int(cycle) % 4
        move = {1: "lookout", 3: "stretch"}.get(turn) if idle else None
        if step:
            phase = step/BREATH_FRAMES
            body["_breath"] = phase, False
            if move:
                body["_idle"] = idle_pose(move, phase*12)
        return picture(body, point, facing, ("mapped", 0, 1+body["_drop"]), BREATH_SECONDS[0]/BREATH_FRAMES,
                       ("seat", contact.x, facing, step, move if step else None))

    def stand(self, x, t, facing=1, wait=STILL):
        if self.reduced:
            return picture(moves.pose("neutral"), (x, self.rail[2]), facing, ("idle", 0, 0), None)
        # The idle clip closes on itself after four seconds, so a loop needs no new frames.
        step = int(t/wait) % round(4/wait)
        return picture(moves.pose("neutral"), (x, self.rail[2]), facing, ("idle", step*wait, 0), wait,
                       ("stand", x, facing, step))

    def perform(self, name, x):
        """One run of a stretch, yoga, push-ups or a trick, dealt as the desktop deals them, from how he is now."""
        options = dict(facing=1, variant=1, seed=secrets.randbits(32), turn=self.repertoire.version(name, 0),
                       deck=self.look[1], hat=self.look[6], held=self.joints)

        def frame(t):
            return picture(dict(moves.pose("neutral"), _beat=(name, t, options)), (x, self.rail[2]),
                           note=ON_HIS_FEET[name])
        return act(name, options).length, frame

    def trip(self, name, a, b):
        passage = wander.Trip(a, b, self.height, name)
        motion = SimpleNamespace(start=a, end=b)

        def frame(t):
            body, point, facing = passage.frame(motion, t)
            # A seat reaches its lowest point at the end of the trip. Keep one pose for both.
            return picture(body, point, facing, ("mapped", 0, 1+body.get("_drop", 0)),
                           travel=max(0, passage.duration-t))
        return passage.duration, frame

    def journey(self, legs, rest, *, lead=1.35):
        """Trips with a seat between them. The first one starts with him already getting up."""
        chain = []
        for move, a, b in legs:
            chain.append(("trip", *self.trip(move, a, b), b))
        total = [duration+rest for _, duration, _, _ in chain]
        cycle = sum(total)

        def frame(t):
            t = (t+lead) % cycle
            for (_, duration, show, end), span in zip(chain, total):
                if t < span:
                    return show(t) if t < duration else self.seat(end, t-duration)
                t -= span
            return self.seat(chain[-1][3], 0)
        return frame

    def spoken(self, names, *, style=None, name=None, hold=2.6):
        """Real lines, arriving the way they do on the desktop."""
        # Only speech previews need the text layout engine and the line bank.
        import bubble
        from speech import Bank, DEFAULT_DELIVERY, LEVELS, arrival
        if self.lines is None:
            try:
                self.lines = {row.name: row.bubbles[0] for row in Bank.find().rows if not row.opt_in}
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                self.lines = {}
        cfg = self.cfg
        style = style or cfg.get("bubble_style", bubble.STYLES[0])
        label = DESKTOP_PET if (cfg.get("speaker_name") is not False if name is None else name) else None
        level = LEVELS.get(cfg.get("talk"), 2) or 2
        shows, total = [], 0
        for line in names:
            text = self.lines.get(line)
            plate = text and bubble.plan(text, label, style=style, max_width=min(bubble.DESKTOP_WIDTH, self.size[0]-24))
            if plate:
                times = arrival(text, DEFAULT_DELIVERY[level], self.reduced or self.still)
                shows.append((plate, times, text, total))
                total += times[-1][0]+hold+.35
        return shows, total, label

    def say(self, point, t, shows, total, label, *, repeat=True):
        import bubble
        if not shows:
            return None
        t = t % total if repeat else t
        plate, times, text, began = next((s for s in reversed(shows) if t >= s[3]), shows[0])
        at = max(0, t-began)
        ending = next((s[3] for s in shows if s[3] > began), total)
        if t > ending-.25:
            return {"text": ""}
        stamp, visible = next((entry for entry in reversed(times) if at+1e-6 >= entry[0]), times[0])
        pad = bubble.CANVAS_PAD
        y = pad+(plate.tab[1]//2+1 if plate.tab else 0)
        w, h = plate.width+2*pad, y+plate.height+pad+plate.tail
        x = max(6, min(self.size[0]-w-6, point[0]-w/2))
        key = ("say", text, label, plate.style, stamp, visible, round(point[0]-x), self.density)
        if key not in self.tiles:
            place = bubble.Placement("above", (0, 0, w, h), ((pad, y),), (point[0]-x, h))
            self.keep(key, png(bubble.entry(place, [plate], 0, stamp, visible, min(3, math.ceil(self.density)), label,
                                            self.deck.get("palette"), self.reduced or self.still)))
        upcoming = next((entry[0] for entry in times if entry[0] > at+1e-6), None)
        top = point[1]-self.height*1.16
        return {"img": self.tiles[key], "x": x, "y": top-h, "w": w, "h": h, "text": text,
                "wait": max(.02, upcoming-at) if upcoming is not None else max(.05, ending-.25-t+.01)}

    def keep(self, key, value):
        self.tiles[key] = value
        while len(self.tiles) > TILES:
            self.tiles.popitem(last=False)

    # The acts. Each returns a function of seconds since it began.
    def act_rest(self):
        home = self.spot(self.home)
        idle = self.cfg.get("idle_moments") != "off"
        return lambda t: self.seat(home, t, idle=idle, breathe=idle)

    def act_enabled(self):
        return self.leave() if self.value == "off" else self.arrive()

    act_hide = leave = lambda self: self.vanish()

    def vanish(self):
        x, y, _ = self.home, self.rail[2], 0
        length = moves.TRACKS["magic_exit"][-1][0]

        def frame(t):
            t -= .35
            if t >= length:
                return gone()
            if t < 0:
                return self.stand(x, 0)
            body, point = moves.travel("magic_exit", t, (x, y), (x, y), self.height)
            return picture(body, point)
        return frame

    def arrive(self):
        home, length = self.spot(self.home), moves.TRACKS["arrive"][-1][0]

        def frame(t):
            t -= .3
            if t < 0:
                return gone(wait=.06)
            if t < length:
                return picture(*moves.travel("arrive", t, home.point, home.point, self.height))
            t -= length
            if t < 1.1:
                return self.stand(home.x, t)
            t -= 1.1
            if t < 1.84:
                return picture(*wander.seat(home, self.height, t))
            return self.seat(home, t-1.84)
        return frame

    act_return = arrive

    def act_rally(self):
        """One demonstration on his actual court. Never open a window on hover."""
        import cairo
        from rally import HEIGHT, WIDTH, Rally
        from rally_art import Court
        court = Court(self.renderer, self.deck, self.look)
        game = Rally()
        game.start()
        game.lanes = (470, 610, 330)
        scale = min(1., (self.size[0]-12)/WIDTH, (self.rail[2]-6)/HEIGHT)
        w, h = max(1, round(WIDTH*scale)), max(1, round(HEIGHT*scale))
        x, y = round((self.size[0]-w)/2), self.rail[2]-h
        previous = 0

        def frame(t):
            nonlocal previous
            if self.still or self.reduced:
                t = 1.28
            game.tick(t-previous)
            previous = t
            if game.phase in ("serve", "out"):
                start = game.lanes[game.score-1] if game.score else 620
                u = 0 if game.phase == "serve" else ramp(game.t, .08, .62)
                game.move(start+(game.target-start)*u)
            canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            c = cairo.Context(canvas)
            c.scale(scale, scale)
            court.paint(c, game)
            still = self.still or self.reduced or not game.live
            reply = dict(img=self.encode(canvas), x=x, y=y, w=w, h=h, t=t, wait=-1 if still else 66)
            if game.live and game.paddle is not None:
                reply["cursor"] = [x+game.paddle*scale, y+291*scale, False]
            return reply
        return frame

    def act_pick(self):
        x, y = self.home, self.rail[2]

        def frame(t):
            t = t % 5.2
            lift = ramp(t, 1.05, 1.5)-ramp(t, 3.3, 3.75)
            hand = [x+90*(1-ramp(t, .1, .9))+120*ramp(t, 4, 4.8), y-self.height*(.92+.8*(1-ramp(t, .1, .9))), 1 < t < 3.8]
            if lift <= 0:
                still = self.stand(x, t)
                still.wait = ACT
                still.extra.update(cursor=hand)
                return still
            sway = 5*math.sin(t*4.1)*lift
            hand[0] += sway
            hand[1] -= 52*lift
            return picture("held", (x+sway, y-52*lift), cursor=hand)
        return frame

    def portrait(self):
        return lambda t: self.stand(self.home, t)

    act_head = act_body = act_more_skater = act_build = act_height = portrait

    def act_costume(self):
        """He stands long enough to be seen, then hops, so the cloth moves."""
        if self.reduced or not self.look[5]:
            return self.portrait()
        return self.hops(*self.spread(.6), 2.2, 1)

    def act_hat(self):
        """The hat, and then what it's for: one trick after another."""
        if self.reduced or not self.look[6]:
            return self.portrait()
        began, length, show = 0, .9, None

        def frame(t):
            nonlocal began, length, show
            while t >= began+length:
                began += length
                # A breath between two tricks, so that each one is its own.
                length, show = (1.3, None) if show else self.perform("magic_trick", self.home)
            return show(t-began) if show else self.stand(self.home, t)
        return frame

    def spread(self, heights):
        """Two resting places this many body heights apart, inside the page."""
        left, right, _ = self.rail
        reach = min(self.height*heights, right-left)
        start = max(left, min(right-reach, self.home-reach/2))
        return self.spot(start), self.spot(start+reach)

    def act_interactivity(self):
        if self.value == "edges":
            return self.lean()
        if self.value == "camp":
            home = self.spot(self.home)
            return lambda t: self.seat(home, t, idle=True)
        # The compositor limits a visit to 1.6 or 2.8 of his heights.
        a, b = self.spread(1.6 if self.value == "wander" else 2.8)
        if self.value == "wander":
            return self.journey([("stroll", a, b), ("stroll", b, a)], 3.2)
        return self.journey(self.tour(a, b), .9)

    def tour(self, a, b):
        """The surfaces he would find on this page: its lower rule and the picture on it."""
        x0, x1, top = self.shelf
        wide = b.x-a.x > self.height*2.9
        legs = [("longboard" if wide else "stroll", a, b)]
        if x1 > x0 and self.rail[2]-top >= self.height:
            near = self.spot(self.rail[1])
            above = terrain.Contact(1, (x0+x1)/2, top, "overlay", camp=True, home="rail",
                                    span=self.rail[:2], route="climb_box", feature=x0)
            down = self.spot(near.x, route="slide", feature=x0)
            legs += [("balance", b, near), ("climb_box", near, above), ("slide", above, down), ("stroll", down, a)]
        else:
            legs += [("balance", b, a)]
        return [leg for leg in legs if leg[1].point != leg[2].point]

    def lean(self):
        width, height = self.size
        cw, ch = actor.bounds(self.height)
        inset = 10

        def frame(t):
            side = 1 if t % 11 < 5.5 else -1
            t = t % 5.5
            u = 1 if self.still else ramp(t, .15, .6)-ramp(t, 4.6, 4.95)
            look = (.9*math.sin(t*1.5), .5*math.sin(t*.9))
            point = (width if side > 0 else 0, height*.56+ch//2-3)
            body = moves.pose("neutral")
            offset = inset*96/self.height
            body.update(root_x=-42+(offset+66)*u, root_y=18, head=-20, gaze_x=look[0], gaze_y=look[1],
                        _margin=math.floor(inset+self.height*2/3),
                        _beat=("peek_around", u*.38, dict(reveal=u, look=look, inset=offset)))
            if u <= 0:
                return gone(wait=.06)
            return picture(body, point, -side, ("mapped", 0, 0), bounds=True)
        return frame

    def act_wandering(self):
        if self.value == "off":
            return self.act_rest()
        left, right, _ = self.rail
        if self.value == "little":
            a, b = self.spread(3)
            return self.journey([("stroll", a, b), ("stroll", b, a)], 5)
        return self.journey(self.tour(self.spot(left), self.spot(min(right, left+self.height*6))), .7)

    def act_getting_around(self):
        a, b = self.spread(4)
        if self.value != "quick":
            return self.journey([("stroll", a, b), ("balance", b, a)], 1.2)
        length = moves.TRACKS["magic"][-1][0]

        def frame(t):
            here, there = (a, b) if t % 4.4 < 2.2 else (b, a)
            t = t % 2.2-.8
            if t < 0 or t >= length:
                x = (here if t < 0 else there).x
                return self.stand(x, max(0, t), 1 if x == a.x else -1)
            body, point = moves.travel("magic", t, here.point, there.point, self.height)
            return picture(body, point, 1 if here is a else -1)
        return frame

    def act_home(self):
        """A furnished portrait. Never consult or advance the desktop rotation."""
        # The portrait fills its own frame, independent of the Notes window's rail.
        seat = terrain.Contact(1, self.home, self.rail[2], "overlay", camp=True, home="room")
        body, point, facing = wander.seat(seat, self.height)
        seated = furnish.seated(body, furnish.scroll_frame("rest", 0))
        return lambda t: picture(seated, point, facing, ("mapped", 0, 1), None, ("home", self.value))

    def act_idle_moments(self):
        if self.value == "off":
            return lambda t: self.seat(self.spot(self.home), 0, breathe=False)
        seat = moves.pose("camp_sit")
        point, tick = (self.home, self.rail[2]), .085
        hobbies = []
        for i, (name, phrase, label) in enumerate(HOBBIES):
            before, after = HOBBIES[i-1][0], HOBBIES[(i+1) % len(HOBBIES)][0]
            origin, leave = camp.CONTACTS[before][1], camp.CONTACTS[after][0]
            shots = []
            for phase, steps in (("take", range(1, 18)), (phrase, range(1, 37)), ("away", range(9, 37))):
                for step in steps:
                    try:
                        key = camp.frame(name, phase, step, origin, leave)
                    except (KeyError, IndexError):
                        continue
                    # Nobody needs to see him hold still between two stories.
                    if phase != phrase and shots and shots[-1][0] == key:
                        continue
                    shots.append((key, label))
            hobbies.append(shots)

        # Between them, now and then, he gets up for something bigger.
        names = [name for name in ON_HIS_FEET if name != "magic_trick" or self.look[6]]
        cuts = [i*len(hobbies)//len(names) for i in range(len(names)+1)]
        parts = [sum(hobbies[a:b], []) for a, b in zip(cuts, cuts[1:])]
        turn, began, length, show = -1, 0, 0, None

        def frame(t):
            nonlocal turn, began, length, show
            while t >= began+length:
                began, turn = began+length, turn+1
                length, show = (self.perform(names[turn//2 % len(names)], point[0]) if turn % 2
                                else (tick*len(parts[turn//2 % len(names)]), None))
            if show:
                return show(t-began)
            key, label = parts[turn//2 % len(names)][int((t-began)/tick+1e-6)]
            return picture(camp.perform(seat, key) if key else seat, point, 1, ("mapped", .65, 0), tick,
                           ("hobby", key, point), note=label)
        return frame

    def act_motion(self):
        x, y = self.home, self.rail[2]
        ease, calm = named("standing"), self.value == "reduced"
        sides = {-1: named("eye_left" if calm else "left"), 1: named("eye_right" if calm else "right")}

        def frame(t):
            swing = math.sin(t*1.15)
            look = math.copysign(min(1, abs(swing)*1.35), swing)
            body = actor.rig.blend(ease, sides[1 if look > 0 else -1], abs(look))
            return picture(body, (x, y), 1, ("mapped", .65 if calm else .65+.2*math.sin(t*1.6), 0),
                           STILL, cursor=[x+170*swing, y-self.height*1.5, False])
        return frame

    def act_games(self):
        corner = self.size[0]-self.height*.9, self.size[1]-8
        if self.value == "yield":
            length = moves.TRACKS["magic_exit"][-1][0]

            def leave(t):
                if t-.45 >= length:
                    return gone()
                body, point = moves.travel("magic_exit", max(0, t-.45), corner, corner, self.height)
                return picture(body, point)
            return leave
        return lambda t: picture(named("left"), corner, 1, wait=None, key=("game",))

    def talker(self, names, **options):
        home = self.spot(self.home)
        shows = self.spoken(names, **options)
        if not shows[0]:
            return lambda t: self.seat(home, t)

        def frame(t):
            # He stops what he is doing while he talks. Only the plate changes.
            still = self.seat(home, 0, breathe=False)
            words = self.say((still.point[0], still.point[1]), t, *shows)
            still.extra["say"] = words
            still.wait = None if self.still else words.pop("wait", .3)
            return still
        return frame

    def act_talk(self):
        if self.value == "off":
            return self.act_rest()
        return self.talker(LINES.get(self.value, LINES["quippy"]), hold=2.6)

    def act_bubble_style(self):
        return self.talker(LINES["quippy"], style=self.value, hold=3)

    def act_speaker_name(self):
        return self.talker(LINES["quippy"][:1], name=bool(self.value), hold=3.4)

    def act_screen_awareness(self):
        home = self.spot(self.home)
        if not self.value:
            return lambda t: self.seat(home, t)

        def frame(t):
            if not .25 <= t < .25+DURATION["notice"]:
                return self.seat(home, max(0, t-1.35))
            body = moves.pose("neutral")
            body["_beat"] = "notice", t-.25, {"side": -1, "size": "small"}
            return picture(body, home.point)
        return frame

    def act_sound_level(self):
        a, b = self.spread(1.5)
        return self.hops(a, b)

    def hops(self, a, b, rest=.6, start=0):
        _, over = self.trip("line_hop", a, b)
        _, back = self.trip("line_hop", b, a)
        crossing = wander.Trip(a, b, self.height, "line_hop")
        rise, span = crossing.rise, crossing.cross

        def frame(t):
            leg = (t+start*(2*span+rest)) % (2*(span+rest))
            show, end = (over, b) if leg < span+rest else (back, a)
            leg %= span+rest
            if leg >= span:
                return self.stand(end.x, leg-span if start else 0, 1 if end is a else -1, STILL if start else .3)
            hop = show(rise+leg)
            hop.extra["travel"] = span-leg
            return hop
        return frame

    def act_sound_moves(self):
        return self.hops(*self.spread(2))

    def act_sound_props(self):
        seat, point = moves.pose("camp_sit"), (self.home, self.rail[2])

        def frame(t):
            step = int(t/.08) % 36+1
            key = camp.frame("sack", "play", step, "feet", "feet")
            return picture(camp.perform(seat, key), point, 1, wait=.08, key=("sack", key))
        return frame

    def act_sound_magic(self):
        value, self.value = self.value, "quick"
        show = self.act_getting_around()
        self.value = value
        return show

    encode = staticmethod(png)

    def frame(self, dt):
        self.t += max(0, dt)
        # One representative moment for people who have asked for less motion.
        show = self.play(STILLS.get(self.act, 0) if self.still else self.t)
        if self.act == "rally":
            return show
        reply = {key: value for key, value in show.extra.items() if key not in ("wait", "bounds", "travel")}
        wait = show.extra.get("wait", show.wait)
        reply["wait"] = -1 if self.still or wait is None else round(wait*1000)
        reply["t"] = round(self.t, 3)
        if show.body is None:
            return reply
        height = self.height
        w, h = actor.bounds(height)
        x, y, _, _ = terrain.box(show.point, math.ceil(w), math.ceil(h),
                                 (0, 0, *self.size) if show.extra.get("bounds") else None)
        offset = show.point[0]-(x+math.ceil(w)/2) if show.extra.get("bounds") else 0
        key = show.key and (show.key, self.look, height, self.density, show.facing)
        if key not in self.tiles or not key:
            if "travel" in show.extra:
                # A costume swings while he travels, as it does on the desktop.
                self.renderer.moving = (*show.point, self.t, show.extra["travel"])
            surface = actor.render(self.deck, height, show.body, self.density, facing=show.facing, offset_x=offset,
                                   renderer=self.renderer, sample=show.sample, look=self.look)
            if self.renderer.failed:
                raise RuntimeError(NO_3D)
            body = show.body if isinstance(show.body, dict) else {}
            self.joints = body.get("_joints")
            origin, masks = (x, y), list(body.get("_behind", ()))
            if "_margin" in body:
                safe = body["_margin"]
                masks.append((x+(safe if show.facing > 0 else 0), y, math.ceil(w)-safe, math.ceil(h)))
            if masks:
                edges.behind(surface, origin, self.density, masks)
            if self.act == "home":
                import cairo
                size = surface.get_width(), surface.get_height()
                furnish.outline(surface, self.density, height)
                room = furnish.layer(size, height, self.density, show.facing, self.look[1], False,
                                     len(furnish.ORDERS[self.value]), 36, self.value)
                painter = cairo.Context(room)
                painter.set_source_surface(surface)
                painter.paint()
                surface = room
            image = self.encode(surface)
            if key:
                self.keep(key, image)
        else:
            self.tiles.move_to_end(key)
            image = self.tiles[key]
        reply.update(img=image, x=round(x, 2), y=round(y, 2), w=math.ceil(w), h=math.ceil(h),
                     foot=[round(show.point[0], 2), round(show.point[1], 2)])
        return reply


STILLS = {"interactivity": 1.2, "wandering": 2.6, "getting_around": 2.4, "idle_moments": 2.2, "motion": 1.1,
          "enabled": 9, "return": 9, "hide": 9, "games": 9, "pick": 2.4, "talk": 1.6, "bubble_style": 1.6,
          "speaker_name": 1.6, "sound-moves": .9, "sound-level": .9, "sound-props": 1, "sound-magic": 2.5}


def serve(source, sink):
    stage, flat, warm = Stage(), None, None
    try:
        for line in source:
            request = json.loads(line)
            try:
                if "cfg" in request:
                    stage.begin(request)
                reply = stage.frame(request.get("dt", 0))
            except Exception as error:  # Studio keeps its controls when one act cannot be drawn.
                if os.getenv("HYPRBRO_BRUDDY_DEBUG") == "1":
                    raise
                reply = {"error": str(error)[:160], "wait": -1}
            flat = note_drawing(stage.renderer, flat)
            reply["id"] = request.get("id", 0)
            print(json.dumps(reply, separators=(",", ":")), file=sink, flush=True)
            if not warm and stage.renderer.handle and not stage.renderer.hat:
                # The hat's drawing program takes seconds to build the first time on a PC. The driver keeps it, so a
                # helper builds it now and ends, and the switch answers at once.
                warm = subprocess.Popen(["nice", sys.executable, "-IB", __file__, "warm"], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        stage.renderer.close()
        if warm:
            warm.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["warm"]:
        renderer = Renderer()
        renderer.hat = True
        renderer.open()
    else:
        serve(sys.stdin, sys.stdout)
