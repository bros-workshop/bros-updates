"""Window terrain in logical compositor coordinates, with no application metadata."""
from dataclasses import dataclass, field, replace
import math


@dataclass(frozen=True)
class Contact:
    window: int
    x: float
    y: float
    plane: str
    facing: int = 1
    camp: bool = False
    walk_here: bool = False
    ledge: tuple | None = None
    gap: int = 0  # exposed strip below a tiled window
    lean: tuple | None = None  # distance from bezel to app, gaze direction

    home: str = ""
    span: tuple | None = None
    route: str = ""
    feature: float = 0
    gutter: str = ""  # Geometry-only visits track a named berth as the window moves.
    inset: float = 0  # Inside rim for a trick, or a tile against the bare display edge.
    shelf: tuple | None = None  # Only this bar may be behind a window perch.

    @property
    def point(self):
        return self.x, self.y

    @property
    def support(self):
        return self.window, self.plane, self.facing, self.camp


def intersects(a, b):
    x, y, w, h = a
    u, v, s, t = b
    return x < u+s and u < x+w and y < v+t and v < y+h


def box(point, width, height, bounds=None):
    x, y = point
    left = x-width/2
    if bounds:
        ox, _, ow, _ = bounds
        left = min(max(left, ox), ox+ow-width)
    return left, y-height+3, width, height


def without_shelf(obstacles, shelf):
    if not shelf or shelf not in obstacles:
        return obstacles
    # A second layer with the same bounds (for example a menu) still blocks.
    rest = list(obstacles)
    rest.remove(shelf)
    return rest


def clear(point, canvas, bounds, obstacles, *, clip=False, shelf=None):
    x, y, w, h = box(point, *canvas, bounds if clip else None)
    ox, oy, ow, oh = bounds
    if shelf:
        # The drawing fits above the contact even if the padded tile would
        # extend past the top of the output.
        if point[1] <= oy:
            return False
        h -= max(0, oy-y)
        y = max(oy, y)
        obstacles = without_shelf(obstacles, shelf)
    return (ox <= x <= point[0] <= x+w <= ox+ow and oy <= y and y+h <= oy+oh and
            not any(intersects((x, y, w, h), rect) for rect in obstacles))


def monitor_bounds(monitor):
    w, h = monitor['width'], monitor['height']
    if monitor.get('transform', 0) % 2:
        w, h = h, w
    return monitor['x'], monitor['y'], int(w/monitor['scale']), int(h/monitor['scale'])


def output_focus(active, pending, observed, now):
    if active is None or observed is None or active == observed:
        return observed, None
    if pending is None or pending[0] != observed:
        pending = observed, now + .4
    return (active, pending) if now < pending[1] else (observed, None)


def shell_obstacles(layers):
    for level, entries in layers.items():
        for layer in entries:
            name = layer['namespace']
            if name.startswith(('hyprbro-zone', 'hyprbro-saver')):
                return None
    return [(layer['x'], layer['y'], layer['w'], layer['h'])
            for level, entries in layers.items() if level != '0'
            for layer in entries if layer['namespace'] not in {'hyprbro-bruddy', 'cursor-fluid', 'hyprbro-rain'}]


def free_spans(left, right, top, bottom, obstacles):
    """Subtract blocked stretches before picking either end of a ledge."""
    for x, y, w, h in sorted(obstacles, key=tuple):
        if y >= bottom or y+h <= top or x+w <= left:
            continue
        if x >= right:
            break
        if x > left:
            yield left, x
        left = max(left, x+w)
    if left < right:
        yield left, right


def ledge_room(y, canvas, bezel=None):
    # Reserve both the standing envelope and the extra travel of dangling feet.
    top, bottom = y-canvas[1]+3, y+3+math.ceil(canvas[1]*.18)
    if bezel is not None:
        # Lowering the full-size pose can put his feet below the usual strip.
        top, bottom = max(bezel, top), max(bezel+canvas[1], bottom)
    return top, bottom


