#!/usr/bin/env python3
"""Roulette: one Little Bro keeps the hacky sack up through the show's six-deck roulette (a callback to Pass), each
Prism wipe repainting his head and the sack as its front passes over him; on Golden Era the sack comes down and
stays balanced on his ring head (bar 76 beat 3); on the outro's downbeat (bar 77) he tips it into his hand, it is
gone, and he gives a small nod to himself.

The roulette's desktop is live, so this is an OVERLAY: Little Bro, the sack, their shadow and their light on
transparency. Premultiplied RGBA, 1920x1080, 60 fps, 840 frames (bars 71-76 of the show and one bar of tail,
into the outro at bar 77).

usage: nice -n 10 python3 -I -B roulette_clip.py OUTDIR [--frames 0,130] [--quick]

  OUTDIR/bruddy-roulette.mov          qtrle (argb, premultiplied alpha), the overlay
  OUTDIR/bruddy-roulette-preview.mp4  the same six bars over a plain stand-in desktop (h264, for judging it)
  OUTDIR/bruddy-roulette-sheet16.png and -key-*.png
  roulette.json (next to this file)   where he stands, and when each wipe's front reaches him

Where he stands: in the open strip under the windows, on the screen's bottom edge (logical y 712 on the 1280x720
desktop at 1.5x), centered at logical x 640: clear of the player (x 64..504) and terminal (x 524..1216) content,
which ends at logical y 516, and of the deck's name at the lower left. He stands about 260 px tall, so the top of
his head stays below the windows; only the sack's highest arcs (the header and the finish) pass the windows'
lower edge.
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

DECKS = ["hackerman", "hellfire", "hyperborea", "vaporwave", "zalgo", "golden-era", "golden-era"]
SHOW_BAR0 = 71                     # the overlay's frame 0 is the show's bar 71, beat 1 (82-bar sheet)
BARS = 7                           # six roulette bars and one bar of the outro
NB = BARS * 4
NF = NB * A.FPB                    # 840
G = 1068.0                         # the floor: the screen's bottom edge (logical y 712 at 1.5x)
SC = 2.7
X = 960.0
R = 19.0
WIPE_BARS = [1, 2, 3, 4, 5]        # bars (0-based in the overlay) that arrive by a Prism wipe; 0 and 6 are cuts


# ------------------------------------------------------------------------------------------ the wipes

def wipe_front(t):
    """(front q, deck before, deck after) at overlay time t seconds, or (None, deck, deck) between wipes."""
    pw = S.prism()
    m = S._PWM
    center = float(m.front_time_for(0.5)) * pw.stretch / 1000.0
    for bi in WIPE_BARS:
        tb = bi * 4 * A.BEAT
        ts = tb - center
        c = (t - ts) * 1000.0 / pw.stretch
        if 0 <= c < m.CRUISE_END:
            return float(m.front_at(c)), DECKS[bi - 1], DECKS[bi]
    bar = int(t // (4 * A.BEAT))
    d = DECKS[min(bar, len(DECKS) - 1)]
    return None, d, d


def front_reaches(q):
    """Seconds after the bar line at which the wipe's front reaches diagonal coordinate q."""
    pw = S.prism()
    m = S._PWM
    return (float(m.front_time_for(q)) - float(m.front_time_for(0.5))) * pw.stretch / 1000.0


# ------------------------------------------------------------------------------------------ poses

def _hip(p):
    kl, fa, fb = S.rig.body_k()[0], S.rig.foot_y(S.rig.author_body()), S.rig.foot_y()
    return ((p["root_y"] - fa) * kl + fb) * SC


def base(act, **ch):
    return act.full(eyes=ch.pop("eyes", "focus"), turn=ch.pop("turn", 0.5), **ch)


def stand(act, x=X, p=None, **ch):
    p = p or base(act, **ch)
    act.place(p, x, G - _hip(p))
    act.plant(p, "n", x + 14, G)
    act.plant(p, "f", x - 14, G)
    return p


KICKS = {
    "knee": dict(leg=84, knee=-92, foot=12),
    "instep": dict(leg=40, knee=-58, foot=-6),
    "heel": dict(leg=-48, knee=-112, foot=0),
    "big": dict(leg=104, knee=-8, foot=30),
}


