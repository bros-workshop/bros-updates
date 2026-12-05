#!/usr/bin/env python3
"""Film-only stills stage for Bruddy's hero concepts (concept phase): one function, render(scene), turns a scene
description into a 1920x1080 frame at film quality, with the real rig and the real deck look.

What is the rig's and what is the film's:
  * Bruddy himself (pose, IK, the face, the deck's head, marks, props, the speech bubble) is bruddy/'s rig, imported
    as a library and drawn by its own draw.draw_bruddy at the scale the frame needs. Nothing here edits, copies or
    writes into bruddy/. All of his drawing goes through draw_character(), so a redesign in bruddy/ shows up on a
    re-render with no change here.
  * Everything else is film-only fakery: the backdrop (the deck's wallpaper with depth of field), glass windows in
    the deck's look with app content, the window burn, the hacky sack, sparks, the light his head throws on the
    glass, rim light, light wrap, bloom, vignette and grain.
  * A frame can be split between two decks by the film's own Prism wipe (showoff/film/prism_wipe.py), held at any
    point of its front. Characters either belong to the world (they are drawn in both decks and the wipe splits
    them) or carry their own deck (drawn after the split, untouched by it).

Decks are resolved by id through LongBoard (longboard.deck.resolve, overrides off), never by directory path. Call
setup(workdir) first: it points HOME, XDG and HYPRBRO_* at a throwaway directory before LongBoard is imported.
Deterministic: the only randomness is seeded (noise fields, embers, grain).
"""
from __future__ import annotations

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FILM = os.path.abspath(os.path.join(HERE, ".."))
W, H = 1920, 1080
FONT_UI = "/usr/share/fonts/inter/InterVariable.ttf"
FONT_KICK = os.path.join(REPO, "bouncer", "fonts", "chakra-petch", "ChakraPetch-Medium.ttf")

np = cairo = Image = ImageFilter = ImageDraw = ImageFont = rig = draw = heads = deckmod = PrismWipe = None
_front_time_for = None


def setup(workdir):
    """Sandbox the environment (LongBoard honors HOME/XDG/HYPRBRO_*), then import the libraries."""
    global np, cairo, Image, ImageFilter, ImageDraw, ImageFont, rig, draw, heads, deckmod, PrismWipe, _front_time_for
    sb = os.path.join(os.path.abspath(workdir), ".sandbox")
    for k, sub in (("HOME", ""), ("XDG_CONFIG_HOME", ".config"), ("XDG_STATE_HOME", ".local/state"),
                   ("XDG_DATA_HOME", ".local/share"), ("XDG_CACHE_HOME", ".cache")):
        os.environ[k] = os.path.join(sb, sub) if sub else sb
    os.environ["HYPRBRO_CONFIG"] = os.path.join(sb, ".config", "hyprbro")
    os.environ["HYPRBRO_STATE"] = os.path.join(sb, ".local", "state", "hyprbro")
    os.environ["HYPRBRO_MOTION"] = "full"
    os.environ["HYPRBRO_NO_LIVE"] = "1"
    for k in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY"):
        os.environ.pop(k, None)
    for p in (os.path.join(REPO, "bruddy", "rig"), os.path.join(REPO, "bruddy", "heads"),
              os.path.join(REPO, "longboard", "lib")):
        if p not in sys.path:
            sys.path.insert(0, p)
    import numpy as _np
    import cairo as _cairo
    from PIL import Image as _I, ImageFilter as _IF, ImageDraw as _ID, ImageFont as _IFo
    import rig as _rig
    import draw as _draw
    import heads as _heads
    from longboard import deck as _deck
    import importlib.util as _iu                    # by path: showoff/film/ has its own rig.py, which would shadow
    _spec = _iu.spec_from_file_location("film_prism_wipe", os.path.join(FILM, "prism_wipe.py"))
    _pwm = _iu.module_from_spec(_spec)
    _spec.loader.exec_module(_pwm)
    _PW, _ftf = _pwm.PrismWipe, _pwm.front_time_for
    globals()["_PWM"] = _pwm
    np, cairo, Image, ImageFilter, ImageDraw, ImageFont = _np, _cairo, _I, _IF, _ID, _IFo
    rig, draw, heads, deckmod, PrismWipe, _front_time_for = _rig, _draw, _heads, _deck, _PW, _ftf
    rig.set_body(None)                              # the house body (skeleton.json "chubby")
    _cap_heads()


# Film-only: the fire and fog heads evaluate procedural noise on a grid sized by the head's radius in pixels, which
# at film scale (5x a desktop) costs seconds per frame. Their picture is resolution independent (their motion
# history is kept in head radii), so the film draws those two at a capped radius into their own surface and scales
# that up. The rig is unchanged: heads.draw is wrapped in this process only.
HEAD_RES = {"fx_fire": 46.0, "fx_fog": 46.0}


def _cap_heads():
    orig = heads.draw
    if getattr(orig, "_film_capped", False):
        return

    def capped(ctx, deck, center, r, rot, t, vel, facing, turn, pose, period=4.8, squash=1.0, opts=None,
               parts=("back", "live", "front")):
        style = heads.style_for(deck, opts)["style"]
        cap = HEAD_RES.get(style)
        if cap is None or r <= cap * 1.05 or "live" not in parts:
            return orig(ctx, deck, center, r, rot, t, vel, facing, turn, pose, period=period, squash=squash,
                        opts=opts, parts=parts)
        k = r / cap
        w, h = int(cap * 10), int(cap * 11)
        cx, cy = w / 2, cap * 6.0
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        c2 = cairo.Context(surf)
        orig(c2, deck, (cx, cy), cap, rot, t, (vel[0] / k, vel[1] / k), facing, turn, pose, period=period,
             squash=squash, opts=opts, parts=parts)
        ctx.save()
        ctx.translate(center[0] - cx * k, center[1] - cy * k)
        ctx.scale(k, k)
        pat = cairo.SurfacePattern(surf)
        pat.set_filter(cairo.FILTER_GOOD)
        ctx.set_source(pat)
        ctx.paint()
        ctx.restore()
    capped._film_capped = True
    heads.draw = capped


# ------------------------------------------------------------------------------------------ helpers

def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def smoothstep(a, b, x):
    u = np.clip((x - a) / (b - a), 0.0, 1.0)
    return u * u * (3 - 2 * u)


