"""Bruddy rig: skeleton, poses, clips, beats, blending, IK, joint limits, secondary motion.

Pure math, no drawing. Everything a real-time renderer needs to reproduce a
frame is here, so this file is the reference for a later C port.

Space ("rig units"): 1 unit = 1 logical px at the default size (feet to the top
of the face ball is about 78 units; the head effect takes him to about 96-105).
y points up, x points the way he faces ("forward"); facing is a mirror applied
at draw time. The clip's anchor (a ledge top or the floor) is y = 0.

Angles are degrees.
  limbs: 0 = hanging straight down, positive swings forward (+x).
         Upper arm is relative to the spine; upper leg is relative to the body
         (root_rot). Elbow and knee are relative to their upper segment, so a
         natural knee bend is negative and a natural elbow bend is positive.
         Joint limits (skeleton.json "limits") clamp knees and elbows so a bad
         clip cannot bend them backwards; IK flips its bend side instead.
  spine: 0 = straight up, positive leans forward.
"""
from __future__ import annotations

import copy
import json
import math
import os
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# ---------------------------------------------------------------- channels

DEFAULTS: dict[str, object] = {
    "root_x": 0.0, "root_y": 22.5, "root_rot": 0.0,
    "spine": 0.0, "bend": 0.0, "neck": 0.0, "head": 0.0,
    "torso_sq": 1.0,           # >1 stretches the torso (thinner), <1 squashes (fatter)
    "arm_n": 8.0, "elbow_n": 10.0, "arm_f": -8.0, "elbow_f": 10.0,
    "leg_n": 3.0, "knee_n": -4.0, "leg_f": -3.0, "knee_f": -4.0,
    "foot_n": 0.0, "foot_f": 0.0,
    # foreshortening (length multipliers)
    "thigh_n": 1.0, "shin_n": 1.0, "thigh_f": 1.0, "shin_f": 1.0,
    "uarm_n": 1.0, "farm_n": 1.0, "uarm_f": 1.0, "farm_f": 1.0,
    "shoulder_lift": 0.0, "head_tuck": 0.0,
    # 0 = facing the viewer, 1 = full profile
    "turn": 0.55,
    "body_turn": None,  # optional body projection for desktop terrain clips
    # +1 / -1: which way he faces, mirrored about his pelvis (flip it where turn is ~0)
    "facing": 1.0,
    # magic: 0 = everything tucked into the head, 1 = normal, >1 briefly stretched
    "sprout": 1.0, "squash": 1.0, "head_spin": 0.0,
    # face
    "gaze_x": 0.0, "gaze_y": 0.0, "lid": 0.0, "eyes": "open", "mouth": "none",
    # head effect emotion (each head reads these in its own vocabulary)
    "fx_excite": 0.0,          # fire flares, ring pulses, aurora brightens, sun rises
    "fx_sleep": 0.0,           # 0..1 sleepy; 1 = asleep (pilot light, dimmed ring...)
    "fx_think": 0.0,           # ring rotates, terminal types, aurora slows to a drift
    "fx_impact": 0.0,          # momentary squash/flare of the effect on a hit
    "fx_glitch": 0.0,          # Zalgo hiccup strength (others ignore it)
    "fx_text": "",             # terminal: text typed across his face
    "fx_type": 1.0,            # 0..1 how much of fx_text is typed
    # the world level of the surface he is standing or sitting on (clips that change level key it;
    # body adaptation scales heights above it, never the world distances between surfaces)
    "ground_y": 0.0,
    # hand IK x in units of the torso's half width beyond its authored value (-1 = wrap behind the back)
    "ik_hand_n_tx": 0.0, "ik_hand_f_tx": 0.0,
    # environment (preview stand-ins the engine drives for real)
    "env_ledge_x": 0.0, "env_ledge_y": 0.0,
    # IK targets; weight 0 = off. Hands: relative to the pelvis (root_x, root_y).
    # Feet: anchor space, so a planted foot stays put while the body moves.
    "ik_hand_n_x": 0.0, "ik_hand_n_y": 0.0, "ik_hand_n_w": 0.0, "ik_hand_n_bend": -1.0,
    "ik_hand_f_x": 0.0, "ik_hand_f_y": 0.0, "ik_hand_f_w": 0.0, "ik_hand_f_bend": -1.0,
    "ik_foot_n_x": 0.0, "ik_foot_n_y": 0.0, "ik_foot_n_w": 0.0,
    "ik_foot_f_x": 0.0, "ik_foot_f_y": 0.0, "ik_foot_f_w": 0.0,
}
VECTORS = ("ik_hand_n", "ik_hand_f", "ik_foot_n", "ik_foot_f")
DISCRETE = {"eyes", "mouth", "fx_text", "facing", "body_turn"}
# channels the secondary-motion springs act on
SPRING_CHANNELS = ("spine", "bend", "neck", "head", "arm_n", "elbow_n", "arm_f", "elbow_f")


