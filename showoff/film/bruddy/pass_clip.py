#!/usr/bin/env python3
"""Pass: Little Bro's hero clip. Two actors, one hacky sack, the Prism front stopped halfway across the desk as a
net between Hackerman (up and left of it) and Hellfire (down and right). Whichever side of the line you are on,
that is your deck: the sack, and the actors too (the front repaints them the way it repaints everything else).
Six bars at 120 BPM: 720 frames at 60 fps, 1920x1080.

usage: nice -n 10 python3 -I -B pass_clip.py OUTDIR [--quick] [--frames 0,300,600] [--json PATH]

  (default)   OUTDIR/bruddy-pass.mp4 (h264 crf 14, yuv420p, no audio), OUTDIR/bruddy-pass-sheet16.png and
              OUTDIR/bruddy-pass-key-*.png (every frame across each key moment)
  --quick     a fast animation test (flat decks, no lighting): OUTDIR/pass-quick.mp4 at 960x540, and its sheets
  --frames    only these frames, as PNGs (review)
  --json      write the beat map for the score (default: pass.json next to this file)

The beat map below (BEATS) is the single source of the timing: the poses, the sack's contacts and crossings, the
front, the effects and pass.json are all built from it.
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

BARS = 6
NB = BARS * 4                     # beats
NF = NB * A.FPB                   # frames (720)
G = 900.0                         # the window top they stand on (one window spanning the desk)
SC = 4.8                          # px per rig unit: he stands about 460 px tall
L = 1650.0                        # the net: x + y = L (the Prism front held at q = L / (W + H))
QN = None                         # set in build(): L / (W + H)
R = 32.0                          # the sack's radius on film
IN, OUT = "hackerman", "hellfire"  # incoming (up-left of the front) and outgoing decks
AX, BX = 600.0, 1500.0            # A starts on the left (Hackerman once the front arrives), B on the right
AX2, BX2 = 1380.0, 820.0          # where they land after the missed hug (each in the other's deck)
MEET = (1095.0, 555.0)            # the hug: where their heads meet, on the line (x + y = L)
HUG_A, HUG_B = 1252.0, 940.0      # where they stand in the hug (pelvis x)
A_END, B_END = MEET[0] + 255, MEET[0] - 215   # where they come down after it (apart, clear of the sack)
T_REL = 20.5                      # beat at which the front moves on

# the beat map (beats from the clip's start; events for the score are generated from it, see pass_json())
EVENTS = [
    (0.0, "start", OUT, "the Prism front sets off from the top-left corner; on the Hellfire desk a code-headed "
                        "Little Bro (red code) and a fire-headed one"),
    (0.5, "repaint", IN, "the front passes over the code Little Bro and the sack in his hand: green code, a code sack"),
    (1.25, "hold", None, "the front comes to rest halfway across the desk: the net"),
    (2.0, "notice", None, "they spot each other across the line"),
    (3.0, "nod", None, "a nod; returned on 3.5"),
    (4.0, "kick", None, "left: the sack off his knee, a lob over the line"),
    (5.5, "cross", OUT, "the sack crosses the line: it turns to fire"),
    (6.0, "kick", None, "right: off his foot, straight up"),
    (7.0, "kick", None, "right: a volley back"),
    (7.5, "cross", IN, "the sack crosses: code"),
    (8.0, "kick", None, "left: off the knee, high over the right Little Bro's head"),
    (8.5, "cross", OUT, "crosses: fire"),
    (9.0, "kick", None, "right: a heel flick behind his back, without looking"),
    (9.5, "cross", IN, "crosses: code"),
    (10.0, "kick", None, "left: a header off his code head"),
    (10.5, "cross", OUT, "crosses: fire"),
    (11.0, "kick", None, "right: he sends it sky-high"),
    (11.5, "cross", IN, "on its way up it crosses: code"),
    (11.25, "arms", None, "both throw their arms wide (come here): a hug, held through the leap"),
    (12.0, "leap", None, "they leap at each other, arms wide"),
    (12.5, "swap", None, "the miss: one sails over the other, arms closing on air; the line repaints each of them"),
    (13.0, "land", None, "each lands in the other's deck hugging himself, eyes shut, smiling"),
    (13.5, "look", None, "eyes open on empty arms; then each checks his recolored head, completely seriously"),
    (14.0, "stop", "none", "the sack lands exactly on the line, half code, half fire: the music stops"),
    (14.5, "turn", None, "they turn around and regard each other"),
    (15.5, "nod", None, "a slow approving nod (green fire to red code), returned on 16.0"),
    (16.5, "windup", "none", "the second try: arms wide again, two slow, sincere steps toward each other (the build)"),
    (19.5, "pause", None, "a breath: they look at each other"),
    (20.0, "drop", "both", "the drop: the hug, heads together on the line; fire and code go up together, hearts"),
    (20.25, "type", None, "the code head types \"> nice._\" (through 21.0)"),
    (20.5, "release", IN, "the front moves on and finishes: everything is Hackerman, the code Little Bro green again"),
    (20.5, "pats", None, "back pats on 20.5 and 21.0, held until 21.75"),
    (21.75, "let go", None, "they let go, a small nod each"),
    (22.5, "sit", None, "they sit down on the window, green code beside green fire"),
    (24.0, "end", IN, "end of the clip (the show continues on Hackerman)"),
]
EVENTS.sort(key=lambda e: e[0])
CROSS = [b for b, kind, _, _ in EVENTS if kind == "cross"]


# ------------------------------------------------------------------------------------------ poses

def base(act, **ch):
    p = act.full(eyes=ch.pop("eyes", "open"), turn=ch.pop("turn", 0.6), **ch)
    return p


def stand(act, x, p=None, spread=15, **ch):
    p = p or base(act, **ch)
    f = act.f * (1 if p.get("facing", 1) >= 0 else -1)
    act.place(p, x, G - _hip(p))
    act.plant(p, "n", x + f * spread, G)
    act.plant(p, "f", x - f * spread, G)
    return p


_HIP = {}


def _hip(p):
    """Pelvis height above the ground in px for a pose's root_y (via the adapted root)."""
    kl, fa, fb = S.rig.body_k()[0], S.rig.foot_y(S.rig.author_body()), S.rig.foot_y()
    return ((p["root_y"] - fa) * kl + fb) * SC


def kick_pose(act, x, kind, **ch):
    """Standing on the far leg (planted at x), the near leg kicking."""
    sets = {
        "knee": dict(leg_n=86, knee_n=-92, foot_n=12, spine=-4, arm_n=-38, elbow_n=30, arm_f=52, elbow_f=40),
        "instep": dict(leg_n=42, knee_n=-58, foot_n=-6, spine=-2, arm_n=-42, elbow_n=24, arm_f=48, elbow_f=30),
        "volley": dict(leg_n=74, knee_n=-18, foot_n=22, spine=-12, arm_n=-52, elbow_n=20, arm_f=62, elbow_f=30),
        "heel": dict(leg_n=-48, knee_n=-112, foot_n=0, spine=20, bend=6, arm_n=40, elbow_n=20, arm_f=-50, elbow_f=20),
        "big": dict(leg_n=108, knee_n=-6, foot_n=30, spine=-20, arm_n=-62, elbow_n=20, arm_f=72, elbow_f=20),
        "header": dict(leg_n=4, knee_n=-10, spine=-6, neck=-14, head=-22, arm_n=60, elbow_n=30, arm_f=-58, elbow_f=30),
    }[kind]
    sets.update(ch)
    p = base(act, **sets)
    f = act.f * (1 if p.get("facing", 1) >= 0 else -1)
    act.place(p, x, G - _hip(p) + (6 if kind != "header" else -10))
    act.plant(p, "f", x - f * 6, G)
    if kind == "header":
        act.plant(p, "n", x + f * 16, G)
    else:
        act.free(p, "n")
    return p


