"""Little Bro's folding furniture. Everything fits behind him in his own tile."""
from math import hypot, pi, sin
import secrets

import cairo

from . import camp
from .beats import BREATH_FRAMES, pulse, ramp
from .heads import MATERIALS
from .motion import ease, mix, setlimb

# Seconds in one place. Wait for empty hands, even if it means finishing
# another chapter first. No independent clock. Only the room rotation lasts across sign-ins.
TIMES = (40, 100, 165, 250, 365, 510)
RUG, TABLE, LUNCH, CHAIR, LAMP, WINDOW = range(1, 7)


# Keep the chair fourth so sitting, standing up and phone use have the
# same support throughout. Both the snack and the lamp need a table.
ORDERS = {
    "cabin": (RUG, TABLE, LUNCH, CHAIR, LAMP, WINDOW),
    "greenhouse": (RUG, TABLE, LAMP, CHAIR, LUNCH, WINDOW),
    "orbit": (RUG, WINDOW, TABLE, CHAIR, LAMP, LUNCH),
}


class Homes:
    """Choose once when the first piece appears. Finish a set before repeating."""
    def __init__(self, path=None):
        self.path = path
        self.recent = None

    def pick(self):
        from bruddy_settings import read, save
        if self.recent is None:
            recent = read(self.path).get("homes") if self.path else None
            if (isinstance(recent, list) and len(recent) <= len(ORDERS)
                    and all(isinstance(h, str) and h in ORDERS for h in recent)
                    and len(set(recent)) == len(recent)):
                self.recent = recent
            else:
                self.recent = []
        if len(self.recent) == len(ORDERS):
            # Do not start the next set with the home he just put away.
            choices = [h for h in ORDERS if h != self.recent[-1]]
            self.recent.clear()
        else:
            choices = [h for h in ORDERS if h not in self.recent]
        home = secrets.choice(choices)
        self.recent.append(home)
        if self.path:
            try:
                save(self.path, {"homes": self.recent})
            except OSError:
                pass  # A read-only state directory still gets variety in this session.
        return home


# The last piece earns a real stay in the chair, even without a camp
# routine on the bare desktop. Each phrase uses the existing breath clock.
WINDOW_SEAT = ("take", "slow", "hold", "aside", "play", "pocket", "rest", "rest", "rise")
VIEW = ("notice", "watch", "settle")


class Stay:
    def __init__(self):
        self.started = self.unpack = self.lounge = None
        self.stage = 0
        self.home = None
        self.phrases = ()
        self.earliest = 0

    def begin(self, now, routine, standing=False):
        if (self.started is None or self.unpack or self.lounge or self.stage == len(TIMES)
                or now < max(self.started+TIMES[self.stage], self.earliest)):
            return False
        if routine.current and routine.current[1] != "away":
            return False
        # Keep the last away pose for step zero and the next pickup.
        self.unpack = routine.leave if routine.current else "feet" if standing else "sit"
        return True

    def interrupt(self):
        self.unpack = self.lounge = None
        self.phrases = ()

    def sit_back(self, origin, *, seated=False):
        self.lounge = origin
        self.phrases = ("rest", "rise") if seated else ("return", "rest", "rise")

    def lounge_frame(self, step):
        phrase = self.phrases[0]
        if phrase == "return":
            return relax_frame(self.lounge, max(20, 36-step))
        if phrase == "rise":
            return relax_frame(self.lounge, step)
        if phrase in VIEW:
            # One continuous movement across three breaths, two ticks per drawing.
            return "chair_view", self.home, (VIEW.index(phrase)*BREATH_FRAMES+step)//2
        return scroll_frame(phrase, step)

    def finish(self, now, keep_seat=False, camped=False):
        if self.phrases:
            # On the desktop he can stay put until the next hobby is due.
            if keep_seat and self.phrases == ("rest", "rise"):
                return
            self.phrases = self.phrases[1:]
            if self.phrases:
                return
        self.lounge = None
        if self.unpack:
            self.stage += 1
            self.earliest = now+35
            if self.stage >= CHAIR:
                self.lounge = self.unpack
                self.phrases = ("rise",)
                if self.stage == WINDOW:
                    self.phrases = (VIEW+("rest", "rest", "rise")
                                    if self.home in ("greenhouse", "orbit") else WINDOW_SEAT)
                    if camped and self.lounge == "sit":
                        self.phrases = self.phrases[:-1]
            self.unpack = None