def blur(a, r):
    """Gaussian blur of a float32 HxW or HxWxC array in [0, 1] (8-bit is plenty for light)."""
    if r <= 0.3:
        return a
    mode = "L" if a.ndim == 2 else "RGB"
    im = Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8), mode)
    return np.asarray(im.filter(ImageFilter.GaussianBlur(r)), np.float32) / 255


def surf_rgba(s):
    """Premultiplied cairo ARGB32 -> float32 premultiplied RGB and alpha arrays."""
    s.flush()
    buf = np.ndarray((s.get_height(), s.get_stride() // 4, 4), np.uint8, s.get_data())[:, :s.get_width()]
    return buf[..., 2::-1].astype(np.float32) / 255, buf[..., 3].astype(np.float32) / 255


def np_to_surface(rgb):
    h, w = rgb.shape[:2]
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    d = np.ndarray((h, s.get_stride() // 4, 4), np.uint8, s.get_data())
    d[:, :w, 0:3] = (np.clip(rgb[..., ::-1], 0, 1) * 255 + 0.5).astype(np.uint8)
    d[:, :w, 3] = 255
    s.mark_dirty()
    return s


def layer():
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    return s, cairo.Context(s)


def over(bg, rgb, a):
    return bg * (1 - a[..., None]) + rgb


def add(bg, rgb):
    return 1 - (1 - bg) * (1 - np.clip(rgb, 0, 1))      # screen: light that never clips harshly


def rrect(ctx, x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    ctx.close_path()


_NOISE = {}


def fbm(h, w, cell, seed, octaves=4):
    """Fractal value noise in [0, 1], HxW, largest feature about `cell` px. Cached."""
    key = (h, w, cell, seed, octaves)
    if key in _NOISE:
        return _NOISE[key]
    rng = np.random.default_rng(seed)
    acc = np.zeros((h, w), np.float32)
    amp, tot, c = 1.0, 0.0, float(cell)
    for _ in range(octaves):
        gh, gw = max(2, int(h / c) + 2), max(2, int(w / c) + 2)
        g = rng.random((gh, gw), dtype=np.float32)
        im = Image.fromarray(g, "F").resize((int(gw * c), int(gh * c)), Image.BICUBIC)
        acc += amp * np.asarray(im, np.float32)[:h, :w]
        tot += amp
        amp *= 0.5
        c = max(2.0, c / 2)
    acc /= tot
    acc = (acc - acc.min()) / max(1e-6, acc.max() - acc.min())
    _NOISE[key] = acc
    return acc


RAMPS = {
    # Drip's burn colors (drip.fire): inferno = the approved default; hellfire = Hellfire's green
    "inferno": [(0.0, (0, 0, 0)), (0.22, (0.45, 0.02, 0.0)), (0.48, (1.0, 0.22, 0.02)), (0.72, (1.0, 0.6, 0.08)),
                (0.9, (1.0, 0.93, 0.55)), (1.0, (1, 1, 1))],
    "hellfire": [(0.0, (0, 0, 0)), (0.22, (0.0, 0.22, 0.04)), (0.48, (0.05, 0.8, 0.22)), (0.72, (0.4, 1.0, 0.42)),
                 (0.9, (0.84, 1.0, 0.7)), (1.0, (1, 1, 1))],
    "code": [(0.0, (0, 0, 0)), (0.4, (0.0, 0.35, 0.1)), (0.75, (0.0, 1.0, 0.4)), (1.0, (0.8, 1.0, 0.85))],
}


def ramp(name, x):
    st = RAMPS[name]
    xs = np.array([s[0] for s in st], np.float32)
    out = np.zeros(x.shape + (3,), np.float32)
    for c in range(3):
        out[..., c] = np.interp(x, xs, np.array([s[1][c] for s in st], np.float32))
    return out


# ------------------------------------------------------------------------------------------ the deck

_DECKS = {}


class Deck:
    """Everything a frame needs from LongBoard, resolved by id (never by directory path)."""

    def __init__(self, name):
        d = deckmod.resolve(name, use_overrides=False)
        self.id = d["name"]
        self.title = d.get("title", self.id)
        self.pal = d["palette"]
        self.window = d.get("window", {}) or {}
        self.wallpaper = d["wallpaper"]
        self.drip = d.get("drip", {}) or {}
        cols = self.window.get("border_colors") or self.pal["rainbow"]
        self.border = [hexrgb(c) for c in cols]
        self.rainbow = np.array([hexrgb(c) for c in self.pal["rainbow"]], np.float32)
        self.rounding = float(self.window.get("rounding", 12) or 0)
        # the head the rig gives this deck; if bruddy/heads.json still lists a renamed deck under an old id, find it
        # through LongBoard's aliases instead of falling back to a motif head
        self.head_opts = None
        if self.id not in heads.HEADS["decks"]:
            for old in deckmod.aliases():
                if deckmod.canonical(old) == self.id and old in heads.HEADS["decks"]:
                    self.head_opts = dict(heads.HEADS["decks"][old])
                    break
        self._wall = {}

    def backdrop(self, zoom=1.0, fx=0.5, fy=0.5, dof=4.0, haze=0.18):
        """The wallpaper cover-fit at `zoom`, its normalized point (fx, fy) on the frame center; depth of field and
        a haze so the desktop sits back. Also the heavy blur the windows' glass shows. Cached."""
        key = (zoom, fx, fy, dof, haze)
        if key not in self._wall:
            im = Image.open(self.wallpaper).convert("RGB")
            k = max(W / im.width, H / im.height) * zoom
            big = im.resize((max(W, int(im.width * k)), max(H, int(im.height * k))), Image.LANCZOS)
            x0 = int(min(max(0, fx * big.width - W / 2), big.width - W))
            y0 = int(min(max(0, fy * big.height - H / 2), big.height - H))
            v = big.crop((x0, y0, x0 + W, y0 + H))
            bg = np.asarray(v.filter(ImageFilter.GaussianBlur(dof)), np.float32) / 255
            bgc = np.array(hexrgb(self.pal["bg"]), np.float32)
            bg = bg * (1 - haze) + bgc * haze
            g = v.resize((W // 4, H // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(8)).resize((W, H), Image.BILINEAR)
            self._wall[key] = (bg.astype(np.float32), g)
        return self._wall[key]

    def glow(self):
        """The color his head throws on the glass around him."""
        return {"hellfire": hexrgb("#ff7a26"), "hackerman": hexrgb("#33ff77"), "golden-era": (1.0, 0.82, 0.95),
                "hyperborea": hexrgb("#8fe8ff"), "vaporwave": hexrgb("#ffb36b"), "zalgo": hexrgb("#ff3bd4"),
                "business": (0.0, 0.0, 0.0)}.get(self.id, hexrgb(self.pal["accent"]))

    def rim(self):
        return {"hellfire": hexrgb("#ff5a2a"), "hackerman": hexrgb("#00ff66"), "golden-era": hexrgb("#b669ff"),
                "hyperborea": hexrgb("#6fd6ff"), "vaporwave": hexrgb("#ff71ce"), "zalgo": hexrgb("#00e8ff"),
                "business": (0.7, 0.7, 0.72)}.get(self.id, hexrgb(self.pal["accent2"]))


def deck(name):
    if name not in _DECKS:
        _DECKS[name] = Deck(name)
    return _DECKS[name]


# ------------------------------------------------------------------------------------------ windows

def win_path(ctx, x0, x1, y, r, bottom):
    ctx.new_path()
    ctx.move_to(x0, bottom)
    ctx.line_to(x0, y + r)
    ctx.arc(x0 + r, y + r, r, math.pi, 1.5 * math.pi)
    ctx.line_to(x1 - r, y)
    ctx.arc(x1 - r, y + r, r, 1.5 * math.pi, 2 * math.pi)
    ctx.line_to(x1, bottom)
    ctx.close_path()


_WIN_CACHE = {}


def paint_windows(img, dk, wins, t, u):
    """Glass windows in the deck's look over img (float RGB). wins: dicts with x0, x1, y, [bottom, content, lines,
    burn]. u = px per rig unit (sets border width and content scale). Returns the new image.
    Without burns, everything but the flowing border is cached per deck and layout (the content is static)."""
    if not wins:
        return img
    if not any(w.get("burn") for w in wins):
        key = (dk.id, dk._cur, u, tuple((w["x0"], w["x1"], w["y"], w.get("bottom"), w.get("content"),
                                         tuple(w.get("lines", ())), w.get("r"), w.get("tint")) for w in wins))
        if key not in _WIN_CACHE:
            if len(_WIN_CACHE) > 12:
                _WIN_CACHE.clear()
            _WIN_CACHE[key] = _paint_windows_full(img, dk, wins, 0.0, u, border=False)
        base = _WIN_CACHE[key]
        return _borders(base, dk, wins, t, u)
    return _paint_windows_full(img, dk, wins, t, u)


def _borders(img, dk, wins, t, u):
    """The deck's neon window borders, flowing (border_colors, border_period), glow baked into the gradients."""
    s, ctx = layer()
    ph = (t / max(1.0, float(dk.window.get("border_period") or 12.0))) % 1.0
    span = 1500.0
    bw = max(2.0, 0.85 * u)
    for w in wins:
        x0, x1, y = w["x0"], w["x1"], w["y"]
        bottom = w.get("bottom", H + 400)
        r = rad(dk, w, u)

        def grad(al):
            g = cairo.LinearGradient(x0 - span * ph, 0, x0 - span * ph + span, 0)
            g.set_extend(cairo.EXTEND_REFLECT)
            for k, cc in enumerate(dk.border):
                g.add_color_stop_rgba(k / max(1, len(dk.border) - 1), cc[0], cc[1], cc[2], al)
            return g
        for wmul, al in ((9.0, 0.05), (5.0, 0.09), (2.6, 0.17), (1.0, 1.0)):
            win_path(ctx, x0, x1, y, r, bottom)
            ctx.set_line_width(bw * wmul)
            ctx.set_source(grad(al))
            ctx.stroke()
        win_path(ctx, x0, x1, y, r, bottom)
        ctx.set_line_width(bw * 0.35)
        ctx.set_source_rgba(1, 1, 1, 0.35)
        ctx.stroke()
    rgb, a = surf_rgba(s)
    return over(img, rgb, a)


def _paint_windows_full(img, dk, wins, t, u, border=True):
    # drop shadows on the wallpaper
    sm = cairo.ImageSurface(cairo.FORMAT_A8, W // 4, H // 4)
    c = cairo.Context(sm)
    c.scale(0.25, 0.25)
    for w in wins:
        win_path(c, w["x0"], w["x1"], w["y"] + 12, rad(dk, w, u), w.get("bottom", H + 400))
        c.set_source_rgba(0, 0, 0, 1)
        c.fill()
    sm.flush()
    a = np.ndarray((H // 4, sm.get_stride()), np.uint8, sm.get_data())[:, :W // 4].astype(np.float32) / 255
    a = np.asarray(Image.fromarray((blur(a, 10) * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32) / 255
    img = img * (1 - 0.5 * a[..., None])
    _, glass = dk.backdrop(*dk._cur)
    gs = draw.pil_to_surface(glass)
    s = np_to_surface(img)
    ctx = cairo.Context(s)
    surf = hexrgb(dk.pal["surface"])
    for w in wins:
        x0, x1, y = w["x0"], w["x1"], w["y"]
        bottom = w.get("bottom", H + 400)
        r = rad(dk, w, u)
        burn = w.get("burn")
        ctx.save()
        if burn:                                  # the burned part is simply gone: clip it away
            clip_unburned(ctx, w, burn)
        win_path(ctx, x0, x1, y, r, bottom)
        ctx.clip()
        ctx.set_source_surface(gs, 0, 0)
        ctx.paint()
        ctx.set_source_rgba(surf[0], surf[1], surf[2], w.get("tint", 0.66))
        ctx.paint()
        ir = cairo.LinearGradient(x0, y, x1, y + 700)
        for k, cc in enumerate(dk.border):
            ir.add_color_stop_rgba(k / max(1, len(dk.border) - 1), cc[0], cc[1], cc[2], 0.06)
        ctx.set_source(ir)
        ctx.paint()
        content(ctx, dk, w, u, t)
        gl = cairo.LinearGradient(0, y, 0, y + 9 * u)
        gl.add_color_stop_rgba(0, 1, 1, 1, 0.16)
        gl.add_color_stop_rgba(0.5, 1, 1, 1, 0.05)
        gl.add_color_stop_rgba(1, 1, 1, 1, 0.0)
        ctx.set_source(gl)
        ctx.rectangle(x0, y, x1 - x0, 9 * u)
        ctx.fill()
        ctx.restore()
        # the neon border, flowing (deck: border_colors, border_period), with glow
        if not border:
            continue
        ctx.save()
        if burn:
            clip_unburned(ctx, w, burn)
        ph = (t / max(1.0, float(dk.window.get("border_period") or 12.0))) % 1.0
        span = 1500.0
        g = cairo.LinearGradient(x0 - span * ph, 0, x0 - span * ph + span, 0)
        g.set_extend(cairo.EXTEND_REFLECT)
        for k, cc in enumerate(dk.border):
            g.add_color_stop_rgba(k / max(1, len(dk.border) - 1), cc[0], cc[1], cc[2], 1)
        bw = max(2.0, 0.85 * u)
        for wmul, al in ((9.0, 0.05), (5.0, 0.09), (2.6, 0.17)):
            win_path(ctx, x0, x1, y, r, bottom)
            ctx.set_line_width(bw * wmul)
            ctx.push_group()
            ctx.set_source(g)
            ctx.stroke()
            ctx.pop_group_to_source()
            ctx.paint_with_alpha(al)
        win_path(ctx, x0, x1, y, r, bottom)
        ctx.set_line_width(bw)
        ctx.set_source(g)
        ctx.stroke()
        win_path(ctx, x0, x1, y, r, bottom)
        ctx.set_line_width(bw * 0.35)
        ctx.set_source_rgba(1, 1, 1, 0.35)
        ctx.stroke()
        ctx.restore()
    return surf_rgba(s)[0]


def rad(dk, w, u):
    return w.get("r", dk.rounding * u * 0.5)


def clip_unburned(ctx, w, burn):
    """Clip to the part of the window above its burn front (a ragged line, burning upward)."""
    xs = np.linspace(w["x0"] - 30, w["x1"] + 30, 90)
    fy = burn_front(w, burn, xs)
    ctx.new_path()
    ctx.move_to(xs[0], -10)
    for x, y in zip(xs, fy):
        ctx.line_to(x, y)
    ctx.line_to(xs[-1], -10)
    ctx.close_path()
    ctx.clip()


def burn_front(w, burn, xs):
    n = fbm(1, 2048, 90, burn.get("seed", 3), 4)[0]
    idx = np.clip(((xs - w["x0"] + 40) * 0.9).astype(int), 0, 2047)
    rag = (n[idx] - 0.5) * burn.get("rag", 46)
    return burn["front"] + rag


def content(ctx, dk, w, u, t):
    kind = w.get("content")
    pal = dk.pal
    mu, fg, acc = hexrgb(pal["muted"]), hexrgb(pal["fg"]), hexrgb(pal["accent"])
    x0, x1, y = w["x0"], w["x1"], w["y"]
    if kind == "terminal":
        ctx.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        fs = 4.2 * u
        ctx.set_font_size(fs)
        lines = w.get("lines", [])
        yy = y + 10 * u + fs
        for k, ln in enumerate(lines):
            if ln.startswith("bro "):
                xx = x0 + 6 * u
                ctx.move_to(xx, yy)
                ctx.set_source_rgba(acc[0], acc[1], acc[2], 0.9)
                ctx.show_text("> ")
                rb = dk.border
                for j, ch in enumerate(ln):
                    cc = rb[(j // 2) % len(rb)] if j < 3 else fg
                    ctx.set_source_rgba(cc[0], cc[1], cc[2], 0.92 if j < 3 else 0.72)
                    ctx.show_text(ch)
            else:
                ctx.move_to(x0 + 6 * u, yy)
                ctx.set_source_rgba(mu[0], mu[1], mu[2], 0.6)
                ctx.show_text(ln)
            yy += fs * 1.55
    elif kind == "player":
        xa, ya = x0 + 7 * u, y + 8 * u
        art = cairo.LinearGradient(0, ya, 0, ya + 22 * u)
        rb = pal["rainbow"]
        for k, c in enumerate(rb):
            cc = hexrgb(c)
            art.add_color_stop_rgba(k / max(1, len(rb) - 1), cc[0], cc[1], cc[2], 0.55)
        rrect(ctx, xa, ya, 22 * u, 22 * u, 2.5 * u)
        ctx.set_source(art)
        ctx.fill()
        ctx.set_source_rgba(fg[0], fg[1], fg[2], 0.55)
        rrect(ctx, xa + 27 * u, ya + 3 * u, 40 * u, 3.2 * u, 1.6 * u)
        ctx.fill()
        ctx.set_source_rgba(mu[0], mu[1], mu[2], 0.45)
        rrect(ctx, xa + 27 * u, ya + 9 * u, 28 * u, 2.4 * u, 1.2 * u)
        ctx.fill()
        # the visualizer: the deck's rainbow in faceted bars
        n = int((x1 - x0 - 14 * u) / (5.2 * u))
        base = ya + 72 * u
        rng = np.random.default_rng(int(w.get("seed", 5)))
        hh = np.convolve(rng.random(n + 6), np.ones(4) / 4, "same")[3:n + 3]
        for k in range(n):
            bh = (10 + 34 * hh[k] * (0.6 + 0.4 * math.sin(k * 0.5 + t * 3))) * u
            cc = hexrgb(rb[int(k / max(1, n) * len(rb)) % len(rb)])
            seg = 2.4 * u
            yy = base
            while yy > base - bh:
                ctx.rectangle(xa + k * 5.2 * u, yy - seg, 4.0 * u, seg - 0.6 * u)
                yy -= seg
            ctx.set_source_rgba(cc[0], cc[1], cc[2], 0.5)
            ctx.fill()


# ------------------------------------------------------------------------------------------ fire

def flames(img, x0, x1, base, height, kind, seed, strength=1.0, embers=40):
    """Tongues of fire rising from a baseline array (screen y per x in x0..x1) up to `height` px; additive."""
    x0, x1 = int(max(0, x0)), int(min(W, x1))
    if x1 <= x0:
        return img
    top = int(max(0, np.min(base) - height * 1.6))
    bot = int(min(H, np.max(base) + 8))
    hh, ww = bot - top, x1 - x0
    if hh <= 2:
        return img
    yy = np.arange(top, bot, dtype=np.float32)[:, None]
    b = np.asarray(base, np.float32)[None, :ww]
    d = b - yy                                                # px above the baseline
    n_low = fbm(1, ww + 1, 70, seed, 3)[0, :ww][None, :]

    def tall(cell, sd, octv):                     # noise stretched upward: tongues, not grass
        n = fbm(max(2, hh // 3), ww, cell, sd, octv)
        return np.asarray(Image.fromarray(n, "F").resize((ww, hh), Image.BICUBIC), np.float32)
    turb = tall(16, seed + 1, 4)
    turb2 = tall(6, seed + 2, 3)
    hloc = height * (0.3 + 1.1 * n_low ** 1.5)
    heat = 1.0 - d / hloc
    heat = heat + (turb - 0.5) * 1.1 + (turb2 - 0.5) * 0.3
    heat = np.clip(heat, 0, 1) * smoothstep(-22, 8, d)          # a soft foot, no hard base line
    heat = heat ** 1.35 * strength
    col = ramp(kind, np.clip(heat, 0, 1))
    alpha = np.clip(heat * 1.6, 0, 1)[..., None]
    patch = img[top:bot, x0:x1]
    glowc = ramp(kind, np.array([0.62], np.float32))[0]
    img = img.copy()
    img[top:bot, x0:x1] = patch * (1 - alpha * 0.85) + col * alpha
    full = np.zeros((H, W), np.float32)          # the glow is computed on the whole frame: no patch edges
    full[top:bot, x0:x1] = np.clip(heat, 0, 1)
    img = add(img, (blur(full, 18) * 0.55 + blur(full, 60) * 0.5)[..., None] * glowc)
    if embers:
        rng = np.random.default_rng(seed + 9)
        s, c = layer()
        ec = ramp(kind, np.array([0.8], np.float32))[0]
        for _ in range(embers):
            ex = rng.uniform(x0, x1)
            bi = int(np.clip(ex - x0, 0, ww - 1))
            ey = base[bi] - rng.uniform(0.3, 2.2) * height
            r = rng.uniform(1.0, 2.6)
            g = cairo.RadialGradient(ex, ey, 0, ex, ey, r * 4)
            g.add_color_stop_rgba(0, 1, 1, 0.9, 0.95)
            g.add_color_stop_rgba(0.3, ec[0], ec[1], ec[2], 0.7)
            g.add_color_stop_rgba(1, ec[0], ec[1], ec[2], 0)
            c.set_source(g)
            c.arc(ex, ey, r * 4, 0, 2 * math.pi)
            c.fill()
        rgb, a = surf_rgba(s)
        img = add(img, rgb)
    return img


def burn_edge(img, w, kind):
    """The char line and flames along a burning window's front (Drip's burn, faked for stills)."""
    burn = w["burn"]
    xs = np.arange(int(w["x0"]), int(w["x1"]))
    fy = burn_front(w, burn, xs.astype(np.float32))
    s, c = layer()
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    glowc = ramp(kind, np.array([0.85], np.float32))[0]
    for lw, col, al in ((26, (0.05, 0.02, 0.01), 0.75), (7, glowc, 0.9), (2.5, (1, 1, 0.9), 0.9)):
        c.new_path()
        c.move_to(xs[0], fy[0])
        for x, y in zip(xs[::6], fy[::6]):
            c.line_to(x, y - (8 if lw > 20 else 0))
        c.set_line_width(lw)
        c.set_source_rgba(col[0], col[1], col[2], al)
        c.stroke()
    rgb, a = surf_rgba(s)
    img = over(img, rgb, a)
    return flames(img, xs[0], xs[-1] + 1, fy, burn.get("height", 220), kind, burn.get("seed", 3) + 20,
                  burn.get("strength", 1.0), burn.get("embers", 60))


# ------------------------------------------------------------------------------------------ characters

def make_clip(ch):
    """A one-frame stand-in clip that carries the character's marks, speech and props for draw_bruddy."""
    return rig.Clip({"name": "still", "duration": 10.0, "keys": [], "props": ch.get("props", []),
                     "marks": ch.get("marks", []), "speech": ch.get("speech", [])})


def char_pose(ch):
    p = {}
    for name in ([ch["base"]] if isinstance(ch.get("base"), str) else ch.get("base", [])):
        p.update(rig.expand(rig.POSES[name]))
    p.update(rig.expand(ch.get("pose", {})))
    full = rig.full_pose(p)
    full["_vel"] = tuple(ch.get("vel", (0.0, 0.0)))
    full["_time"] = ch.get("t", 0.0)
    return full


def draw_character(ctx, ch, dk, scale):
    """THE one place Bruddy is drawn: the rig's own renderer at the frame's scale. Film-only: the head effects
    stream as they do in the 2x review renders (their px/s thresholds are tuned for desktop sizes, so the
    animator's head velocity, in rig units per second, is scaled to what a 2x desktop render would see)."""
    if ch.get("full") is not None:                # a frame of the rig's own pose stream (rig.run)
        p = dict(ch["full"])
        vx, vy = p.get("_vel", (0.0, 0.0))
        p["_vel"] = (vx * 2.0 / scale, vy * 2.0 / scale)
    else:                                         # a still: a pose built from named poses and channels
        p = char_pose(ch)
        vx, vy = p["_vel"]
        p["_vel"] = (vx * 2.0, vy * 2.0)
    clip = make_clip(ch)
    # the palette his head is drawn in: the deck he is in, unless the film maps it (a head keeping its own shape
    # in another deck's colors, see film_palette())
    pal_deck = ch.get("head_deck", {}).get(dk.id, dk.id)
    B = draw.draw_bruddy(ctx, p, pal_deck, ch["x"], ch["y"], scale=scale, facing=ch.get("facing", 1),
                         t=p["_time"], period=4.8, clip=clip, clip_t=ch.get("clip_t", 0.5), bounds=(0, W),
                         head_opts=ch.get("head_opts", dk.head_opts), outfit=ch.get("outfit"))
    return B, p


def film_palette(name, deck_id, **override):
    """Register a film-only head palette `name`: deck_id's palette with some entries replaced (e.g. a rainbow
    long enough for the fire head, which needs five stops). Lives in this process's copy of the rig's palette
    cache only; nothing is written anywhere."""
    p = dict(heads.palette(deck_id))
    p.update(override)
    heads._pal_cache[name] = p
    return name


def head_screen(ch, B, p, scale):
    pf = 1.0 if p.get("facing", 1.0) >= 0 else -1.0
    F = draw.Frame(ch["x"], ch["y"], scale, ch.get("facing", 1), pf, B.pelvis[0])
    hx, hy = F(B.head)
    return hx, hy, B.head_r * scale, F


def head_light(img, chars_drawn, strength=1.0):
    """The light his head throws on everything around him (glass, wallpaper)."""
    for ch, dk, B, p, sc in chars_drawn:
        if ch.get("light", 1.0) <= 0:
            continue
        hx, hy, hr, _ = head_screen(ch, B, p, sc)
        g = dk.glow()
        s, c = layer()
        rg = cairo.RadialGradient(hx, hy + hr * 0.4, hr * 0.3, hx, hy + hr * 0.4, hr * 5.5)
        k = 0.34 * strength * ch.get("light", 1.0)
        rg.add_color_stop_rgba(0, g[0], g[1], g[2], k)
        rg.add_color_stop_rgba(0.4, g[0], g[1], g[2], k * 0.35)
        rg.add_color_stop_rgba(1, g[0], g[1], g[2], 0.0)
        c.set_source(rg)
        c.paint()
        rgb, _ = surf_rgba(s)
        img = add(img, rgb)
    return img


def contact_shadow(img, ch, B, p, sc, ground):
    """Soft shadows under feet that touch a surface (ground = screen y of that surface)."""
    pf = 1.0 if p.get("facing", 1.0) >= 0 else -1.0
    F = draw.Frame(ch["x"], ch["y"], sc, ch.get("facing", 1), pf, B.pelvis[0])
    s, c = layer()
    for side in ("n", "f"):
        ax, ay = F(getattr(B, "ankle_" + side))
        tx, ty = F(getattr(B, "toe_" + side))
        fx, fy = (ax + tx) / 2, max(ay, ty)
        h = ground - fy
        if h > 6 * sc or h < -4 * sc:
            continue
        on = max(0.0, 1.0 - max(0.0, h) / (6 * sc))
        sw = 7.5 * sc
        c.save()
        c.translate(fx, ground + 1)
        c.scale(sw, sw * 0.16)
        rg = cairo.RadialGradient(0, 0, 0, 0, 0, 1)
        rg.add_color_stop_rgba(0, 0.0, 0.0, 0.02, 0.6 * on)
        rg.add_color_stop_rgba(1, 0.0, 0.0, 0.02, 0.0)
        c.set_source(rg)
        c.arc(0, 0, 1, 0, 2 * math.pi)
        c.fill()
        c.restore()
    rgb, a = surf_rgba(s)
    return over(img, rgb, a)


def composite_char(bg, frgb, fa, dk, sc, rim_dir=(-1, -1), rim_k=0.5):
    """Bruddy over the scene, with film polish computed on a crop around him."""
    ys, xs = np.nonzero(fa > 0.004)
    if len(xs) == 0:
        return bg
    pad = int(14 * sc)
    x0, x1 = max(0, xs.min() - pad), min(W, xs.max() + pad)
    y0, y1 = max(0, ys.min() - pad), min(H, ys.max() + pad)
    a = fa[y0:y1, x0:x1]
    c = frgb[y0:y1, x0:x1]
    b = bg[y0:y1, x0:x1]
    edge = np.clip(a - blur(a, sc), 0, 1) * 1.6                # light wrap: the scene bleeds over his edges
    wrap = blur(b, 2 * sc)
    d = max(2, int(round(0.7 * sc)))
    dx, dy = rim_dir
    sh2 = np.roll(np.roll(a, -dy * d, 0), -dx * d, 1)
    rim = np.clip(a - sh2, 0, 1)
    rim = blur(rim, 0.25 * sc) * a
    rim_c = np.array(dk.rim(), np.float32)
    shu = np.roll(a, -d, 0)
    bounce = blur(np.clip(a - shu, 0, 1), 0.3 * sc) * a
    comp = b * (1 - a[..., None]) + c
    comp = comp + wrap * (edge * 0.35)[..., None]
    comp = comp + rim_c * (rim * rim_k)[..., None] + rim_c * (bounce * 0.12)[..., None]
    lum = c.max(axis=2)
    hot = np.clip((lum - 0.6) / 0.4, 0, 1)[..., None] * c
    bl = blur(hot, 1.8 * sc) * 0.42 + blur(hot, 5 * sc) * 0.35
    comp = add(comp, bl)
    out = bg.copy()
    out[y0:y1, x0:x1] = comp
    return out


# ------------------------------------------------------------------------------------------ the frame

_PRISM = {}


def prism():
    if "w" not in _PRISM:
        _PRISM["w"] = PrismWipe(W, H)
    return _PRISM["w"]


def prism_t(q):
    """Seconds into the film's wipe at which its front sits at diagonal coordinate q ((x + y) / (W + H))."""
    pw = prism()
    return float(_front_time_for(q)) * pw.stretch / 1000.0


def _spec_at(colors, x):
    n = len(colors)
    xf = np.clip(x, 0, 1) * (n - 1)
    i = np.minimum(xf.astype(np.int32), n - 2)
    f = (xf - i)[..., None]
    return colors[i] * (1 - f) + colors[i + 1] * f


_TINT = {}


def prism_hold(a, b, env, rainbow):
    """The Prism front of showoff/film/prism_wipe.py, recomposed with every envelope as a parameter, so the front
    can stop, stand as a net, and move on. env: q (the front's diagonal coordinate (x + y) / (W + H)), line (the
    caustic's strength), split (the color split behind the front), ripple + ripple_r0 (the wake and seed rings),
    seed (the corner star), fan (the exit fan), scan (scanlines on the light), t (seconds, for the shimmer along
    the line and the twinkle of the nuclei) and pulse (0..1, a brightening on the beat).
    a = outgoing (down-right of the front), b = incoming (up-left). The terms and constants are the real wipe's
    (read from its PrismWipe grids); what is new: a hold-time shimmer traveling along the line, twinkling nuclei,
    the beat pulse, and every envelope driven from outside instead of from one formation clock."""
    pw = prism()
    k = pw.k
    colors = np.asarray(rainbow, np.float32)
    front = np.float64(env["q"])                  # float64, as in the real wipe (float32 overflows exp() below)
    db = (front - pw.q) * pw.wh
    dbp = np.maximum(db, 0)
    formed = smoothstep(-1.5, 1.5, db)[..., None]
    split = (np.exp(-dbp / (26 * k)) * (db > 0))[..., None] * 0.85 * env.get("split", 1.0)
    d = int(round(2.2 * k))
    fringe = np.stack([np.roll(b[..., 0], (d, d), (0, 1)), b[..., 1], np.roll(b[..., 2], (-d, -d), (0, 1))], -1)
    new = b * (1 - split) + fringe * split
    rip = env.get("ripple", 0.0)
    if rip > 0:
        wake = 0.30 * rip * np.exp(-dbp / (38 * k)) * smoothstep(0, 4 * k, db) * np.sin(dbp * 2 * np.pi / (11 * k))
        rr = pw.seed_r - env.get("ripple_r0", max(front, 0.0) * pw.wh * 0.62)
        rings = 0.39 * rip * np.exp(-np.abs(rr) / (14 * k)) * np.sin(rr * 0.36 / k) * (db > 0)
        rp = (wake + rings)[..., None]
        new = new + 0.30 * rp * np.maximum(rp, 0) - 0.03 * np.maximum(-rp, 0)
    out = a * (1 - formed) + new * formed
    scan_mod = (1 + (pw.scanline - 1) * 0.5 * env.get("scan", 0.0))[..., None]
    add_ = np.zeros_like(out)
    amp = float(smoothstep(-0.04, 0.0, front) * (1 - smoothstep(0.90, 1.06, front))) * env.get("line", 1.0)
    if amp > 0:
        t = env.get("t", 0.0)
        line = np.stack([np.exp(-np.abs(db - 1.8 * k) / (2 * k)), np.exp(-np.abs(db) / (2 * k)),
                         np.exp(-np.abs(db + 1.8 * k) / (2 * k))], axis=-1)
        ck = colors.tobytes()
        if ck not in _TINT:                       # per-pixel constants of the line, cached per rainbow
            _TINT.clear()
            _TINT[ck] = (_spec_at(colors, pw.q).astype(np.float32),
                         ((pw.x - pw.y) * 0.70710678 / 640.0).astype(np.float32),
                         (pw.x * 0.37 + pw.y * 0.71).astype(np.float32))
        tint, along, twk = _TINT[ck]
        g = line[..., 1:2]
        line = line * 0.45 + (g * 0.4 + g * tint * 1.3 * 0.6) * 0.55
        shim = (0.82 + 0.18 * np.sin(2 * np.pi * (along - t / 2.4)))[..., None]
        pulse = 1.0 + 0.45 * env.get("pulse", 0.0)
        halo = np.exp(-np.abs(db) / (22 * k))[..., None] * tint * 0.30
        add_ += (line * 1.05 * shim * pulse + halo * pulse) * amp * scan_mod
        tw = 0.55 + 0.45 * np.sin(twk + t * 5.0)
        ahead = pw.nuclei * tw * np.exp(np.minimum(db, 0.0) / (5 * k)) * (db <= 0) * smoothstep(-14 * k, -2 * k, db)
        add_ += ahead[..., None] * amp * 1.4
    e = env.get("seed", 0.0)
    if e > 0.004:
        ks = k * 1.6
        rad_ = (1.8 + 3.6 * e) * ks
        core = smoothstep(rad_ + 1.5, rad_ - 1.5, pw.seed_r) * float(smoothstep(0, 0.25, e))
        halo = np.exp(-pw.seed_r / ((5 + 17 * e) * ks)) * 0.85 * e
        rays = (np.exp(-np.abs(pw.seed_across) / (0.9 * ks)) * np.exp(-np.abs(pw.seed_along) / ((10 + 34 * e) * ks)) * 0.9
                + np.exp(-np.abs(pw.seed_along) / (0.9 * ks)) * np.exp(-np.abs(pw.seed_across) / ((6 + 16 * e) * ks)) * 0.40) * e
        add_ += ((core * 1.4 * e + halo + rays)[..., None] * np.array([0.96, 0.98, 1.0], np.float32)) * scan_mod
    fan = env.get("fan", 0.0)
    if fan > 0.004:
        u = pw.exit_ang / 0.62
        blades = 0.55 + 0.45 * np.cos(u * 9.0) ** 2
        body = np.exp(-(u * 1.25) ** 4) * np.exp(-pw.exit_r / (0.42 * pw.wh)) * blades
        add_ += body[..., None] * _spec_at(colors, u * 0.5 + 0.5) * fan * 0.55
    return np.clip(out + add_, 0.0, 1.0)


def wipe_env(c):
    """The real wipe's envelopes at formation-clock ms c (prism_wipe.py's Cruise profile), for driving
    prism_hold() like the real thing while the front moves."""
    import importlib  # noqa: F401  (the constants are the module's; see setup())
    m = _PWM
    e = float(1 - (1 - c / m.SEED_END) ** 2) if c < m.SEED_END else float(np.exp(-(c - m.SEED_END) / m.SEED_TAU))
    fan = 0.0
    if m.FAN_START <= c < m.FAN_END:
        fan = float(smoothstep(m.FAN_START, m.FAN_PEAK, c)) if c < m.FAN_PEAK else float(np.exp(-(c - m.FAN_PEAK) / m.FAN_TAU))
    rip = float(3.0 * (1 - smoothstep(300, 900, c)) * smoothstep(m.FRONT_START, m.FRONT_START + 40, c))
    return {"q": float(m.front_at(c)), "seed": e, "fan": fan, "ripple": rip, "scan": float(1 - smoothstep(0, 750, c))}


def env_pass(scene, deck_id):
    dk = deck(deck_id)
    wp = scene.get("wall", {})
    dk._cur = (wp.get("zoom", 1.0), wp.get("fx", 0.5), wp.get("fy", 0.5), wp.get("dof", 4.0), wp.get("haze", 0.18))
    bg, _ = dk.backdrop(*dk._cur)
    img = bg.copy()
    t = scene.get("t", 0.0)
    u = scene.get("u", 5.0)
    for fn in scene.get("under", []):           # film fakery behind the windows (deck-aware callables)
        img = fn(img, dk, scene)
    if scene.get("under"):                     # something painted under the windows: no cache
        img = _paint_windows_full(img, dk, scene.get("windows", []), t, u) if scene.get("windows") else img
    else:
        img = paint_windows(img, dk, scene.get("windows", []), t, u)
    for w in scene.get("windows", []):
        if w.get("burn"):
            img = burn_edge(img, w, w["burn"].get("fire", dk.drip.get("fire", "inferno")))
    for fn in scene.get("world_fx", []):        # world objects: drawn in each deck, so a wipe splits them
        img = fn(img, dk, scene)
    world = [ch for ch in scene.get("chars", []) if ch.get("deck", "world") == "world"
             and dk.id in ch.get("passes", (dk.id,))]     # a Bruddy wholly on one side is drawn in that deck only
    img = place_chars(img, scene, world, dk)
    return img


def place_chars(img, scene, chars, world_deck):
    drawn = []
    for ch in chars:
        dk = world_deck if ch.get("deck", "world") == "world" else deck(ch["deck"])
        sc = ch.get("s", scene.get("u", 5.0))
        s, c = layer()
        B, p = draw_character(c, ch, dk, sc)
        drawn.append((ch, dk, B, p, sc, s))
    img = head_light(img, [(ch, dk, B, p, sc) for ch, dk, B, p, sc, _ in drawn], scene.get("light", 1.0))
    for ch, dk, B, p, sc, s in drawn:
        if ch.get("ground") is not None:
            img = contact_shadow(img, ch, B, p, sc, ch["ground"])
        frgb, fa = surf_rgba(s)
        if ch.get("clip"):                         # e.g. a reflection that exists only inside a window's glass
            x0, y0, x1, y1 = (int(v) for v in ch["clip"])
            m = np.zeros((H, W), np.float32)
            m[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 1.0
            m = blur(m, 2)
            frgb, fa = frgb * m[..., None], fa * m
        if ch.get("alpha", 1.0) < 1.0:
            frgb, fa = frgb * ch["alpha"], fa * ch["alpha"]
        img = composite_char(img, frgb, fa, dk, sc, ch.get("rim_dir", (-1, -1)), ch.get("rim", 0.5))
    return img


_VIG = {}


def grade(img, seed=0, vignette=0.34):
    if vignette not in _VIG:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        r = np.sqrt(((xx - 960) / 960) ** 2 + ((yy - 560) / 640) ** 2)
        _VIG[vignette] = (1 - vignette * np.clip(r - 0.45, 0, 1) ** 1.6)[..., None].astype(np.float32)
    img = img * _VIG[vignette]
    rng = np.random.default_rng(1000 + seed)
    g = rng.standard_normal((H // 2, W // 2)).astype(np.float32)
    g = np.repeat(np.repeat(g, 2, 0), 2, 1)
    return img + (g * (2.2 / 255))[..., None]


def render(scene):
    """scene: {deck, [split: {deck, q}], wall, windows, chars, under, world_fx, top_fx, u, t, seed} -> uint8 HxWx3.
    With split, `deck` is the incoming deck (up and left of the Prism front) and split.deck the outgoing one."""
    a = env_pass(scene, scene["deck"])
    sp = scene.get("split")
    fr_ = scene.get("front")
    if fr_:                                       # the film's own front, every envelope a parameter (hold mode)
        b = env_pass(scene, fr_["deck"])
        img = prism_hold(b, a, fr_, deck(scene["deck"]).rainbow)
    elif sp:
        b = env_pass(scene, sp["deck"])
        img = prism().frame(b, a, prism_t(sp["q"]), deck(scene["deck"]).rainbow)
    else:
        img = a
    own = [ch for ch in scene.get("chars", []) if ch.get("deck", "world") != "world"]
    img = place_chars(img, scene, own, None)
    for fn in scene.get("top_fx", []):
        img = fn(img, scene)
    if scene.get("crop"):                         # a storyboard push-in: (center x, center y, zoom)
        cx, cy, z = scene["crop"]
        w, h = W / z, H / z
        x0, y0 = min(max(0, cx - w / 2), W - w), min(max(0, cy - h / 2), H - h)
        im = Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8))
        im = im.resize((W, H), Image.LANCZOS, box=(x0, y0, x0 + w, y0 + h))
        img = np.asarray(im, np.float32) / 255
    img = grade(img, scene.get("seed", 0), scene.get("vignette", 0.34))
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


# ------------------------------------------------------------------------------------------ boards

def font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def strip(frames, captions, kickers, title, sub, path, tile_w=None):
    """A storyboard strip: frames in a row, a kicker (bar and beat) and a one-line caption under each."""
    n = len(frames)
    tw = tile_w or (600 if n <= 6 else 480)
    th = int(tw * 9 / 16)
    gap, side, top, capt = 14, 28, 104, 92
    sheet = Image.new("RGB", (side * 2 + n * tw + (n - 1) * gap, top + th + capt), (9, 9, 14))
    d = ImageDraw.Draw(sheet)
    d.text((side, 20), title, font=font(FONT_UI, 34), fill=(238, 240, 248))
    d.text((side, 64), sub, font=font(FONT_UI, 19), fill=(150, 156, 178))
    fk, fc = font(FONT_KICK, 15), font(FONT_UI, 17)
    for k, (im, cap, kick) in enumerate(zip(frames, captions, kickers)):
        x = side + k * (tw + gap)
        sheet.paste(Image.fromarray(im).resize((tw, th), Image.LANCZOS), (x, top))
        d.text((x, top + th + 10), kick.upper(), font=fk, fill=(120, 214, 255))
        words, line, lines = cap.split(), "", []
        for wd in words:
            test = (line + " " + wd).strip()
            if d.textlength(test, font=fc) > tw - 4 and line:
                lines.append(line)
                line = wd
            else:
                line = test
        lines.append(line)
        for j, ln in enumerate(lines[:3]):
            d.text((x, top + th + 32 + j * 21), ln, font=fc, fill=(222, 225, 236))
    sheet.save(path, optimize=True)