def kick(act, kind, leg="n", x=X, **ch):
    """Standing on one leg, the other kicking; arms out for balance."""
    other = "f" if leg == "n" else "n"
    k = KICKS[kind]
    sets = {"leg_" + leg: k["leg"], "knee_" + leg: k["knee"], "foot_" + leg: k["foot"],
            "arm_n": -40 if leg == "n" else 46, "elbow_n": 26, "arm_f": 46 if leg == "n" else -40, "elbow_f": 26,
            "spine": {"knee": -4, "instep": -2, "heel": 18, "big": -16}[kind]}
    sets.update(ch)
    p = base(act, **sets)
    act.place(p, x, G - _hip(p) + 5)
    act.plant(p, other, x + (-6 if other == "f" else 6), G)
    act.free(p, leg)
    return p


def header(act, x=X, **ch):
    sets = dict(spine=-6, neck=-14, head=-24, arm_n=58, elbow_n=30, arm_f=-56, elbow_f=30, eyes="closed",
                fx_impact=0.8)
    sets.update(ch)
    p = base(act, **sets)
    act.place(p, x, G - _hip(p) - 8)
    act.plant(p, "n", x + 14, G)
    act.plant(p, "f", x - 14, G)
    return p


# ------------------------------------------------------------------------------------------ the routine

# one touch per beat: (beat, what, leg). The sack flies between consecutive touches.
ROUTINE = [
    # bar 71, Hackerman: easy knees
    (0, "knee", "n"), (1, "knee", "f"), (2, "knee", "n"), (3, "instep", "f"),
    # bar 72, Hellfire (the wipe passes over him and the sack just after the bar line): feet
    (4, "instep", "n"), (5, "instep", "f"), (6, "knee", "n"), (7, "instep", "f"),
    # bar 73, Hyperborea: a header off the fog
    (8, "header", None), (9, "knee", "n"), (10, "instep", "f"), (11, "knee", "n"),
    # bar 74, Vaporwave: behind the back without looking
    (12, "heel", "f"), (13, "instep", "n"), (14, "knee", "f"), (15, "instep", "n"),
    # bar 75, Zalgo: a header, his head glitches, he checks whether anyone saw (still juggling, not looking)
    (16, "header", None), (17, "instep", "n"), (18, "instep", "f"), (19, "knee", "n"),
    # bar 76, Golden Era: up high, and it comes down onto his ring head and stays there
    (20, "big", "n"),
]
STALL = 22.0          # the sack lands on his head (bar 77 beat 3) and stays balanced
TIP = 24.0            # the outro's downbeat (bar 77): he tips his head, it drops into his hand, and it is gone


def contact_point(act, f, what, leg):
    p = act.poses[f]
    if what == "header":
        hx, hy = act.bone(p, "head")
        return hx, hy - S.rig.body()["lengths"]["head_r"] * SC - R + 4
    if what == "knee":
        x, y = act.bone(p, "knee_" + leg)
        return x, y - R - 4
    if what == "heel":
        x, y = act.bone(p, "ankle_" + leg)
        return x, y - R
    tx, ty = act.bone(p, "toe_" + leg)
    ax, ay = act.bone(p, "ankle_" + leg)
    return (tx + ax) / 2, min(ty, ay) - R - 3