def scene(stage, unpack, step, home=None):
    if not unpack or step <= 9:
        return stage, 36
    # Only the placing, settling and last little nudge need new drawings.
    if step >= (18 if stage+1 == RUG else 25):
        return stage+1, 36
    if ORDERS[home or "cabin"][stage] not in (CHAIR, LUNCH) and 18 <= step <= 22:
        return stage+1, 18
    return stage+1, step


def pat(t):
    return pulse(t, 20, .9)+pulse(t, 23, .9)


def placement(item, t):
    """Slide it from behind his back. Stop, check, then square it up."""
    slide = ramp(t, 9, 14 if item == LUNCH else 18)
    square = ramp(t, 22, 25)
    return slide, (1-slide)*(-42 if item != CHAIR else 18), square


def frame(stage, t, origin, home=None):
    item = ORDERS[home or "cabin"][stage-1]
    # Keep the same support at either end, even between two standing hobbies.
    if stage >= CHAIR and t >= 26:
        return "settle_in", item, min(10, t-25)
    if t <= 7 or t >= 30:
        return camp.rest_key(origin, "knees", min(t-1, 36-t)) or (0, None)
    return "unpack", item, t


def scroll_frame(phrase, step):
    # Keep the hips seated throughout. The wrist goes down to the hip
    # before the glass clears it, then follows the same path home.
    if phrase == "take":
        if step <= 18:
            return "recline", round(step*10/18), 0
        return "chair_phone", "lift", min(16, step-18)
    if phrase == "pocket":
        if step < 16:
            return "chair_phone", "lift", 16-step
        return "recline", 0, 0
    if phrase == "rest":
        return "cushion", min(step, 36-step)//3, 0
    _, move, i = camp.frame("phone", phrase, step or 36)
    return ("chair_phone", "lift", 16) if move == "take" else ("chair_phone", move, i)


def chair_frame(routine, step):
    # Once the room is complete, the armchair replaces the old floor
    # sit between hobbies. Keep their standing and kneeling contacts.
    if not routine.current:
        return scroll_frame("rest", step)
    if routine.current[0] == "phone":
        return phone_frame(routine, step or 36, furnished=True)
    key = routine.tile(step)
    if not key:
        return "cushion", 0, 0
    if key[0] == "sit":
        return "rise", round(1.5*key[2]), "feet" if key[1] == "feet" else 0
    return key


def phone_frame(routine, step, furnished=False):
    # Later, voluntary phone checks use the same pocket and chair.
    phrase = routine.current[1]
    if phrase == "take" and not (furnished and routine.origin == "sit"):
        if step <= 7:
            return camp.rest_key(routine.origin, "knees", step-1) or (0, None)
        if step <= 16:
            return "rise", 16-step, 0
        if step <= 18:
            return "recline", 0, 0
    if phrase == "away":
        if step >= 20 and not (furnished and routine.leave == "sit"):
            return relax_frame(routine.leave, step)
        return scroll_frame("pocket", step-1)
    return scroll_frame(phrase, step)


def relax_frame(origin, step):
    # Hold the payoff for an extra breath. Rise before the next pickup,
    # returning to exactly the contact that the interrupted routine expects.
    if step <= 20:
        return "recline", step//2, 0
    if step < 30:
        return "rise", step-20, 0
    return camp.rest_key(origin, "knees", 36-step) or (0, None)


