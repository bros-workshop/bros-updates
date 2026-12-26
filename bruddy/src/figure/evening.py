"""A quiet minute on his board, for those who happen to look. He would rather nobody made a thing of it.

Everything he holds is glass and smoke, drawn over his finished picture in his own units.
"""
from functools import lru_cache
from math import cos, exp, pi, sin
import json
import os
import secrets

import cairo

from . import acts, conjure, hangout
from .conjure import INK, dye, glow
from .motion import ease, mix, pose

SPOT = 32., 15.4        # where it stands, on the deck
GRIP = 21.              # how high up the neck he takes it
BOWL = -9.6, 13.2
LIP = 36.5
# When things happen.
OUT, LIT, DRAWS, HOLDS, BLOWS, RING, HICCUP, AWAY = 1.74, 3.5, 4.9, 7.35, 8.75, 11.28, 18.0, 20.35
LENGTH = 21.7           # seven of his breaths


class Rare:
    """Not in his first days here, hardly ever after that, and he forgets nothing when he is restarted."""
    FIRST, BETWEEN, ONE_IN = 5, 12, 14      # days, days, evenings on his board

    def __init__(self, path):
        self.path = path

    def read(self):
        try:
            days = json.loads(self.path.read_text())
            return {k: int(days[k]) for k in ("first", "last") if k in days}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def write(self, days):
        fresh = self.path.with_name(self.path.name+".new")
        try:
            fresh.write_text(json.dumps(days))
            os.replace(fresh, self.path)
            return True
        except OSError:
            return False

    def arrived(self, today):
        days = self.read()
        if "first" not in days or days["first"] > today:
            self.write({"first": today})

    def due(self, today):
        days = self.read()
        return (today-days.get("first", today) >= self.FIRST
                and today-days.get("last", today-self.BETWEEN) >= self.BETWEEN and not secrets.randbelow(self.ONE_IN))

    def had(self, today):
        """Whether it is written down. Without that it could come again tomorrow, so then it doesn't come at all."""
        return self.write({**self.read(), "last": today})


# Him ----------------------------------------------------------------------------------------------------------------

def sit(lean=0., up=0., head=(0., 0.), look=(.24, -.03, -.05, 1.), left=None, right=None, roll=0., happy=0):
    v = pose(0, 0, 0, 1)
    hangout.deck_sit(v, 0., roll)
    hands = [(v[i+19], v[i+15], v[i+11]) for i in (24, 44)]
    v[16] += lean
    v[17] += up
    v[4] += 1.5*lean+head[0]
    v[5] += up+head[1]
    v[8:12] = look
    v[72] = happy
    if lean or up:
        hands[0] = hands[0][0], hands[0][1]+1.3, hands[0][2]
    for j, want in enumerate((left, right)):
        if want or lean or up:
            acts.reach(v, j, want or hands[j])
    return v


@lru_cache(1)
def act():
    run = acts.Act(sit(), dress={"length": 0.})
    knee = 16., 32., 14.
    neck = SPOT[0], SPOT[1]+GRIP, 9.
    behind = 5., 29., -11.
    run.to(sit(look=(-.44, .02, -.02, 1)), .3, .42)
    run.to(sit(look=(.50, -.02, -.02, 1)), .34, .40)
    run.to(sit(lean=-2.5, look=(.04, .07, .02, 1), right=behind), .28)
    run.to(sit(lean=4, look=(.40, -.03, -.20, 1), right=neck), .72, .5)
    # A light. He always has one on him.
    run.to(sit(lean=3, look=(.22, .02, -.20, 1), left=(13., 33., 20.), right=neck), .52, .62)
    run.to(sit(lean=8, up=-2, head=(.6, -1.6), look=(.26, -.12, -.24, .46), left=(17., 25.5, 18.), right=neck), .74, 2.55)
    run.to(sit(lean=1, up=2.4, head=(-1., 2.), look=(.30, .04, .02, 1), left=(3., 31., 18.), right=neck), .5, .62)
    run.to(sit(lean=-1.5, up=-.5, head=(-1., 0.), look=(.40, .06, .14, .5), right=neck, roll=-1.6), .5, 1.85)
    run.to(sit(lean=1.5, up=1., head=(1.5, 1.), look=(.42, 0, .06, 1), right=neck), .42, .30)
    run.to(sit(lean=-3, up=-1.6, head=(-2., -1.), look=(.40, .07, .16, 1), right=knee, roll=-2.2, happy=1), .9, 3.0)
    run.to(sit(lean=-4, up=-2.2, head=(-2.4, -1.4), look=(.26, .09, .06, .55), left=(-20., 21.4, -5.), right=knee, roll=2.4), 1.0, 1.5)
    run.to(sit(lean=-1, up=1.6, head=(0., 1.8), look=(.36, 0, .05, 1), right=knee), .15, .75)
    run.to(sit(look=(.02, .05, -.02, 1), right=knee, happy=1), .3, .75)
    run.to(sit(lean=4, look=(.36, -.03, -.16, 1), right=neck), .42)
    run.to(sit(lean=-2.5, look=(.06, .04, .02, 1), right=behind), .52, .12)
    run.to(sit(), .55)
    run.length = LENGTH
    run.blink(.52, 3.0, 8.3, 17.4, 21.1)
    run.add(HOLDS, 1.0, held_in)
    run.add(2.96, .5, over_the_edge)
    run.add(8.45, .72, over_the_edge)
    run.show(0., LENGTH, lambda ctx, t, v, dress: pipe(ctx, t, v, dress, True), behind=True)
    run.show(0., LENGTH, lambda ctx, t, v, dress: pipe(ctx, t, v, dress, False))
    run.show(LIT-.75, DRAWS+2.5-LIT+.9, light)
    for one in AIR:
        run.show(*one)
    return run