def expand(vals: dict) -> dict:
    """Accept "ik_hand_n": [x, y] as shorthand for the _x/_y channels."""
    out = {}
    for k, v in vals.items():
        if k in VECTORS:
            out[k + "_x"], out[k + "_y"] = float(v[0]), float(v[1])
        else:
            out[k] = v
    return out


def load_json(path):
    with open(path) as f:
        return json.load(f)


SKELETON = load_json(os.path.join(HERE, "skeleton.json"))
POSES = load_json(os.path.join(HERE, "poses.json"))

# ---------------------------------------------------------------- body variants

_BODY: dict = {}


def body_params(which=None) -> dict:
    """Lengths, widths and colors for a body. `which` is a variant name, a float
    0..1 along stick -> chubby, or None for the default."""
    V = SKELETON["variants"]
    if which is None:
        which = SKELETON["chubby"]
    if isinstance(which, str) and which in V:
        return copy.deepcopy(V[which])
    a, b = V["stick"], V["chubby"]
    out = {}
    for sec in a:
        if isinstance(a[sec], dict):
            out[sec] = {k: a[sec][k] + (b[sec][k] - a[sec][k]) * which for k in a[sec]}
        else:
            out[sec] = a[sec] + (b[sec] - a[sec]) * which
    return out


def set_body(which=None):
    global _BODY
    _BODY = body_params(which)
    return _BODY


def body():
    if not _BODY:
        set_body()
    return _BODY


def foot_y(bp=None):
    """Ankle height that puts the bottom of the foot oval on the ground."""
    bp = bp or body()
    return bp["widths"]["foot_w"] * 0.5 + bp["widths"]["outline"] * 0.6


def full_pose(partial=None):
    p = dict(DEFAULTS)
    p["root_y"] = body()["stand_height"]
    if partial:
        p.update(expand(partial))
    return p


# ---------------------------------------------------------------- easing

def ease(name: str, u: float) -> float:
    u = min(1.0, max(0.0, u))
    if name == "linear":
        return u
    if name == "in":
        return u * u
    if name == "out":
        return 1 - (1 - u) * (1 - u)
    if name == "in3":
        return u * u * u
    if name == "out3":
        return 1 - (1 - u) ** 3
    if name == "hold":
        return 0.0
    if name == "back":  # overshoot then settle
        s = 1.9
        v = u - 1
        return 1 + v * v * ((s + 1) * v + s)
    if name == "elastic":
        if u in (0.0, 1.0):
            return u
        return 1 + 2 ** (-9 * u) * math.sin((u * 6 - 0.5) * math.pi * 0.66)
    # "inout" (default)
    return u * u * (3 - 2 * u)


def lerp(a, b, w):
    if isinstance(a, (tuple, list)):
        return tuple(x + (y - x) * w for x, y in zip(a, b))
    return a + (b - a) * w


def catmull(p0, p1, p2, p3, u):
    return 0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u * u
                  + (-p0 + 3 * p1 - 3 * p2 + p3) * u * u * u)


# ---------------------------------------------------------------- clips

@dataclass
class Track:
    keys: list = field(default_factory=list)  # (t, value, ease)


