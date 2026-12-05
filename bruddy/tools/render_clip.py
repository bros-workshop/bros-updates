#!/usr/bin/env python3
"""Render a clip for review: 30 fps webp + mp4, 12 fps webp + mp4, contact sheets.

usage: render_clip.py CLIP [--deck hellfire] [--scale 2] [--out DIR] [--secondary 1.0]
                            [--every 1] [--sheet-range T0 T1] [--stretch beat=factor ...]

The clip's "view" describes the stage: size, anchor, and "set" pieces:
  {"kind": "window"|"bubble"|"composer"|"floor", "x0", "x1", "y", "light": false,
   "env": true  (moves with env_ledge_x / env_ledge_y: the perch the engine drives),
   "appear": [t0, t1]  (scales in, like a new window opening)}
"""
from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa: E402,F401,F403
import common  # noqa: E402


def stage_bg(clip, deck, scale, cache={}):
    v = clip.data.get("view", {})
    W, Hh = int(v.get("w", 200) * scale), int(v.get("h", 160) * scale)
    ax, ay = v.get("anchor", [100, 40])
    key = (deck, W, Hh, tuple(v.get("wall", (0.5, 0.5))), scale)
    if key not in cache:
        cache[key] = common.wallpaper(deck, W, Hh, tuple(v.get("wall", (0.5, 0.5))), zoom=scale)
    return cache[key].copy(), W, Hh, ax * scale, Hh - ay * scale


def _rrect(ctx, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    ctx.close_path()


def paint_set(ctx, clip, deck, W, Hh, ox, oy, scale, cam_x, pose, t):
    v = clip.data.get("view", {})
    pal = heads.palette(deck)
    acc = draw.hexrgb(pal["accent"])
    acc2 = draw.hexrgb(pal["accent2"])
    for piece in v.get("set", []):
        kind = piece.get("kind", "window")
        dx = dy = 0.0
        if piece.get("env"):
            dx, dy = pose.get("env_ledge_x", 0.0), pose.get("env_ledge_y", 0.0)
        k = 1.0
        if "appear" in piece:
            t0, t1 = piece["appear"]
            u = min(1.0, max(0.0, (t - t0) / max(1e-6, t1 - t0)))
            if u <= 0:
                continue
            k = 1 + (u - 1) ** 2 * (2.4 * (u - 1) + 1.4) if u < 1 else 1.0  # back-ease pop
        kx = rig.body_k()[0] if kind != "floor" else 1.0   # stand-ins sit where the engine would aim him
        x0 = ox + (piece["x0"] * kx + dx - cam_x) * scale
        x1 = ox + (piece["x1"] * kx + dx - cam_x) * scale
        y = oy - (piece["y"] + dy) * scale
        if kind == "floor":
            c = draw.hexrgb(pal["muted"])
            ctx.rectangle(0, y, W, Hh - y)
            ctx.set_source_rgba(0, 0, 0, 0.35)
            ctx.fill()
            ctx.move_to(0, y + 0.5)
            ctx.line_to(W, y + 0.5)
            ctx.set_source_rgba(c[0], c[1], c[2], 0.55)
            ctx.set_line_width(max(1.0, scale * 0.6))
            ctx.stroke()
            travel = clip.travel[0] * rig.body_k()[0] if clip.loop else 0.0
            step = travel / 2 if travel else 12
            k0 = math.floor((cam_x - ox / scale) / step) - 1
            for i in range(k0, k0 + int(W / scale / step) + 3):
                xx = ox + (i * step - cam_x) * scale
                ctx.move_to(xx, y + 2 * scale)
                ctx.line_to(xx, y + 5 * scale)
            ctx.set_source_rgba(c[0], c[1], c[2], 0.45)
            ctx.stroke()
        elif kind == "window":
            h = piece.get("h", 400) * scale
            cx, cy = (x0 + x1) / 2, y + h / 2
            ctx.save()
            ctx.translate(cx, y + 14 * scale)
            ctx.scale(k, k)
            ctx.translate(-cx, -(y + 14 * scale))
            common.window_edge(ctx, deck, x0, y, x1 - x0, h, light=piece.get("light", False), scale=scale * 0.75)
            ctx.restore()
        elif kind in ("bubble", "composer"):
            h = piece.get("h", 22 if kind == "bubble" else 18) * scale
            r = 7 * scale
            _rrect(ctx, x0, y, x1 - x0, h, r)
            if kind == "bubble":
                ctx.move_to(x0 + 6 * scale, y + h - 1)
                ctx.line_to(x0 - 2 * scale, y + h + 6 * scale)
                ctx.line_to(x0 + 14 * scale, y + h - 1)
            ctx.set_source_rgba(acc2[0] * 0.35 + 0.05, acc2[1] * 0.25 + 0.04, acc2[2] * 0.45 + 0.1, 0.92)
            ctx.fill_preserve()
            ctx.set_source_rgba(acc[0], acc[1], acc[2], 0.95)
            ctx.set_line_width(max(1.0, 1.2 * scale))
            ctx.stroke()
            if kind == "bubble":
                for i, f in enumerate((0.85, 0.7, 0.45)):
                    ctx.rectangle(x0 + 8 * scale, y + (5 + i * 5) * scale, (x1 - x0 - 16 * scale) * f, 2 * scale)
                ctx.set_source_rgba(1, 1, 1, 0.35)
                ctx.fill()


def render(clip, deck="hellfire", scale=2.0, fps=30, secondary=1.0, bp=None, outfit=None):
    if isinstance(clip, str):
        clip = rig.Clip.load(clip)
    frames = []
    trail = []
    v = clip.data.get("view", {})
    follow = v.get("follow", False)
    facing = v.get("facing", 1)
    period = clip.duration if clip.loop else 4.8
    for f, pose, an in rig.run(clip, fps=fps, secondary=secondary):
        t = f / fps
        img, W, Hh, ox, oy = stage_bg(clip, deck, scale)
        s, ctx = common.ctx_on(img)
        cam_x = clip.travel[0] * rig.body_k()[0] * (t / clip.duration) if (follow and clip.loop) else 0.0
        paint_set(ctx, clip, deck, W, Hh, ox, oy, scale, cam_x, pose, an.t if clip.loop else t)
        B = rig.solve(pose)
        hx, hy = ox + facing * B.head[0] * scale, oy - B.head[1] * scale
        if B.sprout < 0.35:
            trail.append((hx, hy, B.head_r * scale))
            trail = trail[-6:]
        elif trail:
            trail = trail[1:]
        draw.draw_bruddy(ctx, pose, deck, ox, oy, scale=scale, facing=facing,
                         t=an.time if not clip.loop else (f / fps), period=period, clip=clip,
                         clip_t=an.t, trail=list(trail[:-1]) if trail else None, bounds=(0, W),
                         head_opts=v.get("head_opts"), outfit=outfit)
        frames.append(draw.surface_to_pil(s).convert("RGB"))
    return clip, frames


def encode(frames, fps, path_webp=None, path_mp4=None, loop=True):
    tmp = tempfile.mkdtemp(prefix="bruddy-enc-", dir=os.environ.get("BRUDDY_SCRATCH"))
    try:
        for i, im in enumerate(frames):
            im.save(os.path.join(tmp, "f%04d.png" % i))
        src = ["-framerate", str(fps), "-i", os.path.join(tmp, "f%04d.png")]
        if path_webp:
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *src, "-c:v", "libwebp_anim", "-lossless", "0",
                            "-quality", "72", "-loop", "0", path_webp], check=True)
        if path_mp4:
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *src, "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-r", str(fps),
                            "-movflags", "+faststart", path_mp4], check=True)
    finally:
        shutil.rmtree(tmp)