def crouch(act, x, depth=34, **ch):
    sets = dict(spine=18, bend=6, arm_n=-50, elbow_n=20, arm_f=-44, elbow_f=20, eyes="focus")
    sets.update(ch)
    p = base(act, **sets)
    f = act.f * (1 if p.get("facing", 1) >= 0 else -1)
    act.place(p, x, G - _hip(p) + depth)
    act.plant(p, "n", x + f * 20, G)
    act.plant(p, "f", x - f * 20, G)
    return p


def air(act, x, y, tuck=1.0, **ch):
    sets = dict(leg_n=50 * tuck, knee_n=-100 * tuck, leg_f=22 * tuck, knee_f=-80 * tuck, spine=-6,
                ik_foot_n_w=0.0, ik_foot_f_w=0.0)
    sets.update(ch)
    p = base(act, **sets)
    act.place(p, x, y)
    return p


def sit(act, x, **ch):
    s0 = {k: v for k, v in S.rig.Clip.load("sit_idle").sample(1.0).items() if not k.startswith("_") and k != "facing"}
    s0.update(dict(ik_foot_n_w=0.0, ik_foot_f_w=0.0, turn=0.5))
    s0.update(ch)
    p = act.full(base=[], **s0)
    act.place(p, x, G - 2.8 * SC)
    p["root_y"] = s0["root_y"]
    return p


# ------------------------------------------------------------------------------------------ the clip

class Clip:
    pass