class Clip:
    """A keyframed clip loaded from bruddy/clips/<name>.json.

    keys:   [{"t": seconds, "pose": "<named pose>"?, "set": {channel: value}, "ease": "inout"}]
    beats:  [{"name": "anticipation", "t0": 0.0, "t1": 0.4, "hold": false}]   named stretches of
            time; the engine may stretch any beat (Clip.stretched) or branch at a beat boundary.
    marks:  [{"t", "len", "kind", "at": "head"|"feet"|[x,y], "dx", "dy"}]  punctuation overlays
            (note, ticks, dots, question, bang, stars, sweat, zzz, heart, puff, motion, swish).
    speech: [{"t", "len", "text"}]   the small RPG bubble.
    props / events / view as before.
    Channels never keyed take the clip's "base" pose, then DEFAULTS.
    interp "spline": Catmull-Rom through keys (wrapping for loops); a key whose
    ease is "hold" steps instead. interp "ease": each segment uses the ease of
    the key it starts from. "channel_interp" overrides per channel.
    """

    def __init__(self, data: dict):
        self.data = data
        self.name = data["name"]
        self.duration = float(data["duration"])
        self.loop = bool(data.get("loop", False))
        self.interp = data.get("interp", "ease")
        self.chan_interp = data.get("channel_interp", {})
        self.anchor = data.get("anchor", "ground")
        self.blink = data.get("blink", True)
        self.breathe = data.get("breathe", True)
        self.travel = data.get("travel", [0.0, 0.0])
        self.props = data.get("props", [])
        self.events = data.get("events", [])
        self.marks = data.get("marks", [])
        self.speech = data.get("speech", [])
        self.beats = data.get("beats", [])
        base = {}
        if "base" in data:
            base.update(expand(POSES[data["base"]]))
        base.update(expand(data.get("base_set", {})))
        self.base = full_pose(base)
        self.tracks: dict[str, Track] = {}
        for k in data["keys"]:
            vals = {}
            if "pose" in k:
                vals.update(expand(POSES[k["pose"]]))
            vals.update(expand(k.get("set", {})))
            e = k.get("ease", "inout")
            for ch, v in vals.items():
                if ch not in DEFAULTS:
                    raise KeyError(f"{self.name}: unknown channel {ch}")
                self.tracks.setdefault(ch, Track()).keys.append((float(k["t"]), v, e))
        for tr in self.tracks.values():
            tr.keys.sort(key=lambda x: x[0])

    @classmethod
    def load(cls, name):
        path = name if name.endswith(".json") else os.path.join(ROOT, "clips", name + ".json")
        return cls(load_json(path))

    # -- beats: stretch a hold without re-authoring
    def stretched(self, factors: dict) -> "Clip":
        """Return a copy where each named beat lasts factor times as long. Times
        inside a beat scale; times after it shift. Loops keep their beats too."""
        if not factors:
            return self
        segs = sorted(self.beats, key=lambda b: b["t0"])

        def remap(t):
            out, shift = t, 0.0
            for b in segs:
                f = factors.get(b["name"], 1.0)
                if f == 1.0:
                    continue
                t0, t1 = b["t0"], b["t1"]
                if t <= t0:
                    continue
                if t < t1:
                    shift += (t - t0) * (f - 1)
                else:
                    shift += (t1 - t0) * (f - 1)
            return out + shift

        d = copy.deepcopy(self.data)
        for k in d["keys"]:
            k["t"] = remap(k["t"])
        for sec in ("marks", "speech", "events"):
            for m in d.get(sec, []):
                m["t"] = remap(m["t"])
        for pr in d.get("props", []):
            if "from" in pr:
                pr["from"] = remap(pr["from"])
            if "to" in pr:
                pr["to"] = remap(pr["to"])
            for pk, ks in pr.get("params_keys", {}).items():
                pr["params_keys"][pk] = [[remap(a), b] for a, b in ks]
        for b in d.get("beats", []):
            b["t0"], b["t1"] = remap(b["t0"]), remap(b["t1"])
        d["duration"] = remap(self.duration)
        return Clip(d)

    def beat_at(self, t):
        for b in self.beats:
            if b["t0"] <= t < b["t1"]:
                return b["name"]
        return None

    def sample(self, t: float) -> dict:
        if self.loop:
            t = t % self.duration
        else:
            t = min(max(t, 0.0), self.duration)
        pose = dict(self.base)
        for ch, tr in self.tracks.items():
            pose[ch] = self._sample_track(ch, tr.keys, t)
        return pose

    def _sample_track(self, ch, keys, t):
        n = len(keys)
        if n == 1:
            return keys[0][1]
        D = self.duration
        if self.loop:
            i = n - 1
            for j in range(n):
                if keys[j][0] <= t:
                    i = j
            j = (i + 1) % n
            t0 = keys[i][0]
            t1 = keys[j][0] + (D if j <= i else 0.0)
            tt = t if t >= t0 else t + D
        else:
            if t <= keys[0][0]:
                return keys[0][1]
            if t >= keys[-1][0]:
                return keys[-1][1]
            i = max(j for j in range(n) if keys[j][0] <= t)
            j = i + 1
            t0, t1, tt = keys[i][0], keys[j][0], t
        v0, v1, e = keys[i][1], keys[j][1], keys[i][2]
        if ch in DISCRETE or isinstance(v0, str):
            return v0
        u = 0.0 if t1 <= t0 else (tt - t0) / (t1 - t0)
        mode = self.chan_interp.get(ch, self.interp)
        if e == "hold":
            return v0
        if mode == "spline" and e in ("inout", "spline"):
            if self.loop:
                p0 = keys[(i - 1) % n][1]
                p3 = keys[(j + 1) % n][1]
            else:
                p0 = keys[i - 1][1] if i > 0 else v0
                p3 = keys[j + 1][1] if j + 1 < n else v1
            return catmull(p0, v0, v1, p3, u)
        return lerp(v0, v1, ease(e, u))

    def props_at(self, t):
        if self.loop:
            t = t % self.duration
        return [p for p in self.props if p.get("from", 0.0) <= t <= p.get("to", 1e9)]