def recline(t):
    v = camp.support("knees")
    sigh = ramp(t, 0, 4)-ramp(t, 6, 10)
    swing = pulse(t, 6, 2)
    v[1] = 1
    v[4:6] = -12-2*sigh, 68-3*sigh
    v[8:12] = .43, .13+.09*sigh, .23, 1-.94*sigh
    v[72] = sigh
    v[12:14], v[16:18] = (-11, 23), (-14, 43-2*sigh)
    for j, side in enumerate((-1, 1)):
        setlimb(v, j, (-11+side*5, 23, -side*4), (-4+side*12, 22+3*j, 11),
                (1+side*13+4*j*swing, 7+j*(5+4*swing), 17), .16+.23*j*swing,
                (-14+side*9, 42-2*sigh, -side*3), (-14+side*20, 34, 6),
                (-12+side*27, 33, 13))
    return v


def seated(body, key):
    name, i, t = key
    v = recline(i if name == "recline" else 0)
    if name == "settle_in":
        start = pose(body, i, 25)["_camp"][0]
        v[:] = mix(start[:], v[:], ramp(t, 0, 10))
        # He plants a palm, lifts his hips and sinks into the upholstery.
        camp.bend(v, -9*pulse(t, 5, 1.9)+2*pulse(t, 8, 1), 2*pulse(t, 4, 2))
    elif name == "cushion":
        air = ease(i/6)
        v[5] += 1.8*air
        v[17] += air
        v[9] += .05*air
        v[53] += 2*air
    elif name == "rise":
        v[:] = mix(v[:], camp.support(t or "knees")[:], ramp(i, 0, 9))
        camp.bend(v, -4*pulse(i, 4, 2), 7*pulse(i, 4, 2))
    return dict(body, _camp=(v, 1))


def chair_view(body, home, t, head):
    """Keep the cushion, heels and resting palm fixed while his eyes follow the little visitor."""
    v = recline(0)
    look = ramp(t, 1, 8)-ramp(t, 45, 52)
    notice = pulse(t, 28, 3)*look
    if home == "greenhouse":
        from . import greenhouse
        # The tray slides out beside the chair. He cups the pot from below,
        # sets it back on the saucer and draws his hand away before it slides in.
        tray = ramp(t, 1, 6)-ramp(t, 46, 51)
        grip = ramp(t, 4, 8)-ramp(t, 42, 46)
        lift = ramp(t, 8, 16)-ramp(t, 35, 42)
        elbow = v[60:63]
        camp.grip(v, 1, 15-9*look+12*grip, 33-7*grip+15*lift+2*notice, 13)
        v[60:63] = mix(elbow, v[60:63], look)
        growth = ramp(t, 14, 28)
        x, y = 18-31*(1-tray), 42+15*lift+16*growth
        v[4] -= 4*look+2*notice
        v[5] -= 6*look-5*lift*growth
        v[9] += -.35*look+.47*lift*growth+.12*notice
        blink = 0
        dress = dict(length=0., growth=growth, tray_x=x, held=lift > 0,
                     show=[(greenhouse.saucer, t, True), (greenhouse.sprout, t, tray < 1)] if tray else [])
    else:
        from . import orbit
        # Start inside the porthole. He follows the light up and over his head.
        u = ramp(t, 5, 46)
        x, y = 46-90*u, 95+15*u+10*sin(pi*u)
        v[4] += (5-12*u)*look
        v[5] += 3*look
        v[9] += (.15-.42*u)*look
        blink = pulse(t, 40, .8)*look
        dress = dict(length=0., head=head, light_at=(x, y, look), show=[(orbit.drift, t, False)])
    dx, dy = x-v[4], y-v[5]
    distance = hypot(dx, dy)
    v[8] = mix(v[8], .58*dx/distance, look)
    v[10] = mix(v[10], .45*dy/distance, look)
    v[11] += .25*notice-blink
    return dict(body, _camp=(v, 1), _magic=dress)


