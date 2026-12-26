"""Small, deterministic body-motion tracks for compositor terrain."""
import json
import math
from pathlib import Path

try:
    import rig
except ImportError:
    import actor
    rig = actor.rig

import authored
from motion_events import Cue

POSES = json.loads(Path(__file__).with_name("terrain-poses.json").read_text())
# These edges drive the legacy motion envelopes and their shared event cues.
FOLD_MOMENTS = {
    "magic": (.13, .43), "quiet_magic": (.13, .31), "magic_exit": (.14, None),
    "depart": (.11, None), "arrive": (None, 0), "camp_return": (None, 0),
}
CAMP_WALK_LEAD = .20

# Times are seconds. Positions are fractions of the start-to-end journey,
# except the jump arc, which uses a separate trajectory.
TRACKS = {
    "rig": ((0, "neutral", 0), (.33, "load", 0), (.60, "land", 0), (1.25, "quarter", 0)),
    "facing": ((0, "neutral", 0), (.32, "neutral", 0), (.63, "quarter", 0), (1.55, "quarter", 0), (1.9, "neutral", 0)),
    "jump": ((0, "quarter", 0), (.19, "load", 0), (.30, "launch", 0), (.54, "float", 0),
             (.81, "touch", 0), (.90, "land", 0), (1.25, "quarter", 1)),
    "perch": ((0, "seat_ready", 0), (.31, "seat_brace", 0), (.48, "seat_brace", 0),
              (.70, "seat_fold", .54), (1.02, "seat", 1), (1.24, "seat", 1)),
    "stand_up": ((0, "seat", 1), (.12, "seat", 1), (.39, "seat_fold", .54),
                 (.64, "seat_brace", 0), (.81, "seat_brace", 0), (1.10, "seat_ready", 0)),
    "perch_swing_left": ((0, "seat", 1), (.55, "seat_left", 1), (1.12, "seat", 1)),
    "perch_swing_right": ((0, "seat", 1), (.58, "seat_right", 1), (1.18, "seat", 1)),
    "perch_tilt": ((0, "seat", 1), (.36, "seat_tilt", 1), (.74, "seat_tilt", 1), (1.16, "seat", 1)),
    "perch_look": ((0, "seat", 1), (.22, "seat_look", 1), (.64, "seat_look", 1), (.89, "seat", 1)),
    "perch_down": ((0, "seat", 1), (.28, "seat_down", 1), (.70, "seat_down", 1), (1.05, "seat", 1)),
    "perch_blink": ((0, "seat", 1), (.18, "seat", 1), (.25, "seat_blink", 1),
                    (.39, "seat_blink", 1), (.48, "seat", 1), (.70, "seat", 1)),
    "camp_idle": ((0, "camp_sit", 0), (3.95, "camp_sit", 0)),
    "camp_return": ((0, "camp_sit", 0), (.42, "camp_sit", 0)),
    "camp_depart": ((0, "camp_sit", 0), (.33, "camp_sit", 0)),
    "camp_walk": ((0, "camp_sit", 0), (.20, "quarter", 0), (.70, "quarter", 1), (.95, "camp_sit", 1)),
    "drop": ((0, "neutral", 0), (.19, "float", .14), (.44, "touch", 1),
             (.52, "land", 1), (.76, "neutral", 1)),
    "fall": ((0, "float", 0), (.33, "float", .58), (.52, "touch", 1),
             (.60, "land", 1), (.78, "neutral", 1)),
    "magic": ((0, "neutral", 0), (FOLD_MOMENTS["magic"][0], "fold", 0),
              (FOLD_MOMENTS["magic"][1], "fold", 1), (.62, "neutral", 1)),
    "quiet_magic": ((0, "neutral", 0), (FOLD_MOMENTS["quiet_magic"][0], "fold", 0),
                    (FOLD_MOMENTS["quiet_magic"][1], "fold", 1), (.46, "neutral", 1)),
    "magic_exit": ((0, "neutral", 0), (.24, "fold", 0), (.43, "fold", 0)),
    "depart": ((0, "neutral", 0), (.19, "fold", 0), (.26, "fold", 0)),
    "arrive": ((0, "fold", 0), (.12, "fold", 0), (.35, "neutral", 0)),
    "open": ((0, "neutral", 0), (.26, "neutral", 0), (.53, "notice", 0), (1.03, "notice", 0), (1.35, "quarter", 0)),
    "close": ((0, "sit", 0), (.23, "sit", 0), (.34, "launch", .02), (.49, "float", .34),
              (.76, "touch", 1), (.84, "land", 1), (1.07, "salute", 1), (1.31, "salute", 1), (1.62, "quarter", 1)),
    "move": ((0, "sit", 0), (.22, "balance", .28), (.64, "sit", 1), (1.08, "sit", 1)),
    "burn": ((0, "sit", 0), (.28, "sit", 0), (.42, "notice", 0), (.55, "launch", .10),
             (.71, "float", .55), (.83, "touch", 1), (.92, "land", 1), (1.36, "quarter", 1)),
}
for path in authored.CLIPS.glob("*.json"):
    name = path.stem
    clip = authored.load(name)
    TRACKS[name] = ((0, clip["base"], 0), (clip["duration"], clip["base"], 1))

