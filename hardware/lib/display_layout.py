"""Pure layout planning. Connectors and available modes always come from Halfpipe."""
import hashlib
import json
import math
import re

from core.lib.places import displays

PORT = re.compile(r"(?:eDP|LVDS|DSI|DP|HDMI|DVI|VGA)-[a-zA-Z0-9_-]{1,40}")
MODE = re.compile(r"(\d{2,5})x(\d{2,5})@(\d{1,4}(?:\.\d+)?)Hz")
FIELDS = ("x", "y", "width", "height", "rate", "scale", "off", "mirror")
CHANGED = "The screens changed. Check the new layout and try again."


class Refused(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def choices(width, height, current=None):
    # Halfpipe rounds scales to units of 1/120 and checks for whole logical pixels.
    steps = [s / 120 for s in range(120, 481, 15)
             if width * 120 % s == height * 120 % s == 0
             and width * 120 >= s * 640 and height * 120 >= s * 360]
    return sorted(set([1, *steps, *([current] if current else [])]))


def screen(row, label, number, ids):
    groups = {}
    for value in row.get("availableModes", []):
        match = MODE.fullmatch(value)
        if match:
            w, h, hz = match.groups()
            if int(w) and int(h) and 0 < float(hz) <= 2000:
                groups.setdefault((int(w), int(h)), set()).add(float(hz))
    off = row.get("disabled", False)
    w, h = row["width"], row["height"]
    rate, scale = round(row["refreshRate"], 2), row["scale"]
    if off and (not w or not h or rate <= 0) and groups:
        w, h = next(iter(groups))
        rate = max(groups[w, h])
    if off and scale <= 0:
        scale = 1
    if (not 0 < w <= 65535 or not 0 < h <= 65535 or not 0 < rate <= 2000
            or not 0.25 <= scale <= 8):
        raise Refused("One screen hasn’t reported its mode. Refresh to check again.")
    group = groups.setdefault((w, h), set())
    group.add(rate)
    modes = [dict(width=a, height=b, rates=sorted(rates, reverse=True),
                  scales=choices(a, b, scale if (a, b) == (w, h) else None))
             for (a, b), rates in groups.items()]
    mirror = str(row.get("mirrorOf", "none"))
    return dict(port=row["name"], number=number, label=label, internal=internal(row),
                x=row["x"], y=row["y"], width=w, height=h, rate=rate, scale=scale,
                transform=row.get("transform", 0), off=off, modes=modes,
                mirror="" if mirror in ("none", "") else ids[mirror])


def internal(row):
    return row["name"].startswith(("eDP-", "LVDS-", "DSI-"))


def rect(s):
    w, h = s["width"], s["height"]
    if s["transform"] % 2:
        w, h = h, w
    return s["x"], s["y"], round(w / s["scale"]), round(h / s["scale"])


def snapped(screens):
    """Attach each island to the nearest free edge. Keep already touching edges exact."""
    pending = [s for s in screens if not s["off"] and not s["mirror"]]
    pending.sort(key=lambda s: (s["y"], s["x"]))
    placed = [pending.pop(0)]
    while pending:
        best = None
        for s in pending:
            x, y, w, h = rect(s)
            for anchor in placed:
                a, b, u, v = rect(anchor)
                overlap = min(80, w, h, u, v)
                across = max(a-w+overlap, min(x, a+u-overlap))
                down = max(b-h+overlap, min(y, b+v-overlap))
                for i, j in ((a+u, down), (a-w, down), (across, b+v), (across, b-h)):
                    if any(i < l+cw and i+w > l and j < t+ch and j+h > t
                           for l, t, cw, ch in map(rect, placed)):
                        continue
                    cost = (x-i)**2 + (y-j)**2
                    if not best or cost < best[0]:
                        best = (cost, s, i, j)
        if not best:
            raise Refused("Move the screens closer together and try again.")
        _, s, s["x"], s["y"] = best
        placed.append(s)
        pending.remove(s)
    left = min(s["x"] for s in placed)
    top = min(s["y"] for s in placed)
    for s in placed:
        s["x"] -= left
        s["y"] -= top
    return screens


class Layout:
    def __init__(self, rows):
        if not isinstance(rows, list):
            raise Refused(CHANGED)
        # A virtual screen can even be named DP-1. On a hardware session
        # only a real output can keep the desktop visible.
        drm = [r for r in rows if r.get("hardwareDetails", {}).get("backend") == "drm"]
        rows = sorted((r for r in drm or rows if PORT.fullmatch(r["name"])),
                      key=lambda r: (not internal(r), r["name"]))
        if not 0 < len(rows) <= 16:
            raise Refused("No physical screen is ready. Reconnect a display and refresh.")
        devices = displays([dict(r, disabled=False, mirrorOf="none") for r in rows])
        self.keys = {d.port: d.key for d in devices}
        self.ids = {r["name"]: r["id"] for r in rows}
        if len(self.ids) != len(rows):
            raise Refused(CHANGED)
        # Without a distinct unit identity, a pair of identical panels could trade places.
        weak = [d.label for d in devices if d.by_port and not d.internal]
        self.key = (digest(sorted(self.keys.values())) if len(devices) == len(rows)
                    and len(set(weak)) == len(weak) else "")
        self.on = {r["name"] for r in rows if r.get("dpmsStatus", True) and not r.get("disabled")}
        labels = {d.port: d.label for d in devices}
        ids = {str(r["id"]): r["name"] for r in rows}
        self.screens = [screen(r, "Laptop" if internal(r) else labels.get(r["name"], r["name"]), i, ids)
                        for i, r in enumerate(rows, 1)]
        self.token = digest([self.ids, self.keys, self.screens, sorted(self.on)])

    def record(self, screens):
        return {self.keys[s["port"]]: dict({k: s[k] for k in FIELDS},
                                           mirror=self.keys.get(s["mirror"], ""),
                                           transform=s["transform"]) for s in screens}

    def restore(self, record):
        ports = {v: k for k, v in self.keys.items()}
        if not self.key or type(record) is not dict or record.keys() != ports.keys():
            raise Refused(CHANGED)
        proposed = []
        for s in self.screens:
            row = record[self.keys[s["port"]]]
            if type(row) is not dict or row.get("transform") != s["transform"]:
                raise Refused(CHANGED)
            proposed.append(dict(row, port=s["port"], mirror=ports[row["mirror"]] if row["mirror"] else ""))
        return self.validate(proposed)

    def validate(self, proposed):
        if not isinstance(proposed, list) or len(proposed) != len(self.screens):
            raise Refused(CHANGED)
        result = []
        for old, row in zip(self.screens, proposed):
            if type(row) is not dict or row.get("port") != old["port"]:
                raise Refused(CHANGED)
            s = dict(old, **{k: row[k] for k in FIELDS})
            if (any(type(s[k]) is not int or abs(s[k]) > 65535 for k in ("x", "y", "width", "height"))
                    or any(type(s[k]) not in (int, float) or not math.isfinite(s[k]) for k in ("rate", "scale"))
                    or type(s["mirror"]) is not str or type(s["off"]) is not bool
                    or not any((s["width"], s["height"]) == (m["width"], m["height"])
                               and s["rate"] in m["rates"] and s["scale"] in m["scales"] for m in old["modes"])):
                raise Refused("That mode or zoom isn’t available. Refresh and pick another one.")
            if (s["off"] and s["mirror"]) or (s["off"] and not s["internal"] and not old["off"]):
                raise Refused("Only a laptop screen can be turned off here.")
            result.append(s)
        roots = {s["port"] for s in result if not s["off"] and not s["mirror"]}
        visible = {s["port"] for s in self.screens if not s["mirror"]} & self.on
        if not roots.intersection(visible):
            raise Refused("Keep a screen on. Extend to a lit external display before turning off the laptop screen.")
        if any(s["mirror"] and s["mirror"] not in roots for s in result):
            raise Refused("Choose an active screen to mirror.")
        return snapped(result)

    def plan(self, op, proposal=None):
        if op == "try":
            return self.validate(proposal)
        result = [s.copy() for s in self.screens]
        if op in ("laptop-off", "laptop-on"):
            laptops = [s for s in result if s["internal"]]
            if len(laptops) != 1:
                raise Refused("I couldn’t find one built-in screen on this computer.")
            laptop, = laptops
            laptop.update(off=op == "laptop-off", mirror="")
            if laptop["off"] and any(s["mirror"] == laptop["port"] for s in result):
                raise Refused("Choose Extend first so the other screens have their own desktop.")
        elif op in ("mirror", "extend"):
            active = [s for s in result if not s["off"]]
            if len(active) < 2:
                raise Refused("Turn on a second display to use this layout.")
            source = next((s for s in active if not s["mirror"] and s["port"] in self.on), None)
            if not source:
                raise Refused(CHANGED)
            edge = 0
            for s in active:
                if op == "mirror":
                    s["mirror"] = "" if s is source else source["port"]
                else:
                    s.update(mirror="", x=edge, y=0)
                    edge += rect(s)[2]
        else:
            raise Refused("Pick a layout in Displays.")
        return self.validate(result)

    def matches(self, expected):
        if len(expected) != len(self.screens):
            return False
        for a, b in zip(self.screens, expected):
            if a["port"] != b["port"] or a["off"] != b["off"] or a["mirror"] != b["mirror"]:
                return False
            if not b["off"] and (a["port"] not in self.on or abs(a["rate"] - b["rate"]) > .02
                    or any(a[k] != b[k] for k in ("width", "height", "scale", "transform"))
                    or not b["mirror"] and (a["x"], a["y"]) != (b["x"], b["y"])):
                return False
        return True
