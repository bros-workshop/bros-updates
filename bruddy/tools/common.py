"""Shared helpers for the review tools: backgrounds, window edges, labels."""
from __future__ import annotations

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPO = os.path.dirname(ROOT)
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "heads"))

import cairo  # noqa: E402
from PIL import Image  # noqa: E402

import draw  # noqa: E402
import heads  # noqa: E402
import rig  # noqa: E402

DECK_ORDER = ["golden-era", "hellfire", "hyperborea", "hackerman", "vaporwave", "business", "zalgo"]
SHOTS = os.path.join(ROOT, "shots")
FONT = "Inter"

_wall_cache: dict = {}


def wallpaper(deck, w, h, where=(0.5, 0.5), zoom=1.0):
    """Crop of the deck wallpaper scaled so the crop feels like a 1080p desktop area."""
    key = (deck, w, h, where, zoom)
    if key in _wall_cache:
        return _wall_cache[key].copy()
    p = os.path.join(REPO, "longboard", "decks", deck, "wallpaper.jpg")
    im = Image.open(p).convert("RGB")
    # treat the 4K wallpaper as a 1920-wide desktop: 2x down, then crop
    k = 1920 / im.width * zoom
    im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
    cx, cy = int(where[0] * im.width), int(where[1] * im.height)
    x0 = max(0, min(im.width - w, cx - w // 2))
    y0 = max(0, min(im.height - h, cy - h // 2))
    out = im.crop((x0, y0, x0 + w, y0 + h)).convert("RGBA")
    _wall_cache[key] = out
    return out.copy()


def window_edge(ctx, deck, x, y, w, h, light=False, scale=1.0):
    """A window whose top edge is at y (Bruddy's ledge)."""
    pal = heads.palette(deck)
    rad = 10 * scale
    def path():
        ctx.new_path()
        ctx.move_to(x, y + h)
        ctx.line_to(x, y + rad)
        ctx.arc(x + rad, y + rad, rad, math.pi, 1.5 * math.pi)
        ctx.line_to(x + w - rad, y)
        ctx.arc(x + w - rad, y + rad, rad, 1.5 * math.pi, 2 * math.pi)
        ctx.line_to(x + w, y + h)
    if light:
        path()
        ctx.set_source_rgba(*draw.hexrgb("#f4f5f7"))
        ctx.fill()
        path()
        ctx.set_source_rgba(*draw.hexrgb("#c9ccd3"))
        ctx.set_line_width(1.5 * scale)
        ctx.stroke()
        # title bar hint
        ctx.rectangle(x + 1, y + 1, w - 2, 26 * scale)
        ctx.set_source_rgba(*draw.hexrgb("#e6e8ec"))
        ctx.fill()
        for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
            ctx.arc(x + w - 18 * scale - i * 16 * scale, y + 14 * scale, 4.5 * scale, 0, 2 * math.pi)
            ctx.set_source_rgba(*draw.hexrgb("#b8bcc6"))
            ctx.fill()
        for k in range(3):
            ctx.rectangle(x + 16 * scale, y + 44 * scale + k * 16 * scale, (w - 32 * scale) * (0.8 - 0.2 * k), 6 * scale)
        ctx.set_source_rgba(*draw.hexrgb("#d5d8de"))
        ctx.fill()
    else:
        path()
        bg = draw.hexrgb(pal["surface"])
        ctx.set_source_rgba(bg[0], bg[1], bg[2], 0.86)
        ctx.fill()
        rb = pal.get("rainbow", [pal["accent"]])
        g = cairo.LinearGradient(x, y, x + w, y)
        for i, c in enumerate(rb):
            cc = draw.hexrgb(c)
            g.add_color_stop_rgba(i / max(1, len(rb) - 1), cc[0], cc[1], cc[2], 1)
        # glow under the edge
        for k, a in ((6, 0.10), (3, 0.18)):
            path()
            ctx.set_source(g)
            ctx.set_line_width((2 + k) * scale)
            ctx.push_group()
            ctx.stroke()
            pat = ctx.pop_group()
            ctx.set_source(pat)
            ctx.paint_with_alpha(a)
        path()
        ctx.set_source(g)
        ctx.set_line_width(2 * scale)
        ctx.stroke()
        for k in range(3):
            ctx.rectangle(x + 16 * scale, y + 22 * scale + k * 16 * scale, (w - 32 * scale) * (0.7 - 0.15 * k), 6 * scale)
        fg = draw.hexrgb(pal["muted"])
        ctx.set_source_rgba(fg[0], fg[1], fg[2], 0.35)
        ctx.fill()


def floor_line(ctx, deck, x0, x1, y, scale=1.0):
    pal = heads.palette(deck)
    c = draw.hexrgb(pal["muted"])
    ctx.move_to(x0, y + 0.5)
    ctx.line_to(x1, y + 0.5)
    ctx.set_source_rgba(c[0], c[1], c[2], 0.35)
    ctx.set_line_width(1)
    ctx.stroke()


def label(ctx, text, x, y, size=13, color=(0.91, 0.93, 0.96, 1), weight=cairo.FONT_WEIGHT_NORMAL, align="left"):
    ctx.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, weight)
    ctx.set_font_size(size)
    ext = ctx.text_extents(text)
    if align == "center":
        x -= ext.x_advance / 2
    elif align == "right":
        x -= ext.x_advance
    ctx.move_to(x, y)
    ctx.set_source_rgba(*color)
    ctx.show_text(text)


def ctx_on(img):
    s = draw.pil_to_surface(img)
    return s, cairo.Context(s)


def pose_at(clip_name, t, seconds=None):
    clip = rig.Clip.load(clip_name)
    pose = None
    an = rig.Animator(clip, secondary=1.0)
    dt = 1 / 60
    n = int(t / dt)
    for _ in range(max(1, n)):
        pose = an.step(dt)
    return pose, clip