def contacts(monitor, layers, snapshot, canvas, *, edges_only=False):
    bounds = monitor_bounds(monitor)
    shell = shell_obstacles(layers)
    if shell is None:
        return [], None, bounds
    windows = snapshot.get('windows', [])
    ox, oy, ow, oh = bounds
    candidates, rims = [], []
    bars = [(r["x"], r["y"], r["w"], r["h"])
            for level, entries in layers.items() if level != "0" and edges_only
            for r in entries if (r["namespace"] in {"qoopa-bar", "noctalia-bar"}
                                 or r["namespace"].startswith("noctalia-bar-"))
            and r["w"] > r["h"] and oy <= r["y"] < oy+canvas[1]]
    panes = sorted(w['box'] for w in windows if w['box'][3] >= oh*.72 and w['box'][1] <= oy+canvas[1])
    seams = [(x+w+next_x)/2 for (x, _, w, _), (next_x, _, _, _) in zip(panes, panes[1:])
             if 0 <= next_x-x-w <= 24]
    # Window order is back to front. A floating explorer can have a clear
    # top in front of a filled app. Only surfaces above it can cover it.
    for index in reversed(range(len(windows))):
        window = windows[index]
        x, y, w, h = window['box']
        obstacles = [*shell, *(other['box'] for other in windows[index+1:])]
        tiled = h >= oh*.72 and w >= canvas[0]*2 and y <= oy+canvas[1]
        if window['fullscreen'] or (tiled and not edges_only):
            # Edges mode can stand here. Without a camp cue these x
            # coordinates only anchor a peek below the window.
            inset = canvas[0]/2+6
            left, right = max(x, ox)+inset, min(x+w, ox+ow)-inset
            # Without sampling, keep both standing corners above the composer.
            foot = min(y+h*(.75 if edges_only else 1), oy+oh)-8
            if left <= right:
                for center, facing in ((right, -1), (left, 1)):
                    point = Contact(window['id'], center, foot, 'overlay', facing)
                    if clear(point.point, canvas, bounds, obstacles):
                        rims.append(point)
            if window['fullscreen']:
                break
            continue
        # Top Shelf can sit behind him in Edges. Keep panels, higher windows
        # and the space for dangling feet in the clearance check.
        shelf = next((bar for bar in bars if bar[1] < y and bar[1]+bar[3] > y-canvas[1]+3
                      and bar[0] < x+w and bar[0]+bar[2] > x), None)
        inset_y = 0
        if shelf:
            obstacles = without_shelf(obstacles, shelf)
        elif tiled:
            ceiling = max([oy] + [sy+sh for _, sy, _, sh in shell if sy+sh <= y])
            inset_y = max(0, ceiling + canvas[1] - 3 - y)
        top, bottom = ledge_room(y + inset_y, canvas, oy if shelf else None)
        if h < 32 or top < oy or bottom > oy+oh:
            continue
        for left, right in free_spans(max(x, ox), min(x+w, ox+ow), top, bottom, obstacles):
            room = right-left-canvas[0]
            if room < 0:
                continue
            inset = canvas[0]/2 + min(12, room/2)
            ends = [(right-inset, -1)]
            if room > 24:
                ends.append((left+inset, 1))
            # A floating ledge crossing the split can put him over the
            # seam instead of either reading column.
            ends.extend((sx, 1 if sx < x+w/2 else -1) for sx in seams if left+inset <= sx <= right-inset)
            if shelf:
                # Top Shelf keeps the launcher and clock at its start, the
                # volume and power at its end, and often the clock or the
                # workspaces in the middle. The gap between the start and the
                # middle is usually the quietest stretch, so he sits there.
                quiet = shelf[0]+shelf[2]*.3
                spot = min(max(quiet, left+inset), right-inset)
                if all(abs(spot-center) > 1 for center, _ in ends):
                    ends.append((spot, 1 if spot < ox+ow/2 else -1))
            for center, facing in ends:
                edge = 0 if center in seams else min(center-ox, ox+ow-center)
                rank = (room < 24, window['id'] != snapshot.get('focus'), edge)
                if shelf:
                    # Covering the bar's controls is worse than a window
                    # without focus.
                    edge = abs(center-quiet)
                    rank = (room < 24, edge > canvas[0], edge)
                candidates.append((rank, Contact(window['id'], center, y+inset_y, 'top', facing,
                                                 inset=inset_y, shelf=shelf)))
    candidates = [p for _, p in sorted(candidates, key=lambda item: item[0])]
    rims.sort(key=lambda p: p.window != snapshot.get('focus'))
    return candidates or rims, shell, bounds