def build():
    global QN
    QN = L / (S.W + S.H)
    a = A.Actor("A", AX, G, SC, facing=1, seed=11)
    b = A.Actor("B", BX, G, SC, facing=-1, seed=12)
    # who is who is the head's shape: A is code, B is fire. Which side of the line he is on is its colors (the
    # front repaints the world, him included): fire in Hackerman's greens, code in Hellfire's reds.
    H = S.heads.HEADS["decks"]
    fire_green = S.film_palette("film-hackerman-fire", IN, rainbow=["#004a12", "#00a83a", "#00ff41", "#8bffb5", "#e4ffe9"])
    code_red = S.film_palette("film-hellfire-code", OUT, accent2="#ffb347")
    a.head_opts, a.head_deck = dict(H[IN]), {IN: IN, OUT: code_red}
    b.head_opts, b.head_deck = dict(H[OUT]), {IN: fire_green, OUT: OUT}
    a.ground = b.ground = G
    k = A.Actor.key

    # ---------------- A (starts left)
    hold_hand = (AX + 74, G - 205)

    def a_hold(p):
        return a.reach(p, "n", *hold_hand)
    k(a, 0.0, a_hold(stand(a, AX, eyes="open", gaze_x=0.4, gaze_y=-0.4, head=8, arm_f=-10)))
    k(a, 0.75, a_hold(stand(a, AX, eyes="open", gaze_x=0.4, gaze_y=-0.4, head=8, arm_f=-10)))
    k(a, 1.0, a_hold(stand(a, AX, eyes="wide", gaze_x=0.0, gaze_y=1.0, head=-24, neck=-10, turn=0.45, arm_f=-14)))
    k(a, 1.5, a_hold(stand(a, AX, eyes="wide", gaze_x=0.0, gaze_y=1.0, head=-26, neck=-10, turn=0.45, arm_f=-14)))
    k(a, 1.75, a_hold(stand(a, AX, eyes="happy", gaze_x=0.2, gaze_y=0.0, head=12, turn=0.5, arm_f=-10)))
    k(a, 2.0, a_hold(stand(a, AX, eyes="open", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.55, arm_f=-10)))
    k(a, 2.9, a_hold(stand(a, AX, eyes="open", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.55, arm_f=-10)))
    k(a, 3.0, a_hold(stand(a, AX, eyes="open", gaze_x=0.8, gaze_y=0.2, head=16, turn=0.55, arm_f=-10)))
    k(a, 3.25, a_hold(stand(a, AX, eyes="open", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.55, arm_f=-10)))
    toss = (AX + 84, G - 245)
    k(a, 3.5, a.reach(stand(a, AX, eyes="focus", gaze_x=0.5, gaze_y=-0.2, head=8, turn=0.6), "n", *toss))
    k(a, 3.8, kick_pose(a, AX, "knee", leg_n=40, knee_n=-60, eyes="focus", gaze_y=-0.6, head=12), ease="out")
    k(a, 4.0, kick_pose(a, AX, "knee", eyes="focus", gaze_x=0.5, gaze_y=-0.3, head=10))
    k(a, 4.4, stand(a, AX, eyes="open", gaze_x=0.7, gaze_y=0.6, head=-6, turn=0.6))
    k(a, 5.5, stand(a, AX, eyes="open", gaze_x=0.8, gaze_y=0.2, head=0, turn=0.6))
    k(a, 7.4, stand(a, AX, eyes="focus", gaze_x=0.8, gaze_y=0.0, head=4, turn=0.6))
    k(a, 7.8, kick_pose(a, AX, "knee", leg_n=50, knee_n=-70, eyes="focus", gaze_x=0.6, head=8), ease="out")
    k(a, 8.0, kick_pose(a, AX, "knee", eyes="focus", gaze_x=0.6, gaze_y=0.3, head=4))
    k(a, 8.4, stand(a, AX, eyes="open", gaze_x=0.7, gaze_y=0.7, head=-10))
    k(a, 9.4, stand(a, AX, eyes="focus", gaze_x=0.4, gaze_y=0.9, head=-12))
    k(a, 9.85, kick_pose(a, AX, "header", head=-6, neck=-4, eyes="focus", gaze_y=1.0), ease="out")
    k(a, 10.0, kick_pose(a, AX, "header", eyes="closed"))
    k(a, 10.3, stand(a, AX, eyes="open", gaze_x=0.8, gaze_y=0.4, head=-6))
    k(a, 11.0, stand(a, AX, eyes="open", gaze_x=0.5, gaze_y=1.0, head=-24, neck=-8))
    # the first try: arms thrown wide ("come here"), held; the leap; the arms close on air; a hug of himself
    k(a, 11.15, stand(a, AX, eyes="happy", gaze_x=0.9, gaze_y=0.2, head=0))
    k(a, 11.35, wide(a, AX, eyes="happy", gaze_x=0.9))
    k(a, 11.85, wide(a, AX, eyes="happy", gaze_x=0.9, depth=18))
    leap(a, 12.0, 13.0, AX, AX2, apex=470, arms="hug")
    k(a, 13.0, self_hug(a, AX2, depth=30))
    k(a, 13.4, self_hug(a, AX2))
    k(a, 13.5, self_hug(a, AX2, eyes="wide", mouth="none", gaze_y=-0.8, head=14))
    k(a, 13.75, feel_head(a, AX2, eyes="wide", head=-26, neck=-10))
    k(a, 14.25, feel_head(a, AX2, eyes="wide", head=-30, neck=-12, dy=-12))
    k(a, 14.4, stand(a, AX2, eyes="open", gaze_x=-0.6, gaze_y=0.0, head=0, turn=0.05))
    turn_to(a, 14.5, AX2, -1)
    k(a, 15.0, stand(a, AX2, p=base(a, facing=-1, eyes="open", gaze_x=0.8, gaze_y=0.1, turn=0.6)))
    k(a, 15.4, stand(a, AX2, p=base(a, facing=-1, eyes="half", gaze_x=0.8, gaze_y=0.1, turn=0.6)))
    k(a, 15.75, stand(a, AX2, p=base(a, facing=-1, eyes="half", gaze_x=0.8, gaze_y=0.4, head=18, turn=0.6)))
    k(a, 16.1, stand(a, AX2, p=base(a, facing=-1, eyes="open", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.6)))
    approach(a, AX2, HUG_A, -1)
    k(a, 21.75, hug(a, HUG_A, -1, eyes="happy", pat=0.0))
    k(a, 22.1, stand(a, HUG_A + 40, p=base(a, facing=-1, eyes="happy", gaze_x=0.8, head=10, turn=0.55)))
    k(a, 22.4, stand(a, HUG_A + 40, p=base(a, facing=-1, eyes="open", gaze_x=0.8, head=0, turn=0.55)))
    k(a, 23.3, sit(a, HUG_A + 40, facing=-1, eyes="happy", mouth="smile", gaze_x=0.5))
    k(a, 24.0, sit(a, HUG_A + 40, facing=-1, eyes="happy", mouth="smile", gaze_x=0.5))
    for bb in (2.6, 6.6, 15.2, 18.6, 22.8):
        a.blink(bb)
    a.mark(12.45, "swish", 0.5, at="hand_n", dx=0.0, dy=0.0)
    a.mark(20.05, "heart", 1.1, at="head", dx=0.5, dy=1.25)

    # ---------------- B (starts right)
    k(b, 0.0, stand(b, BX, p=base(b, base="hands_behind", eyes="half", gaze_x=-0.2, gaze_y=0.3, head=6, turn=0.7)))
    k(b, 1.9, stand(b, BX, p=base(b, base="hands_behind", eyes="half", gaze_x=-0.2, gaze_y=0.3, head=6, turn=0.7)))
    k(b, 2.0, stand(b, BX, p=base(b, base="hands_behind", eyes="wide", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.6)))
    k(b, 2.6, stand(b, BX, p=base(b, base="hands_behind", eyes="open", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.6)))
    k(b, 3.5, stand(b, BX, p=base(b, base="hands_behind", eyes="half", gaze_x=0.8, gaze_y=0.3, head=16, turn=0.6)))
    k(b, 3.8, stand(b, BX, eyes="open", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.6))
    k(b, 4.5, stand(b, BX, eyes="open", gaze_x=0.6, gaze_y=0.9, head=-16, turn=0.6))
    k(b, 5.6, stand(b, BX, eyes="focus", gaze_x=0.3, gaze_y=-0.5, head=10, turn=0.6))
    k(b, 5.85, kick_pose(b, BX, "instep", leg_n=20, knee_n=-30, eyes="focus", gaze_y=-0.8, head=14), ease="out")
    k(b, 6.0, kick_pose(b, BX, "instep", eyes="focus", gaze_y=-0.8, head=14))
    k(b, 6.3, stand(b, BX, eyes="focus", gaze_x=0.1, gaze_y=0.8, head=-12))
    k(b, 6.8, kick_pose(b, BX, "instep", leg_n=20, knee_n=-30, eyes="focus", gaze_y=-0.4, head=10), ease="out")
    k(b, 7.0, kick_pose(b, BX, "volley", eyes="focus", gaze_x=0.5, head=4))
    k(b, 7.35, stand(b, BX, eyes="open", gaze_x=0.8, head=0))
    k(b, 8.2, stand(b, BX, eyes="half", gaze_x=0.8, head=0, turn=0.65))
    k(b, 8.75, kick_pose(b, BX, "heel", leg_n=-20, knee_n=-60, eyes="half", gaze_x=0.8, head=-4), ease="out")
    k(b, 9.0, kick_pose(b, BX, "heel", eyes="half", gaze_x=0.8, head=-6))
    k(b, 9.35, stand(b, BX, eyes="half", gaze_x=0.8, head=0, turn=0.6))
    k(b, 10.4, stand(b, BX, eyes="focus", gaze_x=0.6, gaze_y=0.6, head=-8))
    k(b, 10.8, kick_pose(b, BX, "big", leg_n=50, knee_n=-60, eyes="focus", gaze_y=0.2), ease="out")
    k(b, 11.0, kick_pose(b, BX, "big", eyes="focus", gaze_x=0.2, gaze_y=0.9))
    k(b, 11.3, stand(b, BX, eyes="open", gaze_x=0.4, gaze_y=1.0, head=-26, neck=-10))
    k(b, 11.3, stand(b, BX, eyes="happy", gaze_x=0.9, gaze_y=0.2, head=0))
    k(b, 11.5, wide(b, BX, eyes="happy", gaze_x=0.9))
    k(b, 11.85, wide(b, BX, eyes="happy", gaze_x=0.9, depth=18))
    leap(b, 12.0, 13.0, BX, BX2, apex=815, arms="hug", dive=True, tuck=0.5)
    k(b, 13.0, self_hug(b, BX2, depth=30))
    k(b, 13.4, self_hug(b, BX2))
    k(b, 13.5, self_hug(b, BX2, eyes="wide", mouth="none", gaze_y=-0.8, head=14))
    k(b, 13.75, feel_head(b, BX2, eyes="wide", head=-26, neck=-10))
    k(b, 14.25, feel_head(b, BX2, eyes="wide", head=-30, neck=-12, dy=-12))
    k(b, 14.4, stand(b, BX2, eyes="open", gaze_x=-0.6, gaze_y=0.0, head=0, turn=0.05))
    turn_to(b, 14.5, BX2, -1)
    k(b, 15.0, stand(b, BX2, p=base(b, facing=-1, eyes="open", gaze_x=0.8, gaze_y=0.1, turn=0.6)))
    k(b, 15.25, stand(b, BX2, p=base(b, facing=-1, eyes="half", gaze_x=0.8, gaze_y=0.1, turn=0.6)))
    k(b, 15.5, stand(b, BX2, p=base(b, facing=-1, eyes="half", gaze_x=0.8, gaze_y=0.4, head=18, turn=0.6)))
    k(b, 15.85, stand(b, BX2, p=base(b, facing=-1, eyes="open", gaze_x=0.8, gaze_y=0.1, head=0, turn=0.6)))
    approach(b, BX2, HUG_B, -1)
    k(b, 21.75, hug(b, HUG_B, -1, eyes="happy", pat=0.0))
    k(b, 22.1, stand(b, HUG_B - 60, p=base(b, facing=-1, eyes="happy", gaze_x=0.8, head=10, turn=0.6)))
    k(b, 22.4, stand(b, HUG_B - 60, p=base(b, facing=-1, eyes="open", gaze_x=0.8, head=0, turn=0.6)))
    k(b, 23.3, sit(b, HUG_B - 60, facing=-1, eyes="closed", mouth="smile", gaze_x=0.5))
    k(b, 24.0, sit(b, HUG_B - 60, facing=-1, eyes="closed", mouth="smile", gaze_x=0.5))
    for bb in (1.2, 4.9, 9.7, 17.1, 22.2):
        b.blink(bb)
    b.mark(12.45, "swish", 0.5, at="hand_n", dx=0.0, dy=0.0)
    b.mark(20.15, "heart", 1.1, at="head", dx=-0.4, dy=1.3)
    b.mark(2.0, "ticks", 0.6, at="head", dx=0.75, dy=0.85)

    a.run(NB)
    b.run(NB)

    # ---------------- the sack
    sk = A.Sack(L)
    fa = lambda f, nm, dx=0.0, dy=0.0: (lambda: _off(a.bone_at(f, nm), dx, dy))  # noqa: E731
    fb = lambda f, nm, dx=0.0, dy=0.0: (lambda: _off(b.bone_at(f, nm), dx, dy))  # noqa: E731
    rest = (L - (G - R), G - R)                        # on the line, on the floor
    sk.hold(0.0, 3.5, lambda bt: _off(a.bone_at(A.fr(bt), "hand_n"), 6, -R + 4))
    sk.fly(3.5, 4.0, fa(A.fr(3.5), "hand_n", 6, -R + 4), fa(A.fr(4.0), "knee_n", 0, -R - 6), G - 330)
    sk.fly(4.0, 6.0, fa(A.fr(4.0), "knee_n", 0, -R - 6), fb(A.fr(6.0), "toe_n", 0, -R - 4), 340, cross=5.5)
    sk.fly(6.0, 7.0, fb(A.fr(6.0), "toe_n", 0, -R - 4), fb(A.fr(7.0), "toe_n", 0, -R - 4), 560)
    sk.fly(7.0, 8.0, fb(A.fr(7.0), "toe_n", 0, -R - 4), fa(A.fr(8.0), "knee_n", 0, -R - 6), 640, cross=7.5)
    sk.fly(8.0, 9.0, fa(A.fr(8.0), "knee_n", 0, -R - 6), fb(A.fr(9.0), "ankle_n", 0, -R), 210, cross=8.5)
    sk.fly(9.0, 10.0, fb(A.fr(9.0), "ankle_n", 0, -R), fa(A.fr(10.0), "head", 0, -S.rig.body()["lengths"]["head_r"] * SC - R + 8),
           250, cross=9.5)
    sk.fly(10.0, 11.0, fa(A.fr(10.0), "head", 0, -S.rig.body()["lengths"]["head_r"] * SC - R + 8),
           fb(A.fr(11.0), "toe_n", 0, -R - 4), 330, cross=10.5)
    sk.fly(11.0, 14.0, fb(A.fr(11.0), "toe_n", 0, -R - 4), lambda: rest, -900, cross=11.5)
    sk.rest(14.0, NB, rest, bounce=30)
    sk.resolve()
    c = Clip()
    c.a, c.b, c.sack = a, b, sk
    return c


