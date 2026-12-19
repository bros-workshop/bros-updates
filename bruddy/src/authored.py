"""Designer-authored terrain clips: key poses with world contacts.

A clip in terrain-clips/<name>.json lists keys. Each key sets channels at a time
and names the ease into the next key of the same channel (rig.ease names). Body
angles are the rig's own channels. Positions are in desktop body units (one unit
is one pixel when Bruddy is 96 px tall), measured from the current frame:

  frame 0  the start contact (the surface he leaves), +x toward the end point
  frame 1  the end contact (the ledge he is going to), +x the same way

These channels are special:

  root_x, root_y          pelvis, body units in the current frame
  off_x, off_y            an extra pelvis offset (lets a flip rotate about his middle)
  frame                   0..1 journey from the start frame to the end frame;
                          between 0 and 1 the anchor flies a ballistic arc
  grip_n_x/_y/_w          hand contact in the current frame; the solver pins the
  grip_f_x/_y/_w          mitten there (weight _w) so a grip cannot slide
  plant_n_x/_y/_w         ankle contact in the current frame (feet stay put)
  plant_f_x/_y/_w

Every other channel goes to the body pose unchanged, after the clip's base pose.
The clip says how high the flight peaks above the catch ("overshoot", body units).

Optional clip fields:
  rest      a time whose pose the engine may hold indefinitely (a settled rest frame)
  loop      true for a cycle the engine repeats (pose time wraps)
  steps     a stepping clip (the walk): authored contact/down/passing/up phase poses, a start
            weight shift and a settle; travel() fits an even number of steps to the distance and
            solves every foot against a world foothold, so planted feet cannot slide
  markers   [{"t", "name", "event"?, "data"?}]: contact moments and optional shared cues (markers() computes the
            walk's from its step count)
  effect    {"kind", "edge": [x, y], "doc"}: where the effect's nearest visible edge sits in
            frame 0 when the clip starts; the engine places the anchor to put it there
  study_fx  the offscreen stand-in for the effect (studies only; the engine draws nothing)
  props     rig-style props ({"prop", "attach": "hand_n"|"hand_f"|"ground", "at", "from",
            "to", "params", "params_keys"}); "at" is in the current frame, body units
"""
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from motion_events import authored_cue, from_marker

try:
    import rig
except ImportError:
    import actor
    rig = actor.rig

HERE = Path(__file__).resolve().parent
CLIPS = HERE / "terrain-clips"
# The lane-maintained list of clips that have passed review. A clip it does not list is unavailable, and a missing
# list lists nothing (fail closed): is_authored() says no and the engine falls back exactly as it does for a missing clip file.
# One name per line; "#" starts a comment. A name may carry "after=<clip>", which makes it available only while
# that other clip is available too (doze_wake_short wakes from a doze, so it follows doze).
QUALIFIED = CLIPS / "QUALIFIED"
CONTACTS = ("grip_n", "grip_f", "plant_n", "plant_f")
# Channels that can carry whole turns (a flip, a head roll). Limbs and the spine are clamped postures and
# never turn over, so only these two are wrapped on a handoff.
TURN_CHANNELS = ("root_rot", "head_spin")
_CACHE = {}


def wrap_turn(degrees):
    """An angle in (-180, 180]. Values already in range are returned untouched."""
    if -180.0 <= degrees <= 180.0:
        return degrees
    wrapped = (degrees + 180.0) % 360.0 - 180.0
    return 180.0 if wrapped == -180.0 else wrapped


def normalize_turns(pose):
    """Normalize the whole-turn channels mod 360, in place, for handoff to the host or rest pose.

    A clip that ends at -360 then blends into a rest pose at 0 would spin a full turn through the blend.
    Only handoffs call this; inside a clip a deliberate full turn is authored intent and is never unwrapped."""
    for channel in TURN_CHANNELS:
        if isinstance(pose.get(channel), (int, float)):
            pose[channel] = wrap_turn(pose[channel])
    return pose


def load(name):
    if name not in _CACHE:
        data = json.loads((CLIPS / f"{name}.json").read_text())
        events = {}
        for marker in data.get("markers", ()):
            if "event" in marker:
                at = marker["t"]
                if type(at) not in (float, int) or not 0 <= at <= data["duration"]:
                    raise ValueError(f"{name} has an event outside its clip")
                key = at, marker["name"]
                if key in events:
                    raise ValueError(f"{name} has two events on the same marker")
                events[key] = authored_cue(at, marker["event"], marker.get("data"))
        data["_events"] = events
        tracks = {}
        for key in data["keys"]:
            ease = key.get("ease", "inout")
            values = rig.expand(dict(key["set"]))
            for contact in CONTACTS:
                if contact in values:
                    x, y, w = values.pop(contact)
                    values.update({contact + "_x": x, contact + "_y": y, contact + "_w": w})
            for channel, value in values.items():
                tracks.setdefault(channel, []).append((float(key["t"]), value, ease))
        for keys in tracks.values():
            keys.sort(key=lambda k: k[0])
        data["_tracks"] = tracks
        _CACHE[name] = data
    return _CACHE[name]