def side_lean(window, x, y, look, canvas, bounds, shell):
    """Bind the sampled margin to its actual output edge, never a split seam."""
    left, top, width, height = window["box"]
    ox, _, ow, _ = bounds
    facing = 1 if x < left+width/2 else -1
    edge = ox if facing == 1 else ox+ow
    inset = (x-edge)*facing
    if (window.get("fullscreen") or not 0 <= inset <= 24 or
            abs(x-(left if facing == 1 else left+width)) > .1 or
            not top+height*.10 <= y-canvas[0]/3 < y+canvas[0]/3 <= top+height*.75):
        return None
    point = (edge, round(y)+canvas[1]//2-3)
    if clear(point, canvas, bounds, shell, clip=True):
        dx, dy = look
        return Contact(window["id"], *point, "overlay", facing, lean=(inset, (facing*dx/6, dy/6)))


def bottom_peeks(monitor, snapshot, rims, canvas, shell):
    """Only the exposed strip may contain pixels. Never guess at a safe control margin."""
    windows = snapshot["windows"]
    if any(w.get("fullscreen") for w in windows):
        return []
    bounds = monitor_bounds(monitor)
    bottom = bounds[1]+bounds[3]
    boxes = {w["id"]: w["box"] for w in windows}
    result = []
    for rim in rims:
        _, y, _, h = boxes[rim.window]
        gap = min(math.floor(bottom-y-h), canvas[1]//4)
        point = (round(rim.x), bottom-3)
        if gap >= 6 and clear(point, (canvas[0], gap), bounds, [*shell, *boxes.values()]):
            result.append(replace(rim, x=point[0], y=point[1], plane="bottom", gap=gap))
    return result


def reachable(name, a, b, height):
    dx, dy = abs(b.x-a.x), b.y-a.y
    if name == "reach_ledge":
        return b.plane == "top" and .82*height <= -dy <= 1.55*height and dx <= 1.55*height
    if name in {"walk", "camp_walk"}:
        return abs(dy) < 4 and dx <= (2.8 if name == "camp_walk" else 1.6)*height
    return dx <= 2.7*height and -height*.8 <= dy <= height*1.9


def route_clear(name, start, end, canvas, bounds, obstacles, height, *, floor=False):
    from moves import desktop_travel, motion_length
    vertical_drop = floor and 0 < end.y-start.y and abs(end.x-start.x) <= height/2
    if not vertical_drop and not reachable(name, start, end, height):
        return False
    duration = motion_length(name, start.point, end.point, height)
    for index in range(13):
        _, point = desktop_travel(name, duration*index/12, start.point, end.point, height)
        if not clear(point, canvas, bounds, obstacles, clip="overlay" in {start.plane, end.plane},
                     shelf=start.shelf or end.shelf):
            return False
    return True


@dataclass
class World:
    monitor: dict
    rails: list
    shell: list
    bounds: tuple
    snapshot: dict
    canvas: tuple
    floor: Contact | None
    still_since: dict = field(default_factory=dict)

    def observe(self, previous, now):
        """Keep ages for visible windows only. No clock runs between events."""
        if previous and previous.monitor["id"] == self.monitor["id"]:
            before = {w["id"]: w["box"] for w in previous.windows}
            for w in self.windows:
                key = w["id"]
                if before.get(key) == w["box"]:
                    self.still_since[key] = previous.still_since.get(key, now)
        for w in self.windows:
            self.still_since.setdefault(w["id"], now)
        self.rails.sort(key=lambda p: now-self.still_since.get(p.window, now) < 1)

    @property
    def windows(self):
        return self.snapshot.get("windows", [])

    def obstacles(self, *contacts):
        supports = {p.window for p in contacts}
        windows = self.windows
        if len(supports) == 1 and 0 not in supports:
            # Resting or walking on one surface. A transfer between two
            # surfaces still checks the other windows along the route.
            for i, w in enumerate(windows):
                if w["id"] in supports:
                    windows = windows[i+1:]
                    break
        return [*self.shell, *(w["box"] for w in windows if w["id"] not in supports)]

    def column_route(self, start, end):
        """The plugin checked app content. Check the whole path against shell layers too."""
        if (start.home != "column" or start.window != end.window or end.route != "float"
                or not end.span[0] <= start.x <= end.span[1]):
            return False
        width, height = self.canvas
        tile = width+abs(start.x-end.x), height+abs(start.y-end.y)
        center = ((start.x+end.x)/2, max(start.y, end.y))
        box = next((w["box"] for w in self.windows if w["id"] == end.window), None)
        return box and clear(center, tile, box, self.shell)

    def same_camp(self, old, new, previous):
        """Recognize a moving window, without treating its other seats as this one."""
        if (not previous or not old or not new or not old.camp or old.support != new.support
                or old.home != new.home or old.ledge != new.ledge or old.lean != new.lean or old.gap != new.gap
                or self.monitor["id"] != previous.monitor["id"]):
            return False
        if old.gutter or new.gutter:
            return old.gutter == new.gutter
        if math.dist(old.point, new.point) < 1:
            return True
        if old.ledge or old.lean or old.gap or old.home not in ("", "room"):
            return False
        before = next((w["box"] for w in previous.windows if w["id"] == old.window), None)
        after = next((w["box"] for w in self.windows if w["id"] == new.window), None)
        if not before or not after:
            return False
        # Either edge may have moved in a resize. Follow only a fresh cue
        # anchored to the same horizontal and vertical edges.
        return all(min(abs(b-a-(after[i]-before[i])-side*(after[i+2]-before[i+2]))
                       for side in (0, 1)) < 1
                   for i, (a, b) in enumerate(zip(old.point, new.point)))

    def refresh(self, contact, previous):
        """Move with the same surface only. A new rail never inherits its occupant."""
        if contact is None or previous is None or self.monitor["id"] != previous.monitor["id"]:
            return None
        if contact.camp:
            return next((rail for rail in self.rails if self.same_camp(contact, rail, previous)), None)
        if contact.window == 0:
            _, oy, _, height = self.bounds
            on_floor = abs(contact.y-(oy+height-11)) < 1
            on_bar = any(x <= contact.x < x+w and abs(contact.y-(y-3)) < 1 for x, y, w, _ in self.shell)
            fullscreen = any(w["fullscreen"] for w in self.windows)
            if not fullscreen and (on_floor or on_bar) and clear(contact.point, self.canvas, self.bounds, self.obstacles(contact)):
                return contact
            return None
        if contact.plane == "overlay":
            current = next((p for p in self.rails if p.support == contact.support), None)
            before = next((p for p in previous.rails if p.support == contact.support), None)
            if not current or not before:
                return None
            moved = replace(current, x=current.x+contact.x-before.x)
            return moved if clear(moved.point, self.canvas, self.bounds, self.obstacles(moved)) else None
        rail = next((p for p in self.rails if p.window == contact.window and p.plane == "top"), None)
        if not rail:
            return None
        if contact.shelf and contact.inset:
            # A trick borrows the inside rim. Geometry updates must not
            # snap either end of the ride back onto the seated lip.
            if not rail.shelf:
                return None
            stage = self.inside_rim(replace(rail, x=contact.x, facing=contact.facing))
            return stage if self.supports(stage) else None
        # The perch belongs to the window, not to the current list of visible
        # corners. A popup can split that list, and a glance can change facing.
        left, y, width, _ = next(w["box"] for w in self.windows if w["id"] == contact.window)
        old_box = next((w["box"] for w in previous.windows if w["id"] == contact.window), None)
        if not old_box:
            return None
        old, _, span, _ = old_box
        offset = contact.x-old
        if offset > span/2:
            offset += width-span
        moved = replace(contact, x=left+offset, y=rail.y, inset=rail.inset, shelf=rail.shelf)
        if contact.shelf and rail.shelf:
            # Top Shelf does not move. When the window changes size under
            # him, he stays in the same spot over the bar.
            still = replace(moved, x=contact.x)
            if self.supports(still):
                return still
        return moved if self.supports(moved) else None

    def supports(self, contact):
        window = next((w for w in self.windows if w["id"] == contact.window), None)
        if not window or contact.plane != "top":
            return False
        left, y, width, height = window["box"]
        if contact.shelf and contact.inset and contact.inset+3 > height:
            return False
        y += contact.inset
        ox, oy, ow, oh = self.bounds
        top, bottom = ledge_room(y, self.canvas, oy if contact.shelf else None)
        x = contact.x-self.canvas[0]/2
        return (left+22 <= contact.x <= left+width-22 and ox <= x <= ox+ow-self.canvas[0]
                and oy <= top and bottom <= oy+oh and
                not any(intersects((x, top, self.canvas[0], bottom-top), rect)
                        for rect in without_shelf(self.obstacles(contact), contact.shelf)))

    def grip_room(self, rail):
        """An arrival at the lip needs room to hang as well as to sit."""
        if not rail or rail.plane != "top":
            return False
        # Only use a hanging entrance when the ledge floats over an app.
        window = next(w for w in self.windows if w["id"] == rail.window)
        if not any(intersects(w["box"], window["box"]) for w in self.windows[:self.windows.index(window)]):
            return False
        drop = self.canvas[1]/2
        return (window["box"][3] >= drop and
                clear((rail.x, rail.y+drop), self.canvas, self.bounds, self.obstacles(rail), shelf=rail.shelf))

    def inside_rim(self, perch):
        """Reserve a full standing tile below Top Shelf on the same window."""
        y = perch.shelf[1]+perch.shelf[3]+self.canvas[1]-3
        return replace(perch, y=y, inset=y-perch.y)

    def shelf_path(self, source, target):
        """Check the whole hop, including the return from the far end of a ride."""
        if not self.supports(target):
            return False
        x = min(source.x, target.x)-self.canvas[0]/2
        width = abs(target.x-source.x)+self.canvas[0]
        top, _ = ledge_room(min(source.y, target.y), self.canvas, self.bounds[1])
        _, bottom = ledge_room(max(source.y, target.y), self.canvas, self.bounds[1])
        return not any(intersects((x, top, width, bottom-top), rect)
                       for rect in without_shelf(self.obstacles(source, target), target.shelf))

    def shelf_seat(self, source):
        # The ranked rails already account for the quiet stretch and any
        # newly opened panels. Prefer it over parking at the end of a ride.
        return next((p for p in self.rails if p.shelf and self.shelf_path(source, p)), None)

    def shelf_trick(self, perch, length, height):
        """Choose a clear strip for the whole round trip before leaving the seat."""
        rim = self.inside_rim(perch)
        left, _, width, _ = next(w["box"] for w in self.windows if w["id"] == perch.window)
        pad = self.canvas[0]/2
        if length+2*pad > width:
            return None
        # A split can leave less than a full ride ahead of the quiet spot.
        # Turn toward the longer side, or hop a little sideways to start.
        for direction in (perch.facing, -perch.facing):
            x = min(max(perch.x, left+pad+(length if direction < 0 else 0)),
                    left+width-pad-(length if direction > 0 else 0))
            start = replace(rim, x=x, facing=direction)
            end = replace(start, x=x+direction*length)
            if (self.shelf_path(perch, start) and self.shelf_path(end, perch)
                    and self.supports(end) and (not length or self.route_ok("board", start, end, height))):
                return start, end
        return None

    def route_ok(self, name, source, target, height):
        from figure.beats import ACTS
        if name in ACTS:
            name = "idle"   # he stays where he is
        if name in {"board", "sack", "idle"} and source.shelf and not source.inset:
            return False
        if name == "board":
            window = next((w for w in self.windows if w["id"] == source.window), None)
            if not window or source.support != target.support or source.y != target.y:
                return False
            left, top, width, _ = window["box"]
            top += source.inset
            pad = self.canvas[0]/2
            # Test the whole swept rectangle, including short obstacles between samples.
            x = min(source.x, target.x)-pad
            w = abs(target.x-source.x)+2*pad
            # A floating explorer normally has a tiled app *behind* it.
            # Only higher windows cover this particular ledge.
            above = self.windows[self.windows.index(window)+1:]
            blockers = [*self.shell, *(w["box"] for w in above)]
            return (source.y == top and left <= x and x+w <= left+width and
                    clear((x+w/2, top), (w, self.canvas[1]), self.bounds, blockers))
        if name == "reach_ledge":
            window = next((w for w in self.windows if w["id"] == target.window), None)
            if not window or source.window == target.window:
                return False
            left, _, width, _ = window["box"]
            side = left if target.facing == 1 else left+width
            if (side-source.x)*target.facing < .5*height:
                return False
        return route_clear(name, source, target, self.canvas, self.bounds,
                           self.obstacles(source, target), height,
                           floor=target.window == 0 or (target.plane == "overlay" and name == "drop"))

    def beneath(self, rail, x):
        """Prefer landing straight down when the ledge still extends under him."""
        aligned = replace(rail, x=x)
        return aligned if self.supports(aligned) else rail

    def landing_floor(self, source):
        if not self.floor:
            return None
        ox, _, width, _ = self.bounds
        edge = self.canvas[0]/2
        near_x = min(max(ox+edge, source.x), ox+width-edge)
        near = Contact(0, near_x, self.floor.y, "bottom", source.facing)
        on_floor = near.y == self.bounds[1]+self.bounds[3]-11
        on_bar = any(x <= near.x < x+w and near.y == y-3 for x, y, w, _ in self.shell)
        if (on_floor or on_bar) and clear(near.point, self.canvas, self.bounds, self.obstacles(near)):
            return near
        return self.floor if clear(self.floor.point, self.canvas, self.bounds, self.obstacles(self.floor)) else None