def _off(p, dx, dy):
    return (p[0] + dx, p[1] + dy)


def leap(act, b0, b1, x0, x1, apex=None, arms_fwd=False, land_y=None, start_y=None, high_five=False, face=None,
         tuck=1.0, arms=None, dive=False):
    """Dense keys along a ballistic arc for the pelvis from x0 to x1 (screen), peaking at screen y `apex`
    (None: a straight rise to land_y, for the high five). Feet free in the air."""
    pf = {} if face is None else {"facing": face}
    y_stand = G - _hip(base(act))
    ys = start_y if start_y is not None else y_stand - 10
    ye = land_y if land_y is not None else y_stand + 30
    n = 8
    for i in range(n + 1):
        u = i / n
        bt = b0 + (b1 - b0) * u
        x = x0 + (x1 - x0) * u
        if apex is not None:
            # parabola through (0, ys), (1, ye) with its top at apex
            hmax = min(ys, ye) - apex
            y = ys + (ye - ys) * u - 4 * hmax * u * (1 - u)
        else:
            y = ys + (ye - ys) * (1 - (1 - u) ** 2) - 60 * math.sin(u * math.pi) * (1 if not high_five else 0.4)
        if high_five and i == n:
            p = hi5(act, x, y, face=face, eyes="happy")
        else:
            ex = dict(eyes="happy" if not high_five else "focus", gaze_x=0.8)
            if arms == "hug":                      # wide until they pass, then closing on nothing
                c = A.smooth01((u - 0.4) / 0.25)
                ex.update(turn=0.3, arm_n=100 - 54 * c, elbow_n=14 + 104 * c, arm_f=-100 + 140 * c,
                          elbow_f=14 + 110 * c, eyes="happy" if u < 0.7 else "closed")
                if dive:                           # the low one: a lunge, leaning far forward under the other
                    ex.update(spine=34 * math.sin(u * math.pi), head=-10)
            elif arms_fwd:
                ex.update(arm_n=95 - 30 * u, elbow_n=8, arm_f=-50, elbow_f=30)
            elif high_five:
                ex.update(arm_n=40 + 60 * u, elbow_n=30 - 20 * u, arm_f=-40, elbow_f=30)
            p = air(act, x, y, tuck=tuck * (0.4 + 0.6 * math.sin(u * math.pi)), **pf, **ex)
        act.key(bt, p, ease="linear")


def hi5(act, x, y, face=None, eyes="happy"):
    """The high five: in the air, leaning back so the heads stay apart, the near arm stretched to the meeting point."""
    pf = {} if face is None else {"facing": face}
    p = air(act, x, y, tuck=0.8, spine=-28, bend=-8, neck=-6, head=-6, eyes=eyes, gaze_x=0.9, uarm_n=1.75, farm_n=1.75,
            arm_f=-60, elbow_f=40, **pf)
    act.reach(p, "n", *MEET)
    return p


def wide(act, x, depth=0.0, **ch):
    """Arms thrown wide, up and out: "come here". Turned toward us so both arms read."""
    sets = dict(turn=0.18, arm_n=100, elbow_n=14, arm_f=-100, elbow_f=14, spine=-4, head=-6)
    sets.update(ch)
    p = stand(act, x, p=base(act, **sets))
    if depth:
        act.place(p, x, G - _hip(p) + depth)
        f = act.f * (1 if p.get("facing", 1) >= 0 else -1)
        act.plant(p, "n", x + f * 15, G)
        act.plant(p, "f", x - f * 15, G)
    return p


def self_hug(act, x, depth=0.0, **ch):
    """Landed with his arms wrapped around nothing (himself), eyes shut, smiling: he thinks he got the hug."""
    sets = dict(turn=0.35, arm_n=46, elbow_n=118, arm_f=40, elbow_f=124, spine=6, head=12, neck=4,
                eyes="closed", mouth="smile", torso_sq=0.96)
    sets.update(ch)
    p = stand(act, x, p=base(act, **sets))
    if depth:
        act.place(p, x, G - _hip(p) + depth)
        f = act.f * (1 if p.get("facing", 1) >= 0 else -1)
        act.plant(p, "n", x + f * 18, G)
        act.plant(p, "f", x - f * 18, G)
    return p


def hug(act, x, face, pat=0.0, **ch):
    """The hug: leaning in, head tilted onto the other's, arms around him; pat 0..1 lifts the near hand for a pat."""
    sets = dict(facing=face, turn=0.72, spine=11, bend=4, neck=6, head=12, eyes="closed", mouth="smile",
                arm_n=82 + 30 * pat, elbow_n=52 - 20 * pat, arm_f=74, elbow_f=66, squash=0.93, uarm_n=1.15,
                farm_n=1.15, uarm_f=1.15, farm_f=1.15)
    sets.update(ch)
    return stand(act, x, p=base(act, **sets), spread=17)


def approach(act, x0, x1, face):
    """The second try: arms wide again, two slow, sincere steps toward each other through the build, a pause to look
    at each other, and the hug on the drop (20.0); hold it with back pats, then let go (21.75)."""
    k = A.Actor.key
    xm = (x0 + x1) / 2
    k(act, 16.5, wide(act, x0, facing=face, eyes="happy", gaze_x=0.9))
    k(act, 16.9, wide(act, x0, facing=face, eyes="focus", gaze_x=0.9))
    step(act, 17.0, 17.9, x0, xm, face)
    step(act, 18.0, 18.9, xm, x1 + (x0 - x1) * 0.12, face)
    k(act, 19.2, wide(act, x1 + (x0 - x1) * 0.12, facing=face, eyes="open", gaze_x=0.9))
    k(act, 19.6, wide(act, x1 + (x0 - x1) * 0.12, facing=face, eyes="happy", gaze_x=0.9, spine=-8))
    k(act, 19.85, wide(act, x1 + (x0 - x1) * 0.06, facing=face, eyes="happy", gaze_x=0.9, spine=4))
    k(act, 20.0, hug(act, x1, face, fx_impact=0.6), ease="out")
    k(act, 20.25, hug(act, x1, face))
    for i, bt in enumerate((20.5, 20.75, 21.0, 21.25)):
        k(act, bt, hug(act, x1, face, pat=1.0 if i % 2 == 0 else 0.0))
    k(act, 21.5, hug(act, x1, face))


def step(act, b0, b1, x0, x1, face):
    """One slow step from x0 to x1: the back foot lifts and swings past, the body rises a little, arms stay wide."""
    k = A.Actor.key
    f = act.f * face
    pm = wide(act, (x0 + x1) / 2, facing=face, eyes="focus", gaze_x=0.9)
    act.place(pm, (x0 + x1) / 2, G - _hip(pm) - 8)
    act.plant(pm, "n", x0 + f * 15, G)
    act.free(pm, "f")
    pm["leg_f"], pm["knee_f"] = 30, -60
    k(act, (b0 + b1) / 2, pm)
    k(act, b1, wide(act, x1, facing=face, eyes="focus", gaze_x=0.9))