def duration(name):
    return float(load(name)["duration"])


_LIST = {"key": None, "at": -1e9, "value": None}
_WARNED = set()
_REJECTED_WARNED = set()
RECHECK = 1.0       # seconds between looks at the list's modification time


def _warn(key, message):
    if key not in _WARNED:
        _WARNED.add(key)
        print(message, file=sys.stderr)


def forget_qualified():
    """Drop the cached list so the next question re-reads the file (tests, and a list that changed)."""
    _LIST.update(key=None, at=-1e9, value=None)


def read_qualified(path=None):
    """{clip: required clip or None} from the qualified list.

    Fails closed: a missing or unreadable list is an empty one, so no gated clip plays and only the base procedural
    motion remains, with one line on stderr. None means "no gate" and is only reachable by setting QUALIFIED to
    None, which tests do. The result is cached and re-checked at most once a second, by modification time."""
    target = QUALIFIED if path is None else path
    if target is None:
        return None
    now = time.monotonic()
    if _LIST["key"] and _LIST["key"][0] == str(target) and now-_LIST["at"] < RECHECK:
        return _LIST["value"]
    try:
        stamp = Path(target).stat().st_mtime_ns
    except OSError:
        stamp = None
    if _LIST["key"] == (str(target), stamp) and stamp is not None:
        _LIST["at"] = now
        return _LIST["value"]
    listed = {}
    try:
        text = Path(target).read_text()
    except OSError:
        text = None
        _warn(("missing", str(target)), f"bruddy: clip list {target} is missing or unreadable; no gated clip will play")
    for line in (text or "").splitlines():
        fields = line.split("#", 1)[0].split()
        if fields:
            listed[fields[0]] = next((f[6:] for f in fields[1:] if f.startswith("after=")), None)
    _LIST.update(key=(str(target), stamp), at=now, value=listed)
    return listed


def qualified(name):
    """Whether the review list lets this clip play. A clip that follows another is available only with it."""
    listed = read_qualified()
    if listed is None:
        return True
    seen = set()
    while name is not None:
        if name not in listed or name in seen:
            return False
        seen.add(name)
        name = listed[name]
    return True


def qualified_names():
    """The clips that may play now (empty when the list is missing), or None when the gate is off."""
    listed = read_qualified()
    return None if listed is None else frozenset(name for name in listed if qualified(name))


def unqualified_references():
    """Clips the engine's own source names that exist but are not qualified. They fall back; this lists them."""
    names = {p.stem for p in CLIPS.glob("*.json")}
    found = set()
    for source in HERE.glob("*.py"):
        found |= set(re.findall(r"[\"']([a-z][a-z0-9_]*)[\"']", source.read_text()))
    return sorted(n for n in found & names if not qualified(n))


def startup_check():
    """BRUDDY_STRICT_CLIPS=2: once, at startup, say which unqualified clips the engine references. Never raises."""
    if os.environ.get("BRUDDY_STRICT_CLIPS") == "2":
        try:
            held = unqualified_references()
        except OSError:
            return []
        if held:
            print("bruddy: unqualified clips the engine references (they fall back): " + ", ".join(held),
                  file=sys.stderr)
        return held
    return []


def is_authored(name):
    """Never raises. BRUDDY_STRICT_CLIPS=1 also warns once per unqualified clip that is asked for."""
    if not (CLIPS / f"{name}.json").exists():
        return False
    if qualified(name):
        return True
    if os.environ.get("BRUDDY_STRICT_CLIPS") == "1" and name not in _REJECTED_WARNED:
        _REJECTED_WARNED.add(name)
        print(f"bruddy: clip {name} is not qualified; falling back", file=sys.stderr)
    return False


def _track(keys, t):
    if t <= keys[0][0]:
        return keys[0][1]
    if t >= keys[-1][0]:
        return keys[-1][1]
    for (t0, v0, e), (t1, v1, _) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            if isinstance(v0, str) or e == "hold":
                return v0
            u = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
            return v0 + (v1 - v0) * rig.ease(e, u)
    return keys[-1][1]