LEGACY_CUES = {
    "jump": (("launch", "jump"),),
    "burn": (("notice", "effect_reaction"), ("launch", "jump")),
    "perch": (("seat", "sit"),),
    "stand_up": (("seat_brace", "stand"),),
}


def touchdown_time(name):
    if authored.is_authored(name):
        return authored.load(name).get("touchdown")
    if name in {"jump", "close", "burn", "drop"}:
        return next(t for t, pose, _ in TRACKS[name] if pose == "touch")
    return None


def event_cues(name, start, end, height, touchdown):
    source = "walk" if name == "camp_walk" else name
    if authored.is_authored(source):
        lead = CAMP_WALK_LEAD if name == "camp_walk" else 0
        for cue in authored.events(source, start, end, height):
            yield Cue(cue.at+lead, cue.name, cue.data)
        return
    if name in FOLD_MOMENTS:
        out, back = FOLD_MOMENTS[name]
        if out is not None:
            yield Cue(out, "magic_move_start")
        if back is not None:
            yield Cue(back, "magic_move_end")
    for pose, event in LEGACY_CUES.get(name, ()):
        stamp = next(t for t, key, _ in TRACKS[name] if key == pose)
        data = {"effect": "window_burn"} if name == "burn" and event == "effect_reaction" else {}
        yield Cue(stamp, event, data)
    if touchdown is not None:
        yield Cue(touchdown, "land")


def pose(name):
    entry = POSES[name]
    body = rig.full_pose({**rig.POSES[entry.get("base", "stand")], **entry})
    if name == "camp_sit":
        body["_stance"] = "camp_ground"
    return body


def sample(name, elapsed):
    keys = TRACKS[name]
    # Quantize pose time independently of media frame rate.
    time = min(keys[-1][0], math.floor(max(0.0, elapsed) * 120 + 1e-8) / 120)
    for (a, first, start), (b, second, end) in zip(keys, keys[1:]):
        if time > b:
            continue
        u = (time - a) / (b - a)
        w = u*u*(3 - 2*u)
        old, new = pose(first), pose(second)
        body = rig.blend(old, new, w)
        body["body_turn"] = (1-w)*old["body_turn"] + w*new["body_turn"]
        return body, (1-w)*start + w*end
    return pose(keys[-1][1]), keys[-1][2]


PASTIMES = {"board": 11.98, "sack": 6., "idle": 4.}


def motion_length(name, start, end, height):
    if name in PASTIMES:
        return PASTIMES[name]
    if name == "camp_walk":
        return authored.length("walk", start, end, height)+.45
    if authored.is_authored(name):
        return authored.length(name, start, end, height)
    return TRACKS[name][-1][0]


# Emotes that give back a prop another overlay left held: the stow starts from the host under the umbrella.
RELEASES = {"umbrella_stow": "umbrella_open"}