def feel_head(act, x, dy=0.0, **ch):
    """Both hands up to the sides of his head, eyes rolled up to look at it: checking his new colors."""
    sets = dict(gaze_x=0.0, gaze_y=1.0, turn=0.35, uarm_n=1.3, farm_n=1.3, uarm_f=1.3, farm_f=1.3)
    sets.update(ch)
    p = stand(act, x, p=base(act, **sets))
    hx, hy = act.bone(p, "head")
    r = S.rig.body()["lengths"]["head_r"] * SC
    act.reach(p, "n", hx + act.f * 0.95 * r, hy + 0.45 * r + dy, bend=1.0)
    act.reach(p, "f", hx - act.f * 0.95 * r, hy + 0.45 * r + dy, bend=1.0)
    return p


def turn_to(act, beat, x, face):
    """Turn around in place: through the front view, the pose's facing flips (the rig mirrors about the pelvis)."""
    p0 = stand(act, x, p=base(act, eyes="open", gaze_x=0.0, turn=0.05))
    act.key(beat - 0.1, p0)
    p1 = stand(act, x, p=base(act, facing=face, eyes="open", gaze_x=0.0, turn=0.05))
    act.key(beat, p1, ease="inout")


def windup(act, x, face):
    """A long, sincere wind-up for the second try: rock, arms back, deep crouch (16.5 .. 19.0)."""
    k = A.Actor.key
    k(act, 16.5, crouch(act, x, depth=12, facing=face, eyes="focus", gaze_x=0.9, arm_n=-20, arm_f=-20, spine=8))
    k(act, 17.0, crouch(act, x, depth=8, facing=face, eyes="focus", gaze_x=0.9, arm_n=50, elbow_n=30, arm_f=46,
                        elbow_f=30, spine=2))
    k(act, 17.5, crouch(act, x, depth=30, facing=face, eyes="focus", gaze_x=0.9, arm_n=-60, arm_f=-56, spine=20))
    k(act, 18.0, crouch(act, x, depth=10, facing=face, eyes="focus", gaze_x=0.9, arm_n=56, elbow_n=30, arm_f=50,
                        elbow_f=30, spine=2))
    k(act, 18.6, crouch(act, x, depth=48, facing=face, eyes="squint", gaze_x=0.9, arm_n=-70, arm_f=-64, spine=28))
    k(act, 18.95, crouch(act, x, depth=50, facing=face, eyes="squint", gaze_x=0.9, arm_n=-72, arm_f=-66, spine=30))


# ------------------------------------------------------------------------------------------ the front

def front_at_beat(beat):
    """The front for this beat: approach (ease-out to the net, passing the sack in A's hand on beat 0.5), hold,
    release (the real wipe's curve from the net onward, from T_REL)."""
    m = S._PWM
    st = S.prism().stretch
    t = beat * A.BEAT
    if beat < T_REL:
        T = APPROACH_T
        u = min(1.0, t / T)
        q = m.FRONT_MIN + (QN - m.FRONT_MIN) * (1 - (1 - u) ** 3)
        env = S.wipe_env(t * 1000 / st)
        env["q"] = q
        env["fan"] = 0.0                      # the exit fan belongs to the front leaving the frame, not to the hold
        env["scan"] = max(env["scan"], 0.22)
        env["split"] = 1.0 - 0.35 * min(1.0, t / 1.5)
        return env
    c_hold = float(m.front_time_for(QN))
    c = c_hold + (t - T_REL * A.BEAT) * 1000 / st
    env = S.wipe_env(c)
    env["seed"] = 0.0
    env["split"] = 0.65
    return env


APPROACH_T = None


def solve_approach(q_sack):
    """Approach time so the front passes the sack in A's hand exactly on beat 0.5."""
    m = S._PWM
    v = (q_sack - m.FRONT_MIN) / (QN - m.FRONT_MIN)       # 1 - (1 - u)^3 = v at t = 0.25 s
    u = 1 - (1 - v) ** (1 / 3)
    return 0.25 / u


# ------------------------------------------------------------------------------------------ frames

def chars_for(c, f, front):
    out = []
    for act in (c.a, c.b):
        ch = act.char(f, deck="world")
        ch["head_opts"], ch["head_deck"] = act.head_opts, act.head_deck
        x0, y0, x1, y1 = act.bbox(f)
        qmin, qmax = (x0 + y0) / (S.W + S.H), (x1 + y1) / (S.W + S.H)
        if front is None or front >= 1.08:
            ch["passes"] = (IN,)
        elif qmax < front - 0.03:
            ch["passes"] = (IN,)
        elif qmin > front + 0.03:
            ch["passes"] = (OUT,)
        else:
            ch["passes"] = (IN, OUT)
        out.append(ch)
    return out


def sack_fx(c, beat):
    (x, y), (vx, vy), sq = c.sack.at(beat)

    def fn(img, dk, scene):
        return draw_sack_anim(img, dk, x, y, vx, vy, sq, beat)
    return fn