def build():
    act = A.Actor("roulette", X, G, SC, facing=1, seed=21)
    act.ground = G
    k = A.Actor.key
    for beat, what, leg in ROUTINE:
        b0 = beat - 0.22
        # recover between touches: a light stance, eyes on the sack
        k(act, b0 - 0.25, stand(act, eyes="focus", gaze_x=0.2, gaze_y=0.3, head=6))
        if what == "header":
            k(act, b0, stand(act, eyes="focus", gaze_y=1.0, head=-10, neck=-6), ease="out")
            k(act, beat, header(act))
        elif what == "heel":
            k(act, b0, kick(act, "heel", leg, knee_f=-60, leg_f=-20, eyes="half", gaze_x=0.8), ease="out")
            k(act, beat, kick(act, "heel", leg, eyes="half", gaze_x=0.8))
        else:
            lead = {"knee": dict(leg=40, knee=-60), "instep": dict(leg=18, knee=-30), "big": dict(leg=50, knee=-60)}[what]
            k(act, b0, kick(act, what, leg, **{"leg_" + leg: lead["leg"], "knee_" + leg: lead["knee"]},
                            eyes="focus", gaze_y=-0.6, head=12), ease="out")
            k(act, beat, kick(act, what, leg, eyes="focus" if what != "big" else "wide", gaze_y=-0.5, head=10))
    # the Zalgo bar: the glitch on the header, then the glance at us while the feet keep going
    k(act, 16.3, stand(act, eyes="half", gaze_x=-0.2, gaze_y=0.0, head=0, turn=0.15, fx_glitch=1.0))
    k(act, 16.6, stand(act, eyes="half", gaze_x=-0.1, gaze_y=0.1, head=-4, turn=0.1, fx_glitch=0.0))
    k(act, 16.75, kick(act, "instep", "n", leg_n=18, knee_n=-30, eyes="half", gaze_x=-0.1, gaze_y=0.1, turn=0.15),
      ease="out")
    k(act, 17.0, kick(act, "instep", "n", eyes="half", gaze_x=-0.1, gaze_y=0.1, turn=0.15))
    # the finish: watching it come down, a small step under it, and it lands on his head: stillness
    k(act, 20.4, stand(act, eyes="focus", gaze_y=1.0, head=-12, neck=-6))
    k(act, 21.6, stand(act, eyes="focus", gaze_y=1.0, head=-6, neck=-2, arm_n=30, elbow_n=20, arm_f=-30, elbow_f=20))
    k(act, 22.0, stand(act, eyes="closed", gaze_y=0.4, head=0, arm_n=34, elbow_n=20, arm_f=-34, elbow_f=20, fx_excite=0.4))
    k(act, 22.15, stand(act, eyes="happy", gaze_y=0.4, head=0, arm_n=34, elbow_n=20, arm_f=-34, elbow_f=20))
    k(act, 23.5, stand(act, eyes="happy", gaze_y=0.4, head=0, arm_n=26, elbow_n=20, arm_f=-26, elbow_f=20))
    # the tip, on the outro's downbeat: head forward, the near hand comes up and catches it; it pops; hands
    # behind his back; a small nod to himself
    k(act, TIP - 0.2, act.reach(stand(act, eyes="open", gaze_x=0.6, gaze_y=-0.6, head=26, neck=10), "n", X + 62, G - 150))
    k(act, TIP + 0.2, act.reach(stand(act, eyes="open", gaze_x=0.6, gaze_y=-0.6, head=14, neck=4), "n", X + 58, G - 140))
    k(act, TIP + 0.6, stand(act, p=base(act, base="hands_behind", eyes="happy", head=6, turn=0.55)))
    k(act, TIP + 1.6, stand(act, p=base(act, base="hands_behind", eyes="closed", head=16, turn=0.55)))
    k(act, TIP + 2.0, stand(act, p=base(act, base="hands_behind", eyes="happy", head=4, turn=0.55)))
    k(act, NB, stand(act, p=base(act, base="hands_behind", eyes="happy", head=4, turn=0.55)))
    for bb in (5.6, 13.4, 22.9, 26.7):
        act.blink(bb)
    act.mark(TIP + 0.12, "puff", 0.6, at="hand_n", dx=0.0, dy=0.0)
    act.run(NB)

    # the sack
    sk = A.Sack(None)
    pts = []
    for beat, what, leg in ROUTINE:
        pts.append((beat, contact_point(act, A.fr(beat), what, leg)))
    for (b0, p0), (b1, p1) in zip(pts, pts[1:]):
        apex = min(p0[1], p1[1]) - (150 if b1 - b0 >= 1 else 90)
        sk.fly(b0, b1, (lambda p=p0: p), (lambda p=p1: p), apex)
    head_top = lambda bt: _on_head(act, bt)  # noqa: E731
    sk.fly(20.0, STALL, (lambda p=pts[-1][1]: p), (lambda: _on_head(act, STALL)), 560)
    sk.hold(STALL, TIP, head_top)
    sk.hold(TIP, TIP + 0.12, lambda bt: _drop(act, bt))
    sk.rest(TIP + 0.12, NB, (-200, -200))          # gone (popped out of existence)
    sk.resolve()
    return act, sk