def contact(frames, every, cols, title, path, fps, beats=None, t_range=None):
    idx = [i for i in range(0, len(frames), every)
           if t_range is None or (t_range[0] <= i / fps <= t_range[1])]
    w, h = frames[0].size
    rows = math.ceil(len(idx) / cols)
    pad = 16
    sheet = Image.new("RGBA", (cols * w, rows * (h + pad) + 34), (10, 9, 16, 255))
    for k, i in enumerate(idx):
        sheet.paste(frames[i], ((k % cols) * w, 34 + (k // cols) * (h + pad)))
    s, ctx = common.ctx_on(sheet)
    common.label(ctx, title, 10, 22, 14, weight=cairo.FONT_WEIGHT_BOLD)
    for k, i in enumerate(idx):
        t = i / fps
        b = ""
        for bt in (beats or []):
            if bt["t0"] <= t < bt["t1"]:
                b = bt["name"]
        common.label(ctx, "f%d %.2fs %s" % (i, t, b), (k % cols) * w + 4, 34 + (k // cols) * (h + pad) + h + 12, 9,
                     color=(0.6, 0.65, 0.75, 1))
    img = draw.surface_to_pil(s).convert("RGB")
    if path.endswith(".webp"):
        img.save(path, quality=82, method=6)
    else:
        img.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip")
    ap.add_argument("--deck", default=None)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--secondary", type=float, default=1.0)
    ap.add_argument("--out", default=common.SHOTS)
    ap.add_argument("--tag", default="")
    ap.add_argument("--every", type=int, default=1, help="contact sheet: every Nth frame (1 = every frame)")
    ap.add_argument("--stretch", nargs="*", default=[])
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--chubby", type=float, default=None)
    ap.add_argument("--outfit", default=None, help="hoodie | scarf | headset (drip demo)")
    args = ap.parse_args()
    rig.set_body(args.chubby)
    name = os.path.basename(args.clip).replace(".json", "")
    clip = rig.Clip.load(args.clip)
    if args.stretch:
        clip = clip.stretched({k: float(v) for k, v in (s.split("=") for s in args.stretch)})
    deck = args.deck or clip.data.get("view", {}).get("deck", "hellfire")
    base = os.path.join(args.out, name + args.tag)
    of = {"kind": args.outfit, "hood": "down", "trim": [(0.0, 0.91, 1.0, 1), (1.0, 0.17, 0.84, 1)]} if args.outfit else None
    _, f30 = render(clip, deck, args.scale, 30, args.secondary, outfit=of)
    _, f12 = render(clip, deck, args.scale, 12, args.secondary, outfit=of)
    if not args.no_video:
        encode(f30, 30, None, base + ".mp4", loop=clip.loop)  # 30 fps: mp4 only (size)
        encode(f12, 12, base + "-12fps.webp", base + "-12fps.mp4", loop=clip.loop)
    # contact sheets at true size: every frame at 30 fps and every frame at 12 fps
    _, s30 = render(clip, deck, 1.0, 30, args.secondary, outfit=of)
    _, s12 = render(clip, deck, 1.0, 12, args.secondary, outfit=of)
    cols = max(6, min(16, int(1800 / s30[0].width)))
    contact(s30, args.every, cols, "%s  ·  %s  ·  1x  ·  every frame at 30 fps  ·  %.2fs %s" % (
        name, deck, clip.duration, "loop" if clip.loop else "one-shot"), base + "-sheet30.webp", 30, clip.beats)
    contact(s12, 1, cols, "%s  ·  %s  ·  1x  ·  every frame at 12 fps" % (name, deck), base + "-sheet12.webp", 12,
            clip.beats)
    print(base, len(f30), "frames")


if __name__ == "__main__":
    main()