def is_overlay(name):
    return authored.is_authored(name) and bool(authored.load(name).get("overlay"))


def held_base(pose):
    """The pose he holds, as the base an overlay blends over: whole turns wrapped, per-frame prop fields dropped."""
    return authored.normalize_turns({key: value for key, value in pose.items() if not key.startswith("_")})


def travel(name, elapsed, start, end, height=72, base=None):
    """base: the pose he holds. Only overlay clips use it (they play over whatever he holds)."""
    if name in PASTIMES:
        if name == "board":
            from figure import rail
            return pose("neutral"), rail.position("longboard", elapsed, dict(length=rail.LEDGE), start, end, height)
        return pose("neutral"), start
    if name == "camp_idle":
        body, _ = authored.travel("camp_ponder", max(0, elapsed-.35), start, end, height, BODY, pose("neutral"))
        weight = ease(elapsed/.35)*(1-ease((elapsed-3.55)/.40))
        seat = pose("camp_sit")
        # Keep the seated support through the toe check and shrug.
        thought = rig.blend(seat, body, weight)
        for key in ("neck", "head", "head_tuck", "gaze_x", "gaze_y", "eyes", "lid", "shoulder_lift"):
            seat[key] = thought[key]
        return seat, start
    if name == "camp_walk":
        walk = authored.length("walk", start, end, height)
        body, point = authored.travel("walk", max(0, elapsed-CAMP_WALK_LEAD), start, end, height, BODY, pose("quarter"))
        weight = ease(elapsed/CAMP_WALK_LEAD)*(1-ease((elapsed-walk-CAMP_WALK_LEAD)/.25))
        return rig.blend(pose("camp_sit"), body, weight), point
    if authored.is_authored(name):
        mirrored = name == "wall_walk" and end[0] < start[0]
        launch = (-start[0], start[1]) if mirrored else start
        landing = (-end[0], end[1]) if mirrored else end
        declared = base if base is not None and authored.load(name).get("overlay") else pose(authored.load(name)["base"])
        body, point = authored.travel(name, elapsed, launch, landing, height, BODY, declared)
        if name == "wall_kick":
            body, point = fit_jump_canvas(body, point, height)
        if name in ("doze", "camp_sit", "reach_ledge", "umbrella_open", "umbrella_stow"):
            body["_stance"] = name
        return body, (-point[0], point[1]) if mirrored else point
    body, progress = sample(name, elapsed)
    size = height / 72
    lift = 0
    if name == "jump":
        progress = min(1, max(0, (elapsed-.30)/.51))
        lift = min(24, abs(end[0]-start[0])*.24) * 4 * progress * (1-progress)
    if name in {"close", "burn"}:
        rise = 30 if name == "close" else 12
        lift = min(rise, abs(end[0]-start[0])*.27) * 4 * progress * (1-progress)
    x = (1-progress)*start[0] + progress*end[0]
    y = (1-progress)*start[1] + progress*end[1] - lift
    if name in SEAT_MOTION:
        offset = seat_offset(height)
        if name in {"perch", "stand_up"}:
            pin_seat_hands(body, height, offset, progress, elapsed if name == "perch" else 1.11-elapsed)
        return body, (start[0], start[1] + offset * progress)
    if name == "move":
        y += 11 * size
    elif name in {"close", "burn"}:
        y += 11 * size * (1-progress) * max(0, 1-elapsed/.48)
    if name == "magic":
        y -= 11 * size * 4 * progress * (1-progress)
    if name == "quiet_magic":
        fade, appear = FOLD_MOMENTS[name]
        body["opacity"] = 1-ease(elapsed/fade) + ease((elapsed-appear)/.15)
    elif name == "camp_return":
        body["opacity"] = ease(elapsed/.38)
    elif name == "camp_depart":
        body["opacity"] = 1-ease(elapsed/TRACKS[name][-1][0])
    elif name == "magic_exit":
        body["opacity"] = 1-ease((elapsed-FOLD_MOMENTS[name][0])/.29)
    elif name == "depart":
        body["opacity"] = 1-ease((elapsed-FOLD_MOMENTS[name][0])/.15)
    elif name == "arrive":
        body["opacity"] = ease(elapsed/.16)
    return body, (x, y)


