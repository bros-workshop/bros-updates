"""The same little court in Studio and in the playable window."""
import io
from math import ceil, pi, tau
from pathlib import Path
import re

import cairo
from PIL import Image, ImageOps

import actor
from bruddy_settings import DESKTOP_PET
from figure.motion import sack
from rally import BACK, FLOOR, HALF, HEIGHT, HOME, LANES, OUT, PADDLE, UNIT, WIDTH, ease, mix

INK, WHITE, MUTED = (.025, .04, .095), (.97, .99, 1), (.74, .81, .91)
BUTTON = (533, 340, 161, 46)
CLOSE = (656, 12, 48, 46)


def rgb(value, fallback):
    if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
        value = fallback
    return tuple(c/255 for c in bytes.fromhex(value[1:]))


def poly(c, points, color, alpha=1):
    c.new_path()
    for x, y in points:
        c.line_to(x, y)
    c.close_path()
    c.set_source_rgba(*color, alpha)
    c.fill()


def plate(c, x, y, w, h, color, alpha=1, cut=9):
    poly(c, [(x+cut, y), (x+w, y), (x+w, y+h-cut), (x+w-cut, y+h), (x, y+h), (x, y+cut)], color, alpha)


def jewel(c, x, y, r, color, alpha=1):
    poly(c, [(x-r, y), (x, y-r), (x+r, y), (x, y+r)], color, alpha)


def glow(c, x, y, w, h, color, alpha):
    c.save()
    c.translate(x, y)
    c.scale(w, h)
    shade = cairo.RadialGradient(0, 0, 0, 0, 0, 1)
    shade.add_color_stop_rgba(0, *color, alpha)
    shade.add_color_stop_rgba(1, *color, 0)
    c.set_source(shade)
    c.rectangle(-1, -1, 2, 2)
    c.fill()
    c.restore()


def label(c, x, y, size, text, color=WHITE, bold=True, center=False):
    c.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL,
                       cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    c.set_font_size(size)
    if center:
        x -= c.text_extents(text).x_advance/2
    c.set_source_rgb(*color)
    c.move_to(x, y)
    c.show_text(text)


def backdrop(deck, colors, margin=0):
    # The floor and sky reach the sides even in a wide window. The play
    # coordinates remain fixed, and the sky fades into the tall-window surround.
    width = WIDTH+2*margin
    canvas = cairo.ImageSurface(cairo.FORMAT_RGB24, width, HEIGHT)
    c = cairo.Context(canvas)
    c.translate(margin, 0)
    c.set_source_rgb(*INK)
    c.paint()
    name = deck.get("name") or "golden-era"
    if isinstance(name, str) and re.fullmatch("[a-z0-9-]+", name):
        path = Path(__file__).resolve().parents[2]/"longboard/decks"/name/"wallpaper.jpg"
        try:
            with Image.open(path) as raw:
                raw.draft("RGB", (width, HEIGHT))
                sky = ImageOps.fit(raw.convert("RGB"), (width, HEIGHT))
                buf = io.BytesIO()
                sky.save(buf, "PNG", compress_level=1)
                buf.seek(0)
                c.set_source_surface(cairo.ImageSurface.create_from_png(buf), -margin, 0)
                c.paint_with_alpha(.65)
        except OSError:  # A personal Deck can have a different wallpaper layout.
            pass
    haze = cairo.LinearGradient(0, 0, 0, FLOOR)
    for y, opacity in [(0, 1), (.18, .6), (.56, .15), (1, .89)]:
        haze.add_color_stop_rgba(y, *INK, opacity)
    c.set_source(haze)
    c.paint()
    glow(c, HOME, FLOOR-75, 190, 160, colors[0], .21)
    # Perspective lines recede into the wallpaper. Scanlines stay below the type.
    for i in range(-ceil(width/32), ceil(width/32)+1):
        x = WIDTH/2+52*i
        poly(c, [(x, FLOOR), (x+1, FLOOR), (WIDTH/2+i*16, 224)], colors[0], .31)
    for y in (233, 244, 259, 281, 310):
        c.set_source_rgba(*colors[0], .12)
        c.rectangle(-margin, y, width, 1)
        c.fill()
    for y in range(66, FLOOR, 4):
        c.set_source_rgba(*INK, .14)
        c.rectangle(-margin, y, width, 1)
        c.fill()
    c.set_source_rgb(*INK)
    c.rectangle(-margin, FLOOR, width, HEIGHT-FLOOR)
    c.fill()
    band = cairo.LinearGradient(-margin, 0, WIDTH+margin, 0)
    for i, color in enumerate(colors):
        band.add_color_stop_rgb(i/(len(colors)-1), *color)
    for y, h, strength in ((FLOOR-6, 14, .12), (FLOOR-2, 6, .23), (FLOOR, 2, 1)):
        c.save()
        c.rectangle(-margin, y, width, h)
        c.clip()
        c.set_source(band)
        c.paint_with_alpha(strength)
        c.restore()
    return canvas


