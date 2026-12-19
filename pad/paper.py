"""Paper, binding and short-lived animations of the actual typeset sheets."""
import math
import random
import cairo
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gtk, Gsk, Graphene

MARGIN = 63


def rgb(color):
    return tuple(b/255 for b in bytes.fromhex(color.lstrip("#")))


def band(c, x, y, width, height, *stops, horizontal=False):
    paint = cairo.LinearGradient(x, y, x+width if horizontal else x, y if horizontal else y+height)
    for offset, color, alpha in stops:
        paint.add_color_stop_rgba(offset, *rgb(color), alpha)
    c.set_source(paint)
    c.rectangle(x, y, width, height)
    c.fill()


def grain():
    rand = random.Random(47)
    tile = cairo.ImageSurface(cairo.FORMAT_ARGB32, 128, 128)
    c = cairo.Context(tile)
    for _ in range(6000):
        tone = rand.choice([0, 1])
        c.set_source_rgba(tone, tone, tone, rand.uniform(.007, .037))
        c.rectangle(rand.randrange(128), rand.randrange(128), rand.choice([1, 1, 2]), 1)
        c.fill()
    pattern = cairo.SurfacePattern(tile)
    pattern.set_extend(cairo.EXTEND_REPEAT)
    return pattern


GRAIN = grain()


def binding(c, w, h, palette):
    band(c, 0, 0, w, h, (0, "ffffff", .22), (.05, "000000", 0),
         (.82, "000000", .18), (1, "000000", .55))
    for y in range(1, h, 3):
        c.set_source_rgba(1, 1, 1, .032)
        c.rectangle(0, y, w, 1)
        c.fill()
    c.set_source(GRAIN)
    c.paint()
    for x in (w*.31, w*.61):
        # Recessed wire, with a nick at each end.
        for dx in (0, 29):
            c.set_source_rgba(0, 0, 0, .7)
            c.arc(x+dx, 26, 3, 0, math.tau)
            c.fill()
        band(c, x, 24, 29, 5, (0, "505053", 1), (.23, "f3eee3", 1),
             (.58, "a4a3a3", 1), (.8, "525254", 1), (1, "100e10", 1))
    colors = palette["rainbow"]
    for i, color in enumerate(colors):
        c.set_source_rgb(*rgb(color))
        c.rectangle(i*w/len(colors), h-5, w/len(colors)+.5, 3)
        c.fill()


def stock(c, w, h):
    band(c, 0, 0, w, h, (0, "fcefaa", 1), (.13, "fff5b6", 1), (.56, "fff4b0", 1),
         (1, "f6e69b", 1))
    band(c, 0, 0, w, h, (0, "965609", .09), (.026, "ffffff", .02),
         (.93, "ffffff", .04), (1, "a97428", .09), horizontal=True)
    c.set_source(GRAIN)
    c.paint()
    for x in (MARGIN-4, MARGIN):
        c.set_source_rgba(.78, .22, .17, .5)
        c.rectangle(x, 0, 1.2, h)
        c.fill()
    band(c, 0, 0, w, 13, (0, "47241a", .32), (.35, "634222", .09), (1, "543119", 0))
    for x in range(3, w, 8):
        for y, color in [(12, "fffad7"), (11, "b9a564")]:
            c.set_source_rgb(*rgb(color))
            c.rectangle(x, y, 4, 1)
            c.fill()


def edges(c, w, h):
    for y, col in enumerate(["b2975d", "fff6be", "e8d488", "a8924f", "f8ebb0", "d2b969",
                             "87703e", "f9e899", "c2a762", "7e5037", "956644", "563825"]):
        c.set_source_rgb(*rgb(col))
        c.rectangle(0, y, w, 1)
        c.fill()


class Ruling(Gtk.TextView):
    def __init__(self):
        super().__init__(wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=MARGIN+14,
                         right_margin=22, top_margin=5, bottom_margin=12,
                         pixels_below_lines=9, pixels_inside_wrap=9)
        self.add_css_class("ink")

    def do_snapshot_layer(self, layer, snapshot):
        if layer != Gtk.TextViewLayer.BELOW_TEXT:
            return
        rect = self.get_visible_rect()
        if rect.width <= 0 or rect.height <= 0:
            return
        c = snapshot.append_cairo(Graphene.Rect().init(rect.x, rect.y, rect.width, rect.height))
        # Follow the actual Pango rectangles, including soft wraps, fallback fonts and scroll.
        it, _ = self.get_line_at_y(max(rect.y, 0))
        self.backward_display_line_start(it)
        height = self.get_iter_location(it).height
        step = height + self.get_pixels_below_lines()
        c.set_source_rgba(.18, .45, .65, .46)
        bottom = rect.y + rect.height
        while True:
            r = self.get_iter_location(it)
            y = r.y + r.height - 3
            if y > bottom:
                break
            if y >= rect.y:
                c.rectangle(rect.x, y, rect.width, 1)
            if not self.forward_display_line(it):
                while y < bottom:
                    y += step
                    c.rectangle(rect.x, y, rect.width, 1)
                break
        c.fill()