def blend(a: dict, b: dict, w: float) -> dict:
    """Crossfade two full poses. Discrete channels switch at the midpoint."""
    out = {}
    for ch in DEFAULTS:
        va, vb = a.get(ch, DEFAULTS[ch]), b.get(ch, DEFAULTS[ch])
        if ch in DISCRETE or isinstance(va, str):
            out[ch] = vb if w >= 0.5 else va
        else:
            out[ch] = lerp(va, vb, w)
    return out


# ---------------------------------------------------------------- skeleton solve

def _dir_down(a):
    r = math.radians(a)
    return (math.sin(r), -math.cos(r))


def _dir_up(a):
    r = math.radians(a)
    return (math.sin(r), math.cos(r))


def _add(p, d, s=1.0):
    return (p[0] + d[0] * s, p[1] + d[1] * s)


def _ang_down(dx, dy):
    """Angle from straight down, positive forward (+x), degrees."""
    return math.degrees(math.atan2(dx, -dy))


def two_bone_ik(root, target, l1, l2, bend_sign):
    """Mid joint for a two-bone chain. bend_sign +1 puts the joint on the +x side
    of the root->target line (knees forward), -1 on the other side."""
    dx, dy = target[0] - root[0], target[1] - root[1]
    dist = math.hypot(dx, dy)
    d = max(abs(l1 - l2) + 1e-3, min(dist, (l1 + l2) * 0.9999))
    a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    ux, uy = (dx / dist, dy / dist) if dist > 1e-6 else (0.0, -1.0)
    mx, my = root[0] + ux * a, root[1] + uy * a
    px, py = -uy, ux
    if px * bend_sign < 0 or (abs(px) < 1e-6 and bend_sign < 0):
        px, py = -px, -py
    return (mx + px * h, my + py * h)


def _ik_end(root, mid, target, l2):
    dx, dy = target[0] - mid[0], target[1] - mid[1]
    d = max(1e-6, math.hypot(dx, dy))
    return (mid[0] + dx / d * l2, mid[1] + dy / d * l2)


def blend_chain(root, mid, end, ik_mid, ik_end, l1, l2, weight):
    """Blend links by their shortest angular arc while keeping the bone lengths."""
    angles = []
    for a, b, c, d in ((root, mid, root, ik_mid), (mid, end, ik_mid, ik_end)):
        fk = _ang_down(b[0] - a[0], b[1] - a[1])
        ik = _ang_down(d[0] - c[0], d[1] - c[1])
        angles.append(fk + math.remainder(ik - fk, 360) * weight)
    joint = _add(root, _dir_down(angles[0]), l1)
    return joint, _add(joint, _dir_down(angles[1]), l2)


