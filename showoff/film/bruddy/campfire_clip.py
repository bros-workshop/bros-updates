#!/usr/bin/env python3
"""Campfire: on the Hellfire desk the terminal window burns away in green hellfire (Drip's real burn) and comes
back through a ring of sparks (Drip's portal). Bruddy is sitting on that window, reading. When it catches he
looks at the fire for a beat, and then a marshmallow on a long stick is simply in his hand. He toasts it in the
burning window. The window is gone; he is sitting on nothing; he notices, and does not fall. The window comes back
under him. First bite. Perfect.

An OVERLAY for the live desk, like the roulette: Bruddy, the book, the stick and the marshmallow, his shadow and
his light, on transparency (premultiplied RGBA), 1920x1080, 60 fps. The burn and the portal are the show's own;
their times are parameters (beats from the overlay's first frame):

usage: nice -n 10 python3 -I -B campfire_clip.py OUTDIR [--burn 8] [--burn-len 3.6] [--portal 14] [--portal-len 1.7]
                                                        [--frames 0,300]

Defaults: the overlay starts on the Hellfire section's fifth bar (show bar 23); the burn starts on the seventh
bar's first beat (beat 8) and lasts 1.8 s (3.6 beats); the portal starts on beat 3 of the eighth bar (beat 14)
and lasts 0.85 s (1.7 beats). Five bars: 600 frames.

Where he sits: on the terminal window's bottom edge (logical y 516), near its right end (logical x 1080), his
legs dangling into the open strip below, so he never covers the top of the terminal where its text is. The
burning window is above and around him; he holds the marshmallow up into it.

  OUTDIR/bruddy-campfire.mov            qtrle (argb, premultiplied), the overlay
  OUTDIR/bruddy-campfire-preview.mp4    over a plain stand-in Hellfire desk with a stand-in burn (h264)
  campfire.json (next to this file)     the timing it was rendered with
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stage as S  # noqa: E402
import anim as A  # noqa: E402

DECK = "hellfire"
SHOW_BAR0 = 23
BARS = 5
NB = BARS * 4
NF = NB * A.FPB
U = 1.5                                   # logical px -> film px
WIN = (524 * U, 1216 * U, 76 * U, 516 * U)   # the terminal: x0, x1, y0, y1
LEDGE = WIN[3]                            # he sits on its bottom edge
X = 1080 * U                              # where he sits
SC = 2.6
T = {"burn": 8.0, "burn_len": 3.6, "portal": 14.0, "portal_len": 1.7}


# ------------------------------------------------------------------------------------------ poses

def sit(act, **ch):
    s0 = {k: v for k, v in S.rig.Clip.load("sit_idle").sample(1.0).items() if not k.startswith("_") and k != "facing"}
    s0.update(dict(ik_foot_n_w=0.0, ik_foot_f_w=0.0, ik_hand_n_w=0.0, ik_hand_f_w=0.0, turn=0.55))
    s0.update(ch)
    p = act.full(base=[], **s0)
    act.place(p, X, LEDGE - 2.8 * SC)
    p["root_y"] = s0["root_y"]
    return p


def reading(act, **ch):
    sets = dict(eyes="half", gaze_x=0.6, gaze_y=-0.7, head=18, neck=6, spine=4)
    sets.update(ch)
    p = sit(act, **sets)
    act.reach(p, "n", X - 58, LEDGE - 62)
    act.reach(p, "f", X - 44, LEDGE - 66)
    return p


def toasting(act, up=1.0, **ch):
    sets = dict(eyes="focus", gaze_x=0.6, gaze_y=0.7, head=-10, neck=-4, spine=-6)
    sets.update(ch)
    p = sit(act, **sets)
    act.reach(p, "n", X - 70, LEDGE - 120 * up)
    act.reach(p, "f", X + 10, LEDGE - 8)          # leaning on his far hand
    return p


def build():
    act = A.Actor("campfire", X, LEDGE, SC, facing=-1, seed=31)
    act.ground = None
    k = A.Actor.key
    b0, bl, p0, pl = T["burn"], T["burn_len"], T["portal"], T["portal_len"]
    gone = b0 + bl
    # reading (the Hellfire section's quiet bars)
    k(act, 0.0, reading(act))
    k(act, 3.8, reading(act))
    k(act, 4.0, reading(act, head=22))                 # turns a page
    k(act, 4.3, reading(act))
    k(act, b0 - 0.1, reading(act))
    # it catches: he looks up at it. A beat.
    k(act, b0 + 0.35, reading(act, eyes="open", gaze_x=0.3, gaze_y=1.0, head=-20, neck=-8))
    k(act, b0 + 1.0, reading(act, eyes="flat", gaze_x=0.3, gaze_y=1.0, head=-20, neck=-8))
    # the stick is simply in his hand; he holds it up into the fire
    k(act, b0 + 1.25, toasting(act, up=0.7, eyes="open"))
    k(act, b0 + 1.6, toasting(act, eyes="focus"))
    k(act, b0 + 2.6, toasting(act, eyes="closed", mouth="smile", head=-6))
    k(act, gone - 0.1, toasting(act, eyes="closed", mouth="smile", head=-6))
    # his ledge is gone: he notices. He does not fall.
    k(act, gone + 0.4, toasting(act, up=0.9, eyes="open", gaze_x=0.2, gaze_y=-1.0, head=24, neck=10))
    k(act, gone + 1.4, toasting(act, up=0.9, eyes="flat", gaze_x=0.2, gaze_y=-1.0, head=24, neck=10))
    k(act, gone + 1.8, toasting(act, up=0.6, eyes="half", gaze_x=0.6, gaze_y=0.0, head=0))
    # the window comes back under him; first bite
    k(act, p0 + pl, toasting(act, up=0.6, eyes="half", gaze_x=0.6, gaze_y=0.0, head=0))
    bite = p0 + pl + 0.3
    k(act, bite - 0.25, toasting(act, up=0.95, eyes="open", gaze_x=0.4, gaze_y=0.4, head=-4))
    k(act, bite, toasting(act, up=1.05, eyes="closed", mouth="o", gaze_x=0.4, gaze_y=0.4, head=6))
    k(act, bite + 0.5, toasting(act, up=0.8, eyes="happy", mouth="smile", head=0))
    k(act, bite + 1.5, toasting(act, up=0.8, eyes="happy", mouth="smile", head=14))
    k(act, bite + 1.9, toasting(act, up=0.8, eyes="happy", mouth="smile", head=0))
    k(act, NB, toasting(act, up=0.8, eyes="closed", mouth="smile", head=0))
    for bb in (2.3, 6.1, b0 + 3.0, NB - 2.2):
        act.blink(bb)
    act.mark(b0 + 0.4, "ticks", 0.6, at="head", dx=0.8, dy=0.8)
    act.mark(gone + 0.5, "dots", 1.4, at="head", dx=-0.3, dy=1.3)
    act.mark(b0 + 2.7, "note", 1.2, at="head", dx=-1.0, dy=0.9)
    act.run(NB)
    return act


# ------------------------------------------------------------------------------------------ props and layers

def phase(beat):
    b0, bl, p0, pl = T["burn"], T["burn_len"], T["portal"], T["portal_len"]
    return {"book": beat < b0 + 1.15, "stick": beat >= b0 + 1.2, "ledge": beat < b0 + bl or beat >= p0 + pl * 0.6,
            "toast": min(1.0, max(0.0, (beat - (b0 + 1.4)) / (bl - 1.4))),
            "bitten": beat >= p0 + pl + 0.3, "fire": b0 <= beat < b0 + bl}


def stick_layer(ctx, act, f, toast, bitten, pop):
    """The skewer from his near hand up into the fire, a marshmallow on the end."""
    p = act.poses[f]
    hx, hy = act.bone(p, "hand_n")
    ex, ey = act.bone(p, "elbow_n")
    a = math.atan2(hy - ey, hx - ex)
    a = a * 0.4 + math.radians(-140) * 0.6           # mostly up and forward (he faces left)
    L = 150 * pop
    tx, ty = hx + math.cos(a) * L, hy + math.sin(a) * L
    ctx.set_line_cap(S.cairo.LINE_CAP_ROUND)
    for lw, col in ((6, (0.04, 0.03, 0.05)), (3, (0.62, 0.44, 0.28))):
        ctx.move_to(hx, hy)
        ctx.line_to(tx, ty)
        ctx.set_line_width(lw)
        ctx.set_source_rgba(*col, 1)
        ctx.stroke()
    mx, my = hx + math.cos(a) * (L - 14), hy + math.sin(a) * (L - 14)
    ctx.save()
    ctx.translate(mx, my)
    ctx.rotate(a)
    ctx.scale(pop, pop)
    w, h = 40, 30
    S.rrect(ctx, -w / 2, -h / 2, w, h, 10)
    ctx.set_source_rgba(0.04, 0.03, 0.05, 1)
    ctx.set_line_width(4)
    ctx.stroke_preserve()
    raw, gold, burnt = (0.98, 0.96, 0.92), (0.93, 0.66, 0.3), (0.42, 0.22, 0.1)
    col = [raw[i] + (gold[i] - raw[i]) * toast for i in range(3)]
    g = S.cairo.LinearGradient(0, -h / 2, 0, h / 2)
    g.add_color_stop_rgba(0, raw[0], raw[1], raw[2], 1)
    g.add_color_stop_rgba(0.55, col[0], col[1], col[2], 1)
    g.add_color_stop_rgba(1, *(col[i] * (1 - 0.35 * toast) + burnt[i] * 0.35 * toast for i in range(3)), 1)
    ctx.set_source(g)
    ctx.fill()
    if bitten:
        ctx.arc(w / 2 - 4, -h / 2 + 6, 12, 0, 2 * math.pi)
        ctx.set_operator(S.cairo.OPERATOR_CLEAR)
        ctx.fill()
        ctx.set_operator(S.cairo.OPERATOR_OVER)
    ctx.restore()


def frame_rgba(f):
    import numpy as np
    beat = f / A.FPB
    ph = phase(beat)
    dk = S.deck(DECK)
    ch = _ACT.char(f, deck=DECK)
    if ph["book"]:
        ch["props"] = [{"prop": "book", "attach": "hand_n", "params": {"tilt": 14,
                                                                       "_pop": min(1.0, (T["burn"] + 1.15 - beat) / 0.15)}}]
    s, c = S.layer()
    B, p = S.draw_character(c, ch, dk, SC)
    if ph["stick"]:
        pop = min(1.0, (beat - (T["burn"] + 1.2)) / 0.12)
        stick_layer(c, _ACT, f, ph["toast"], ph["bitten"], 0.3 + 0.7 * pop)
    rgb, a = S.surf_rgba(s)
    # the green fire's light on him while the window burns (from above and behind)
    if ph["fire"]:
        k = min(1.0, (beat - T["burn"]) / 0.6) * min(1.0, (T["burn"] + T["burn_len"] - beat) / 0.4)
        sh = np.roll(a, 3, 0)
        rim = np.clip(a - sh, 0, 1)
        rgb = rgb + np.array([0.25, 1.0, 0.4], np.float32) * (S.blur(rim, 1.0) * 0.9 * k * a)[..., None]
    # bloom of his bright parts (his flame head), as premultiplied glow
    lum = rgb.max(axis=2)
    hot = np.clip((lum - 0.6) / 0.4, 0, 1)[..., None] * rgb
    bl = S.blur(hot, 1.8 * SC) * 0.42 + S.blur(hot, 5 * SC) * 0.35
    rgb = rgb + bl * (1 - a)[..., None]
    a = np.clip(a + np.clip(bl.max(axis=2), 0, 1) * (1 - a) * 0.9, 0, 1)
    # under him: his head's warm light on the glass, and a shadow on the ledge while there is one
    hx, hy, hr, F = S.head_screen(ch, B, p, SC)
    s2, c2 = S.layer()
    g = dk.glow()
    rg = S.cairo.RadialGradient(hx, hy + hr * 0.4, hr * 0.3, hx, hy + hr * 0.4, hr * 5)
    rg.add_color_stop_rgba(0, g[0], g[1], g[2], 0.18)
    rg.add_color_stop_rgba(1, g[0], g[1], g[2], 0)
    c2.set_source(rg)
    c2.paint()
    if ph["ledge"]:
        px, py = F(B.pelvis)
        c2.save()
        c2.translate(px, LEDGE + 2)
        c2.scale(18 * SC, 18 * SC * 0.12)
        rg = S.cairo.RadialGradient(0, 0, 0, 0, 0, 1)
        rg.add_color_stop_rgba(0, 0, 0, 0.02, 0.5)
        rg.add_color_stop_rgba(1, 0, 0, 0.02, 0)
        c2.set_source(rg)
        c2.arc(0, 0, 1, 0, 2 * math.pi)
        c2.fill()
        c2.restore()
    under, ua = S.surf_rgba(s2)
    rgb = rgb + under * (1 - a)[..., None]
    a = a + ua * (1 - a)
    out = np.zeros((S.H, S.W, 4), np.uint8)
    out[..., :3] = (np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8)
    out[..., 3] = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    return out


# ------------------------------------------------------------------------------------------ the preview

_PLATE = {}


def plate(present=1.0):
    """The stand-in Hellfire desk: wallpaper, the player, the terminal (faded by `present`), the bar."""
    import numpy as np
    key = round(present, 2)
    if key not in _PLATE:
        wins = [{"x0": 64 * U, "x1": 504 * U, "y": 76 * U, "bottom": 516 * U, "content": "player", "seed": 4, "r": 9}]
        base = {"deck": DECK, "u": 4.0, "wall": {"zoom": 1.0, "dof": 0.0, "haze": 0.05}, "t": 0.0, "chars": []}
        img = S.env_pass(dict(base, windows=wins), DECK)
        if present > 0:
            full = S.env_pass(dict(base, windows=wins + [{"x0": WIN[0], "x1": WIN[1], "y": WIN[2], "bottom": WIN[3],
                                                          "content": "terminal", "r": 9,
                                                          "lines": ["bro ride the hellfire deck"]}]), DECK)
            img = img * (1 - present) + full * present
        img[:int(36 * U)] = img[:int(36 * U)] * 0.35 + 0.02
        if len(_PLATE) > 40:
            _PLATE.clear()
        _PLATE[key] = img
    return _PLATE[key]


def stand_in_burn(img, beat):
    """A stand-in for Drip's green burn on the terminal (ignites at a point, spreads, flames, gone)."""
    import numpy as np
    u = (beat - T["burn"]) / T["burn_len"]
    x0, x1, y0, y1 = (int(v) for v in WIN)
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    ign = (x0 + (x1 - x0) * 0.45, y1 - 40)
    d = np.hypot(xx - ign[0], (yy - ign[1]) * 1.3) / ((x1 - x0) * 0.95)
    n = S.fbm(y1 - y0, x1 - x0, 60, 5, 4)
    g = u * 1.15 - d - (n - 0.5) * 0.5
    burnt = np.clip((g - 0.28) * 6, 0, 1)                             # 1 = gone (a wide band burns before it goes)
    front = np.clip(1 - np.abs(g - 0.12) * 2.6, 0, 1) * (1 - np.clip((u - 0.85) / 0.15, 0, 1))
    clean = plate(0.0)[y0:y1, x0:x1]
    region = img[y0:y1, x0:x1] * (1 - burnt[..., None]) + clean * burnt[..., None]
    region = region * (1 - 0.6 * front[..., None])
    img = img.copy()
    img[y0:y1, x0:x1] = region
    fl = np.zeros((S.H, S.W), np.float32)
    turb = S.fbm(y1 - y0, x1 - x0, 14, 6 + int(beat * 20) % 7, 3)
    fl[y0:y1, x0:x1] = np.clip(front * 1.3 + (turb - 0.5) * 0.6 * front, 0, 1)
    fl = np.maximum(fl, np.roll(S.blur(fl, 6), -40, 0) * 0.8)
    keep = np.zeros_like(fl)                      # tongues stay inside the window (the roll must not spill out)
    keep[y0:y1, x0:x1] = 1.0
    fl = fl * S.blur(keep, 8)
    col = S.ramp("hellfire", np.clip(fl, 0, 1))
    return S.add(img, col * np.clip(fl * 1.5, 0, 1)[..., None] + S.blur(fl, 30)[..., None] * np.array([0.1, 0.6, 0.2]))