def _on_head(act, beat):
    hx, hy = act.bone(act.poses[min(A.fr(beat), NF - 1)], "head")
    return hx, hy - S.rig.body()["lengths"]["head_r"] * SC - R + 5


def _drop(act, beat):
    u = (beat - TIP) / 0.12
    p0 = _on_head(act, TIP)
    hx, hy = act.bone(act.poses[min(A.fr(beat), NF - 1)], "hand_n")
    return p0[0] + (hx - p0[0]) * u, p0[1] + (hy - 8 - p0[1]) * u ** 2


# ------------------------------------------------------------------------------------------ frames

_ACT = _SK = None


def sack_layer(dk, beat):
    (x, y), (vx, vy), sq = _SK.at(beat)
    if x < -100:
        return None
    import pass_clip as P
    P.R = R
    P.SACK_AT = _SK.at
    P.IN, P.OUT = "hackerman", "hellfire"
    return lambda img: P.draw_sack_anim(img, dk, x, y, vx, vy, sq, beat)


def draw_one(f, dk):
    """Him and the sack in one deck, on transparency: (premultiplied rgb, alpha) float arrays."""
    import numpy as np
    beat = f / A.FPB
    ch = _ACT.char(f, deck=dk.id)
    s, c = S.layer()
    B, p = S.draw_character(c, ch, dk, SC)
    rgb, a = S.surf_rgba(s)
    # rim light in the deck's color on his own pixels (no background to wrap light from)
    d = 2
    sh = np.roll(np.roll(a, d, 0), d, 1)
    rim = np.clip(a - sh, 0, 1) * a
    rim = S.blur(rim, 0.6)
    rgb = rgb + np.array(dk.rim(), np.float32) * (rim * 0.5)[..., None] * a[..., None]
    # bloom of his bright parts, as premultiplied glow
    lum = rgb.max(axis=2)
    hot = np.clip((lum - 0.6) / 0.4, 0, 1)[..., None] * rgb
    bl = S.blur(hot, 1.8 * SC) * 0.42 + S.blur(hot, 5 * SC) * 0.35
    bl_a = np.clip(bl.max(axis=2), 0, 1)
    rgb = rgb + bl * (1 - a)[..., None]
    a = np.clip(a + bl_a * (1 - a) * 0.9, 0, 1)
    # the sack, over him
    sl = sack_layer(dk, beat)
    if sl is not None:
        base_ = np.zeros((S.H, S.W, 3), np.float32)
        srgb = sl(base_)                       # drawn over black = premultiplied rgb
        # recover alpha: the sack layer drawn over white gives the other end of the over() line
        white = sl(np.ones((S.H, S.W, 3), np.float32))
        sa = np.clip(1 - (white - srgb).mean(axis=2), 0, 1)
        rgb = srgb + rgb * (1 - sa)[..., None]
        a = sa + a * (1 - sa)
    return rgb, a, B, p, ch