def chair_phone(body, phrase, i):
    """Draw the glass up through the pocket opening, then read at arm's length."""
    lift = phrase == "lift"
    pose = camp.perform(body, ("phone", "take", 9) if lift else ("phone", phrase, i))
    v = pose["_camp"][0]
    phone = pose["_props"][0]
    seat = recline(0)
    # Keep the planted palm, seat and both feet. Only the reading arm
    # moves with the screen. Let his eyes get to the pocket first.
    for start, stop in ((12, 14), (24, 55)):
        v[start:stop] = seat[start:stop]
    v[4] += 7
    v[5] += 24
    v[10] -= .27
    v[17] += 22
    v[57] += 22
    x, y = phone["at"]
    x, y = x+8, y+11
    if lift:
        reach, draw = ramp(i, 0, 5), ramp(i, 5, 16)
        v[:] = mix(seat[:], v[:], draw)
        v[8] = mix(seat[8], .46, reach)
        v[10] -= .54*(reach-draw)
        v[9] -= .32*(reach-draw)
        x, y = mix(4, x, draw), mix(10, y, draw)
        # The phone is edge-on as it slips out. The lip stays at hip
        # height, in local prop coordinates, even as the wrist rises.
        phone["params"].update(pocket=1-draw, _lip=y-28, tilt=12-24*draw)
        if i <= 5:
            pose["_props"] = []
        camp.grip(v, 1, mix(seat[63], x-5, reach), mix(seat[59], max(26, y-2), reach))
        v[60:63] = mix(seat[60:63], v[60:63], reach)
    else:
        camp.grip(v, 1, x-5, y-2)
    phone["at"] = x, y
    return pose


def bite(t):
    return ramp(t, 15, 19)-ramp(t, 21, 25)


def burger_at(t):
    # Center of the bun relative to the table. Lift it off the saucer,
    # hold at his chin, then show the bitten side on the way down.
    return -5-18*bite(t), 38+5*pulse(t, 17, 1.1)+5*pulse(t, 23, 1.2)


def tray_height(t):
    return 5*pulse(t, 12, 1.5)