def draw_sack_anim(img, dk, x, y, vx, vy, sq, beat):
    """The hacky sack in the material of the deck it is in, spinning, squashing on contact, with a short trail."""
    s, ctx = S.layer()
    kind = {"hellfire": OUT, "hackerman": IN}.get(dk.id, dk.id)
    cols = SACK_COLS.get(dk.id)
    if cols is None:
        acc = S.hexrgb(dk.pal["accent"])
        cols = [(1, 1, 1), acc, tuple(v * 0.4 for v in acc)]
    sp = math.hypot(vx, vy)
    # trail: where it was over the last ~0.12 beat
    if sp > 50:
        for kk in range(1, 7):
            bb = beat - kk * 0.025
            (tx, ty), _, _ = SACK_AT(bb)
            u = 1 - kk / 7
            rr = R * (0.3 + 0.6 * u)
            g = S.cairo.RadialGradient(tx, ty, 0, tx, ty, rr * 2.2)
            g.add_color_stop_rgba(0, cols[1][0], cols[1][1], cols[1][2], 0.5 * u)
            g.add_color_stop_rgba(1, cols[2][0], cols[2][1], cols[2][2], 0.0)
            ctx.set_source(g)
            ctx.arc(tx, ty, rr * 2.2, 0, 2 * math.pi)
            ctx.fill()
            if kind == IN:
                ctx.select_font_face("monospace", S.cairo.FONT_SLANT_NORMAL, S.cairo.FONT_WEIGHT_BOLD)
                ctx.set_font_size(R * 0.85)
                ctx.set_source_rgba(0.3, 1, 0.55, 0.8 * u)
                ctx.move_to(tx - R * 0.3, ty + R * 0.3)
                ctx.show_text("01<>/=#;{}"[(kk + int(beat * 8)) % 10])
    if kind == OUT and sp > 30:
        bx, by = -vx / sp, -vy / sp
        for kk in range(7):
            a = (kk - 3) * 0.3 + 0.15 * math.sin(beat * 20 + kk)
            ca, sa = math.cos(a), math.sin(a)
            dx, dy = bx * ca - by * sa, bx * sa + by * ca
            dy -= 0.5
            ll = R * (1.8 + 0.9 * ((kk * 0.618 + beat * 3) % 1.0)) * min(1.6, 0.6 + sp / 900)
            tipx, tipy = x + dx * ll, y + dy * ll
            ctx.move_to(x - dy * R * 0.7, y + dx * R * 0.7)
            ctx.curve_to(x + dx * ll * 0.5 - dy * R * 0.5, y + dy * ll * 0.5 + dx * R * 0.5, tipx, tipy, tipx, tipy)
            ctx.curve_to(tipx, tipy, x + dx * ll * 0.5 + dy * R * 0.5, y + dy * ll * 0.5 - dx * R * 0.5,
                         x + dy * R * 0.7, y - dx * R * 0.7)
            ctx.close_path()
            g = S.cairo.LinearGradient(x, y, tipx, tipy)
            g.add_color_stop_rgba(0, 1.0, 0.8, 0.3, 0.85)
            g.add_color_stop_rgba(1, 0.9, 0.1, 0.0, 0.0)
            ctx.set_source(g)
            ctx.fill()
    elif kind == OUT:                       # at rest: a small flame licking up
        for kk in range(3):
            h = R * (1.3 + 0.4 * math.sin(beat * 9 + kk * 2))
            ox = (kk - 1) * R * 0.45
            ctx.move_to(x + ox - R * 0.35, y - R * 0.5)
            ctx.curve_to(x + ox - R * 0.3, y - R * 0.5 - h * 0.6, x + ox, y - R * 0.5 - h, x + ox, y - R * 0.5 - h)
            ctx.curve_to(x + ox, y - R * 0.5 - h, x + ox + R * 0.3, y - R * 0.5 - h * 0.6, x + ox + R * 0.35, y - R * 0.5)
            ctx.close_path()
            ctx.set_source_rgba(1.0, 0.6, 0.12, 0.8)
            ctx.fill()
    g = S.cairo.RadialGradient(x, y, R * 0.5, x, y, R * 4.5)
    g.add_color_stop_rgba(0, cols[1][0], cols[1][1], cols[1][2], 0.45)
    g.add_color_stop_rgba(1, cols[1][0], cols[1][1], cols[1][2], 0.0)
    ctx.set_source(g)
    ctx.arc(x, y, R * 4.5, 0, 2 * math.pi)
    ctx.fill()
    ctx.save()
    ctx.translate(x, y)
    if sq < 1.0:
        ctx.scale(1 + (1 - sq) * 0.8, sq)
    ctx.rotate(beat * 4.2)
    ctx.arc(0, 0, R + 2.2, 0, 2 * math.pi)
    ctx.set_source_rgba(0.04, 0.03, 0.06, 1)
    ctx.fill()
    g = S.cairo.RadialGradient(-R * 0.35, -R * 0.4, R * 0.1, 0, 0, R)
    for st, cc in ((0, cols[0]), (0.6, cols[1]), (1, cols[2])):
        g.add_color_stop_rgba(st, cc[0], cc[1], cc[2], 1)
    ctx.arc(0, 0, R, 0, 2 * math.pi)
    ctx.set_source(g)
    ctx.fill()
    if kind == IN:
        ctx.save()
        ctx.arc(0, 0, R * 0.92, 0, 2 * math.pi)
        ctx.clip()
        px = max(2.0, R / 4.5)
        for i in range(-5, 6):
            for j in range(-5, 6):
                if ((i * 31 + j * 17 + int(beat * 6)) % 5) < 2:
                    ctx.rectangle(i * px * 1.25, j * px * 1.25, px, px)
        ctx.set_source_rgba(0.75, 1, 0.8, 0.8)
        ctx.fill()
        ctx.restore()
    elif dk.id == "vaporwave":                 # the sunset: banded lower half, a chrome glint
        ctx.save()
        ctx.rotate(-beat * 4.2)
        ctx.arc(0, 0, R * 0.98, 0, 2 * math.pi)
        ctx.clip()
        for kk in range(4):
            yy = R * (0.12 + 0.22 * kk)
            ctx.rectangle(-R, yy, 2 * R, R * (0.05 + 0.03 * kk))
        ctx.set_source_rgba(0.08, 0.02, 0.16, 0.9)
        ctx.fill()
        ctx.restore()
    elif dk.id == "zalgo":                     # prism glass: the planes split apart and the edges step
        ctx.set_operator(S.cairo.OPERATOR_ADD)
        for (cx_, cy_, col) in ((-R * 0.18, 0, (0.0, 0.9, 1.0)), (R * 0.18, 0, (1.0, 0.17, 0.84))):
            ctx.arc(cx_, cy_, R * 0.9, 0, 2 * math.pi)
            ctx.set_source_rgba(col[0], col[1], col[2], 0.55)
            ctx.fill()
        ctx.set_operator(S.cairo.OPERATOR_OVER)
        if int(beat * 7) % 5 == 0:
            ctx.rectangle(-R * 1.3, -R * 0.2, R * 2.6, R * 0.28)
            ctx.set_source_rgba(0.0, 0.9, 1.0, 0.7)
            ctx.fill()
    elif dk.id == "golden-era":                # a little piece of his own head: smoked glass in a neon rainbow ring
        ctx.arc(0, 0, R * 0.78, 0, 2 * math.pi)
        ctx.set_source_rgba(0.08, 0.08, 0.12, 0.85)
        ctx.fill()
        rb = dk.rainbow
        n = len(rb)
        for kk in range(n):
            a0, a1 = kk / n * 2 * math.pi + beat * 2, (kk + 1) / n * 2 * math.pi + beat * 2
            ctx.arc(0, 0, R * 0.86, a0, a1)
            ctx.set_source_rgba(float(rb[kk][0]), float(rb[kk][1]), float(rb[kk][2]), 1)
            ctx.set_line_width(R * 0.22)
            ctx.stroke()
    elif dk.id == "hyperborea":                # ice: frost facets and a cold glint
        ctx.set_line_width(max(1.0, R * 0.07))
        ctx.set_source_rgba(1, 1, 1, 0.7)
        for a in (0.3, 1.4, 2.6, 3.7, 4.9):
            ctx.move_to(math.cos(a) * R * 0.2, math.sin(a) * R * 0.2)
            ctx.line_to(math.cos(a) * R * 0.9, math.sin(a) * R * 0.9)
        ctx.stroke()
    else:
        ctx.set_line_width(max(1.0, R * 0.09))
        ctx.set_source_rgba(1, 1, 1, 0.5)
        for a in (0.4, 2.1, 3.9):
            ctx.move_to(0, 0)
            ctx.line_to(math.cos(a) * R * 0.95, math.sin(a) * R * 0.95)
        ctx.stroke()
    ctx.restore()
    rgb, al = S.surf_rgba(s)
    return S.over(img, rgb, al)


SACK_AT = None
# the sack in each deck's material: (hot core, body, rim)
SACK_COLS = {
    "hellfire": [(1.0, 0.95, 0.6), (1.0, 0.55, 0.08), (0.9, 0.12, 0.02)],
    "hackerman": [(0.8, 1.0, 0.85), (0.0, 1.0, 0.4), (0.0, 0.35, 0.1)],
    "hyperborea": [(1.0, 1.0, 1.0), (0.56, 0.89, 1.0), (0.29, 0.45, 0.85)],
    "vaporwave": [(1.0, 0.95, 0.7), (1.0, 0.7, 0.42), (1.0, 0.44, 0.81)],
    "zalgo": [(0.95, 0.95, 1.0), (0.37, 0.42, 1.0), (0.2, 0.05, 0.35)],
    "golden-era": [(1.0, 1.0, 1.0), (0.22, 0.85, 0.87), (0.71, 0.41, 1.0)],
}


