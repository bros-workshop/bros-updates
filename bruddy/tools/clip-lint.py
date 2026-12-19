#!/usr/bin/env python3
"""Lint the designer-authored terrain clips (bruddy/src/terrain-clips/*.json).

Errors (exit status 1):
  turn-final   a whole-turn channel (root_rot, head_spin) whose final value is not within 1 degree of a whole
               number of turns from its start orientation. The clip would hand off to the host rotated.

Warnings (exit status 0 unless --strict):
  big-step     consecutive keys on an angle channel more than 270 degrees apart: almost always a wrap bug
               (a flip keyed -360 and then 0 spins the other way through the second segment).
  late-first   a channel first keyed after t = 0 whose value differs from the base pose it replaces. The
               loader applies a channel's first key from frame 0, so it pops in on the first frame.

Usage: clip-lint.py [--strict] [clip.json ...]   (no arguments: every clip in src/terrain-clips)
Standard library only.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIPS = ROOT / "src" / "terrain-clips"
sys.path.insert(0, str(ROOT / "rig"))
import rig  # noqa: E402  (standard library only)

TURN_CHANNELS = ("root_rot", "head_spin")
ANGLES = TURN_CHANNELS + (
    "spine", "bend", "neck", "head", "arm_n", "elbow_n", "arm_f", "elbow_f",
    "leg_n", "knee_n", "leg_f", "knee_f", "foot_n", "foot_f")
CONTACT = ("grip_n", "grip_f", "plant_n", "plant_f")
# channels whose first key legitimately differs from the base: the pelvis and contacts are set by position,
# and an IK target does nothing while its weight (ik_*_w, keyed separately) is 0
SKIP_LATE = {"frame", "root_x", "root_y", "off_x", "off_y", "ground_y"}
SKIP_LATE_PREFIX = CONTACT + ("ik_hand_", "ik_foot_")
TURN_TOLERANCE = 1.0
STEP_LIMIT = 270.0


def tracks(spec):
    """{channel: [(t, value)]} in time order, the way authored.load expands a clip's keys."""
    out = {}
    for key in spec.get("keys", ()):
        values = rig.expand(dict(key["set"]))
        for contact in CONTACT:
            if contact in values:
                x, y, w = values.pop(contact)
                values.update({contact + "_x": x, contact + "_y": y, contact + "_w": w})
        for channel, value in values.items():
            out.setdefault(channel, []).append((float(key["t"]), value))
    for keys in out.values():
        keys.sort(key=lambda k: k[0])
    return out


def base_pose(spec, poses):
    base = dict(rig.DEFAULTS)
    entry = poses.get(spec.get("base"))
    if entry:
        base.update(rig.expand(dict(entry)))
    return base


def lint(name, spec, poses=None):
    """[(severity, rule, message)] for one clip's spec."""
    found = []
    by_channel = tracks(spec)
    base = base_pose(spec, poses or {})
    for channel, keys in sorted(by_channel.items()):
        numeric = [(t, v) for t, v in keys if isinstance(v, (int, float))]
        if channel in TURN_CHANNELS and numeric:
            start = numeric[0][1] if numeric[0][0] <= 0 else float(base.get(channel) or 0.0)
            turns = (numeric[-1][1] - start) / 360.0
            off = abs(turns - round(turns)) * 360.0
            if off > TURN_TOLERANCE:
                found.append(("error", "turn-final",
                              f"{channel} starts at {start:g} and ends at {numeric[-1][1]:g}: "
                              f"{off:.0f} degrees from a whole number of turns"))
        if channel in ANGLES:
            for (t0, a), (t1, b) in zip(numeric, numeric[1:]):
                if abs(b - a) > STEP_LIMIT:
                    found.append(("warning", "big-step",
                                  f"{channel} jumps {a:g} to {b:g} between {t0:g}s and {t1:g}s"))
        if channel in SKIP_LATE or channel.startswith(SKIP_LATE_PREFIX) or not keys or keys[0][0] <= 0:
            continue
        first, then = keys[0][1], base.get(channel)
        tolerance = 0.25 if channel in ANGLES else 0.02
        if isinstance(first, (int, float)) and isinstance(then, (int, float)):
            differs = abs(first - then) > tolerance
        else:
            differs = first != then
        if differs:
            found.append(("warning", "late-first",
                          f"{channel} is first keyed at {keys[0][0]:g}s ({first!r}) but applies from 0s "
                          f"(the {'host' if spec.get('overlay') else 'base'} pose has {then!r})"))
    return found


def main(argv):
    strict = "--strict" in argv
    paths = [Path(a) for a in argv if not a.startswith("--")] or sorted(CLIPS.glob("*.json"))
    poses = json.loads((ROOT / "src" / "terrain-poses.json").read_text())
    errors = warnings = 0
    for path in paths:
        name = path.stem
        for severity, rule, message in lint(name, json.loads(path.read_text()), poses):
            print(f"{severity}: {name}: [{rule}] {message}")
            errors += severity == "error"
            warnings += severity == "warning"
    print(f"{len(paths)} clips, {errors} errors, {warnings} warnings")
    return 1 if errors or (strict and warnings) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