class Court:
    def __init__(self, renderer, deck, look):
        self.renderer, self.deck, self.look = renderer, deck, look
        palette = deck.get("palette") or actor.heads.palette("golden-era")
        self.accent = rgb(palette.get("accent"), "#38d9de")
        self.light = mix(self.accent, WHITE, .42)
        self.colors = [rgb(k, "#b669ff") for k in palette.get("rainbow", [])[:9]]
        if len(self.colors) < 2:
            self.colors = [self.accent, rgb(palette.get("accent2"), "#b669ff")]
        self.back = None
        self.tile = self.previous = None
        # Render the original stitched bag once in clear air at the edge of
        # his tile. Spin this small transparent patch independently in flight.
        v = sack(0, 0, 1, 0)
        v[68:72] = [55, 111, 9.6, 0]
        tile = self.figure(v)
        self.prop = cairo.ImageSurface(cairo.FORMAT_ARGB32, 54, 54)
        c = cairo.Context(self.prop)
        c.set_source_surface(tile, 27-tile.get_width()/2-55*UNIT, 29-tile.get_height()+111*UNIT)
        c.paint()

    def figure(self, v):
        pose = actor.rig.full_pose(actor.rig.POSES["stand"])
        pose["_camp"] = v, 1  # a fully fitted set of joints, like his seated hobbies
        image = actor.render(self.deck, round(96*UNIT), pose, renderer=self.renderer,
                             sample=("mapped", 0, 0), look=self.look)
        if self.renderer.failed:
            raise RuntimeError("no 3D graphics")
        return image

    def paint(self, c, game, hover=None, extra=0):
        # Cache in small steps so dragging a window edge needn't decode the
        # wallpaper at every pixel. A narrow split has more space above and below.
        margin = min(4096, max(0, ceil(extra/32)*32))
        if self.back is None or self.back.get_width() != WIDTH+2*margin:
            self.back = backdrop(self.deck, self.colors, margin)
        c.set_source_surface(self.back, -margin, 0)
        c.get_source().set_extend(cairo.EXTEND_PAD)
        c.paint()
        phase, t = game.phase, game.t
        x, y = game.ball()
        color = self.light
        self.header(c, game, hover)
        self.controls(c, game, hover)
        # His pose is held between kicks. Moving the paddle never redraws him.
        key = (phase, game.score, int(t*24))
        if key != self.previous:
            self.tile = self.figure(game.joints())
            self.previous = key
        c.set_source_surface(self.tile, HOME-self.tile.get_width()/2, FLOOR-self.tile.get_height()+2)
        c.paint()
        glow(c, x, FLOOR-1, 34, 6, INK, max(.1, 1-(FLOOR-y)/190))
        if phase in ("serve", "out", "place", "back"):
            for lane in LANES:
                jewel(c, lane, PADDLE+19, 4, MUTED, .52)
            if phase != "back":
                at = game.target
                glow(c, at, PADDLE, 105, 58, color, .42)
                for sign in (-1, 1):
                    edge = at+sign*HALF
                    poly(c, [(edge, PADDLE-11), (edge+sign*7, PADDLE),
                             (edge, PADDLE+11), (edge-sign*3, PADDLE)], WHITE)
                jewel(c, at, PADDLE+19, 11, color)
                jewel(c, at, PADDLE+19, 7, INK)
                jewel(c, at, PADDLE+19, 4, WHITE)
            if game.paddle is not None:
                at = game.paddle
                shine = phase == "back" or game.lined_up
                glow(c, at, PADDLE, 86, 20, color, .84 if shine else .38)
                plate(c, at-HALF, PADDLE, 2*HALF, 9, color if shine else MUTED, cut=5)
                plate(c, at-HALF+3, PADDLE, 2*HALF-6, 3, WHITE, cut=2)
        if (phase == "back" and t < .23) or (phase == "stall" and t < .45):
            # One restrained spray at contact, tinted by the last player.
            u = t/(.23 if phase == "back" else .45)
            px, py = (game.lanes[game.score-1], PADDLE) if phase == "back" else game.ball()
            for i, tint in enumerate(self.colors):
                a = pi*(.08+.84*i/(len(self.colors)-1))
                c.save()
                c.translate(px, py)
                c.rotate(-a)
                jewel(c, 20+54*ease(u), 0, 4*(1-u), tint)
                c.restore()
        glow(c, x, y, 34, 34, color, .48)
        c.save()
        c.translate(x, y)
        # A full turn each way keeps the seam continuous at both contacts.
        if phase == "out":
            c.rotate(t*tau/OUT[game.score])
        elif phase == "back":
            c.rotate(-t*tau/BACK)
        elif phase in ("drop", "miss"):
            c.rotate(tau*min(.26, t)/OUT[game.score])
        c.set_source_surface(self.prop, -27, -27)
        c.paint()
        c.restore()

    def header(self, c, game, hover):
        label(c, 26, 43, 27, "Hacky sack")
        label(c, 219, 42, 17, DESKTOP_PET, self.light)
        label(c, 415, 40, 14, "RETURNS", MUTED)
        for i in range(3):
            x = 524+40*i
            active = i < game.score
            if active:
                glow(c, x, 35, 32, 32, self.accent, .63)
            jewel(c, x, 35, 13, self.light if active else MUTED, 1 if active else .63)
            jewel(c, x, 35, 10, self.accent if active else INK)
            if active:
                jewel(c, x, 35, 6, WHITE)
        c.set_line_width(2)
        c.set_source_rgb(*(WHITE if hover == "close" else MUTED))
        for sign in (-1, 1):
            c.move_to(672, 35+sign*8)
            c.line_to(688, 35-sign*8)
        c.stroke()

    def controls(self, c, game, hover):
        phase = game.phase
        title = {"ready": "Send three kicks back", "miss": "That one got away",
                 "won": "Three for three", "stall": "Three for three",
                 "drop": "That one got away", "back": "Right back to him",
                 "place": "Line up with the sack"}.get(phase, "Slide to the diamond")
        hint = ("Move the pointer left or right. No clock." if game.calm else
                "Slide your pointer to the diamond before the sack lands.")
        if phase in ("miss", "drop"):
            hint = f"{game.score} of 3 returned. Try another round."
        elif phase in ("won", "stall"):
            hint = "Perfect rally. He stuck the landing."
        elif phase in ("serve", "out", "back"):
            hint = "Move the paddle with your pointer or the arrow keys."
        label(c, 26, 358, 21, title)
        label(c, 26, 384, 15, hint, MUTED, False)
        if game.live:
            label(c, 587, 368, 16, "Esc   Close", MUTED)
        else:
            x, y, w, h = BUTTON
            plate(c, x, y, w, h, WHITE if hover == "start" else self.light)
            label(c, x+w/2, y+29, 17, "Serve" if phase == "ready" else "Play again", INK, center=True)