def channels(name, elapsed):
    clip = load(name)
    # Pose time is quantized independently of the media frame rate.
    t = math.floor(max(0.0, elapsed) * 120 + 1e-8) / 120
    t = t % clip["duration"] if clip.get("loop") or clip.get("cycle") else min(clip["duration"], t)
    return {ch: _track(keys, t) for ch, keys in clip["_tracks"].items()}, t


def _to_author_y(y, body):
    ab = rig.author_body()
    kl = rig.body_k(body)[0]
    return (y - rig.foot_y(body)) / kl + rig.foot_y(ab)


def _to_body_y(y, body):
    ab = rig.author_body()
    kl = rig.body_k(body)[0]
    return (y - rig.foot_y(ab)) * kl + rig.foot_y(body)


def pose_at(name, elapsed, body_params, base_pose):
    """The rig pose (author units) with the pelvis in the frame's body units, and the frame."""
    ch, t = channels(name, elapsed)
    clip = load(name)
    pose = dict(base_pose)
    kl, ka = rig.body_k(body_params)
    overlay = clip.get("overlay")
    if overlay:
        # the host pose he holds may carry a whole turn from an earlier clip; blend from its short way round
        base_pose = normalize_turns(dict(base_pose))
        pose = dict(base_pose)
    if overlay:
        # an overlay plays on top of whatever pose he holds: unkeyed channels (the pelvis included) stay his
        base_root = (base_pose.get("root_x", 0.0) * kl, _to_body_y(base_pose.get("root_y", 27.0), body_params))
        root_b = (ch.get("root_x", base_root[0]), ch.get("root_y", base_root[1]))
    else:
        root_b = (ch.get("root_x", 0.0), ch.get("root_y", 31.0))
    # off_x/off_y: a pelvis offset on top of the root (used to rotate about his middle, not the pelvis)
    root_b = (root_b[0] + ch.get("off_x", 0.0), root_b[1] + ch.get("off_y", 0.0))
    for key, value in ch.items():
        if key in ("root_x", "root_y", "frame", "off_x", "off_y") or key.startswith(CONTACTS):
            continue
        pose[key] = value
    if "turn" in ch and "body_turn" not in ch:
        pose["body_turn"] = ch["turn"]
    pose["root_x"] = root_b[0] / kl
    pose["root_y"] = _to_author_y(root_b[1], body_params)
    for side in ("n", "f"):
        w = ch.get(f"plant_{side}_w", 0.0)
        if w > 0:
            pose[f"ik_foot_{side}_x"] = ch[f"plant_{side}_x"] / kl
            pose[f"ik_foot_{side}_y"] = _to_author_y(ch[f"plant_{side}_y"], body_params)
            pose[f"ik_foot_{side}_w"] = w
        elif f"plant_{side}_w" in ch:
            pose[f"ik_foot_{side}_w"] = 0.0
    total = body_params["lengths"]["upper_arm"] + body_params["lengths"]["forearm"]
    for side in ("n", "f"):
        w = ch.get(f"grip_{side}_w", 0.0)
        if w <= 0:
            if f"grip_{side}_w" in ch and f"ik_hand_{side}_w" not in ch:
                pose[f"ik_hand_{side}_w"] = 0.0
            continue
        target = (ch[f"grip_{side}_x"], ch[f"grip_{side}_y"])
        pose[f"ik_hand_{side}_x"] = (target[0] - root_b[0]) / ka
        pose[f"ik_hand_{side}_y"] = (target[1] - root_b[1]) / ka
        pose[f"ik_hand_{side}_w"] = w
        # A grip never floats off the edge: stretch the arm a little if it must.
        solved = rig.solve(pose, body_params)
        shoulder = getattr(solved, "shoulder_" + side)
        authored = ch.get(f"uarm_{side}", 1.0)
        need = math.dist(shoulder, target) / (total * 0.999)
        stretch = max(authored, min(1.3, need))
        stretch = authored + w * (stretch - authored)
        pose[f"uarm_{side}"] = pose[f"farm_{side}"] = stretch
    if overlay:
        dur = float(clip["duration"])
        w = 1.0
        if t < overlay.get("in", 0.12):
            w = rig.ease("inout", t / max(1e-6, overlay.get("in", 0.12)))
        elif dur - t < overlay.get("out", 0.2):
            w = rig.ease("inout", (dur - t) / max(1e-6, overlay.get("out", 0.2)))
        blended = rig.blend(base_pose, pose, w)
        for key, value in pose.items():
            blended.setdefault(key, value)
        b0, b1 = base_pose.get("body_turn"), pose.get("body_turn")
        if b0 is not None and b1 is not None:
            blended["body_turn"] = b0 + (b1 - b0) * w
        pose = blended
    return pose, ch.get("frame", 0.0), root_b, clip