def held_in(v, u):
    """Full to the top, and keeping it there."""
    f = ease(u/.2)*(1-ease((u-.8)/.2))
    v[17] += 1.4*f
    v[5] += 1.2*f+.35*f*sin(46*u)
    v[11] = mix(v[11], 1.12, f)


def over_the_edge(v, u):
    """His hand goes back behind him over the deck and not through it."""
    v[39] += 9*sin(pi*u)
    v[41] += 4*sin(pi*u)


def sample(v, t):
    drawn, _ = act().pose(min(t, LENGTH))
    if drawn[43] < -4:
        # The hand he leans on is on the deck, never in it.
        drawn[39] = max(drawn[39], 18.8+2.4*ease(t/.5)*(1-ease((t-LENGTH+.5)/.5)))
    v[4:67], v[72], v[82] = drawn[4:67], drawn[72], drawn[82]
    v[88:92] = drawn[88:92]
    hangout.lay(v, drawn[70])
    v[0] = t


def dress(t, head):
    return {**act().pose(min(t, LENGTH))[1], "head": head}


# What he has with him -----------------------------------------------------------------------------------------------

def place(t, v):
    """Where its foot is and how it leans. It is in his hand until he sets it down, and again when he puts it away."""
    hand = v[63], v[59]
    down = ease((t-OUT-.45)/.25)*(1-ease((t-AWAY-.05)/.12))
    lean = .30*(1-down)*(1 if t < 8 else .8)
    x, y = hand[0]+GRIP*sin(lean), hand[1]-GRIP*cos(lean)
    return mix((x, y), SPOT, down), lean


def pipe(ctx, t, v, dress, behind):
    """Behind him first, and only where he doesn't cover it. Then in front."""
    if t < OUT-.25 or t > AWAY+.62 or behind != (t < OUT+.12 or t > AWAY+.42):
        return
    (x, y), lean = place(t, v)
    draws = ease((t-DRAWS)/.35)*(1-ease((t-HOLDS+.2)/.25))
    glass(ctx, x, y, lean, t, dress.get("head", "fire"), draws, smoke=ease((t-DRAWS-.5)/1.5)*(1-ease((t-HOLDS+.55)/.6)),
          ember=ease((t-LIT-.6)/.5)*(1-ease((t-HOLDS)/1.6)))


def body(ctx):
    """A round belly, a neck and a lip."""
    ctx.move_to(-2.5, LIP)
    ctx.line_to(-2.5, 12.6)
    ctx.curve_to(-3., 9.6, -8.2, 8.6, -8.2, 4.4)
    ctx.curve_to(-8.2, 1.4, -6.4, 0, -4.6, 0)
    ctx.line_to(4.6, 0)
    ctx.curve_to(6.4, 0, 8.2, 1.4, 8.2, 4.4)
    ctx.curve_to(8.2, 8.6, 3., 9.6, 2.5, 12.6)
    ctx.line_to(2.5, LIP)


