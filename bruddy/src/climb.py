"""A spoken climb or inspection belongs to one window and one supported route."""
from dataclasses import dataclass, replace

from authored import is_authored
from terrain import Contact, intersects, ledge_room


@dataclass(frozen=True)
class Plan:
    source: Contact
    target: Contact
    box: tuple
    monitor: int
    focus: int


@dataclass(frozen=True)
class Inspection:
    source: Contact
    target: Contact     # a viewing spot on the same support
    window: int         # the new pane below it
    box: tuple
    monitor: int
    focus: int
    height: int


def allowed(s):
    """Cheap interruption check between geometry updates."""
    return (s.on_ac and not s.quiet and s.on_foot and s.idle_enabled and not s.asked
            and not s.turn and not s.peek and not s.menu[0] and not s.suppressed
            and not s.renderer.failed and not s.held_clip and not s.clips.ducked
            and not s.waiting_for_camp and not s.pending_world
            and s.action not in {"pickup", "held", "release", "wake", "grip"})


def supported(world, point):
    return (point.plane == "top" and not point.shelf and not point.inset and not point.camp
            and not point.gap and not point.lean and world.supports(point)
            and any(p.window == point.window and p.plane == "top" and p.y == point.y
                    and not p.shelf and not p.inset for p in world.rails))


def inspect(s, start, address, box):
    """Walk along his own ledge until he can look down into the exposed corner."""
    world, h = s.world, s.height
    x, y, width, height = box
    side = start.facing
    edge = x if side > 0 else x+width
    head = round(.6*h)
    if (not s.surface_visible or s.clips.sitting or not is_authored("walk")
            or not 0 <= (edge-start.x)*side < head
            or not ledge_room(start.y, world.canvas)[1] < y < start.y+head):
        return
    ids = [w["id"] for w in world.windows]
    i = ids.index(address)
    if ids.count(start.window) != 1 or ids.index(start.window) >= i:
        return
    # Enough of that window must be visible for his gaze, even if the walk is clear.
    span = round(1.25*h)
    left = edge if side > 0 else edge-span
    ox, oy, ow, oh = world.bounds
    above = [*world.shell, *(w["box"] for w in world.windows[i+1:])]
    if (width < span or height < head or left < ox or left+span > ox+ow or y+head > oy+oh
            or any(intersects((left, y, span, head), rect) for rect in above)):
        return
    stop = replace(start, x=edge+side*round(.5*h))
    if world.shelf_path(start, stop) and world.route_ok("walk", start, stop, h):
        return Inspection(start, stop, address, box, world.monitor["id"], world.snapshot.get("focus"), h)


def bind(s, address, source=None):
    """No alternative landing. The face on the far side is normally out of reach."""
    world = s.world
    start = source or s.contact
    if (not address or not world or not start or start.window == address or not allowed(s)
            or world.shell is None or world.snapshot.get("speech_clear") is not True
            or any(w["fullscreen"] for w in world.windows)
            or not supported(world, start)):
        return
    boxes = [tuple(w["box"]) for w in world.windows if w["id"] == address]
    if len(boxes) != 1:
        return
    if boxes[0][1] > start.y:
        return inspect(s, start, address, boxes[0])
    if not is_authored("reach_ledge"):
        return
    matches = [p for p in world.rails if p.window == address and supported(world, p)
               and world.route_ok("reach_ledge", start, p, s.height)]
    if len(matches) == 1:
        return Plan(start, matches[0], boxes[0], world.monitor["id"], world.snapshot.get("focus"))


def valid(s, plan, source=None):
    if isinstance(plan, Inspection):
        return bind(s, plan.window, source) == plan
    return bool(plan and bind(s, plan.target.window, source) == plan)
