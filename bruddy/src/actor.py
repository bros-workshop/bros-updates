"""Offscreen pose rendering shared by the desktop worker and previews."""
from collections import OrderedDict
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
import legible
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


def render(deck, height, pose_name, density=1, *, facing=1, offset_x=0, backdrop=None, renderer=None, sample=None,
           look=None, headroom=None):
    """Keep a fixed foot line and bounded head envelope across all poses.

    backdrop: luminance 0-1 of the page behind him; None = unknown, and nothing is drawn.  The soft rim
    shade or spill is measured from his rendered head, so it is absent wherever he already reads."""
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
    props = None
    solid = []
    if isinstance(pose_name, dict):
        pose, clip, t = pose_name, None, .65
        solid = [pr for pr in pose.get("_props") or () if pr.get("solid")]
        if pose.get("_props") or pose.get("_marks"):
            props = _Props([pr for pr in pose.get("_props") or () if not pr.get("solid")], pose.get("_marks") or [])
            t = pose.get("_clip_t", t)
    elif pose_name.startswith("idle_"):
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
    opacity = pose.get("opacity", 1)
    ox, oy, scale = width/2 + offset_x, canvas_height - (1 if clip else 2) - lift, height / 96
    if headroom is not None:
        # The surface stops at the bezel. Keep the requested height and let
        # the solved pose determine how far below the lip he needs to sit.
        oy = min(oy, headroom+1)

    if "_bead" in pose:
        trail = pose["_bead"]
        from figure.heads import MATERIALS
        trail_color = MATERIALS[look[1]].trail
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_source_rgba(*trail_color, .8)
        ctx.set_line_width(3*scale)
        for i, ((x, y), (xx, yy)) in enumerate(zip(trail, trail[1:])):
            strength = 1-i/len(trail)
            ctx.set_source_rgba(*trail_color, strength)
            ctx.set_line_width(3*scale*strength)
            ctx.move_to(ox+x, oy+y)
            ctx.line_to(ox+xx, oy+yy)
            ctx.stroke()
        for r, color in ((3, trail_color), (1.6, (1, 1, 1))):
            ctx.set_source_rgb(*color)
            ctx.arc(ox+trail[0][0], oy+trail[0][1], scale*r, 0, 2*math.pi)
            ctx.fill()
        return surface

    def solids(layer):
        # ground props marked solid (a portal) belong to the world, not to him: they ignore his fade
        for pr in solid:
            if pr.get("layer", "front") != layer:
                continue
            x, y = pr.get("at", (0, 0))
            params = dict(pr.get("params", {}))
            for key, keys in pr.get("params_keys", {}).items():
                params[key] = draw._keyed(keys, t)
            draw.props.draw(ctx, pr["prop"], (ox + facing * x * scale, oy - y * scale), 0.0, scale, facing,
                            heads.palette("desktop"), t, params, pose)

    figure = solved = None
    if renderer is not None:
        solved = rig.solve(pose, BODY)
        figure = renderer.frame(ctx, pose, solved, sample, look, facing, ox, oy,
                                scale, density, backdrop, shelf=headroom is not None)
        if figure is not None and props:
            # The figure draws these itself. The flat ones stand in for it without 3D graphics.
            props.props = [pr for pr in props.props if not pr.get("flat")]
    if figure is None and (breath := pose.get("_breath")):
        from figure.beats import air
        lift_chest = air(breath[0])
        pose = dict(pose, torso_sq=pose["torso_sq"]+.17*lift_chest,
                    shoulder_lift=pose["shoulder_lift"]+2.8*lift_chest,
                    head_tuck=pose["head_tuck"]+3.6*lift_chest-5.9*air(breath[0]-.055))
    if figure is None and (gesture := pose.get("_idle")):
        pose = {**pose, **{key: pose[key]+value for key, value in gesture.items()}}
    if figure is None and headroom is not None:
        bones = rig.solve(pose, BODY)
        oy = max(oy, (bones.head[1]+bones.head_r)*scale+1)
    solids("back")
    if opacity < 1:
        ctx.push_group()
    heads.draw = quiet_head
    # decided before any pixel work: no rule for this deck/backdrop costs nothing; a repeated frame reuses its halo
    name = deck.get("name")
    wanted = figure is None and legible.applies(name, backdrop)
    key = (None if not wanted or not isinstance(pose_name, str) else
           (name, json.dumps(deck.get("palette"), sort_keys=True, default=str), deck.get("motif"), pose_name,
            facing, offset_x, density, height, round(float(backdrop) * 40)))
    cached = _HALOS.get(key, _MISS) if key else _MISS
    if cached is not _MISS:
        _HALOS.move_to_end(key)
        _paint_halo(ctx, cached, density)
    grouped = wanted and cached is _MISS
    if grouped:
        ctx.push_group()
    try:
        bones = draw.draw_bruddy(ctx, pose, "desktop", ox, oy,
                         bp=BODY, scale=scale, facing=facing, head_opts=opts, t=t, clip=clip or props, clip_t=t, figure=figure,
                         solved=solved if figure is not None else None)
    finally:
        heads.draw = original
    if grouped:
        figure = ctx.pop_group()
        pf = 1.0 if pose.get("facing", 1.0) >= 0 else -1.0
        head = draw.Frame(ox, oy, scale, facing, pf, bones.pelvis[0])(bones.head)
        focus = (head[0] * density, head[1] * density, bones.head_r * scale * density)
        glow = _treat(ctx, figure, width, canvas_height, density, height, backdrop, focus, name)
        if key:
            _HALOS[key] = glow
            while len(_HALOS) > 128:
                _HALOS.popitem(last=False)
    if opacity < 1:
        ctx.pop_group_to_source()
        ctx.paint_with_alpha(opacity)
    solids("front")
    if "_sparks" in pose:
        u, (hx, hy) = pose["_sparks"]
        for i, x in enumerate((-26, 0, 26)):
            ctx.set_source_rgba(.31+.28*i, .9-.23*i, 1, 1-u*u)
            ctx.arc(ox+facing*scale*(x*(1-u)+u*hx),
                    oy-scale*(8+(hy-8)*u+9*math.sin(math.pi*u+i*.4)), scale*2, 0, 2*math.pi)
            ctx.fill()
    return surface