def glass(ctx, x, y, lean, t, head, draws=0., smoke=0., ember=0., a=1.):
    cool, warm = dye(head, 0), dye(head, 1)
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(lean)
    # The little arm with the bowl on it.
    for width, color, alpha in ((4.4, INK, 1.), (2.6, mix(list(warm), [1, 1, 1], .35), .95)):
        ctx.move_to(-3.6, 6.4)
        ctx.line_to(BOWL[0]+.8, BOWL[1]-1.2)
        ctx.set_source_rgba(*color, alpha*a)
        ctx.set_line_width(width)
        ctx.stroke()
    ctx.move_to(BOWL[0]-3.3, BOWL[1]+2.4)
    ctx.curve_to(BOWL[0]-3., BOWL[1]-2.2, BOWL[0]+2.4, BOWL[1]-2.2, BOWL[0]+2.9, BOWL[1]+2.4)
    ctx.close_path()
    ctx.set_source_rgba(*mix(list(warm), [1, 1, 1], .2), a)
    ctx.fill_preserve()
    ctx.set_source_rgba(*INK, a)
    ctx.set_line_width(1.3)
    ctx.stroke()
    if ember > 0:
        beat = ember*(.72+.28*sin(9*t))*(.6+.4*draws)
        glow(ctx, BOWL[0]-.2, BOWL[1]+2.8, 6.5, (1, .45, .08), .9*beat*a)
        ctx.set_source_rgba(1, .72, .30, ember*a)
        ctx.arc(BOWL[0]-.2, BOWL[1]+2.5, 1.7, 0, 2*pi)
        ctx.fill()
    # Clear glass, with water in its belly.
    body(ctx)
    ctx.set_source_rgba(*mix(list(cool), [1, 1, 1], .55), .30*a)
    ctx.fill()
    ctx.save()
    body(ctx)
    ctx.clip()
    slosh = .5*sin(3.1*t)*(1+2*draws)
    ctx.move_to(-10, -1)
    ctx.line_to(-10, 6.2+slosh)
    ctx.curve_to(-3, 6.8-slosh, 3, 5.6+slosh, 10, 6.2-slosh)
    ctx.line_to(10, -1)
    ctx.close_path()
    ctx.set_source_rgba(*mix(list(cool), [.25, .45, 1], .25), .62*a)
    ctx.fill()
    if smoke > 0:
        fog = cairo.LinearGradient(0, 6, 0, LIP)
        for at in (0, .5, 1):
            fog.add_color_stop_rgba(at, .97, .97, 1, a*.88*max(0., min(1., 1.6*smoke-.6*at)))
        ctx.set_source(fog)
        ctx.rectangle(-9, 6.4, 18, LIP)
        ctx.fill()
    if draws > .02:
        for k in range(9):
            u = (t*(1.5+.13*(k % 3))+k*.37) % 1
            bx, r = 5.2*sin(2.4*k+1)*(1-.45*u)+.6*sin(17*t+k), (.8+.45*(k % 3))*(.6+.5*u)
            ctx.arc(bx, .6+7.6*u, r*draws, 0, 2*pi)
            ctx.set_source_rgba(1, 1, 1, .92*draws*a)
            ctx.set_line_width(.6)
            ctx.stroke_preserve()
            ctx.set_source_rgba(1, 1, 1, .30*draws*a)
            ctx.fill()
    ctx.restore()
    body(ctx)
    ctx.set_source_rgba(*INK, a)
    ctx.set_line_width(1.5)
    ctx.stroke()
    for width, color in ((3.4, INK), (1.9, mix(list(cool), [1, 1, 1], .3))):
        ctx.move_to(-3.1, LIP)
        ctx.line_to(3.1, LIP)
        ctx.set_source_rgba(*color, a)
        ctx.set_line_width(width)
        ctx.stroke()
    ctx.set_source_rgba(1, 1, 1, .85*a)
    ctx.set_line_width(1.1)
    ctx.move_to(-1.1, 14)
    ctx.line_to(-1.1, LIP-3)
    ctx.stroke()
    ctx.arc(-3.6, 5, 2.4, .55*pi, 1.05*pi)
    ctx.stroke()
    ctx.restore()


def light(ctx, t, v, dress):
    """A little of his own fire, on the tip of a finger. A shake, and it is gone."""
    whole = DRAWS+2.5-LIT+.9
    a = ease((t-.45)/.16)*(1-ease((t-whole+.25)/.2))
    if a <= .01:
        return
    x, y = v[43]+2.2, v[39]+4.2
    cool, warm = dye(dress.get("head", "fire"), 0), dye(dress.get("head", "fire"), 1)
    glow(ctx, x, y+2.6, 10*a, warm, .55*a)
    # It leans over into the bowl while he draws.
    pull = 2.6*ease((t+LIT-.75-DRAWS)/.3)*(1-ease((t+LIT-.75-HOLDS+.6)/.3))
    for size, color in ((1., cool), (.58, [1, 1, 1])):
        h = (7.4+.8*sin(31*t))*a*size
        w = 2.5*a*size
        ctx.move_to(x, y)
        ctx.curve_to(x-1.5*w, y+.25*h, x-.7*w+pull*size, y+.7*h, x+pull*size+.4*sin(23*t), y+h)
        ctx.curve_to(x+.7*w+pull*size, y+.6*h, x+1.5*w, y+.2*h, x, y)
        ctx.set_source_rgba(*color, .95*a)
        ctx.fill()