def burst_fx(beat):
    """The high five: a white flash, sparks of fire to the fire side and of code to the code side, glyphs."""
    age = beat - 20.0
    if age < 0 or age > 1.2:
        return None
    import numpy as np
    x, y = MEET

    def fn(img, scene):
        rng = np.random.default_rng(4)
        s, c = S.layer()
        u = age / 1.2
        fl = max(0.0, 1 - age / 0.3) * 0.45           # soft: the faces must stay readable through it
        r = 120 * (0.6 + 0.8 * min(1.0, age / 0.25))
        g = S.cairo.RadialGradient(x, y, 0, x, y, r * 1.8)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.95 * fl)
        g.add_color_stop_rgba(0.15, 1, 1, 0.95, 0.55 * fl)
        g.add_color_stop_rgba(1, 1, 1, 1, 0.0)
        c.set_source(g)
        c.arc(x, y, r * 1.8, 0, 2 * math.pi)
        c.fill()
        ring = 60 + 420 * (1 - (1 - min(1.0, age / 0.6)) ** 2)
        c.set_line_width(4.0 * (1 - u))
        c.set_source_rgba(1, 1, 1, 0.7 * (1 - min(1.0, age / 0.6)))
        c.arc(x, y, ring, 0, 2 * math.pi)
        c.stroke()
        c.set_line_cap(S.cairo.LINE_CAP_ROUND)
        for kk in range(60):
            fire = kk % 2 == 0
            a = rng.uniform(0, 2 * math.pi)
            side = 1 if fire else -1            # fire sparks fly to the fire side (down-right), code up-left
            dxn, dyn = math.cos(a), math.sin(a)
            if (dxn + dyn) * side < 0:
                dxn, dyn = -dxn, -dyn
            spd = rng.uniform(300, 900)
            d0 = spd * age
            d1 = d0 + 40 * (1 - u)
            col = (1.0, 0.7, 0.2) if fire else (0.35, 1.0, 0.55)
            al = max(0.0, 1 - age / rng.uniform(0.5, 1.2))
            if al <= 0:
                continue
            gy = 300 * age * age
            c.move_to(x + dxn * d0, y + dyn * d0 + gy)
            c.line_to(x + dxn * d1, y + dyn * d1 + gy)
            c.set_line_width(rng.uniform(2, 5))
            c.set_source_rgba(col[0], col[1], col[2], al)
            c.stroke()
        c.select_font_face("monospace", S.cairo.FONT_SLANT_NORMAL, S.cairo.FONT_WEIGHT_BOLD)
        for kk in range(16):
            a = math.radians(225) + rng.uniform(-0.9, 0.9)
            rr = 40 + rng.uniform(200, 500) * min(1.0, age / 0.8)
            al = max(0.0, 1 - age / 1.1)
            c.set_font_size(rng.uniform(16, 30))
            c.set_source_rgba(0.4, 1, 0.6, al)
            c.move_to(x + math.cos(a) * rr, y + math.sin(a) * rr)
            c.show_text("01<>{}#"[kk % 7])
        rgb, _ = S.surf_rgba(s)
        return S.add(img, rgb + S.blur(rgb, 8) * 0.6)
    return fn