@dataclass
class Bones:
    pelvis: tuple
    chest: tuple
    spine_ctrl: tuple
    neck: tuple
    head: tuple            # head center
    head_rot: float        # degrees, for drawing the face
    head_r: float
    shoulder_n: tuple; elbow_n: tuple; hand_n: tuple
    shoulder_f: tuple; elbow_f: tuple; hand_f: tuple
    hip_n: tuple; knee_n: tuple; ankle_n: tuple; toe_n: tuple
    hip_f: tuple; knee_f: tuple; ankle_f: tuple; toe_f: tuple
    sprout: float
    turn: float
    torso_w: float


_AUTHOR: dict = {}


def author_body():
    if not _AUTHOR:
        _AUTHOR.update(body_params(SKELETON["author_chubby"]))
    return _AUTHOR


def body_k(bp=None):
    """(k_leg, k_arm): how this body's legs and arms compare with the body clips are authored on."""
    bp = bp or body()
    ab = author_body()
    kl = (bp["stand_height"] - foot_y(bp)) / (ab["stand_height"] - foot_y(ab))
    ka = (bp["lengths"]["upper_arm"] + bp["lengths"]["forearm"]) / (ab["lengths"]["upper_arm"] + ab["lengths"]["forearm"])
    return kl, ka


def adapt(p: dict, bp: dict | None = None) -> dict:
    """Map a pose authored on the author body onto bp, so one clip drives every `chubby` value:
    x positions (root, planted feet) scale with leg length about 0 (planted feet stay planted, strides
    and the engine's travel scale by body_k()[0]); heights above ground_y scale with leg length while
    ground contact (foot_y) is kept exactly; hand targets (pelvis-relative) scale with arm length, and
    their _tx part follows the torso width."""
    bp = bp or body()
    ab = author_body()
    if bp is ab or bp == ab:
        return p
    kl, ka = body_k(bp)
    fa, fb = foot_y(ab), foot_y(bp)
    g = p.get("ground_y", 0.0)
    q = dict(p)
    q["root_x"] = p["root_x"] * kl
    q["root_y"] = g + (p["root_y"] - g - fa) * kl + fb
    for s in ("n", "f"):
        q["ik_foot_%s_x" % s] = p["ik_foot_%s_x" % s] * kl
        q["ik_foot_%s_y" % s] = g + (p["ik_foot_%s_y" % s] - g - fa) * kl + fb
        q["ik_hand_%s_y" % s] = p["ik_hand_%s_y" % s] * ka
        q["ik_hand_%s_x" % s] = p["ik_hand_%s_x" % s] * ka
    return q