def stand_in_portal(img, beat):
    import numpy as np
    u = (beat - T["portal"]) / T["portal_len"]
    s, c = S.layer()
    rng = np.random.default_rng(5)
    x0, x1, y0, y1 = WIN
    for kk in range(220):
        side = kk % 4
        v = rng.random()
        px, py = [(x0 + (x1 - x0) * v, y0), (x0 + (x1 - x0) * v, y1), (x0, y0 + (y1 - y0) * v), (x1, y0 + (y1 - y0) * v)][side]
        rr = rng.uniform(1.5, 4)
        k = max(0.0, 1 - abs(u - rng.uniform(0.1, 0.9)) * 3)
        g = S.cairo.RadialGradient(px, py, 0, px, py, rr * 4)
        g.add_color_stop_rgba(0, 1, 1, 0.9, k)
        g.add_color_stop_rgba(0.3, 0.3, 1, 0.45, 0.8 * k)
        g.add_color_stop_rgba(1, 0.3, 1, 0.45, 0)
        c.set_source(g)
        c.arc(px, py, rr * 4, 0, 2 * math.pi)
        c.fill()
    rgb, _ = S.surf_rgba(s)
    return S.add(img, rgb + S.blur(rgb, 10) * 0.8)


def preview(f):
    import numpy as np
    beat = f / A.FPB
    b0, bl, p0, pl = T["burn"], T["burn_len"], T["portal"], T["portal_len"]
    if beat < b0:
        bg = plate(1.0)
    elif beat < b0 + bl:
        bg = stand_in_burn(plate(1.0), beat)
    elif beat < p0:
        bg = plate(0.0)
    elif beat < p0 + pl:
        u = (beat - p0) / pl
        bg = stand_in_portal(plate(round(min(1.0, u * 1.2) * 20) / 20), beat)
    else:
        bg = plate(1.0)
    o = frame_rgba(f).astype(np.float32) / 255
    img = o[..., :3] + bg * (1 - o[..., 3:4])
    return (np.clip(S.grade(img, f, 0.25), 0, 1) * 255 + 0.5).astype(np.uint8)