def frame_rgba(f):
    """The overlay for frame f: premultiplied RGBA uint8."""
    import numpy as np
    t = f / A.FPS
    q, d0, d1 = wipe_front(t)
    if q is None:
        rgb, a, B, p, ch = draw_one(f, S.deck(d0))
        glow = S.deck(d0).glow()
    else:
        r0, a0, B, p, ch = draw_one(f, S.deck(d0))
        r1, a1, _, _, _ = draw_one(f, S.deck(d1))
        pw = S.prism()
        db = (q - pw.q) * pw.wh
        m = S.smoothstep(-1.5, 1.5, db)          # the new deck up and left of the front
        rgb = r0 * (1 - m[..., None]) + r1 * m[..., None]
        a = a0 * (1 - m) + a1 * m
        # the front's light where it crosses him (the live wipe draws its line on the desktop under him)
        lk = np.exp(-np.abs(db) / (2 * pw.k)) * float(S.smoothstep(-0.04, 0.0, q) * (1 - S.smoothstep(0.9, 1.06, q)))
        tint = S._spec_at(S.deck(d1).rainbow, pw.q)
        rgb = rgb + (lk[..., None] * (0.6 + 0.5 * tint)) * a[..., None]
        glow = S.deck(d1).glow() if q > (X + G - 150) / (S.W + S.H) else S.deck(d0).glow()
    # his head's light on what is around him, and a contact shadow under planted feet, behind him
    hx, hy, hr, F = S.head_screen(ch, B, p, SC)
    s, c = S.layer()
    for side in ("n", "f"):
        ax, ay = F(getattr(B, "ankle_" + side))
        tx, ty = F(getattr(B, "toe_" + side))
        fx, fy = (ax + tx) / 2, max(ay, ty)
        h = G - fy
        if -4 * SC < h < 6 * SC:
            on = max(0.0, 1 - max(0.0, h) / (6 * SC))
            c.save()
            c.translate(fx, G - 2)
            c.scale(7.5 * SC, 7.5 * SC * 0.16)
            g = S.cairo.RadialGradient(0, 0, 0, 0, 0, 1)
            g.add_color_stop_rgba(0, 0, 0, 0.02, 0.55 * on)
            g.add_color_stop_rgba(1, 0, 0, 0.02, 0)
            c.set_source(g)
            c.arc(0, 0, 1, 0, 2 * math.pi)
            c.fill()
            c.restore()
    if sum(glow) > 0:
        g = S.cairo.RadialGradient(hx, hy + hr * 0.4, hr * 0.3, hx, hy + hr * 0.4, hr * 5)
        g.add_color_stop_rgba(0, glow[0], glow[1], glow[2], 0.09)
        g.add_color_stop_rgba(1, glow[0], glow[1], glow[2], 0)
        c.set_source(g)
        c.paint()
    under, ua = S.surf_rgba(s)
    rgb = rgb + under * (1 - a)[..., None]
    a = a + ua * (1 - a)
    out = np.zeros((S.H, S.W, 4), np.uint8)
    out[..., :3] = (np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8)
    out[..., 3] = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    return out


_PLATE = {}


def plate(deck_id):
    """A plain stand-in desktop for the preview: the deck's wallpaper, the two windows' glass, the bar."""
    if deck_id not in _PLATE:
        import numpy as np
        u = 1.5
        sc = {"deck": deck_id, "u": 4.0, "wall": {"zoom": 1.0, "dof": 0.0, "haze": 0.05}, "t": 0.0,
              "windows": [{"x0": 64 * u, "x1": 504 * u, "y": 76 * u, "bottom": 516 * u, "content": "player", "seed": 4,
                           "r": 12},
                          {"x0": 524 * u, "x1": 1216 * u, "y": 76 * u, "bottom": 516 * u, "content": "terminal", "r": 12,
                           "lines": ["bro ride the " + S.deck(deck_id).title.lower() + " deck"]}],
              "chars": []}
        img = S.env_pass(sc, deck_id)
        img[:int(36 * u)] = img[:int(36 * u)] * 0.35 + 0.02
        _PLATE[deck_id] = img
    return _PLATE[deck_id]


def preview(f):
    import numpy as np
    t = f / A.FPS
    q, d0, d1 = wipe_front(t)
    if q is None:
        bg = plate(d0)
    else:
        env = S.wipe_env((t - _wipe_start(t)) * 1000 / S.prism().stretch)
        bg = S.prism_hold(plate(d0), plate(d1), env, S.deck(d1).rainbow)
    o = frame_rgba(f).astype(np.float32) / 255
    img = o[..., :3] + bg * (1 - o[..., 3:4])
    return (np.clip(S.grade(img, f, 0.25), 0, 1) * 255 + 0.5).astype(np.uint8)


def _wipe_start(t):
    pw = S.prism()
    center = float(S._PWM.front_time_for(0.5)) * pw.stretch / 1000.0
    for bi in WIPE_BARS:
        ts = bi * 4 * A.BEAT - center
        if 0 <= t - ts < S._PWM.CRUISE_END * pw.stretch / 1000:
            return ts
    return 0.0


