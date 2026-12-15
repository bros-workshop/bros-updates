#!/usr/bin/env python3
"""Campfire (take 2): two fires, both of them the show's own.

On the Hellfire desk Little Bro sits on the terminal's bottom edge, reading. The pointer heads for the close button; he
knows what comes next, so a marshmallow on a long stick is simply in his hand and he holds it up into the window.
Drip's burn sweeps the terminal in a wall of green hellfire: the marshmallow catches, burns green, he blows it out,
and it is charcoal. A flat look. The terminal is gone; he is sitting on nothing and does not mind. Then the user's
burning pointer (the Hellfire mouse effect, a real flame in the recording) swoops past his face, he leans back,
and it comes to rest right under him: a small, steady fire. He looks at it. A fresh marshmallow, and he toasts it
slowly over the pointer's flame while the window comes back under him through its portal. First bite. Perfect.

The take-1 review was judged "doesn't read as any fire to cook the marshmallow": it sat over a stand-in burn, and in
the real recording Drip's burn had left his end of the window before he started toasting. Take 2 is timed and
placed from a frame-by-frame measurement of the real base (cut/hellfire-tail-base.mp4): the burn is a wall of
green fire over the terminal's upper right from frame 250 to 290 (0.7 s: enough to set a marshmallow alight, not
to cook one); the pointer's flame rests at about (1165, 950) from frame 360 to the end (6 s of real fire).

An OVERLAY for the recorded desk: Little Bro, the book, the stick, the marshmallow and its flames, his light and shadow
on transparency (premultiplied RGBA), 1920x1080, 60 fps, 720 frames (6 bars; frame 0 = the first frame of the
recorded Hellfire tail, show bars 27-32 of the 92-bar sheet).

usage: nice -n 10 python3 -I -B campfire_clip.py OUTDIR [--frames 0,300] [--measure BASE] [--base BASE] [--resume]
                                                        [--from-frame N]

  OUTDIR/bruddy-campfire.mov                      the overlay (qtrle argb, premultiplied)
  OUTDIR/bruddy-campfire-review.mp4               a "what changed" card, then the overlay over the real base
  OUTDIR/bruddy-campfire-sheet16.png, -key-*.png  sheets of the review composite
  campfire.json (next to this file)               the measured events and placement it was rendered with

--measure BASE re-measures the burn, the pointer's rest and the closing Prism front from a re-recorded base before
rendering (the numbers below are this measurement for the current recording). --base BASE is the desk the review
is composited over. --from-frame N re-renders only frames N onward and splices them onto the existing overlay.

The recording ends in the show's Prism wipe into Hackerman (frames 702 to 716); the measured front repaints him as
it passes (a code head from about frame 712), the way it repaints the desk.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stage as S  # noqa: E402
import anim as A  # noqa: E402

DECK = "hellfire"
SHOW_BAR0 = 27
NF = 720
BASE = "cut/hellfire-tail-base.mp4"
LEDGE = 774.0                                # the terminal's bottom edge (logical y 516 at 1.5x)
X = 1400.0                                   # where he sits, facing left toward the pointer's resting place
SC = 2.6
# the real base, measured frame by frame (measure_base() below): frames
EV = {"corner": 200,      # the pointer reaches the terminal's top-right corner (the close button)
      "burn": 250,        # Drip's burn ignites at the top right and sweeps left as a wall of green fire
      "burn_end": 292,    # the wall has left the right half of the window
      "gone": 300,        # the terminal is gone
      "swoop": 318,       # the burning pointer passes his face on its way down
      "rest": 360,        # the pointer comes to rest under him and stays to the end
      "portal": 430,      # the window starts coming back through its portal
      "back": 462}        # the window is back
FIRE = (1165.0, 950.0)    # the resting pointer's flame (center of its hot core)
FIRE_TOP = 865.0          # the top of its hot core
SEAR = (1335.0, 560.0)    # where he holds the first marshmallow: inside the burn's wall from frame 252 to 270

# the recorded base ends in the real Prism wipe into Hackerman: the front's diagonal coordinate q = (x + y) / (w + h)
# per frame, measured (measure_front()); the front repaints him as it passes, as it repaints everything else
NEXT = "hackerman"
FRONT = {702: 0.1563, 703: 0.2383, 704: 0.2987, 705: 0.361, 706: 0.4205, 707: 0.4847, 708: 0.5422, 709: 0.595,
         710: 0.647, 711: 0.6967, 712: 0.7387, 713: 0.7883, 714: 0.843, 715: 0.8723, 716: 0.9047}

# his own beats, in frames
B = {"look": 212, "stick": 228, "raise": 240, "catch": 258, "blow": 296, "char": 302, "dodge": 314,
     "watch": 336, "see": 362, "toss": 374, "fresh": 380, "toast": 392, "golden": 560, "lift": 572, "bite": 588,
     "end": NF}


# ------------------------------------------------------------------------------------------ measuring the base

def measure_base(path):
    """The burn's window and the pointer's resting place, from a recorded base (see the docstring)."""
    import numpy as np
    W, H = 1920, 1080
    pr = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          stdout=subprocess.PIPE)
    green, hot = [], []
    while True:
        buf = pr.stdout.read(W * H * 3)
        if len(buf) < W * H * 3:
            break
        a = np.frombuffer(buf, np.uint8).reshape(H, W, 3).astype(np.int16)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        gm = (g > 150) & (g > r * 1.4) & (g > b * 1.3)
        green.append(int(gm[114:774, 786:1824].sum()))
        hm = (r > 240) & (g > 200) & (b < 200)
        hm[114:774, 96:756] = False
        hm[:60] = False
        ys, xs = np.nonzero(hm)
        if len(xs) > 30:
            mx, my = np.median(xs), np.median(ys)
            k = (np.abs(xs - mx) < 160) & (np.abs(ys - my) < 200)
            hot.append((float(np.median(xs[k])), float(np.median(ys[k])), float(ys[k].min())))
        else:
            hot.append(None)
    base = sorted(green)[len(green) // 4]
    burning = [i for i, v in enumerate(green) if v > base * 4]
    ev = dict(EV)
    if burning:
        ev["burn"], ev["burn_end"] = burning[0], burning[0] + int(0.75 * (burning[-1] - burning[0]))
    # the rest: the last long run where the pointer stays within 40 px
    tail = [h for h in hot[len(hot) // 2:] if h]
    fx = sorted(h[0] for h in tail)[len(tail) // 2]
    fy = sorted(h[1] for h in tail)[len(tail) // 2]
    top = sorted(h[2] for h in tail)[len(tail) // 2]
    rest = next((i for i in range(len(hot)) if hot[i] and all(hot[j] and abs(hot[j][0] - fx) < 40
                 and abs(hot[j][1] - fy) < 40 for j in range(i, min(len(hot), i + 30)))), ev["rest"])
    ev["rest"] = rest
    return ev, (fx, fy), top


def measure_front(path, first=None):
    """{frame: q} of a diagonal Prism front in the recorded base (green on the left, the Hellfire desk on the
    right), from `first` (default: the last 40 frames) to the end. {} if there is none."""
    import numpy as np
    W, H = 1920, 1080
    n = int(subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                            "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True,
                           text=True).stdout.strip().split(",")[0])
    first = n - 40 if first is None else first
    pr = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          stdout=subprocess.PIPE)
    out, f = {}, 0
    while True:
        buf = pr.stdout.read(W * H * 3)
        if len(buf) < W * H * 3:
            break
        if f >= first:
            a = np.frombuffer(buf, np.uint8).reshape(H, W, 3).astype(np.float32)
            qs = []
            for y in range(120, 1060, 40):
                row = a[y - 6:y + 6].mean(axis=0)
                d = np.convolve(row[:, 1] - row[:, 0], np.ones(61) / 61, "same")
                g = d > 8
                if g[:200].mean() > 0.6 and (~g[-300:]).mean() > 0.6:
                    qs.append((int(np.argmax(~g[200:]) + 200) + y) / (W + H))
            if len(qs) >= 2:
                out[f] = round(float(np.median(qs)), 4)
        f += 1
    return out


def front_q(f):
    """The recorded front at frame f: None before it starts, > 1 once it has passed (linear between and past the
    measured frames)."""
    if not FRONT:
        return None
    ks = sorted(FRONT)
    if f < ks[0]:
        return None
    if f >= ks[-1]:
        v = (FRONT[ks[-1]] - FRONT[ks[-2]]) if len(ks) > 1 else 0.06
        return FRONT[ks[-1]] + v * (f - ks[-1])
    for a, b in zip(ks, ks[1:]):
        if a <= f <= b:
            return FRONT[a] + (FRONT[b] - FRONT[a]) * (f - a) / (b - a)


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


def holding(act, hand, lean=0.0, far=(X + 14, LEDGE - 6), **ch):
    """Sitting, the near hand at screen point `hand` (it holds the stick), the far hand on the ledge behind him."""
    sets = dict(eyes="focus", spine=lean)
    sets.update(ch)
    p = sit(act, **sets)
    act.reach(p, "n", *hand)
    act.reach(p, "f", *far)
    return p


# the stick: (frame, hand point, marshmallow point), eased between keys
STICK = []


def build():
    act = A.Actor("campfire", X, LEDGE, SC, facing=-1, seed=31)
    act.ground = None
    k = A.Actor.key
    # reading
    k(act, 0, reading(act))
    k(act, 3.8, reading(act))
    k(act, 4.0, reading(act, head=22))
    k(act, 4.3, reading(act))
    k(act, B["look"] / 30 - 0.4, reading(act))
    # the pointer goes for the close button: he looks up and back at it (it is behind him, top right)
    k(act, B["look"] / 30, reading(act, eyes="open", turn=0.25, gaze_x=-0.7, gaze_y=0.9, head=-18, neck=-6))
    k(act, B["stick"] / 30 - 0.1, reading(act, eyes="half", turn=0.3, gaze_x=-0.6, gaze_y=0.8, head=-16))
    # he knows what is coming: the stick is in his hand, the marshmallow up in the window
    k(act, B["raise"] / 30, holding(act, (X - 50, LEDGE - 150), eyes="focus", gaze_x=0.2, gaze_y=0.9, head=-16, lean=-6))
    k(act, B["catch"] / 30, holding(act, (X - 52, LEDGE - 160), eyes="focus", gaze_x=0.2, gaze_y=0.9, head=-18, lean=-8))
    # it catches: a green flame on the end of his stick; he looks at it
    k(act, B["catch"] / 30 + 0.4, holding(act, (X - 60, LEDGE - 140), eyes="wide", gaze_x=0.3, gaze_y=0.8, head=-14, lean=-10))
    k(act, B["blow"] / 30 - 0.35, holding(act, (X - 70, LEDGE - 100), eyes="wide", gaze_x=0.6, gaze_y=0.6, head=-6, lean=4))
    k(act, B["blow"] / 30, holding(act, (X - 70, LEDGE - 100), eyes="closed", mouth="o", gaze_x=0.6, gaze_y=0.6, head=-4, lean=8))
    k(act, B["char"] / 30 + 0.1, holding(act, (X - 70, LEDGE - 100), eyes="flat", gaze_x=0.6, gaze_y=0.5, head=-2, lean=6))
    k(act, B["dodge"] / 30 - 0.05, holding(act, (X - 66, LEDGE - 96), eyes="flat", gaze_x=0.6, gaze_y=0.5, head=-2, lean=6))
    # the burning pointer swoops past his face: he leans back out of its way, eyes on it
    k(act, B["dodge"] / 30 + 0.2, holding(act, (X - 30, LEDGE - 120), eyes="wide", turn=0.4, gaze_x=0.4, gaze_y=0.4,
                                          head=-24, neck=-10, lean=-26))
    k(act, B["watch"] / 30, holding(act, (X - 40, LEDGE - 110), eyes="open", gaze_x=0.9, gaze_y=-0.8, head=20, neck=8, lean=-6))
    # it has come to rest under him: he looks at it. A campfire.
    k(act, B["see"] / 30, holding(act, (X - 50, LEDGE - 104), eyes="open", gaze_x=0.9, gaze_y=-0.9, head=24, neck=10, lean=0))
    k(act, B["toss"] / 30, holding(act, (X - 60, LEDGE - 100), eyes="happy", gaze_x=0.9, gaze_y=-0.9, head=22, neck=10, lean=2))
    # toasting over the pointer's flame: leaning in, slowly turning it
    k(act, B["toast"] / 30, holding(act, (X - 112, LEDGE - 30), eyes="focus", gaze_x=0.9, gaze_y=-1.0, head=26, neck=12, lean=18))
    for i, fr_ in enumerate(range(B["toast"] + 30, B["golden"], 30)):
        k(act, fr_ / 30, holding(act, (X - 112 - 6 * math.sin(i), LEDGE - 30 + 4 * math.cos(i * 1.3)),
                                 eyes="closed" if 2 <= i <= 4 else "half", mouth="smile" if 2 <= i <= 4 else "none",
                                 gaze_x=0.9, gaze_y=-1.0, head=24 + 2 * math.sin(i), neck=12, lean=18))
    k(act, B["golden"] / 30, holding(act, (X - 108, LEDGE - 34), eyes="open", gaze_x=0.9, gaze_y=-1.0, head=24, neck=10, lean=16))
    # lift it, look at it (golden), bite
    k(act, B["lift"] / 30, holding(act, (X - 70, LEDGE - 120), eyes="wide", gaze_x=0.4, gaze_y=0.4, head=0, lean=0))
    k(act, B["bite"] / 30 - 0.3, holding(act, (X - 60, LEDGE - 130), eyes="open", gaze_x=0.3, gaze_y=0.2, head=6, lean=4))
    k(act, B["bite"] / 30, holding(act, (X - 50, LEDGE - 136), eyes="closed", mouth="o", gaze_x=0.2, head=10, lean=8))
    k(act, B["bite"] / 30 + 0.5, holding(act, (X - 64, LEDGE - 112), eyes="happy", mouth="smile", head=4, lean=2))
    k(act, B["bite"] / 30 + 1.6, holding(act, (X - 64, LEDGE - 112), eyes="happy", mouth="smile", head=14, lean=2))
    k(act, B["bite"] / 30 + 2.0, holding(act, (X - 64, LEDGE - 112), eyes="happy", mouth="smile", head=2, lean=2))
    k(act, NF / 30, holding(act, (X - 64, LEDGE - 112), eyes="closed", mouth="smile", head=2, lean=2))
    for bb in (2.3, 5.4, 13.6, 16.8):
        act.blink(bb)
    act.mark(B["look"] / 30 + 0.1, "ticks", 0.6, at="head", dx=-0.8, dy=0.8)
    act.mark(B["char"] / 30 + 0.15, "dots", 0.38, at="head", dx=0.2, dy=1.3)
    act.mark(B["see"] / 30 + 0.05, "ticks", 0.6, at="head", dx=0.8, dy=0.7)
    act.mark(15.0, "note", 1.4, at="head", dx=-1.0, dy=0.9)
    act.run(NF / 30)
    # the stick's far end (the marshmallow), keyed in screen space
    hand = lambda f: act.bone(act.poses[min(f, NF - 1)], "hand_n")  # noqa: E731
    STICK[:] = [
        (B["stick"], None, None),                               # pops in here
        (B["raise"], None, SEAR),
        (B["catch"] + 14, None, (SEAR[0] - 8, SEAR[1] + 6)),
        (B["blow"] - 10, None, (X - 170, LEDGE - 170)),
        (B["char"], None, (X - 170, LEDGE - 170)),
        (B["dodge"] - 2, None, (X - 168, LEDGE - 166)),
        (B["dodge"] + 12, None, (X - 120, LEDGE - 220)),
        (B["watch"], None, (X - 140, LEDGE - 190)),
        (B["see"], None, (X - 150, LEDGE - 180)),
        (B["toast"], None, (FIRE[0] + 8, FIRE_TOP + 2)),
        (B["golden"], None, (FIRE[0] + 4, FIRE_TOP - 4)),
        (B["lift"], None, (X - 170, LEDGE - 200)),
        (B["bite"] - 9, None, None),                            # at his mouth (computed below)
        (NF, None, (X - 160, LEDGE - 190)),
    ]
    act._hand = hand
    return act


def stick_end(act, f):
    """Screen point of the marshmallow at frame f (eased between the keyed points; at the bite, at his mouth)."""
    pts = []
    for fr_, _, p in STICK:
        if p is None and fr_ == B["bite"] - 9:
            hx, hy = act.bone(act.poses[min(fr_, NF - 1)], "head")
            p = (hx - 40, hy + 34)
        pts.append((fr_, p))
    pts = [(a, p) for a, p in pts if p is not None]
    if f <= pts[0][0]:
        return pts[0][1]
    for (f0, p0), (f1, p1) in zip(pts, pts[1:]):
        if f <= f1:
            u = A.smooth01((f - f0) / max(1, f1 - f0))
            return (p0[0] + (p1[0] - p0[0]) * u, p0[1] + (p1[1] - p0[1]) * u)
    return pts[-1][1]


def marsh_state(f):
    """(which marshmallow, toast 0..1, burning 0..1, charred 0..1, bitten, pop scale)."""
    if f < B["stick"]:
        return None
    if f < B["toss"]:
        pop = min(1.0, (f - B["stick"]) / 6)
        burning = 0.0
        if B["catch"] <= f < B["blow"] + 6:
            burning = min(1.0, (f - B["catch"]) / 5) * min(1.0, (B["blow"] + 6 - f) / 6)
        char = min(1.0, max(0.0, (f - B["catch"] - 4) / 20))
        return ("first", 0.0, burning, char, False, pop)
    if f < B["fresh"]:
        return ("first", 0.0, 0.0, 1.0, False, max(0.0, 1 - (f - B["toss"]) / 5))
    pop = min(1.0, (f - B["fresh"]) / 6)
    toast = min(1.0, max(0.0, (f - B["toast"]) / (B["golden"] - B["toast"])))
    return ("second", toast, 0.0, 0.0, f >= B["bite"], pop)


def draw_stick(ctx, act, f, beat_t):
    st = marsh_state(f)
    if st is None:
        return
    which, toast, burning, char, bitten, pop = st
    hx, hy = act.bone(act.poses[min(f, NF - 1)], "hand_n")
    ex, ey = stick_end(act, f)
    L = math.hypot(ex - hx, ey - hy)
    ang = math.atan2(ey - hy, ex - hx)
    tip = (hx + math.cos(ang) * (L + 20), hy + math.sin(ang) * (L + 20))
    s_pop = min(1.0, (f - B["stick"]) / 6)
    ctx.set_line_cap(S.cairo.LINE_CAP_ROUND)
    for lw, col in ((6, (0.04, 0.03, 0.05)), (3, (0.62, 0.44, 0.28))):
        ctx.move_to(hx, hy)
        ctx.line_to(hx + (tip[0] - hx) * s_pop, hy + (tip[1] - hy) * s_pop)
        ctx.set_line_width(lw)
        ctx.set_source_rgba(*col, 1)
        ctx.stroke()
    if pop <= 0.01:
        return
    ctx.save()
    ctx.translate(ex, ey)
    ctx.rotate(ang)
    ctx.scale(pop, pop)
    w, h = 40, 30
    S.rrect(ctx, -w / 2, -h / 2, w, h, 10)
    ctx.set_source_rgba(0.04, 0.03, 0.05, 1)
    ctx.set_line_width(4)
    ctx.stroke_preserve()
    raw, gold, burnt = (0.98, 0.96, 0.92), (0.93, 0.62, 0.26), (0.42, 0.22, 0.1)
    coal = (0.11, 0.07, 0.06)
    col = [raw[i] + (gold[i] - raw[i]) * toast for i in range(3)]
    col = [col[i] * (1 - char) + coal[i] * char for i in range(3)]
    g = S.cairo.LinearGradient(0, -h / 2, 0, h / 2)
    g.add_color_stop_rgba(0, *(raw[i] * (1 - char) + coal[i] * 1.4 * char for i in range(3)), 1)
    g.add_color_stop_rgba(0.55, col[0], col[1], col[2], 1)
    g.add_color_stop_rgba(1, *(col[i] * (1 - 0.35 * toast) + burnt[i] * 0.35 * toast for i in range(3)), 1)
    ctx.set_source(g)
    ctx.fill()
    if char > 0.5:                                   # embers in the charcoal
        for i in range(6):
            a = (i * 2.4 + f * 0.05) % 6.28
            ctx.arc(math.cos(a) * 12, math.sin(a * 1.3) * 8, 2.2, 0, 2 * math.pi)
            ctx.set_source_rgba(1.0, 0.45, 0.08, 0.6 + 0.4 * math.sin(f * 0.3 + i))
            ctx.fill()
    if bitten:
        ctx.arc(-w / 2 + 2, -h / 2 + 6, 12, 0, 2 * math.pi)
        ctx.set_operator(S.cairo.OPERATOR_CLEAR)
        ctx.fill()
        ctx.set_operator(S.cairo.OPERATOR_OVER)
    ctx.restore()
    if burning > 0.01:                              # it caught Drip's hellfire: green flames off the end
        t = f / 60.0
        tall = (0.55, 1.0, 0.7, 0.9, 0.45, 0.8, 0.6)
        for i in range(7):
            ph = i * 2.3 + t * (8 + i)
            hgt = (40 + 60 * tall[i] + 18 * math.sin(ph)) * burning
            wd = 9 + 7 * tall[i] + 3 * math.sin(ph * 1.3)
            ox = (i - 3) * 8 + 4 * math.sin(ph * 0.7)
            sway = 10 * math.sin(ph * 0.9) + 6 * math.sin(t * 13 + i)
            bx, by = ex + ox, ey - 4
            ctx.move_to(bx - wd, by)
            ctx.curve_to(bx - wd * 1.1, by - hgt * 0.45, bx + sway * 0.4, by - hgt * 0.75, bx + sway, by - hgt)
            ctx.curve_to(bx + sway * 0.5, by - hgt * 0.7, bx + wd * 1.1, by - hgt * 0.4, bx + wd, by)
            ctx.close_path()
            gr = S.cairo.LinearGradient(bx, by, bx, by - hgt)
            gr.add_color_stop_rgba(0, 0.85, 1.0, 0.8, 0.95 * burning)
            gr.add_color_stop_rgba(0.4, 0.2, 1.0, 0.4, 0.85 * burning)
            gr.add_color_stop_rgba(1, 0.0, 0.5, 0.15, 0.0)
            ctx.set_source(gr)
            ctx.fill()
        gl = S.cairo.RadialGradient(ex, ey - 30, 0, ex, ey - 30, 130)
        gl.add_color_stop_rgba(0, 0.4, 1.0, 0.5, 0.7 * burning)
        gl.add_color_stop_rgba(1, 0.3, 1.0, 0.45, 0.0)
        ctx.set_source(gl)
        ctx.arc(ex, ey - 30, 130, 0, 2 * math.pi)
        ctx.fill()
    if B["char"] - 4 <= f < B["char"] + 40:          # a wisp of smoke off the charcoal
        u = (f - B["char"] + 4) / 44
        ctx.set_line_width(5)
        for i in range(3):
            yy = ey - 20 - u * 110 - i * 30
            if yy > ey - 10:
                continue
            ctx.move_to(ex + 10 * math.sin(i + u * 6), yy + 30)
            ctx.curve_to(ex - 14, yy + 15, ex + 14, yy, ex + 6 * math.sin(i * 2 + u * 8), yy - 10)
            ctx.set_source_rgba(0.6, 0.6, 0.62, 0.45 * (1 - u))
            ctx.stroke()
    if B["blow"] - 2 <= f < B["blow"] + 14:          # the puff he blows
        u = (f - B["blow"] + 2) / 16
        hx2, hy2 = act.bone(act.poses[min(f, NF - 1)], "head")
        for i in range(3):
            px = hx2 - 70 - u * 70 - i * 14
            py = hy2 + 20 + u * 30 + i * 6
            ctx.arc(px, py, 7 + 6 * u, 0, 2 * math.pi)
            ctx.set_source_rgba(1, 1, 1, 0.55 * (1 - u))
            ctx.fill()


def body(f, deck_id):
    """Him, the stick and the marshmallow in one deck: premultiplied rgb, alpha, bones, pose, char."""
    import numpy as np
    dk = S.deck(deck_id)
    ch = _ACT.char(f, deck=deck_id)
    if f < B["stick"]:
        ch["props"] = [{"prop": "book", "attach": "hand_n",
                        "params": {"tilt": 14, "_pop": min(1.0, (B["stick"] - f) / 6)}}]
    s, c = S.layer()
    Bn, p = S.draw_character(c, ch, dk, SC)
    draw_stick(c, _ACT, f, f / 60)
    rgb, a = S.surf_rgba(s)
    # light from the fires on him: Drip's green wall from above and behind while it burns; the pointer's warm flame
    # from below and in front once it rests under him
    d = 3
    if EV["burn"] <= f < EV["burn_end"] + 10:
        k = min(1.0, (f - EV["burn"]) / 6) * min(1.0, (EV["burn_end"] + 10 - f) / 10)
        rim = np.clip(a - np.roll(a, d, 0), 0, 1)
        rgb = rgb + np.array([0.25, 1.0, 0.4], np.float32) * (S.blur(rim, 1.0) * 0.9 * k * a)[..., None]
    if f >= EV["rest"] - 10:
        k = min(1.0, (f - EV["rest"] + 10) / 20)
        rim = np.clip(a - np.roll(np.roll(a, -d, 0), d, 1), 0, 1)
        rgb = rgb + np.array([1.0, 0.62, 0.22], np.float32) * (S.blur(rim, 1.2) * 0.8 * k * a)[..., None]
    lum = rgb.max(axis=2)
    hot = np.clip((lum - 0.6) / 0.4, 0, 1)[..., None] * rgb
    bl = S.blur(hot, 1.8 * SC) * 0.42 + S.blur(hot, 5 * SC) * 0.35
    rgb = rgb + bl * (1 - a)[..., None]
    a = np.clip(a + np.clip(bl.max(axis=2), 0, 1) * (1 - a) * 0.9, 0, 1)
    return rgb, a, Bn, p, ch


def frame_rgba(f):
    import numpy as np
    q = front_q(f)
    if q is None or q < 0.45:                      # the front has not reached him (he is at q 0.6 to 0.75)
        deck_id = DECK
        rgb, a, Bn, p, ch = body(f, DECK)
    elif q > 0.85:
        deck_id = NEXT
        rgb, a, Bn, p, ch = body(f, NEXT)
    else:                                          # the front is on him: up-left of it he is the next deck already
        r0, a0, Bn, p, ch = body(f, DECK)
        r1, a1, _, _, _ = body(f, NEXT)
        pw = S.prism()
        db = (q - pw.q) * pw.wh
        m = S.smoothstep(-1.5, 1.5, db)
        rgb = r0 * (1 - m[..., None]) + r1 * m[..., None]
        a = a0 * (1 - m) + a1 * m
        lk = np.exp(-np.abs(db) / (2 * pw.k))
        tint = S._spec_at(S.deck(NEXT).rainbow, pw.q)
        rgb = rgb + (lk[..., None] * (0.6 + 0.5 * tint)) * a[..., None]
        deck_id = DECK if q < 0.68 else NEXT
    dk = S.deck(deck_id)
    hx, hy, hr, F = S.head_screen(ch, Bn, p, SC)
    s2, c2 = S.layer()
    g = dk.glow()
    rg = S.cairo.RadialGradient(hx, hy + hr * 0.4, hr * 0.3, hx, hy + hr * 0.4, hr * 5)
    rg.add_color_stop_rgba(0, g[0], g[1], g[2], 0.1)
    rg.add_color_stop_rgba(1, g[0], g[1], g[2], 0)
    c2.set_source(rg)
    c2.paint()
    if f < EV["gone"] or f >= EV["back"]:
        px, py = F(Bn.pelvis)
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
    rgb = np.minimum(rgb, a[..., None] + 0.25)        # keep the additive glow modest over the desk
    out = np.zeros((S.H, S.W, 4), np.uint8)
    out[..., :3] = (np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8)
    out[..., 3] = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    return out


# ------------------------------------------------------------------------------------------ review

CARD = ("CAMPFIRE · TAKE 2", "What changed",
        ["Take 1 had no fire under the marshmallow in the real show.",
         "Now the window's own hellfire flash-burns his first marshmallow to charcoal,",
         "and he toasts the second, slowly, over your burning mouse pointer, which rests right under him.",
         "Shown over the real recorded Hellfire desk."])


def card_png(path, card):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (S.W, S.H), (9, 9, 14))
    d = ImageDraw.Draw(im)
    d.text((160, 330), card[0], font=S.font(S.FONT_KICK, 34), fill=(120, 214, 255))
    d.text((160, 385), card[1], font=S.font(S.FONT_UI, 72), fill=(240, 242, 250))
    for i, ln in enumerate(card[2]):
        d.text((160, 500 + i * 52), ln, font=S.font(S.FONT_UI, 36), fill=(205, 210, 225))
    im.save(path)


def review(out, overlay, base, card, name, seconds=4.5):
    """A card, then the overlay composited over the real base (premultiplied), one encode."""
    cp = os.path.join(out, ".card.png")
    card_png(cp, card)
    path = os.path.join(out, name)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "60", "-t", str(seconds), "-i", cp,
           "-i", base, "-i", overlay, "-filter_complex",
           "[1:v][2:v]overlay=alpha=premultiplied:format=gbrp:shortest=1,format=yuv420p,setsar=1[v];"
           "[0:v]format=yuv420p,setsar=1[c];[c][v]concat=n=2:v=1:a=0[o]",
           "-map", "[o]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", path]
    subprocess.run(["nice", "-n", "10"] + cmd, check=True)
    os.remove(cp)
    return path


def composite_still(overlay_rgba, base_img):
    import numpy as np
    o = overlay_rgba.astype(np.float32) / 255
    b = np.asarray(base_img, np.float32) / 255
    return (np.clip(o[..., :3] + b * (1 - o[..., 3:4]), 0, 1) * 255 + 0.5).astype(np.uint8)


# ------------------------------------------------------------------------------------------ main

_ACT = None
KEY_MOMENTS = {"a-the-window-burns": (236, 310), "b-the-pointer-comes": (306, 380), "c-toasting": (380, 450),
               "d-the-bite": (556, 640)}


def main():
    global _ACT, EV, FIRE, FIRE_TOP
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--frames", default=None)
    ap.add_argument("--measure", default=None, help="re-measure the burn and the pointer from this recorded base")
    ap.add_argument("--base", default=BASE, help="the recorded desk the review is composited over")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--resume", action="store_true", help="keep finished chunks of an interrupted render")
    ap.add_argument("--from-frame", type=int, default=None, dest="from_frame",
                    help="re-render only frames from here on and splice them onto the existing overlay")
    args = ap.parse_args()
    out = os.path.abspath(args.outdir)
    os.makedirs(out, exist_ok=True)
    S.setup(out)
    t0 = time.time()
    if args.measure:
        EV, FIRE, FIRE_TOP = measure_base(args.measure)
        FRONT.clear()
        FRONT.update(measure_front(args.measure))
        print("measured", EV, FIRE, FIRE_TOP, "front", FRONT, flush=True)
    _ACT = build()
    with open(os.path.join(HERE, "campfire.json"), "w") as fh:
        json.dump({"_comment": "Little Bro's campfire overlay (take 2): frame 0 = the first frame of the recorded Hellfire "
                               "tail (show bar %d beat 1 of the 92-bar sheet); 60 fps; premultiplied RGBA. Frames "
                               "below are measured from the recorded base (campfire_clip.py measure_base)." % SHOW_BAR0,
                   "clip": "bruddy-campfire.mov", "frames": NF, "fps": A.FPS, "show_bar_at_frame_0": SHOW_BAR0,
                   "base_events_frames": EV, "pointer_rest_px": FIRE, "pointer_flame_top_px": FIRE_TOP,
                   "first_marshmallow_px": SEAR, "his_beats_frames": B, "sits_px": [X, LEDGE],
                   "base_front_q_by_frame": {str(k): v for k, v in sorted(FRONT.items())}, "next_deck": NEXT,
                   "music": "nothing needed"}, fh, indent=1)
        fh.write("\n")
    print("built %.1fs" % (time.time() - t0), flush=True)
    from PIL import Image
    if args.frames:
        idx = [int(x) for x in args.frames.split(",")]
        bases = A.frames_from_video(args.base, idx) if os.path.exists(args.base) else {}
        for f in idx:
            o = frame_rgba(f)
            im = composite_still(o, bases[f]) if f in bases else o[..., :3]
            Image.fromarray(im).save(os.path.join(out, "campfire-f%03d.png" % f))
            print("frame", f, "%.1fs" % (time.time() - t0), flush=True)
        return
    import pass_clip as P
    path = os.path.join(out, "bruddy-campfire.mov")
    if args.from_frame is not None and os.path.exists(path):
        k0 = args.from_frame
        head = os.path.join(out, ".head.mov")
        tail = os.path.join(out, ".tail.mov")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", path, "-frames:v", str(k0), "-c", "copy", head],
                       check=True)
        A.render_video(frame_rgba, NF, tail, alpha=True, workers=args.workers, frames=range(k0, NF))
        lst = os.path.join(out, ".splice.txt")
        with open(lst, "w") as fh:
            fh.write("file '%s'\nfile '%s'\n" % (head, tail))
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
                        path + ".new.mov"], check=True)
        os.replace(path + ".new.mov", path)
        for x in (head, tail, lst):
            os.remove(x)
    else:
        A.render_video(frame_rgba, NF, path, alpha=True, workers=args.workers, resume=args.resume)
    rv = review(out, path, args.base, CARD, "bruddy-campfire-review.mp4")
    skip = int(4.5 * 60)
    P.sheets(rv, out, "bruddy-campfire-review", None, nf=NF + skip,
             moments={k: (a + skip, b + skip) for k, (a, b) in KEY_MOMENTS.items()})
    print("done %.0fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