def fit_jump_canvas(body, point, height):
    from actor import bounds
    bones = rig.solve(body, BODY)
    scale = height/96
    # Reserve the headset and ears as well as the face. Move the sprite origin
    # and the local rig in opposite directions, preserving world contacts.
    top = bones.head[1]+1.95*bones.head_r
    shift = max(0.0, top-(bounds(height)[1]-5)/scale)
    if shift:
        amount = shift/rig.body_k(BODY)[0]
        body["root_y"] -= amount
        for side in ("n", "f"):
            body[f"ik_foot_{side}_y"] -= amount
    return body, (point[0], point[1]-shift*scale)


def desktop_travel(name, elapsed, start, end, height, base=None):
    body, point = travel(name, elapsed, start, end, height, base)
    if name == "drop":
        u = min(1, max(0, (elapsed-.10)/.34))
        point = (start[0]+(end[0]-start[0])*ease(u), start[1]+(end[1]-start[1])*u*u)
    elif name == "close" and end[1] > start[1]:
        u = min(1, max(0, (elapsed-.12)/.64))
        point = (start[0]+(end[0]-start[0])*u, start[1]+(end[1]-start[1])*u*u)
    if name in ("camp_return", "camp_depart"):
        body["_stance"] = "camp_ground"
    if name == "jump":
        body["_stance"] = name
    return body, point


BODY = rig.body_params(.1)
GESTURES = ("perch_swing_left", "perch_look", "perch_blink", "perch_swing_right", "perch_tilt", "perch_down")
SEAT_MOTION = {"perch", "stand_up", *GESTURES}


def seat_offset(height):
    return rig.adapt(pose("seat"), BODY)["root_y"] * height / 96 - 1.5


def shelf_hop(motion, elapsed, height):
    """Leave the seat for a standing trick, or spring back and sit in one motion."""
    start, end = motion.start, motion.end
    rising = motion.name == "perch"
    flight = motion.duration-.55
    t = elapsed-(.24 if rising else .32)
    u = min(1, max(0, t/flight))
    seated = ease((t-flight+.16)/.38) if rising else 1-ease((t+.21)/.39)
    drop = seat_offset(height)*seated
    x = start.x+(end.x-start.x)*ease(u)
    y = start.y+(end.y-start.y)*u-abs(end.y-start.y)*u*(1-u)
    body = pose("neutral")
    body["_beat"] = "shelf_hop", t, dict(flight=flight, seated=seated)
    body["_drop"] = drop
    facing = start.facing if u < .5 else end.facing
    if abs(end.x-start.x) > height/2 and .05 < u < .95:
        facing = 1 if end.x > start.x else -1
    return body, (x, y+drop), facing


def pin_seat_hands(body, height, offset, progress, elapsed):
    model = rig.adapt(body, BODY)
    arm_scale = rig.body_k(BODY)[1]
    weight = ease((elapsed-.05)/.22)
    arms = rig.solve(body, BODY)
    total = BODY["lengths"]["upper_arm"] + BODY["lengths"]["forearm"]
    for side, sign in (("n", 1), ("f", -1)):
        target = (sign*16, (offset*progress+1)/(height/96))
        shoulder = getattr(arms, "shoulder_" + side)
        extension = min(1.5, max(1, (math.dist(shoulder, target)+.2)/total))
        body[f"ik_hand_{side}_x"] = (target[0]-model["root_x"])/arm_scale
        body[f"ik_hand_{side}_y"] = (target[1]-model["root_y"])/arm_scale
        body[f"uarm_{side}"] = body[f"farm_{side}"] = 1 + weight*(extension-1)
        body[f"ik_hand_{side}_w"] = weight


def ease(progress):
    u = min(1.0, max(0.0, progress))
    return u * u * (3 - 2 * u)


def looks_back(name, elapsed):
    return name == "close" and elapsed >= .92