def solve(p: dict, bp: dict | None = None) -> Bones:
    bp = bp or body()
    p = adapt(p, bp)
    L = bp["lengths"]
    lim = SKELETON["limits"]
    rot = p["root_rot"]
    P = (p["root_x"], p["root_y"])
    turn = min(1.0, max(0.0, p["turn"]))
    projection = p.get("body_turn")
    body_turn = turn if projection is None else min(1.0, max(0.0, projection))
    spread = 1.0 - body_turn
    sq = max(0.5, p["torso_sq"])

    def R(pt):
        if not rot:
            return pt
        r = math.radians(-rot)
        x, y = pt[0] - P[0], pt[1] - P[1]
        return (P[0] + x * math.cos(r) - y * math.sin(r), P[1] + x * math.sin(r) + y * math.cos(r))

    s = p["spine"]
    spine_len = L["spine"] * sq
    C = _add(P, _dir_up(s), spine_len)
    mid = _add(P, _dir_up(s), spine_len * 0.5)
    ctrl = _add(mid, _dir_up(s + 90), p["bend"] * 0.12)
    na = s + p["neck"]
    N = _add(C, _dir_up(na), L["neck"] + (2.0 if projection is not None else 0))
    hr = L["head_r"]
    H = _add(N, _dir_up(na + p["head"] * 0.35), hr * bp["head_sink"])
    H = (H[0], H[1] - p["head_tuck"])
    head_rot = na + p["head"] + rot

    sh_off = bp["shoulder_spread"] * (1.0 - 0.85 * turn)
    hip_off = bp["hip_spread"] * spread
    chest_drop = _add(C, _dir_up(s), -bp["shoulder_drop"])
    sh_n = (chest_drop[0] + sh_off, chest_drop[1])
    sh_f = (chest_drop[0] - sh_off, chest_drop[1])
    hip_n = (P[0] + hip_off, P[1])
    hip_f = (P[0] - hip_off, P[1])
    if projection is not None:
        half_shoulder = 4.55
        shoulder_y = chest_drop[1] - 2.4 + p["shoulder_lift"]
        sh_n = (chest_drop[0] + half_shoulder * (1 - .54 * body_turn),
                shoulder_y + 1.1 * body_turn)
        sh_f = (chest_drop[0] - half_shoulder * (1 + .30 * body_turn),
                shoulder_y - 1.1 * body_turn)
    limit_on = turn >= 0.45  # facing us, image-plane "backwards" bends are legitimate

    def clampj(v, lo, hi):
        return min(hi, max(lo, v)) if limit_on else v

    def arm(side, sh):
        lu = L["upper_arm"] * p["uarm_" + side]
        lf = L["forearm"] * p["farm_" + side]
        a = p["arm_" + side] + s
        el = clampj(p["elbow_" + side], *lim["elbow"])
        e = _add(sh, _dir_down(a), lu)
        h = _add(e, _dir_down(a + el), lf)
        w = p["ik_hand_%s_w" % side]
        if w > 0:
            tx = p.get("ik_hand_%s_tx" % side, 0.0) * bp["widths"]["torso"] * 0.5
            tgt = (P[0] + p["ik_hand_%s_x" % side] + tx, P[1] + p["ik_hand_%s_y" % side])
            sign = 1.0 if p["ik_hand_%s_bend" % side] >= 0 else -1.0
            e2 = two_bone_ik(sh, tgt, lu, lf, sign)
            h2 = _ik_end(sh, e2, tgt, lf)
            if projection is None:
                e, h = lerp(e, e2, w), lerp(h, h2, w)
            else:
                e, h = blend_chain(sh, e, h, e2, h2, lu, lf, w)
        return e, h

    def leg(side, hip):
        lt = L["thigh"] * p["thigh_" + side]
        ls = L["shin"] * p["shin_" + side]
        a = p["leg_" + side]
        kn = clampj(p["knee_" + side], *lim["knee"])
        k = _add(hip, _dir_down(a), lt)
        an = _add(k, _dir_down(a + kn), ls)
        w = p["ik_foot_%s_w" % side]
        if w > 0:
            tgt = (p["ik_foot_%s_x" % side], p["ik_foot_%s_y" % side])
            k2 = two_bone_ik(hip, tgt, lt, ls, +1)
            if limit_on:  # never let IK hyperextend the knee
                ta = _ang_down(k2[0] - hip[0], k2[1] - hip[1])
                sa = _ang_down(tgt[0] - k2[0], tgt[1] - k2[1])
                if sa - ta > lim["knee"][1]:
                    k2 = two_bone_ik(hip, tgt, lt, ls, -1)
            a2 = _ik_end(hip, k2, tgt, ls)
            if projection is None:
                k, an = lerp(k, k2, w), lerp(an, a2, w)
            else:
                k, an = blend_chain(hip, k, an, k2, a2, lt, ls, w)
        sx, sy = an[0] - k[0], an[1] - k[1]
        sl = max(1e-6, math.hypot(sx, sy))
        sx, sy = sx / sl, sy / sl
        sign = 1.0 if (side == "n" or turn >= 0.4) else -1.0
        fa = math.radians(p["foot_" + side] * sign)
        fx, fy = -sy * sign, sx * sign
        fx, fy = fx * math.cos(fa) - fy * math.sin(fa), fx * math.sin(fa) + fy * math.cos(fa)
        fl = L["foot"] * (0.6 + 0.4 * turn)
        if projection is not None:
            lateral = 1 if side == "n" else -1
            fx = lateral * (1 - body_turn) * .62 + body_turn
            fy = -.35 * (1 - body_turn)
            fl = max(3.5, fl)
        toe = (an[0] + fx * fl, an[1] + fy * fl)
        return k, an, toe

    e_n, h_n = arm("n", sh_n)
    e_f, h_f = arm("f", sh_f)
    k_n, a_n, t_n = leg("n", hip_n)
    k_f, a_f, t_f = leg("f", hip_f)

    pts = dict(pelvis=P, chest=C, spine_ctrl=ctrl, neck=N, head=H,
               shoulder_n=sh_n, elbow_n=e_n, hand_n=h_n,
               shoulder_f=sh_f, elbow_f=e_f, hand_f=h_f,
               hip_n=hip_n, knee_n=k_n, ankle_n=a_n, toe_n=t_n,
               hip_f=hip_f, knee_f=k_f, ankle_f=a_f, toe_f=t_f)
    pts = {k: R(v) for k, v in pts.items()}
    sp = min(1.25, max(0.0, p["sprout"]))
    Hc = pts["head"]
    if sp != 1.0:
        for k in pts:
            if k != "head":
                v = pts[k]
                pts[k] = (Hc[0] + (v[0] - Hc[0]) * sp, Hc[1] + (v[1] - Hc[1]) * sp)
    return Bones(head_rot=head_rot + p["head_spin"], head_r=hr, sprout=sp, turn=turn,
                 torso_w=bp["widths"]["torso"] / math.sqrt(sq), **pts)


