"""Offscreen pose rendering shared by the desktop worker and previews."""
from functools import lru_cache
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
for directory in ("rig", "heads"):
    sys.path.insert(0, str(ROOT / directory))

import cairo
import draw
import heads
import rig

POSES = json.loads((ROOT / "src/poses.json").read_text())
BODY = rig.body_params(.1)


def outfit(deck):
    installed = heads.HEADS["decks"].get(deck.get("name"))
    if installed:
        return installed
    return heads.HEADS["by_motif"].get(deck.get("motif"), {"style": "ring"})


@lru_cache(maxsize=1)
def idle():
    entry = POSES["idle"]
    clip = rig.Clip.load(entry["clip"])
    return clip, list(rig.run(clip, fps=entry["frames"] / clip.duration))


def render(deck, height, pose_name, density=1):
    """Keep a fixed foot line and bounded head envelope across all poses."""
    palette = heads.palette("golden-era").copy()
    candidate = deck.get("palette")
    if isinstance(candidate, dict):
        palette.update({key: value for key, value in candidate.items() if key in palette})
    palette["_motif"] = deck.get("motif", "ring")
    heads._pal_cache["desktop"] = palette
    style = outfit(deck)
    opts = dict(style)
    rainbow = palette.get("rainbow")
    if not isinstance(rainbow, list) or not rainbow:
        rainbow = heads.palette("golden-era")["rainbow"]
    palette["rainbow"] = [rainbow[min(i, len(rainbow)-1)] for i in range(max(5, len(rainbow)))]
    # The older Ring material has a very long accent across the shoulders.
    # Keep just its calm live ring on this small surface.
    original = heads.draw
    if style["style"] == "glass_ring":
        opts["style"] = "ring"

    def quiet_head(*args, **kwargs):
        if opts["style"] == "ring":
            kwargs["parts"] = tuple(part for part in kwargs.get("parts", ()) if part == "live")
        return original(*args, **kwargs)

    lift = 0
    if pose_name.startswith("idle_"):
        clip, frames = idle()
        _, pose, _ = frames[int(pose_name.removeprefix("idle_"))]
        t = int(pose_name.removeprefix("idle_")) * clip.duration / len(frames)
    else:
        entry = POSES[pose_name]
        base = entry.get("base", "stand")
        pose = rig.full_pose({**rig.POSES[base], **POSES["standing"], **entry}
                             if base == "stand" else {**rig.POSES[base], **entry})
        clip, t = None, .65
        lift = entry.get("lift", 0)

    width, canvas_height = bounds(height)
    surface, ctx = draw.new_surface(math.ceil(width * density), math.ceil(canvas_height * density))
    ctx.scale(density, density)
    heads.draw = quiet_head
    try:
        draw.draw_bruddy(ctx, pose, "desktop", width / 2, canvas_height - (1 if clip else 2) - lift,
                         bp=BODY, scale=height / 96, head_opts=opts, t=t, clip=clip, clip_t=t)
    finally:
        heads.draw = original
    return surface


def bounds(height):
    return round(height * 1.5), round(height * 1.42)


def put(directory, deck, height, pose_name, density):
    target = directory / f"{pose_name}.png"
    if not target.exists():
        render(deck, height, pose_name, density).write_to_png(str(target))