# ------------------------------------------------------------------------------------------ main

_ACT = None
KEY_MOMENTS = {"a-catch": (230, 300), "b-toast": (290, 360), "c-sitting-on-nothing": (345, 420),
               "d-bite": (420, 520)}


def main():
    global _ACT
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--burn", type=float, default=T["burn"])
    ap.add_argument("--burn-len", type=float, default=T["burn_len"])
    ap.add_argument("--portal", type=float, default=T["portal"])
    ap.add_argument("--portal-len", type=float, default=T["portal_len"])
    ap.add_argument("--frames", default=None)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--resume", action="store_true", help="keep finished chunks of an interrupted render")
    args = ap.parse_args()
    T.update(burn=args.burn, burn_len=args.burn_len, portal=args.portal, portal_len=args.portal_len)
    out = os.path.abspath(args.outdir)
    os.makedirs(out, exist_ok=True)
    S.setup(out)
    t0 = time.time()
    _ACT = build()
    with open(os.path.join(HERE, "campfire.json"), "w") as fh:
        json.dump({"_comment": "Bruddy's campfire overlay: frame 0 = show bar %d beat 1; 60 fps; premultiplied RGBA. "
                               "Times in beats from frame 0. Written by campfire_clip.py." % SHOW_BAR0,
                   "clip": "bruddy-campfire.mov", "frames": NF, "fps": A.FPS, "show_bar_at_frame_0": SHOW_BAR0,
                   "timing_beats": T, "sits_px": [X, LEDGE], "sits_logical": [X / U, LEDGE / U],
                   "music": "nothing needed: the Hellfire mix as it is (bars 23-24 are its half bars, for the reading)"},
                  fh, indent=1)
        fh.write("\n")
    print("built %.1fs" % (time.time() - t0), flush=True)
    from PIL import Image
    if args.frames:
        for f in [int(x) for x in args.frames.split(",")]:
            Image.fromarray(preview(f)).save(os.path.join(out, "campfire-f%03d.png" % f))
            print("frame", f, "%.1fs" % (time.time() - t0), flush=True)
        return
    import pass_clip as P
    path = os.path.join(out, "bruddy-campfire.mov")
    A.render_video(frame_rgba, NF, path, alpha=True, workers=args.workers, resume=args.resume)
    P.sheets(path, out, "bruddy-campfire", None, alpha=True, moments=KEY_MOMENTS, nf=NF)
    path = os.path.join(out, "bruddy-campfire-preview.mp4")
    A.render_video(preview, NF, path, workers=args.workers, resume=args.resume)
    P.sheets(path, out, "bruddy-campfire-preview", None, moments=KEY_MOMENTS, nf=NF)
    print("done %.0fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
