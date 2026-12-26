"""Render the small pictures on Little Bro's Studio page.

Each choice is one frame of the act the stage plays for it, drawn by the same
code. The background stays clear so a tile of any shape can hold it.
"""
import math
from pathlib import Path
import sys

import cairo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage
import actor
import bubble
import moves
import wander
from speech import arrival

W, H, SCALE, TALL = 220, 118, 2, 72
RULE = 106
CFG = dict(body="house", head="fire", more_skater=False, build=50, height=TALL, motion="normal", idle_moments="on",
           talk="quippy", bubble_style="pocket-prism", speaker_name=True)
GOLD, TEAL, LINE = (1, .855, .525), (.435, .867, .886), (.36, .48, .62)


class Tile:
    def __init__(self, show, width=W, height=H, rule=RULE, tall=TALL):
        self.show, self.w, self.h, self.rule, self.tall = show, width, height, rule, tall
        self.image = cairo.ImageSurface(cairo.FORMAT_ARGB32, width*SCALE, height*SCALE)
        self.ctx = cairo.Context(self.image)
        self.ctx.scale(SCALE, SCALE)
        self.ctx.set_line_cap(cairo.LINE_CAP_ROUND)

    def rail(self, x0=0, x1=None):
        """The edge he stands on. It fades out so the tile has no seam."""
        x1 = self.w if x1 is None else x1
        fade = cairo.LinearGradient(x0, 0, x1, 0)
        for at, alpha in ((0, 0), (.16, 1), (.84, 1), (1, 0)):
            fade.add_color_stop_rgba(at, *LINE, alpha)
        self.ctx.set_source(fade)
        self.ctx.set_line_width(1.5)
        self.ctx.move_to(x0, self.rule+.75)
        self.ctx.line_to(x1, self.rule+.75)
        self.ctx.stroke()

    def him(self, act, t, x, *, value=None, alpha=1, y=None, **cfg):
        """The stage's own frame for this act, with his feet at x."""
        s = self.show
        s.begin(dict(cfg={**CFG, "height": self.tall, **cfg}, act=act, value=value, density=SCALE*2, desk=[4000, 1200],
                     rail=[500, 3500, 900], shelf=[0, 0, 0], home=2000))
        shot = s.play(t)
        self.body(shot.body, x, self.rule if y is None else y, shot.facing, shot.sample, alpha)

    def body(self, body, x, y, facing=1, sample=("mapped", .65, 0), alpha=1):
        s = self.show
        picture = actor.render(s.deck, self.tall, body, SCALE*2, facing=facing, renderer=s.renderer, sample=sample,
                               look=s.look)
        if s.renderer.failed:
            raise RuntimeError("A working offscreen renderer is required to produce the tiles")
        w, h = (math.ceil(n) for n in actor.bounds(self.tall))
        left, top, _, _ = stage.terrain.box((x, y), w, h, None)
        self.ctx.save()
        self.ctx.translate(left, top)
        self.ctx.scale(1/(SCALE*2), 1/(SCALE*2))
        self.ctx.set_source_surface(picture, 0, 0)
        self.ctx.get_source().set_filter(cairo.FILTER_BEST)
        self.ctx.paint_with_alpha(alpha)
        self.ctx.restore()

    def dots(self, points, color=GOLD, r=1.6):
        self.ctx.set_source_rgb(*color)
        for x, y in points:
            self.ctx.arc(x, y, r, 0, 2*math.pi)
            self.ctx.fill()

    def reach(self, x0, x1, y=9):
        """How far he goes."""
        c = self.ctx
        c.set_source_rgb(*GOLD)
        c.set_line_width(1.6)
        c.move_to(x0, y)
        c.line_to(x1, y)
        for x, way in ((x0, 1), (x1, -1)):
            c.move_to(x+4*way, y-4)
            c.line_to(x, y)
            c.line_to(x+4*way, y+4)
        c.stroke()

    def beats(self, count):
        """Trips across ten minutes."""
        c, y = self.ctx, 9
        x0, x1 = self.w/2-56, self.w/2+56
        c.set_source_rgb(*LINE)
        c.set_line_width(2)
        c.move_to(x0, y)
        c.line_to(x1, y)
        c.stroke()
        step = (x1-x0)/max(1, count)
        self.dots([(x0+step*(i+.5), y) for i in range(count)], r=3)

    def facts(self, words, x):
        c = self.ctx
        c.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        c.set_font_size(10.5)
        for i, word in enumerate(words):
            y = 22+i*25
            rounded(c, x, y, 92, 20, 5)
            c.set_source_rgb(.043, .102, .173); c.fill_preserve()
            c.set_source_rgb(*GOLD); c.set_line_width(1.2); c.stroke()
            c.move_to(x+8, y+14); c.show_text(word)

    def plate(self, line, style="pocket-prism", name=True):
        s = self.show
        text = s.lines[line]
        label = stage.DESKTOP_PET if name else None
        plan = bubble.plan(text, label, style=style, max_width=250)
        pad = bubble.CANVAS_PAD
        y = pad+(plan.tab[1]//2+1 if plan.tab else 0)
        w, h = plan.width+2*pad, y+plan.height+pad+plan.tail
        place = bubble.Placement("above", (0, 0, w, h), ((pad, y),), (w/2, h))
        at, visible = arrival(text, stage.DEFAULT_DELIVERY[2], True)[-1]
        image = bubble.entry(place, [plan], 0, at, visible, 3, label, None, True)
        # One scale for every plate, so the sizes compare too.
        zoom = .8
        self.ctx.save()
        self.ctx.translate(self.w/2-w*zoom/2, (self.h-h*zoom)/2)
        self.ctx.scale(zoom/3, zoom/3)
        self.ctx.set_source_surface(image, 0, 0)
        self.ctx.get_source().set_filter(cairo.FILTER_BEST)
        self.ctx.paint()
        self.ctx.restore()

    def save(self, path):
        from PIL import Image
        self.image.flush()
        Image.frombuffer("RGBa", (self.image.get_width(), self.image.get_height()), bytes(self.image.get_data()), "raw",
                         "BGRa", self.image.get_stride(), 1).convert("RGBA").save(path, optimize=True)


def tiles(show):
    mid = W/2

    def tile():
        t = Tile(show)
        t.rail()
        return t

    t = tile(); t.him("head", 0, mid); yield "enabled-on", t
    t = tile(); t.him("head", 0, mid, alpha=.16); yield "enabled-off", t
    for body in ("house", "skater"):
        t = tile(); t.him("body", 0, mid, body=body); yield "body-"+body, t

    # Where he goes: the edge of the screen, one seat, a short walk, the whole page.
    t = Tile(show)
    c = t.ctx
    c.set_source_rgb(*TEAL); c.set_line_width(2)
    c.move_to(mid+34, 6); c.line_to(mid+34, H-6); c.stroke()
    c.save(); c.rectangle(0, 0, mid+33, H); c.clip()
    t.him("interactivity", 1.6, mid+34, value="edges", y=108)
    c.restore(); yield "goes-edges", t
    t = tile(); t.him("rest", 0, mid); yield "goes-camp", t
    t = tile(); t.him("rest", 0, mid-30, alpha=.2); walking(t, mid+26); t.reach(mid-34, mid+34); yield "goes-wander", t
    t = tile(); t.him("rest", 0, mid-58, alpha=.2); riding(t, mid+60); t.reach(mid-88, mid+88); yield "goes-live", t

    t = tile(); t.him("rest", 0, mid); t.beats(0); yield "wander-off", t
    t = tile(); walking(t, mid); t.beats(2); yield "wander-little", t
    t = tile(); walking(t, mid); t.beats(9); yield "wander-lot", t

    t = tile(); walking(t, mid-50, .2, .3); walking(t, mid-6, .45, .42); walking(t, mid+44); yield "travel-on-foot", t
    t = tile()
    for at, x in ((.34, mid-52), (None, mid+48)):
        if at is None:
            t.him("head", 0, x)
        else:
            body, _ = moves.travel("magic", at, (0, 0), (0, 0), TALL)
            t.body(body, x, RULE)
    yield "travel-quick", t

    for label, name, step, x in (("idle-on", "handheld", 18, mid),):
        t = tile()
        for prop, place, n in (("sack", mid-60, 12), (name, x, step), ("read", mid+62, 18)):
            key = stage.camp.frame(prop, "play", n, "feet", "feet")
            t.body(stage.camp.perform(moves.pose("camp_sit"), key), place, RULE)
        yield label, t
    t = tile(); t.him("rest", 0, mid, idle_moments="off"); yield "idle-off", t

    t = tile()
    ease = stage.named("standing")
    t.body(stage.named("left"), mid-34, RULE, alpha=.28); t.body(stage.named("right"), mid+34, RULE, alpha=.28)
    t.body(ease, mid, RULE); yield "motion-normal", t
    t = tile(); t.body(ease, mid, RULE); yield "motion-reduced", t

    for value in ("yield", "show"):
        t = Tile(show)
        c = t.ctx
        c.set_source_rgb(.059, .231, .263); rounded(c, 8, 5, W-16, H-10, 8); c.fill_preserve()
        c.set_source_rgb(.408, .878, .769); c.set_line_width(1.5); c.stroke()
        c.set_source_rgba(.408, .878, .769, .4); c.move_to(mid, 6); c.line_to(mid, H-6); c.stroke()
        c.arc(mid, H/2, 22, 0, 2*math.pi); c.stroke()
        c.set_source_rgb(.95, .98, 1)
        for x, y in ((20, 26), (W-25, 18)):
            rounded(c, x, y, 5, 30, 2.5); c.fill()
        t.dots([(mid+22, 34)], r=4.5)
        if value == "show":
            t.him("head", 0, W-52, y=H-9)
        yield "games-"+value, t

    lines = {"chatty": "window_open/06", "quippy": "idle/18", "stoic": "kindness/13"}
    for level, line in lines.items():
        t = Tile(show); t.plate(line); yield "talk-"+level, t
    t = tile(); t.him("rest", 0, mid); yield "talk-off", t
    for style in bubble.STYLES:
        t = Tile(show); t.plate("idle/18", style); yield "bubble-"+style, t
    for value in (False, True):
        t = Tile(show); t.plate("idle/18", name=value); yield "name-"+("on" if value else "off"), t

    t = tile(); t.him("rest", 0, mid-46); t.facts(("Notes", "Weekend plans", "Window"), mid+2); yield "aware-on", t
    t = Tile(show)
    c = t.ctx
    c.set_source_rgb(*LINE); c.set_line_width(2); c.move_to(28, H/2); c.line_to(W-28, H/2); c.stroke()
    yield "sound-off", t

    # The Showroom picture: a whole page of him.
    t = Tile(show, 420, 180, 160, 112)
    t.rail()
    show.deck = {}
    for x, act, options in ((98, "rest", {"head": "golden-era"}), (348, "head", {"head": "hellfire", "body": "skater"})):
        t.him(act, 0, x, **options)
    show_ride = show.trip
    t.him("rest", 0, 0, alpha=0)
    riding(t, 226)
    yield "showroom", t


def walking(t, x, alpha=1, at=.4):
    trip_frame(t, "stroll", x, at, alpha)


def riding(t, x):
    trip_frame(t, "longboard", x, .42, 1)


def trip_frame(t, name, x, at, alpha):
    show = t.show
    show.height, show.reduced, show.still = t.tall, False, False
    show.look = ("house", "fire", False, 50, False)
    a = stage.terrain.Contact(1, 1000, 900, "overlay", camp=True, home="rail", span=(500, 3500))
    b = stage.terrain.Contact(1, 1000+t.tall*4, 900, "overlay", camp=True, home="rail", span=(500, 3500))
    duration, frame = show.trip(name, a, b)
    shot = frame(duration*at)
    t.body(shot.body, x, t.rule+(shot.point[1]-900), shot.facing, shot.sample, alpha)


def rounded(c, x, y, w, h, r):
    c.new_sub_path()
    for cx, cy, a in ((x+w-r, y+r, -90), (x+w-r, y+h-r, 0), (x+r, y+h-r, 90), (x+r, y+r, 180)):
        c.arc(cx, cy, r, math.radians(a), math.radians(a+90))
    c.close_path()


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    show = stage.Stage()
    try:
        for name, tile in tiles(show):
            tile.save(folder/(name+".png"))
    finally:
        show.renderer.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