def roulette_json(path):
    p = _ACT.poses[0]
    hx, hy = _ACT.bone(p, "head")
    qh, qf = (hx + hy) / (S.W + S.H), (X + G) / (S.W + S.H)
    wipes = []
    for bi in WIPE_BARS:
        tb = bi * 4 * A.BEAT
        wipes.append({"show_bar": SHOW_BAR0 + bi, "from": DECKS[bi - 1], "to": DECKS[bi], "bar_line_s": tb,
                      "front_reaches_his_head_s": round(tb + front_reaches(qh), 4),
                      "front_reaches_his_feet_s": round(tb + front_reaches(qf), 4)})
    data = {
        "_comment": "Little Bro's roulette overlay. Frame 0 = show bar 71 beat 1 (the 82-bar sheet); 60 fps; 840 "
                    "frames (bars 71-77). "
                    "Premultiplied RGBA. His head and the sack change deck exactly where each Prism wipe's front "
                    "passes over them (prism_wipe.py: q = (x + y) / (w + h), the front crosses q = 0.5 on the bar "
                    "line, stretch 1.25). Written by showoff/film/bruddy/roulette_clip.py.",
        "clip": "bruddy-roulette.mov", "frames": NF, "fps": A.FPS, "show_bar_at_frame_0": SHOW_BAR0,
        "stands": {"px": [X, G], "logical": [X / 1.5, G / 1.5],
                   "why": "the open strip under the windows, on the screen's bottom edge, centered: clear of the "
                          "player and terminal content and of the deck name at the lower left; about 260 px tall"},
        "decks_by_bar": {str(SHOW_BAR0 + i): d for i, d in enumerate(DECKS)},
        "wipes": wipes,
        "beats": [{"beat": b, "show_bar": SHOW_BAR0 + int(b // 4), "beat_in_bar": b % 4 + 1, "touch": w}
                  for b, w, _ in ROUTINE] + [
            {"beat": STALL, "show_bar": SHOW_BAR0 + int(STALL // 4), "beat_in_bar": STALL % 4 + 1,
             "touch": "the sack lands on his ring head and stays"},
            {"beat": TIP, "show_bar": SHOW_BAR0 + int(TIP // 4), "beat_in_bar": TIP % 4 + 1,
             "touch": "he tips it into his hand; it pops out of existence"}],
        "music": "nothing needed: the roulette's own per-bar mixes; touches are on the beats",
    }
    with open(path, "w") as fh:
        json.dump(data, fh, indent=1)
        fh.write("\n")


KEY_MOMENTS = {"a-hellfire-wipe": (110, 150), "b-zalgo-glance": (470, 530), "c-goldenera-stall": (590, 690),
               "d-tip": (700, 800)}


def main():
    global _ACT, _SK
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--frames", default=None)
    ap.add_argument("--quick", action="store_true", help="preview every 2nd frame only, no overlay file")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--resume", action="store_true", help="keep finished chunks of an interrupted render")
    args = ap.parse_args()
    out = os.path.abspath(args.outdir)
    os.makedirs(out, exist_ok=True)
    S.setup(out)
    t0 = time.time()
    _ACT, _SK = build()
    roulette_json(os.path.join(HERE, "roulette.json"))
    print("built %.1fs" % (time.time() - t0), flush=True)
    from PIL import Image
    if args.frames:
        for f in [int(x) for x in args.frames.split(",")]:
            Image.fromarray(preview(f)).save(os.path.join(out, "roulette-f%03d.png" % f))
            print("frame", f, "%.1fs" % (time.time() - t0), flush=True)
        return
    import pass_clip as P
    if not args.quick:
        path = os.path.join(out, "bruddy-roulette.mov")
        A.render_video(frame_rgba, NF, path, alpha=True, workers=args.workers, resume=args.resume)
        P.sheets(path, out, "bruddy-roulette", None, alpha=True, moments=KEY_MOMENTS, nf=NF)
    path = os.path.join(out, "bruddy-roulette-preview.mp4")
    A.render_video(preview, NF, path, workers=args.workers, resume=args.resume)
    P.sheets(path, out, "bruddy-roulette-preview", None, moments=KEY_MOMENTS, nf=NF)
    print("done %.0fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