def type_fx(c, f, beat):
    """"> nice._" typed across the code head's face (A's), drawn by the film so it is never mirrored."""
    if beat < 20.25 or beat > 22.0:
        return None
    text = "> nice._"
    n = min(len(text), int((beat - 20.25) / 0.08) + 1)
    shown = text[:n] if n < len(text) else (text if int(beat * 4) % 2 == 0 else text[:-1] + " ")
    al = min(1.0, (22.0 - beat) / 0.3)
    p = c.a.poses[f]
    hx, hy = c.a.bone(p, "head")
    r = S.rig.body()["lengths"]["head_r"] * SC

    def fn(img, scene):
        s, ctx = S.layer()
        ctx.arc(hx, hy, r * 0.93, 0, 2 * math.pi)
        ctx.clip()
        ctx.rectangle(hx - r, hy - r * 0.16, r * 2, r * 0.36)
        ctx.set_source_rgba(0.0, 0.08, 0.02, 0.85 * al)
        ctx.fill()
        ctx.select_font_face("monospace", S.cairo.FONT_SLANT_NORMAL, S.cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(r * 0.3)
        ext = ctx.text_extents(text)
        ctx.move_to(hx - ext.x_advance / 2, hy + r * 0.1)
        ctx.set_source_rgba(0.55, 1.0, 0.65, al)
        ctx.show_text(shown)
        rgb, a_ = S.surf_rgba(s)
        return S.add(S.over(img, rgb, a_), S.blur(rgb, 4) * 0.6)
    return fn


def cross_fx(beat):
    """A flash on the net where the sack crosses it (and where the actors cross it in the swap)."""
    hits = [(cb, None) for cb in CROSS]
    fns = []
    for cb, _ in hits:
        age = beat - cb
        if 0 <= age < 0.35:
            (x, y), _, _ = SACK_AT(cb)
            k = 1 - age / 0.35

            def fn(img, scene, x=x, y=y, k=k):
                s, c = S.layer()
                g = S.cairo.RadialGradient(x, y, 0, x, y, 240)
                g.add_color_stop_rgba(0, 1, 1, 1, 0.8 * k)
                g.add_color_stop_rgba(0.25, 0.85, 1, 0.9, 0.3 * k)
                g.add_color_stop_rgba(1, 1, 1, 1, 0)
                c.set_source(g)
                c.arc(x, y, 240, 0, 2 * math.pi)
                c.fill()
                rr = 40 + 260 * (1 - k)                 # a ring running out along the net
                c.set_line_width(3.0 * k + 0.5)
                c.set_source_rgba(1, 1, 1, 0.6 * k)
                c.arc(x, y, rr, 0, 2 * math.pi)
                c.stroke()
                rgb, _ = S.surf_rgba(s)
                return S.add(img, rgb)
            fns.append(fn)
    return fns


WALL = {"zoom": 1.15, "fy": 0.42}


def scene_for(c, f):
    beat = f / A.FPB
    env = front_at_beat(beat)
    q = env["q"]
    done = q >= 1.07 and env["fan"] <= 0.004
    # the beat pulse on the net, stronger on the crossings
    ph = beat - math.floor(beat)
    env["pulse"] = 0.5 * math.exp(-ph * 6)
    for cb in CROSS:
        if 0 <= beat - cb < 0.4:
            env["pulse"] = max(env["pulse"], 1.0 * math.exp(-(beat - cb) * 6))
    env["t"] = f / A.FPS
    env["deck"] = OUT
    chars = chars_for(c, f, None if done else q)
    sc = {"deck": IN, "u": SC, "wall": WALL, "chars": chars, "t": f / A.FPS, "seed": f,
          "windows": [{"x0": -60, "x1": S.W + 60, "y": G, "content": None}],
          "world_fx": [sack_fx(c, beat)], "top_fx": []}
    if not done:
        sc["front"] = env
    for fx in (burst_fx(beat), type_fx(c, f, beat)):
        if fx:
            sc["top_fx"].append(fx)
    sc["top_fx"] += cross_fx(beat)
    return sc


_C = None


def frame(f):
    return S.render(scene_for(_C, f))


# ------------------------------------------------------------------------------------------ quick test

_QBG = {}


def quick(f):
    """A fast animation test: flat deck colors split by the front, the rig's drawing, the sack. 960x540."""
    import numpy as np
    from PIL import Image
    c = _C
    beat = f / A.FPB
    env = front_at_beat(beat)
    q = env["q"]
    if "g" not in _QBG:
        yy, xx = np.mgrid[0:S.H, 0:S.W].astype(np.float32)
        _QBG["g"] = (xx + yy) / (S.W + S.H)
    qq = _QBG["g"]
    cin = np.array(S.hexrgb("#062a12"), np.float32)
    cout = np.array(S.hexrgb("#3a0d08"), np.float32)
    img = np.where((qq < q)[..., None], cin, cout).astype(np.float32)
    img[int(G):] *= 0.6
    img[int(G) - 2:int(G) + 2] = 0.8
    line = np.exp(-np.abs(qq - q) * (S.W + S.H) / 4)[..., None] * 0.9
    img = img + line
    (sx, sy), (vx, vy), sq = c.sack.at(beat)
    s = S.np_to_surface(np.clip(img, 0, 1))
    ctx = S.cairo.Context(s)
    for act in (c.a, c.b):
        p = dict(act.poses[f])
        hx, hy = act.bone(p, "head")
        dk = IN if (hx + hy) / (S.W + S.H) < q else OUT
        vx_, vy_ = p.get("_vel", (0, 0))
        p["_vel"] = (vx_ * 2.0 / SC, vy_ * 2.0 / SC)
        S.draw.draw_bruddy(ctx, p, act.head_deck[dk], act.ox, act.oy, scale=SC, facing=act.f, t=p["_time"],
                           period=4.8, clip=S.make_clip({"marks": act.marks}), clip_t=f / A.FPS, bounds=(0, S.W),
                           head_opts=act.head_opts)
    sdk = IN if (sx + sy) < L else OUT
    ctx.arc(sx, sy, R, 0, 2 * math.pi)
    ctx.set_source_rgb(*((0.2, 1, 0.5) if sdk == IN else (1, 0.5, 0.1)))
    ctx.fill()
    ctx.set_source_rgb(1, 1, 1)
    ctx.select_font_face("sans", S.cairo.FONT_SLANT_NORMAL, S.cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(30)
    ctx.move_to(30, 50)
    ctx.show_text("bar %d beat %.2f  f%d" % (int(beat // 4) + 1, beat % 4 + 1, f))
    rgb, _ = S.surf_rgba(s)
    im = Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).resize((960, 540), Image.BILINEAR)
    return np.asarray(im)


# ------------------------------------------------------------------------------------------ the score's data

def flips():
    """[beat, mix] from the beat map: the mix after every event that names one, collapsed to real changes; the stop
    and the drop's 'both' are left to the section's miss and drop."""
    out, cur = [], None
    for b, kind, mix, _ in EVENTS:
        if mix in (IN, OUT) and mix != cur and kind != "end":
            out.append([b, mix])
            cur = mix
    return out


def pass_json(path, c):
    ev = []
    for b, kind, mix, what in EVENTS:
        e = {"beat": b, "bar": int(b // 4) + 1, "beat_in_bar": round(b % 4 + 1, 3), "event": kind, "what": what}
        if mix:
            e["mix_after"] = mix
        ev.append(e)
    # where the sack really crosses the net: sample its path at 1/240 beat and find each change of side
    measured, prev = [], None
    for i in range(int(14.0 * 240) + 1):
        bt = i / 240
        (x, y), _, _ = c.sack.at(bt)
        side = (x + y) > L
        if prev is not None and side != prev:
            measured.append(round(bt, 3))
        prev = side
    data = {
        "_comment": "Little Bro's hero clip Pass, as data for the score. 120 BPM, 4/4; beats count from the clip's first "
                    "frame (beat 0 = bar 1 beat 1). mix_after: which deck's mix plays after the event: the music "
                    "follows the sack (its deck is the side of the line it is on). 'none' = the stop (the sack lies "
                    "on the line, half and half), 'both' = the drop, where both mixes may hit together before "
                    "Hackerman takes over on the release. Written by showoff/film/bruddy/pass_clip.py from its beat "
                    "map; edit that, not this.",
        "clip": "bruddy-pass.mp4",
        "bpm": 120,
        "bars": BARS,
        "frames": NF,
        "fps": A.FPS,
        "place": "added bars between the Hellfire section and the Hackerman section",
        "decks": {"left": IN, "right": OUT},
        # the composer's `pass` section: flips = [beat, the mix that sounds from that beat]; the music follows the
        # sack (its deck is the side of the line it is on); miss = [beat, length] the missed high five, a hole
        # from the moment they sail past each other until the sack lands on the line; drop = the palms meeting,
        # on a bar line (the two bars before it are the wind-up)
        "section": {"bars": BARS, "flips": flips(), "miss": [12.5, 1.5], "drop": 20.0},
        "events": ev,
        "sack_crossings_measured": measured,
    }
    with open(path, "w") as fh:
        json.dump(data, fh, indent=1)
        fh.write("\n")


# ------------------------------------------------------------------------------------------ review

CARD = ("PASS · TAKE 2", "What changed",
        ["The high five didn't read, so it is now a hug.",
         "First try: arms thrown wide, they leap, miss (one over, one under) and hug the air.",
         "Second try, on the drop: two slow steps, and they hug on the line.",
         "Same 6 bars, same flips, same miss and drop for the music."])


def review(out, clip, card, name, seconds=4.5):
    """A 'what changed' card, then the clip, in one encode."""
    import campfire_clip as C
    cp = os.path.join(out, ".card-pass.png")
    C.card_png(cp, card)
    path = os.path.join(out, name)
    import subprocess
    cmd = ["nice", "-n", "10", "ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "60", "-t",
           str(seconds), "-i", cp, "-i", clip, "-filter_complex",
           "[0:v]format=yuv420p,setsar=1[c];[1:v]format=yuv420p,setsar=1[v];[c][v]concat=n=2:v=1:a=0[o]",
           "-map", "[o]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", path]
    subprocess.run(cmd, check=True)
    os.remove(cp)
    return path


# ------------------------------------------------------------------------------------------ main

KEY_MOMENTS = {
    "a-repaint": (0, 60), "b-first-pass": (110, 190), "c-rally": (215, 345), "d-the-missed-hug": (330, 430),
    "e-regard": (425, 505), "f-the-hug": (560, 660), "g-end": (640, 719),
}


def main():
    global _C, SACK_AT, APPROACH_T
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--frames", default=None)
    ap.add_argument("--json", default=os.path.join(HERE, "pass.json"))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--chunk", type=int, default=30)
    ap.add_argument("--resume", action="store_true", help="keep finished chunks of an interrupted render")
    args = ap.parse_args()
    out = os.path.abspath(args.outdir)
    os.makedirs(out, exist_ok=True)
    S.setup(out)
    A.FA = S.rig.foot_y(S.rig.author_body())
    t0 = time.time()
    QN_ = L / (S.W + S.H)
    globals()["QN"] = QN_
    _C = build()
    SACK_AT = _C.sack.at
    (sx, sy), _, _ = _C.sack.at(0.5)
    APPROACH_T = solve_approach((sx + sy) / (S.W + S.H))
    print("built in %.1fs; approach %.3fs; sack crossings at beats %s" % (
        time.time() - t0, APPROACH_T, [round(x, 2) for x in _C.sack.cross_beats]), flush=True)
    pass_json(args.json, _C)
    from PIL import Image
    if args.frames:
        for f in [int(x) for x in args.frames.split(",")]:
            im = quick(f) if args.quick else frame(f)
            Image.fromarray(im).save(os.path.join(out, "pass-f%03d.png" % f))
            print("frame", f, "%.1fs" % (time.time() - t0), flush=True)
        return
    if args.quick:
        import subprocess
        path = os.path.join(out, "pass-quick.mp4")
        ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                               "960x540", "-r", "30", "-i", "-", "-c:v", "libx264", "-crf", "20", "-pix_fmt",
                               "yuv420p", path], stdin=subprocess.PIPE)
        import multiprocessing as mp
        with mp.get_context("fork").Pool(args.workers) as pool:
            for im in pool.imap(quick, range(0, NF, 2), chunksize=4):
                ff.stdin.write(im.tobytes())
        ff.stdin.close()
        ff.wait()
        print(path, "%.0fs" % (time.time() - t0), flush=True)
        return
    path = os.path.join(out, "bruddy-pass.mp4")
    A.render_video(frame, NF, path, workers=args.workers, chunk=args.chunk, resume=args.resume)
    print(path, "%.0fs" % (time.time() - t0))
    sheets(path, out, "bruddy-pass", (1920, 1080), alpha=False)
    rv = review(out, path, CARD, "bruddy-pass-review.mp4")
    print(rv, "%.0fs" % (time.time() - t0))


def sheets(path, out, stem, size, alpha=False, moments=None, nf=NF):
    moments = moments or KEY_MOMENTS
    even = [round(j * (nf - 1) / 15) for j in range(16)]
    ims = A.frames_from_video(path, even, size=(480, 270), alpha=alpha)
    A.sheet([ims[i] for i in even], 4, ["f%d  bar %d beat %.2f" % (i, i // 120 + 1, (i % 120) / 30 + 1) for i in even],
            "%s | 16 evenly spaced frames | 60 fps, a beat is 30 frames" % stem, os.path.join(out, stem + "-sheet16.png"))
    for name, (f0, f1) in moments.items():
        idx = list(range(f0, min(f1, nf - 1) + 1))
        ims = A.frames_from_video(path, idx, size=(320, 180), alpha=alpha)
        A.sheet([ims[i] for i in idx], 10, ["f%d %d.%.2f" % (i, i // 120 + 1, (i % 120) / 30 + 1) for i in idx],
                "%s | every frame f%d-f%d (%s)" % (stem, f0, f1, name), os.path.join(out, "%s-key-%s.png" % (stem, name)))


if __name__ == "__main__":
    main()