def pose(body, item, t):
    v = camp.support("knees")
    side = -1 if item == CHAIR else 1
    high = item in (WINDOW, LAMP)
    slide = ramp(t, 9, 18)
    reach = ramp(t, 8, 12)-ramp(t, 25, 30)
    lean = pulse(t, 17, 4)+.55*pulse(t, 24, 1.6)
    check = ramp(t, 16, 21)-ramp(t, 26, 29)
    nod = pulse(t, 27, 1)
    if item == CHAIR:
        lean = pulse(t, 16, 3)+.58*pat(t)
    elif item == LUNCH:
        # Lift the burger clear of the plate and savor the first bite.
        chew = pulse(t, 22, .8)+.8*pulse(t, 24.5, .85)
        lean = -.5*pulse(t, 14, 2)-1.2*bite(t)
        nod = 1.3*pulse(t, 27, 1.1)
    elif item == LAMP:
        lean += .36*pulse(t, 23, 1)
    elif item == RUG:
        lean += .7*pulse(t, 21, 1.7)
    dy = (12 if high else -5)*lean-3*nod
    dx = side*(5*reach+7*lean)
    if item == LUNCH:
        dx += 12*bite(t)
        dy += 5*bite(t)-2*chew
        v[67], v[84] = 5, .6*chew
    if item == WINDOW:
        dy += 15*reach
        v[13] += 13*reach
        v[25] += 13*reach
        v[45] += 13*reach
    if item == LAMP:
        dx *= .45
    v[4] += dx
    v[5] += dy
    v[16] += dx*.66
    v[17] += dy*.52
    v[8] = mix(v[8], .52*side, ramp(t, 7, 10)-ramp(t, 27, 30))
    v[9] += side*(.14*check-.1*lean-.15*nod)
    v[10] = (-.33*reach+(.65 if high else .08)*check)
    v[11] -= .3*check+.5*nod
    if item == WINDOW:
        # Something is crooked. Check the tilt, then try a tiny correction.
        v[9] -= .42*(ramp(t, 18, 20)-ramp(t, 23, 26))
    elif item == LUNCH:
        # Lean over the meal. Keep the near shoulder and elbow below
        # the bun, including on the wider Skater build.
        v[16] -= 8*bite(t)
        v[8] -= .23*bite(t)
        v[9] -= .32*bite(t)
        v[10] -= .19*bite(t)
        v[11] *= 1-ramp(t, 17, 19)+ramp(t, 22, 25)
        v[72] = ramp(t, 17, 19)-ramp(t, 24, 28)
    elif item == LAMP:
        v[11] += .28*pulse(t, 25, 1)
    elif item == RUG:
        v[10] -= .13*check
    for j, sign in enumerate((-1, 1)):
        k = 24+20*j
        v[k+12] += dx*.66
        v[k+13] += dy*.52
        if item == RUG:
            x, y = 12+21*slide-7*pulse(t, 21, 1.6), 5
        elif item == LUNCH and sign == side:
            x, y = burger_at(t)
            _, offset, square = placement(item, t)
            x += 47-3*(1-square)+offset+6
            y += tray_height(t)-11
            v[k+12] -= 9*bite(t)
            v[k+13] -= 6*bite(t)
        elif sign == side:
            target = {TABLE: 21, CHAIR: 38, LAMP: 50, WINDOW: 65}[item]
            x = 14+22*slide+4*pulse(t, 24, 1)
            y = mix(7, target, slide)+7*pulse(t, 14, 2.7)
            if item == CHAIR:
                y -= 9*pat(t)
            elif item == LAMP:
                x += 4*slide
                y -= 7*pulse(t, 24, .9)
            elif item == WINDOW:
                y += 4*pulse(t, 24, 1.3)
        else:
            x, y = 23, 5
        camp.grip(v, j, sign*mix(16, x, reach), mix(14, y, reach))
    return dict(body, _camp=(v, 1))


INK = "181428"


def rgb(color):
    return tuple(n/255 for n in bytes.fromhex(color))


def shade(low, high, *colors):
    g = cairo.LinearGradient(0, low, 0, high)
    for i, color in enumerate(colors):
        g.add_color_stop_rgb(i/(len(colors)-1), *rgb(color))
    return g


def fill(c, color, rim=0):
    if rim:
        c.set_line_width(rim*2)
        c.set_source_rgb(*rgb(INK))
        c.stroke_preserve()
    if isinstance(color, str):
        c.set_source_rgb(*rgb(color))
    elif isinstance(color, tuple):
        c.set_source_rgba(*color)
    else:
        c.set_source(color)
    c.fill()


def oval(c, x, y, rx, ry, color, rim=0):
    c.save()
    c.translate(x, y)
    c.scale(rx, ry)
    c.arc(0, 0, 1, 0, 2*pi)
    c.restore()
    fill(c, color, rim)


def block(c, x, y, w, h, r, color, rim=0):
    for i, (cx, cy) in enumerate(((x+w-r, y+h-r), (x+r, y+h-r), (x+r, y+r), (x+w-r, y+r))):
        c.arc(cx, cy, r, i*pi/2, (i+1)*pi/2)
    c.close_path()
    fill(c, color, rim)


def shape(c, points, color, rim=0):
    for point in points:
        c.line_to(*point)
    c.close_path()
    fill(c, color, rim)