def icon(name):
    area = Gtk.DrawingArea(content_width=20, content_height=20)
    def draw(widget, c, w, h):
        col = widget.get_color()
        c.set_source_rgba(col.red, col.green, col.blue, col.alpha)
        c.set_line_width(1.65)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        c.set_line_join(cairo.LINE_JOIN_ROUND)
        def line(*points):
            for x, y in points:
                c.line_to(x, y)
            c.stroke()
        if name == "stack":
            line((2, 7), (10, 3), (18, 7), (10, 11), (2, 7))
            for y in (11, 15):
                line((2, y), (10, y+4), (18, y))
        elif name == "tear":
            line((3, 4), (17, 4))
            line((3, 8), (6, 6), (9, 8), (12, 6), (15, 8), (17, 7), (17, 18), (3, 18), (3, 8))
        elif name == "save":
            line((10, 2), (10, 13))
            line((5, 8), (10, 13), (15, 8))
            line((3, 13), (3, 17), (17, 17), (17, 13))
        elif name == "plus":
            line((3, 10), (17, 10))
            line((10, 3), (10, 17))
        elif name == "close":
            line((4, 4), (16, 16))
            line((16, 4), (4, 16))
        elif name == "down":
            line((6, 8), (10, 12), (14, 8))
        else:
            sign = 1 if name == "next" else -1
            line((10-3*sign, 4), (10+3*sign, 10), (10-3*sign, 16))
    area.set_draw_func(draw)
    return area


def translate(snapshot, x, y):
    snapshot.translate(Graphene.Point().init(x, y))


class Sheet(Gtk.Overlay):
    """Keep the last painted sheet even when a cursor blink invalidates the next frame."""
    image = None

    def do_snapshot(self, snapshot):
        page = Gtk.Snapshot.new()
        Gtk.Overlay.do_snapshot(self, page)
        w, h = self.get_width(), self.get_height()
        self.image = page.to_paintable(Graphene.Size().init(w, h))
        if self.image:
            self.image.snapshot(snapshot, w, h)


class Turn(Gtk.Widget):
    """Carry a frozen image over the live page. No input or timers once it lands."""
    def __init__(self):
        super().__init__(can_target=False, overflow=Gtk.Overflow.HIDDEN)
        self.frame = None
        self.tick = None

    def start(self, sheet, frame, action):
        if self.tick:
            self.remove_tick_callback(self.tick)
        self.frame, self.action, self.progress = frame, action, 0.
        self.sheet = sheet
        start = self.get_frame_clock().get_frame_time()
        def advance(widget, clock):
            self.progress = min(1., (clock.get_frame_time()-start)/(560000 if action == "tear" else 410000))
            self.queue_draw()
            if self.progress < 1:
                return True
            self.frame = self.sheet = self.tick = None
            return False
        self.tick = self.add_tick_callback(advance)
        self.queue_draw()

    def do_snapshot(self, s):
        if self.frame is None:
            return
        w, h = self.get_width(), self.get_height()
        p = self.progress
        if self.action == "tear":
            self.tear(s, w, h, p)
            return
        page = self.frame
        if self.action == "previous":
            page.snapshot(s, w, h)
            if not self.sheet.image:
                return
            page = self.sheet.image
            p = 1-p
        fold = h*(1-p*p*(3-2*p))
        if fold < 1:
            return
        # Reflect the ink through a tilted crease. The free corner leads the fold.
        angle = -5 * math.sin(math.pi*p)**2
        s.save()
        translate(s, w/2, fold)
        s.rotate(angle)
        shadow = s.append_cairo(Graphene.Rect().init(-w, 0, 2*w, 42))
        band(shadow, -w, 0, 2*w, 42, (0, "4a3010", .42), (1, "583519", 0))
        del shadow
        s.push_clip(Graphene.Rect().init(-w, -2*h, 2*w, 2*h))
        s.save()
        s.rotate(-angle)
        translate(s, -w/2, -fold)
        page.snapshot(s, w, h)
        s.restore()

        s.scale(1, -1)
        s.rotate(-angle)
        translate(s, -w/2, -fold)
        c = s.append_cairo(Graphene.Rect().init(-15, -5, w+30, h+23))
        band(c, 0, h, w, 18, (0, "4a3010", .29), (1, "583519", 0))
        band(c, -12, 0, 12, h, (0, "583519", 0), (1, "4a3010", .22), horizontal=True)
        c.rectangle(0, 0, w, h)
        c.clip()
        c.translate(w/2, fold)
        c.rotate(math.radians(angle))
        band(c, -w, 0, w*2, h, (0, "b08d4b", 1), (.014, "fff8cd", 1),
             (.06, "fffbdc", 1), (.25, "ffefab", 1), (.55, "eddb8e", 1), (1, "fff0af", 1))
        del c
        s.push_opacity(.20)
        page.snapshot(s, w, h)
        s.pop()
        s.pop()
        s.restore()

    def tear(self, s, w, h, p):
        # The left corner gives first. A short hinge at the right releases into the fall.
        pull = min(1., p/.61)
        fall = max(0., (p-.53)/.47)**2
        s.save()
        translate(s, w-52*fall, h*1.18*fall)
        s.rotate(-15*pull**1.65-11*fall)
        translate(s, -w, 0)
        edge = Gsk.PathBuilder.new()
        edge.move_to(0, h)
        rand = random.Random(9)
        for x in range(0, w, 3):
            edge.line_to(x, 11+rand.uniform(-3, 3))
        edge.line_to(w, 11)
        edge.line_to(w, h)
        edge.close()
        path = edge.to_path()
        c = s.append_cairo(Graphene.Rect().init(-15, -12, w+30, h+30))
        band(c, -10, -10, w+20, 22, (0, "503115", 0), (1, "503115", .38))
        band(c, -13, 12, 13, h, (0, "503115", 0), (1, "503115", .28), horizontal=True)
        del c
        s.push_fill(path, Gsk.FillRule.WINDING)
        self.frame.snapshot(s, w, h)
        c = s.append_cairo(Graphene.Rect().init(0, 0, w, h))
        band(c, 0, 0, w, h, (0, "b98d35", .25), (.16, "fffbd9", .33),
             (.42, "512b06", 0), (1, "512b06", .08), horizontal=True)
        del c
        s.pop()
        s.restore()