def lowest(pose, body_params):
    b = rig.solve(pose, body_params)
    pts = (b.ankle_n, b.ankle_f, b.toe_n, b.toe_f, b.knee_n, b.knee_f, b.hand_n, b.hand_f, b.pelvis)
    return min(p[1] for p in pts) - rig.foot_y(body_params)


def walk_plan(name, start, end, height):
    """The variable step plan of a stepping clip for one journey (body units, seconds).

    A start step, middle steps near the authored stride, then the authored finishing strides (shorter,
    so he decelerates into the stop). Returns contact positions, step timings and pelvis keys."""
    clip = load(name)
    spec = clip["steps"]
    st = spec["stance"]
    D = abs(end[0] - start[0]) / (height / 96)
    first, finish = spec["first"], list(spec["finish"])
    # D = st + sum(strides) - last/2 (the pelvis ends midway between the final two feet)
    room = D - st + finish[-1] / 2 - first - sum(finish)
    if room < spec["stride"] * 0.5:
        # short trip: scale the start and finishing strides down together, no middle steps
        k = max(0.35, (D - st) / max(1e-6, first + sum(finish) - finish[-1] / 2))
        strides = [first * k] + [f * k for f in finish]
        mids = 0
    else:
        mids = max(1, round(room / spec["stride"]))
        strides = [first] + [room / mids] * mids + finish
    times = [spec["t_first"]] + [spec["t_mid"]] * mids + list(spec["t_finish"])
    times = times[:len(strides)]
    # alternate feet so the last step is always the near-front foot (n): he ends in the authored stance
    order = ["f", "n"] if len(strides) % 2 == 0 else ["n", "f"]
    feet = {"f": -st, "n": st}
    xs = [st]
    mids_x = [0.0]
    t0 = spec["start"]
    steps_ = []
    for k, (s_k, T) in enumerate(zip(strides, times)):
        side = order[k % 2]
        lead = max(feet.values())
        steps_.append({"side": side, "t0": t0, "t1": t0 + T, "from": feet[side], "to": lead + s_k})
        feet[side] = lead + s_k
        xs.append(feet[side])
        mids_x.append((feet["n"] + feet["f"]) / 2)
        t0 += T
    # pelvis keys: at each contact the pelvis is midway between the feet; zero speed at both ends
    mids_t = [spec["start"]] + [stp["t1"] for stp in steps_]
    end_t = mids_t[-1] + spec["settle"]
    return {"steps": steps_, "px": mids_x, "pt": mids_t, "end": end_t, "total": mids_x[-1],
            "final_feet": (feet["n"], feet["f"])}


def _hermite(ts, xs, t):
    """Monotone-ish cubic through (ts, xs) with zero end velocities."""
    if t <= ts[0]:
        return xs[0]
    if t >= ts[-1]:
        return xs[-1]
    n = len(ts)
    v = [0.0] * n
    for i in range(1, n - 1):
        v[i] = (xs[i + 1] - xs[i - 1]) / (ts[i + 1] - ts[i - 1])
    for i in range(n - 1):
        if ts[i] <= t <= ts[i + 1]:
            h = ts[i + 1] - ts[i]
            u = (t - ts[i]) / h
            h00, h10 = 2 * u ** 3 - 3 * u * u + 1, u ** 3 - 2 * u * u + u
            h01, h11 = -2 * u ** 3 + 3 * u * u, u ** 3 - u * u
            return h00 * xs[i] + h10 * h * v[i] + h01 * xs[i + 1] + h11 * h * v[i + 1]
    return xs[-1]


def length(name, start=None, end=None, height=72):
    """Seconds this clip runs for a given journey (stepping clips depend on the distance)."""
    clip = load(name)
    if clip.get("wall") and start is not None:
        return wall_length(name, start, end, height)
    if clip.get("steps") and start is not None:
        return walk_plan(name, start, end, height)["end"]
    return float(clip["duration"])