def rug(c, accent, slide):
    c.save()
    c.scale(.12+.88*slide, 1)
    # A hardwood ledge with a chamfered edge and two inset brass feet.
    for x in (-49, 49):
        block(c, x-8, -.65, 16, 5, 1, "e99247", .8)
    shape(c, [(-69, 8), (-63, 16), (63, 16), (69, 8), (65, 1), (-65, 1)],
          shade(1, 8, "4b2030", "9f4336", "ef9950"), 1.2)
    block(c, -69, 6, 138, 2.4, 1, "ffce7c", .85)
    for x in (-59, 59):
        oval(c, x, 3.5, 1.4, 1.2, "ffcd74", .6)
    c.translate(0, 7)
    for side in (-1, 1):
        for i in range(4):
            oval(c, side*(64-i), 1.7+i*2.4, 3, 1, "ffc578", .65)
    shape(c, [(-63, 1), (63, 1), (56, 11), (-56, 11)], shade(1, 11, "76335c", "df5469", "763160"), 1.35)
    shape(c, [(-58, 2.4), (58, 2.4), (54, 9), (-54, 9)], "24223d")
    for x in range(-49, 50, 14):
        shape(c, [(x-6, 5.5), (x, 8.4), (x+6, 5.5), (x, 2.6)], accent)
    oval(c, 0, 6, 34, 3.3, (0, 0, .1, .48))
    c.restore()


def table(c, slide):
    # The top clears his shoulder. The two legs swing out under it.
    for side in (-1, 1):
        x = side*10
        end = x+side*(4*slide-11*(1-slide))
        shape(c, [(x-2.6, 18), (x+2.6, 18), (end+1.4, 8), (end-1.4, 8)],
              shade(4, 18, "f1a456", "723037"), 1.4)
    block(c, -14, 13, 28, 10, 2, shade(13, 23, "723237", "be5941", "4a222c"), 1.5)
    block(c, -4, 16, 8, 2.4, 1, "ffd679", .85)
    block(c, -17, 21, 34, 4.5, 2, shade(21, 25, "8c3933", "ffae5b", "ffe8a7"), 1.45)


def lunch(c, t):
    # Porcelain saucer, sesame bun, pickle, tomato, a corner of melting cheese.
    oval(c, -5, 27, 11.8, 2.2, "c4ecff", 1)
    c.save()
    x, y = burger_at(t)
    c.translate(x+5, y-38)
    if t >= 21:
        # A deep bite through the crown, lettuce and cheese. Cut the
        # silhouette itself so the background shows through on any page.
        c.move_to(-20, 34)
        c.line_to(-11, 34)
        c.curve_to(-7, 33, -5, 35, -6, 38)
        c.curve_to(-1, 38, -1, 42, -4, 43)
        c.curve_to(-2, 45, -4, 47, -5, 48)
        c.line_to(-5, 51)
        c.line_to(10, 51)
        c.line_to(10, 24)
        c.line_to(-20, 24)
        c.close_path()
        c.clip()
    block(c, -14, 28, 18, 4, 1.8, "ffac37", 1)
    block(c, -15, 31, 20, 4, 2, "69312b", 1)
    shape(c, [(-15, 35), (-9, 32), (-5, 34), (5, 34), (5, 36), (-15, 36)], "ffde32")
    block(c, -14, 35, 18, 2, 1, "ff3d36")
    for x in (-13, -8, -3, 2):
        oval(c, x, 38, 3.4, 1.7, "85e034", .55)
    c.arc(-5, 38.6, 9.2, 0, pi)
    fill(c, shade(38, 48, "d76b19", "ffa931", "ffdc79"), 1)
    for x, y in ((-10, 42), (-6, 45), (-5, 41), (-1, 43)):
        oval(c, x, y, 1, .7, "fff3bc")
    c.restore()
    if 21 <= t <= 24:
        fall = (t-21)/3
        oval(c, -24+7*fall, 42-24*fall**2, 1.25, 1, "ffcd64", .4)
        oval(c, -26+3*fall, 40-29*fall**2, 1, .9, "ffc051", .4)
    # Enamel mug, with an open handle and a dark coffee surface.
    c.arc(14, 31.5, 3, 0, 2*pi)
    c.arc_negative(14, 31.5, 1.45, 2*pi, 0)
    fill(c, "fff0cd", .7)
    block(c, 5, 26, 9, 11, 2.6, shade(26, 37, "0a6a85", "25dcca", "bdfff4"), 1)
    oval(c, 9.5, 36.5, 4.5, 1.6, "fff0cd", .75)
    oval(c, 9.5, 36.5, 3.2, .93, "5e2b20")