# ---------------------------------------------------------------- animator

class Rng:
    """Tiny deterministic LCG so previews are reproducible (and portable to C)."""

    def __init__(self, seed=1):
        self.s = seed & 0xFFFFFFFF

    def next(self):
        self.s = (1664525 * self.s + 1013904223) & 0xFFFFFFFF
        return self.s / 4294967296.0


class Animator:
    """Plays clips with crossfades, adds blink/breath, runs secondary springs,
    and tracks a smoothed head velocity that the head effects stream along.

    secondary: 0 = off, 1 = full. Step at a fixed tick (60 Hz) and render at any rate.
    """

    def __init__(self, clip: Clip, secondary=1.0, seed=7):
        self.clip = clip
        self.t = 0.0
        self.prev = None
        self.fade = 1.0
        self.fade_len = 0.0
        self.secondary = secondary
        self.rng = Rng(seed)
        self.seed_base = seed
        self.next_blink = 1.2 + 2.5 * self.rng.next()
        self.blink_t = -1.0
        self.spring = {}
        self.spring_v = {}
        self.last_root = None
        self.root_v = (0.0, 0.0)
        self.last_head = None
        self.head_v = (0.0, 0.0)
        self.time = 0.0
        self._cyc = None

    def play(self, clip: Clip, blend_s=0.25):
        self.prev = (self.clip, self.t)
        self.clip = clip
        self.t = 0.0
        self.fade_len = blend_s
        self.fade = 0.0 if blend_s > 0 else 1.0
        self._cyc = None

    def target(self):
        p = self.clip.sample(self.t)
        if self.prev and self.fade < 1.0:
            pc, pt = self.prev
            q = pc.sample(pt + self.t)
            p = blend(q, p, ease("inout", self.fade))
        return p

    def step(self, dt):
        self.time += dt
        self.t += dt
        if self.prev and self.fade_len > 0:
            self.fade = min(1.0, self.fade + dt / self.fade_len)
        p = self.target()
        if self.clip.breathe:
            if self.clip.loop:
                per = self.clip.duration / max(1, round(self.clip.duration / 3.6))
                ph = math.sin((self.t % self.clip.duration) * 2 * math.pi / per)
            else:
                ph = math.sin(self.time * 2 * math.pi / 3.6)
            p["spine"] += 0.9 * ph
            p["neck"] -= 0.5 * ph
            p["root_y"] += 0.22 * ph
            p["torso_sq"] *= 1.0 + 0.012 * ph
        if self.clip.loop:
            cyc = math.floor(self.t / self.clip.duration)
            if cyc != self._cyc:
                self._cyc = cyc
                r = Rng(self.seed_base)
                self.blink_t = -1.0
                self.next_blink = cyc * self.clip.duration + 0.6 + (self.clip.duration - 1.2) * r.next()
        if self.clip.blink and p["eyes"] in ("open", "half", "wide", "focus", "suave"):
            now = self.t if self.clip.loop else self.time
            if now >= self.next_blink:
                self.blink_t = now
                self.next_blink = math.inf if self.clip.loop else now + 2.2 + 3.3 * self.rng.next()
            bt = now - self.blink_t
            if 0 <= bt < 0.14:
                p["lid"] = max(p["lid"], 1.0 - abs(bt - 0.07) / 0.07 * 0.9)
        rp = (p["root_x"], p["root_y"])
        if self.last_root is not None and dt > 0:
            v = ((rp[0] - self.last_root[0]) / dt, (rp[1] - self.last_root[1]) / dt)
            acc = ((v[0] - self.root_v[0]) / dt, (v[1] - self.root_v[1]) / dt)
            self.root_v = v
        else:
            acc = (0.0, 0.0)
        self.last_root = rp
        amt = self.secondary
        if amt > 0:
            k, zeta = 170.0, 0.42
            c = 2 * zeta * math.sqrt(k)
            for ch in SPRING_CHANNELS:
                tv = p[ch]
                if ch == "head":
                    tv += max(-12, min(12, -acc[0] * 0.004))
                x = self.spring.get(ch, tv)
                v = self.spring_v.get(ch, 0.0)
                kk = k * (0.55 if ch in ("head", "neck") else 1.0)
                cc = c * (0.75 if ch in ("head", "neck") else 1.0)
                v += (kk * (tv - x) - cc * v) * dt
                x += v * dt
                self.spring[ch], self.spring_v[ch] = x, v
                p[ch] = p[ch] + amt * (x - p[ch])
        # smoothed head velocity: the head effect streams along it
        Bs = solve(p)
        hc = Bs.head
        # head history in world (clip) space, for effects whose parcels live in the world (round 5):
        # x mirrored by the pose's facing about the pelvis, plus the travel a loop hands the engine
        pf = 1.0 if p.get("facing", 1.0) >= 0 else -1.0
        tv0 = self.clip.travel[0] / self.clip.duration if self.clip.loop else 0.0
        hxw = Bs.pelvis[0] + pf * (hc[0] - Bs.pelvis[0]) + pf * tv0 * self.time
        hist = getattr(self, "hist", None)
        if hist is None or (hist and self.time < hist[-1][0]):
            hist = self.hist = []
        hist.append((self.time, hxw, hc[1], pf))
        while len(hist) > 2 and hist[0][0] < self.time - 1.4:
            hist.pop(0)
        if self.last_head is not None and dt > 0:
            iv = ((hc[0] - self.last_head[0]) / dt, (hc[1] - self.last_head[1]) / dt)
            a = 1 - math.exp(-dt / 0.12)
            self.head_v = (self.head_v[0] + (iv[0] - self.head_v[0]) * a,
                           self.head_v[1] + (iv[1] - self.head_v[1]) * a)
        self.last_head = hc
        tv = self.clip.travel[0] / self.clip.duration if self.clip.loop else 0.0
        p["_vel"] = (self.head_v[0] + tv, self.head_v[1])  # in-place loops still move him
        p["_time"] = self.time
        p["_hhist"] = list(self.hist)
        p["_hr"] = Bs.head_r
        p["_pf"] = pf
        return p


def run(clip: Clip, fps=30, secondary=1.0, tick=60, seconds=None, seed=7, preroll=None):
    """Yield (frame_index, pose, animator) at fps, stepping at `tick` Hz.
    Loops get a one-cycle preroll so springs settle and frame 0 matches the loop end."""
    an = Animator(clip, secondary=secondary, seed=seed)
    dur = seconds if seconds is not None else clip.duration
    if preroll is None:
        preroll = clip.duration if clip.loop else 0.0
    sub = max(1, round(tick / fps))
    dt = 1.0 / (fps * sub)
    for _ in range(int(round(preroll * fps * sub))):
        an.step(dt)
    if clip.loop:
        an.t = 0.0
        an.last_root = None
        an.last_head = None
        an._cyc = None
    nframes = int(round(dur * fps))
    pose = None
    for f in range(nframes):
        if f == 0:
            pose = an.step(1e-6)
        else:
            for _ in range(sub):
                pose = an.step(dt)
        yield f, pose, an