def markers(name, start=None, end=None, height=72):
    """Named contact markers [(t, name)]. Stepping clips also compute contacts."""
    clip = load(name)
    fixed = [(m["t"], m["name"]) for m in clip.get("markers", ())]
    if clip.get("wall") and start is not None:
        plan = _wall_plan(name, start, end, height)
        t1, t2, t3, t4, t5 = plan["t"]
        T = plan["spec"]["time"]
        out = [(0.0, "look_up"), (round(t1 + (t2 - t1) / 2, 3), "wall_plant_f"), (round(t2, 3), "wall_plant_n")]
        for k in range(plan["n"]):
            out.append((round(t2 + (k + 1) * T, 3), "wall_plant_" + ("f" if k % 2 == 0 else "n")))
        out += [(round(t3 + (t4 - t3) / 2, 3), "foot_plant_f"), (round(t4, 3), "foot_plant_n"),
                (round(t4 + 0.25, 3), "nod")]
        return sorted(dict.fromkeys(fixed + out))
    if not clip.get("steps") or start is None:
        return fixed
    plan = walk_plan(name, start, end, height)
    spec = clip["steps"]
    out = [(round(spec["start"] * 0.5, 3), "weight_shift")]
    for stp in plan["steps"]:
        out.append((round(stp["t0"], 3), f"toe_off_{stp['side']}"))
        out.append((round(stp["t1"], 3), f"heel_{stp['side']}"))
    out.append((round(plan["pt"][-1] + spec["settle"] * 0.6, 3), "settle"))
    return sorted(dict.fromkeys(fixed + out))


def events(name, start=None, end=None, height=72):
    """Project the actual clip markers onto the shared motion event vocabulary."""
    explicit = load(name)["_events"]
    for at, marker in markers(name, start, end, height):
        cue = explicit.get((at, marker)) or from_marker(name, at, marker)
        if cue:
            yield cue


def _phase(spec, u):
    """Blend the authored walk positions across one step (u 0..1): contact, down, passing, up, contact."""
    marks = spec["phases"]          # [[u, {channel: value}], ...] with u in 0..1
    for (u0, a), (u1, b) in zip(marks, marks[1:]):
        if u0 <= u <= u1:
            w = rig.ease("inout", (u - u0) / max(1e-6, u1 - u0))
            return {k: a[k] + (b.get(k, a[k]) - a[k]) * w for k in a}
    return dict(marks[-1][1])


def _stepper(name, elapsed, start, end, height, body_params, base_pose):
    """Planted footholds by construction: every foot target is a world position from the step plan, the
    pelvis follows a smooth curve through the midpoints (zero speed at the start and the stop), and the
    authored phase poses give height, lean, arm swing and the foot roll across each step's own duration."""
    clip = load(name)
    spec = clip["steps"]
    plan = walk_plan(name, start, end, height)
    kl = rig.body_k(body_params)[0]
    fy = rig.foot_y(body_params)
    T0, Ts = spec["start"], spec["settle"]
    t = max(0.0, elapsed)
    walk_end = plan["pt"][-1]
    feet = {"n": spec["stance"], "f": -spec["stance"]}
    swing, u, k_now = None, 0.0, -1
    for k, stp in enumerate(plan["steps"]):
        if t >= stp["t1"]:
            feet[stp["side"]] = stp["to"]
        elif t >= stp["t0"]:
            swing, k_now = stp, k
            u = (t - stp["t0"]) / (stp["t1"] - stp["t0"])
    px = _hermite(plan["pt"], plan["px"], t)
    n_steps = len(plan["steps"])
    pose = dict(base_pose)
    rest = spec["rest"]
    if t <= T0:
        w = rig.ease("inout", t / T0)
        ph = {key: rest.get(key, 0.0) + (spec["shift"].get(key, rest.get(key, 0.0)) - rest.get(key, 0.0)) * w
              for key in set(rest) | set(spec["shift"])}
        amp = 0.0
    elif swing:
        ph = _phase(spec, u)
        amp = 1.0
        if k_now == 0:
            amp = rig.ease("inout", u)
        # the lean comes off during the last step so he stops upright, with no rock back afterwards
        if k_now >= n_steps - 2:
            span = plan["steps"][-1]["t1"] - plan["steps"][-2]["t0"]
            g = min(1.0, (t - plan["steps"][-2]["t0"]) / span)
            ph["spine"] = ph["spine"] + (spec["stop_lean"] - ph["spine"]) * rig.ease("inout", g)
            amp *= 1 - 0.6 * g
    else:
        w = rig.ease("inout", min(1.0, (t - walk_end) / Ts))
        last = dict(spec["phases"][0][1], spine=spec["stop_lean"])
        ph = {key: last.get(key, rest.get(key, 0.0)) + (rest.get(key, 0.0) - last.get(key, rest.get(key, 0.0))) * w
              for key in set(last) | set(rest)}
        # one small weighted settle down and up over the feet
        ph["root_y"] = ph.get("root_y", 31.0) - spec["settle_dip"] * math.sin(math.pi * w)
        amp = 0.0
    arm = spec["arm"] * amp * math.cos(math.pi * u) if swing else 0.0
    root_y = ph.pop("root_y", 31.0)
    for key, value in ph.items():
        pose[key] = value
    if swing and swing["side"] == "f":
        pose["arm_f"] = pose.get("arm_f", -17) + arm
        pose["arm_n"] = pose.get("arm_n", 4) - arm
    elif swing:
        pose["arm_n"] = pose.get("arm_n", 4) + arm
        pose["arm_f"] = pose.get("arm_f", -17) - arm
    pose["root_x"] = 0.0
    pose["root_y"] = _to_author_y(root_y, body_params)
    for side in ("n", "f"):
        x, y, roll = feet[side] - px, fy, 0.0
        if swing and side == swing["side"]:
            span = swing["to"] - swing["from"]
            # the foot lifts clear before it travels and is set down after it arrives (no skating)
            lead = spec.get("lift_lead", 0.0)
            prog = min(1.0, max(0.0, (u - lead) / max(1e-6, 1.0 - 1.6 * lead)))
            x = swing["from"] + span * rig.ease("inout", prog) - px
            y = fy + spec["lift"] * min(1.0, span / spec["stride"] + 0.25) * math.sin(math.pi * u)
            roll = spec["toe_off"] * (1 - rig.ease("out", min(1.0, u * 2.5))) + \
                spec["heel"] * rig.ease("in", max(0.0, u * 1.6 - 0.6))
        pose[f"ik_foot_{side}_x"] = x / kl
        pose[f"ik_foot_{side}_y"] = _to_author_y(y, body_params)
        pose[f"ik_foot_{side}_w"] = 1.0
        pose[f"foot_{side}"] = roll
    if t <= T0:   # the back heel lifts as the weight shifts forward
        pose["foot_f"] = spec["toe_off"] * 0.6 * rig.ease("inout", t / T0)
    total = plan["total"]
    frac = px / total if total else 1.0
    return pose, (start[0] + (end[0] - start[0]) * frac, start[1] + (end[1] - start[1]) * frac)