def chair(c, press):
    for x in (-13, 13):
        block(c, x-2, 4, 4, 8, 1, "e29752", 1.4)
    block(c, -17, 11, 34, 31, 8, shade(11, 42, "082440", "11829a", "58f1da"), 1.8)
    block(c, -14, 17, 28, 22, 6, shade(17, 39, "103753", "0fa4a9"), 1)
    c.save()
    c.translate(-4, 25-2*press)
    c.scale(1+.12*press, 1-.25*press)
    c.rotate(.24)
    block(c, -8, -7, 16, 14, 3, shade(-7, 7, "b12950", "ff7861", "ffd285"), 1)
    shape(c, [(-4, 0), (0, 4), (4, 0), (0, -4)], "fff09b")
    c.restore()
    block(c, -17, 8, 34, 10, 3, shade(8, 18, "0b284e", "118893"), 1.5)
    block(c, -13, 12, 26, 7, 3, shade(12, 19, "0f637f", "44e5ce"), 1)
    for x in (-19, 10):
        block(c, x, 9, 9, 17, 4, shade(9, 26, "0d405f", "118ea4", "7affdb"), 1.35)


def lamp(c, t):
    # A brass task light clamped to the far edge of the table. The
    # chain hangs on his side, within a mitten of the top of the burger.
    block(c, 10, 23, 3.2, 37, 1, "ffbb55", 1.1)
    block(c, 2, 59, 11, 3, 1, "fbd174", 1)
    on = t >= 24
    if on:
        g = cairo.RadialGradient(1, 56, 0, 1, 56, 16)
        g.add_color_stop_rgba(0, 1, .74, .24, .64)
        g.add_color_stop_rgba(1, 1, .32, .03, 0)
        oval(c, 1, 56, 16, 16, g)
    pull = 49-6*pulse(t, 24, .9)
    block(c, -6, pull, 1.3, 10+(49-pull), .6, "ffde88", .5)
    oval(c, -5.35, pull, 2.1, 2.2, "ffc04b", .8)
    glow = shade(54, 68, "fff9b3", "ffb535", "fb632d") if on else "974345"
    shape(c, [(-11, 55), (15, 55), (9, 68), (-5, 68)], glow, 1.4)
    for x in (-6, 0, 6):
        shape(c, [(x+2, 67), (x*1.55+2, 55), (x*1.55+4, 55)], (1, .95, .66, .48))
    oval(c, 2, 55, 13, 2, "fffede" if on else "ffe3a3", 1)


def outline(image, density, height):
    """Keep the pale lower silhouette distinct on unsampled light backgrounds."""
    c = cairo.Context(image)
    y = image.get_height()-height*density*.52
    c.rectangle(0, y, image.get_width(), image.get_height()-y)
    c.clip()
    c.push_group()
    c.set_source_rgba(.09, .045, .18, .85)
    for dx, dy in ((-1, 0), (1, 0), (0, 1), (0, -1)):
        c.mask_surface(image, dx*density, dy*density)
    c.pop_group_to_source()
    c.set_operator(cairo.OPERATOR_DEST_OVER)
    c.paint()