def shade(v, dress):
    """White over a dark page. Over a light one it needs some gray to be seen at all."""
    tint = dye(dress.get("head", "fire"), .8)
    return tint, [.60, .58, .72] if v[74] else [1, 1, 1]


def fluff(ctx, x, y, r, a, tint):
    if a <= .01:
        return
    tint, white = tint
    soft = cairo.RadialGradient(x-.2*r, y+.25*r, 0, x, y, r)
    soft.add_color_stop_rgba(0, *white, .80*a)
    soft.add_color_stop_rgba(.55, *mix(white, list(tint), .16), .55*a)
    soft.add_color_stop_rgba(1, *mix(white, list(tint), .26), 0)
    ctx.set_source(soft)
    ctx.arc(x, y, r, 0, 2*pi)
    ctx.fill()


def puffs(ctx, t, v, dress):
    """Out slowly, and up, and in no hurry."""
    tint = shade(v, dress)
    for k in range(26):
        age = t-.066*k
        if not 0 < age < 3.0:
            continue
        u = age/3.
        far = 1-exp(-1.7*age)
        # Each wisp has its own mind about where it is going.
        x = 21+far*(23+11*sin(2.4*k+.7))+(1.5+2.5*u)*sin(2.1*age+1.3*k)
        y = 51+far*(2+9*sin(1.7*k))+(4.5+2.4*cos(3.1*k))*age**1.3
        fluff(ctx, x, y, 2.4+(4.6+2.2*(k % 3))*far, .40*min(1., 8*u)*(1-ease((u-.22)/.78)), tint)


def ring(ctx, t, v, dress, start, size):
    """It opens as it goes, keeps its shape for longer than it should, and then it is just air."""
    tint = shade(v, dress)
    life = 3.9 if size > .6 else 1.9
    u = t/life
    a = min(1., 9*u)*(1-ease((u-.62)/.38))
    r = size*(3.5+12.5*(1-exp(-1.15*t)))
    x = start[0]+size*(19*(1-exp(-.9*t))+1.2*t)
    y = start[1]+size*(3.6*t+1.7*t*t)
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(.24+.10*sin(1.4*t))
    count = 34
    for k in range(count):
        b = 2*pi*k/count
        wide = 1+.05*sin(3*b+2.1*t)*ease(u)
        px, py = .50*r*cos(b)*wide, r*sin(b)*wide
        # The near side of it is a little thicker and brighter.
        near = .72+.28*cos(b+.5)
        fluff(ctx, px, py, size*(3.0+2.2*u)*(.8+.3*near), .52*a*near, tint)
    for w, alpha in ((size*3.0, .34), (size*1.3, .55)):
        ctx.save()
        ctx.scale(.50, 1)
        ctx.arc(0, 0, r, 0, 2*pi)
        ctx.restore()
        ctx.set_source_rgba(*tint[1], alpha*a*(1-.7*u))
        ctx.set_line_width(w)
        ctx.stroke()
    ctx.restore()


AIR = ((BLOWS, 4.8, puffs),
       (RING, 3.9, lambda ctx, t, v, dress: ring(ctx, t, v, dress, (27., 53.), 1.)),
       (HICCUP, 1.9, lambda ctx, t, v, dress: ring(ctx, t, v, dress, (19., 47.), .42)))


def hide(held, u, head, t, same=True):
    """Somebody came. It goes behind his back, quicker than it came out. same: he still faces the way he did."""
    if not OUT-.1 < t < AWAY+.5 or u >= .62:
        return None
    (x, y), lean = place(t, held)
    y += held[71]           # he may have moved down onto the line since
    if not same:
        x, lean = -x, -lean
    f = ease(u/.5)

    def paint(ctx, _, v, dress):
        goal = v[16]-4, v[17]-26
        at = mix((x, y), goal, f)
        glass(ctx, at[0], at[1]+5*sin(pi*f), lean+.5*f, t, head, a=1-ease((u-.5)/.12))

    def air(ctx, _, v, dress):
        # What he blew out thins where it hangs.
        ctx.save()
        ctx.scale(1 if same else -1, 1)
        ctx.translate(0, held[71])
        ctx.push_group()
        for at, length, draw in AIR:
            if at <= t < at+length:
                draw(ctx, t-at+.5*u, v, dress)
        ctx.pop_group_to_source()
        ctx.paint_with_alpha(1-ease(u/.6))
        ctx.restore()
    return {"length": 0., "head": head, "show": [(paint, 0., u > .2), (air, 0., False)]}