def _rot(v, deg):
    r = math.radians(deg)
    return (v[0] * math.cos(r) - v[1] * math.sin(r), v[0] * math.sin(r) + v[1] * math.cos(r))


def _mix(a, b, w):
    return {k: a.get(k, b.get(k, 0.0)) + (b.get(k, a.get(k, 0.0)) - a.get(k, b.get(k, 0.0))) * w for k in set(a) | set(b)}


def _wall_plan(name, start, end, height):
    clip = load(name)
    spec = clip["wall"]
    s = height / 96
    H = (start[1] - end[1]) / s
    py0 = spec["low"] + spec["stance"]
    total = max(spec["step"], H - spec["top_gap"] - spec["stance"] - py0)
    n = max(2, 2 * round(total / (2 * spec["step"])))
    t1 = spec["look"]
    t2 = t1 + spec["on"]
    t3 = t2 + n * spec["time"]
    t4 = t3 + spec["over"]
    t5 = t4 + spec["settle"]
    return dict(spec=spec, s=s, H=H, py0=py0, total=total, n=n, step=total / (n / 2), t=(t1, t2, t3, t4, t5))


def wall_length(name, start, end, height=72):
    return _wall_plan(name, start, end, height)["t"][-1]


def _wall_walk(name, elapsed, start, end, height, body_params, base_pose):
    """Walk up a vertical window border as though gravity were optional (Bible §2). World units have the
    origin at the foot of the wall, x toward the wall, y up; the wall face is x = 0 and its top is y = H.
    The engine's start is the floor point `offset` units out from the wall; its end is on the top rail."""
    plan = _wall_plan(name, start, end, height)
    spec, s, H, py0, n, step = plan["spec"], plan["s"], plan["H"], plan["py0"], plan["n"], plan["step"]
    t1, t2, t3, t4, t5 = plan["t"]
    fy = rig.foot_y(body_params)
    st, off, T = spec["stance"], spec["offset"], spec["time"]
    ch = spec["channels"]
    t = min(max(0.0, elapsed), t5)
    wall_x = -fy
    stand_p = (-off, 31.0)
    feet0 = {"n": (-off + st, fy), "f": (-off - st, fy)}
    wall_p0 = (-31.0, py0)
    wall_feet0 = {"n": (wall_x, py0 + st), "f": (wall_x, py0 - st)}
    py1 = py0 + plan["total"]
    top_p = (spec["land"], H + 31.0)
    top_feet = {"n": (spec["land"] + st, H + fy), "f": (spec["land"] - st, H + fy)}
    pose_ch = dict(ch["rest"])
    arm = 0.0

    def arc(a, b, w, lift_dir, lift):
        return (a[0] + (b[0] - a[0]) * w + lift_dir[0] * lift * math.sin(math.pi * w),
                a[1] + (b[1] - a[1]) * w + lift_dir[1] * lift * math.sin(math.pi * w))

    if t <= t1:                                     # look up the wall
        w = rig.ease("inout", t / t1)
        P, theta, feet = stand_p, 0.0, dict(feet0)
        pose_ch = _mix(ch["rest"], ch["look"], w)
    elif t <= t2:                                   # step onto it: the back foot first, then the front
        u = (t - t1) / (t2 - t1)
        w = rig.ease("inout", u)
        theta = -90.0 * w
        mid = (stand_p[0] * 0.45 + wall_p0[0] * 0.55 - 4, max(stand_p[1], wall_p0[1]) + 4)
        P = arc(stand_p, wall_p0, w, (0, 1), 4.0) if False else (
            stand_p[0] + (wall_p0[0] - stand_p[0]) * w, stand_p[1] + (wall_p0[1] - stand_p[1]) * w + 5 * math.sin(math.pi * w))
        uf = min(1.0, u * 2)
        un = max(0.0, u * 2 - 1)
        feet = {"f": arc(feet0["f"], wall_feet0["f"], rig.ease("inout", uf), (-0.6, 0.8), 5.0),
                "n": arc(feet0["n"], wall_feet0["n"], rig.ease("inout", un), (-0.7, 0.7), 5.0)}
        pose_ch = _mix(ch["look"], ch["wall"], w)
    elif t <= t3:                                   # walk up the wall
        k = min(n - 1, int((t - t2) // T))
        u = min(1.0, (t - t2 - k * T) / T)
        ys = {"n": py0 + st, "f": py0 - st}
        for j in range(k):
            ys["f" if j % 2 == 0 else "n"] += step
        swing = "f" if k % 2 == 0 else "n"
        prof = 2 * u * u - u ** 3 if k == 0 else (u + u * u - u ** 3 if k == n - 1 else u)
        P = (-31.0, py0 + step / 2 * (k + prof))
        feet = {sd: (wall_x, ys[sd]) for sd in ("n", "f")}
        feet[swing] = (wall_x - spec["lift"] * math.sin(math.pi * u), ys[swing] + step * rig.ease("inout", u))
        theta = -90.0
        pose_ch = dict(ch["wall"])
        pose_ch["root_y_b"] = 31.0 + (-1.2 if u < 0.25 else 0.5) * math.sin(math.pi * min(1.0, u / 0.25 if u < 0.25 else (u - 0.25) / 0.75))
        arm = spec["arm"] * math.cos(math.pi * u) * (1 if swing == "f" else -1)
    elif t <= t4:                                   # over the corner: the lower foot first, then the upper
        u = (t - t3) / (t4 - t3)
        w = rig.ease("inout", u)
        wall_end_p = (-31.0, py1)
        wf = {"n": (wall_x, py1 + st), "f": (wall_x, py1 - st)}
        corner = (-10.0, H + 18.0)
        if w < 0.5:
            P = arc(wall_end_p, corner, w * 2, (0, 0), 0)
        else:
            P = arc(corner, top_p, w * 2 - 1, (0, 0), 0)
        theta = -90.0 * (1 - w)
        uf = min(1.0, u * 2)
        un = max(0.0, u * 2 - 1)
        feet = {"f": arc(wf["f"], top_feet["f"], rig.ease("inout", uf), (-0.7, 0.7), 8.0),
                "n": arc(wf["n"], top_feet["n"], rig.ease("inout", un), (-0.3, 1.0), 6.0)}
        pose_ch = _mix(ch["wall"], ch["over"], math.sin(math.pi * w)) if w < 1 else dict(ch["rest"])
        if w > 0.5:
            pose_ch = _mix(pose_ch, ch["rest"], (w - 0.5) * 2)
    else:                                           # settle on the rail with a private nod
        u = (t - t4) / (t5 - t4)
        P, theta, feet = top_p, 0.0, dict(top_feet)
        pose_ch = _mix(ch["rest"], ch["nod"], math.sin(math.pi * min(1.0, u * 1.4)))
    # to the rig: the body rotates about the pelvis, footholds stay in the world
    kl = rig.body_k(body_params)[0]
    local_p = (12.0 * (-theta / 90.0), pose_ch.pop("root_y_b", 31.0))
    pose = dict(base_pose)
    for key, value in pose_ch.items():
        pose[key] = value
    pose["arm_n"] = pose.get("arm_n", 4.0) - arm
    pose["arm_f"] = pose.get("arm_f", -17.0) + arm
    pose["root_rot"] = theta
    pose["root_x"] = local_p[0] / kl
    pose["root_y"] = _to_author_y(local_p[1], body_params)
    for side, (wx, wy) in feet.items():
        q = _rot((wx - P[0], wy - P[1]), theta)
        q = (local_p[0] + q[0], local_p[1] + q[1])
        pose[f"ik_foot_{side}_x"] = q[0] / kl
        pose[f"ik_foot_{side}_y"] = _to_author_y(q[1], body_params)
        pose[f"ik_foot_{side}_w"] = 1.0
    origin = (start[0] + off * s, start[1])
    pw = (origin[0] + P[0] * s, origin[1] - P[1] * s)
    return pose, (pw[0] - local_p[0] * s, pw[1] + local_p[1] * s)


def travel(name, elapsed, start, end, height, body_params, base_pose):
    """(pose, point): point is the pixel the renderer's anchor sits on.

    base_pose is the pose he holds when the clip starts. An overlay clip (chuckle, nod, send_off, ...) blends
    over it and back to it, so pass the pose he is actually holding, not the clip's declared base. Once the
    clip has ended (or reached its rest frame) the whole-turn channels come back mod 360 for the handoff."""
    pose, point = _travel(name, elapsed, start, end, height, body_params, base_pose)
    clip = load(name)
    if not (clip.get("loop") or clip.get("cycle")) and elapsed >= clip.get("rest", clip.get("duration", 0.0)):
        normalize_turns(pose)
    return pose, point


def _travel(name, elapsed, start, end, height, body_params, base_pose):
    if load(name).get("wall"):
        return _wall_walk(name, elapsed, start, end, height, body_params, base_pose)
    scale = height / 96
    if load(name).get("steps"):
        return _stepper(name, elapsed, start, end, height, body_params, base_pose)
    pose, frame, root_b, clip = pose_at(name, elapsed, body_params, base_pose)
    sx, sy = start
    ex, ey = end
    u = min(1.0, max(0.0, frame))
    ax = sx + (ex - sx) * u
    ay = sy + (ey - sy) * u
    if 0.0 < u < 1.0 and "flight" in clip:
        # World pelvis heights at launch and catch, in body units with y up.
        launch, catch = clip["flight"]["launch_root_y"], clip["flight"]["catch_root_y"]
        y0 = -sy / scale + launch
        y1 = -ey / scale + catch
        dy = y1 - y0
        over = clip["flight"].get("overshoot", 8.0)
        if "apex" in clip["flight"]:   # a hop that peaks a set height above the launch, whatever the drop
            over = max(over, (y0 - y1) + clip["flight"]["apex"])
        if dy + over > 0:
            a = 2 * (dy + over) + 2 * math.sqrt((dy + over) * over)
            ay -= (a - dy) * u * (1 - u) * scale
    # Poses below the anchor (a hang) move the sprite down instead of off its canvas. An overlay keeps the
    # host's anchor: the pose he holds already sits where it sits.
    drop = 0.0 if clip.get("overlay") else max(0.0, -lowest(pose, body_params) + 2.0)
    if drop:
        pose["root_y"] += drop / rig.body_k(body_params)[0]
        for side in ("n", "f"):
            if pose.get(f"ik_foot_{side}_w", 0) > 0:
                pose[f"ik_foot_{side}_y"] += drop / rig.body_k(body_params)[0]
    t = channels(name, elapsed)[1]
    active = []
    for prop in clip.get("props", ()):
        if prop.get("from", 0.0) <= t <= prop.get("to", 1e9):
            prop = dict(prop)
            if "at_keys" in prop:   # a released prop (a petal) drifts on its own path
                ks = prop["at_keys"]
                prop["at"] = ks[-1][1]
                for (t0, a0), (t1, a1) in zip(ks, ks[1:]):
                    if t0 <= t <= t1:
                        w = rig.ease("inout", (t - t0) / max(1e-6, t1 - t0))
                        prop["at"] = (a0[0] + (a1[0] - a0[0]) * w, a0[1] + (a1[1] - a0[1]) * w)
                        break
                if t < ks[0][0]:
                    prop["at"] = ks[0][1]
            if "at" in prop:
                ax0, ay0 = prop["at"]
                if "frame" in prop:   # a prop that belongs to the start (0) or end (1) contact stays put
                    fx, fy_ = (start if prop["frame"] == 0 else end)
                    ax0 += (fx - ax) / scale
                    ay0 -= (fy_ - (ay)) / scale
                prop["at"] = (ax0, ay0 + drop)
            active.append(prop)
    marks = [m for m in clip.get("marks", ()) if m["t"] <= t <= m["t"] + m.get("len", 0.6)]
    if active or marks:
        pose["_props"], pose["_marks"], pose["_clip_t"] = active, marks, t
    return pose, (ax, ay + drop * scale)