def window(c):
    # A deep arched sash, with the sun offset from the central mullion.
    c.move_to(-18, 0)
    c.line_to(18, 0)
    c.arc(0, 32, 18, 0, pi)
    c.close_path()
    fill(c, shade(0, 50, "914137", "ffb064", "fff2c4"), 1.7)
    c.save()
    c.move_to(-15, 2)
    c.line_to(15, 2)
    c.arc(0, 32, 15, 0, pi)
    c.close_path()
    c.set_source_rgb(*rgb("502338"))
    c.set_line_width(2)
    c.stroke_preserve()
    c.clip()
    c.set_source(shade(10, 47, "ffba67", "ff5a7d", "854ab4", "242672"))
    c.paint()
    oval(c, 7, 24, 5, 5, "fff997")
    for x, y in ((-8, 36), (-4, 43), (6, 39), (11, 34)):
        oval(c, x, y, .85, .85, "ffffdf")
    shape(c, [(-16, 13), (-16, 20), (-8, 28), (3, 16), (9, 18), (16, 23), (16, 13)], "69307f")
    shape(c, [(-13, 23), (-8, 28), (-3, 22.5), (-8, 25), (-10, 23)], "ffe0bb")
    shape(c, [(-16, 17), (-7, 20), (5, 13), (16, 19), (16, 12), (-16, 12)], "292356")
    block(c, -16, 0, 32, 13, 1, shade(0, 13, "104486", "39e0e8"), 0)
    for x, y, w in ((6, 12, 4), (7, 10, 3), (5, 8, 2), (8, 6, 3)):
        oval(c, x, y, w, .7, "fff3ad")
    for x, h in ((-14, 22), (-10, 16), (14, 19)):
        shape(c, [(x-5, 2), (x, h), (x+4, 2)], "141737")
    c.restore()
    block(c, -1, 1, 2, 47, 1, "ffca83", .7)
    block(c, -16, 30, 32, 2, 1, "ffce8b", .7)
    block(c, -20, -1, 40, 4, 1.5, shade(-1, 3, "af4933", "fff0a8"), 1.25)


def layer(size, height, density, facing, head, compact, stage, step, home="cabin"):
    """One cached still between setups. Only the incoming object moves."""
    image = cairo.ImageSurface(cairo.FORMAT_ARGB32, *size)
    c = cairo.Context(image)
    c.translate(size[0]/2, size[1]-3*density)
    scale = height*density/96
    c.scale(facing*scale, -scale)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    if compact:
        c.scale(.88, .94)
    if home == "greenhouse":
        from . import greenhouse as art
    elif home == "orbit":
        from . import orbit as art
    else:
        from . import furnish as art
    placed = ORDERS[home][:stage]
    # Drawing order is independent of the order in which he unpacks.
    for item in (RUG, WINDOW, CHAIR, LAMP, TABLE, LUNCH):
        if item not in placed:
            continue
        t = step if item == placed[-1] else 36
        slide, offset, square = placement(item, t)
        c.save()
        if item == RUG:
            # Odd canvas widths can round down. Leave a clear pixel beyond
            # the 69-unit lip and its 1.2-unit outline at small sizes.
            c.scale(min(1, (size[0]/2-1.1)/(70.2*scale)), 1)
            art.rug(c, MATERIALS[head].trail, slide)
        else:
            side = -1 if item == CHAIR else 1
            x = 16 if item == CHAIR else 47
            c.translate(side*(x-3*(1-square))+offset, 0)
            if item == TABLE:
                c.translate(0, 10*(1-slide)+5*pulse(t, 15, 2))
                art.table(c, slide)
            elif item == LUNCH:
                c.translate(0, tray_height(t))
                art.lunch(c, t)
            elif item == CHAIR:
                c.translate(0, 3+4*pulse(t, 14, 2))
                c.scale(.45+1.42*slide, .35+.94*slide)
                art.chair(c, pat(t))
            elif item == LAMP:
                c.translate(0, 20*(1-slide))
                c.scale(1, .35+.65*slide)
                art.lamp(c, t)
            elif item == WINDOW:
                c.translate(24*(1-slide), 75)
                c.rotate(.11*(1-square))
                c.scale(1, .12+.83*slide)
                art.window(c)
        c.restore()
    return image