_HALOS = OrderedDict()   # (deck, palette, pose, size, backdrop bucket) -> halo or None, for resting and idle frames
_MISS = object()


def _paint_halo(ctx, glow, density):
    if glow is not None:
        surface, shrink = glow
        ctx.save()
        ctx.scale(shrink / density, shrink / density)
        ctx.set_source_surface(surface, 0, 0)
        ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
        ctx.paint()
        ctx.restore()


def _treat(ctx, figure, width, canvas_height, density, height, backdrop, focus, deck=None):
    """Paint the figure over a contrast halo sized to how badly he reads on the backdrop; returns the halo."""
    w, h = math.ceil(width * density), math.ceil(canvas_height * density)
    probe, pctx = draw.new_surface(w, h)
    pctx.scale(density, density)
    pctx.set_source(figure)
    pctx.paint()
    glow = legible.halo(probe, backdrop, density, height, focus, deck)
    _paint_halo(ctx, glow, density)
    ctx.set_source(figure)
    ctx.paint()
    return glow


class _Props:
    """The few clip fields the renderer reads, for props an authored terrain clip carries."""
    events = speech = ()

    def __init__(self, active, marks=()):
        self.props = active
        self.marks = list(marks)

    def props_at(self, t):
        return self.props


def bounds(height):
    return round(height * 1.5), round(height * 1.42)


def put(directory, deck, height, pose_name, density, **kwargs):
    target = directory / f"{pose_name}.png"
    if not target.exists():
        render(deck, height, pose_name, density, **kwargs).write_to_png(str(target))
