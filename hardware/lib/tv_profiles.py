"""Offline per-output desktop calibration. No IPC or device discovery."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from hardware.lib.display_layout import Layout, digest

INVALID = (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError)


def require(ok):
    if not ok:
        raise ValueError("Invalid TV calibration")


def extent(width, height):
    require(all(type(n) is int and 0 < n <= 1000000 for n in (width, height)))
    return dict(width=width, height=height)


@dataclass(frozen=True)
class Observation:
    generation: str
    _wire: str
    _active: str

    @property
    def active(self):
        return json.loads(self._active)

    def same_target(self, other):
        # Applying a preview changes the readback, never the target.
        return isinstance(other, Observation) and (self.generation, self._wire) == (
            other.generation, other._wire)

    @property
    def descriptor(self):
        return json.loads(self._wire)


def observe(rows, port):
    """Read a fresh j/monitors all response, including the compositor capability."""
    try:
        view = Layout(rows)
        target, = [s for s in view.screens if s["port"] == port]
        row, = [r for r in rows if r["name"] == port]
        require(row.get("hardwareDetails", {}).get("backend", "drm") == "drm")
        capability = row["tvFit"]
        require(type(capability["version"]) is int and capability["version"] == 1)
        require(capability["available"] is True and not row.get("hidden"))
        generation = capability["generation"]
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", generation))
        require(row.get("dpmsStatus", True) is True and row.get("disabled", False) is False)
        require(port in view.on and not target["internal"] and not target["off"])
        require(not target["mirror"] and not any(s["mirror"] == port for s in view.screens))
        require(len(set(view.ids.values())) == len(view.ids))
        key = view.keys[port]
        if key.startswith("v1:port:"):
            # Includes repeated serials downgraded by places, even on sleeping outputs.
            require(sum(s["label"].casefold() == target["label"].casefold()
                        for s in view.screens if not s["internal"]) == 1)
        w, h, t = (target[k] for k in ("width", "height", "transform"))
        require(type(t) is int and 0 <= t <= 7)
        require(type(row["refreshRate"]) in (float, int) and type(row["scale"]) in (float, int))
        physical = extent(h, w) if t % 2 else extent(w, h)
        require(physical == extent(**capability["physical"]))
        measured = extent(**capability["logical"])
        require(all(abs(physical[k] / target["scale"] - measured[k]) <= 1 for k in measured))
        mode = dict(width=w, height=h, rate=float(target["rate"]), transform=t)
        desc = dict(version=1, port=port, key=key, token=view.token,
                    mode=mode, physical=physical, logical=measured)
        active = capability["rect"]
        if active is None:
            require(capability["destination"] is None)
        else:
            destination = capability["destination"]
            require(type(destination) is dict and all(type(v) is int for v in destination.values()))
            require(check_fit(active, desc) == destination)
        return Observation(generation, json.dumps(desc), json.dumps(active, sort_keys=True))
    except INVALID:
        return None


def project(rect, source, dest):
    """Preserve exact fractions of physical edges until final inward rounding."""
    require(type(rect) is dict and rect.keys() == {"x", "y", "width", "height"})
    require(all(type(n) is int for n in rect.values()))
    result = {}
    for pos, size in (("x", "width"), ("y", "height")):
        start, length, old, new = rect[pos], rect[size], source[size], dest[size]
        require(start >= 0 and 2 * length >= old and start + length <= old)
        result[pos] = (start * new + old - 1) // old
        result[size] = (start + length) * new // old - result[pos]
        require(result[size] > 0)
    return result


def check_fit(rect, desc):
    pixels = project(rect, desc["logical"], desc["physical"])
    destination = {}
    for pos, a, b in (("x", "width", "height"), ("y", "height", "width")):
        span = pixels[a]
        excess = max(0, span * desc["physical"][b] - pixels[b] * desc["physical"][a])
        margin = -(-excess // (2 * desc["physical"][b]))
        destination[pos] = pixels[pos] + margin
        destination[a] = span - 2 * margin
        require(destination[a] > 0)
    return destination


def identity(desc):
    return {k: desc[k] for k in ("version", "key", "mode")}


def private(path, kind):
    info = path.lstat()
    require(kind(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    return info


def unique_fields(items):
    result = dict(items)
    require(len(items) == len(result))
    return result


@dataclass(frozen=True)
class Offer:
    observation: Observation
    requires_confirmation: bool
    rect: dict


class TVProfiles:
    def __init__(self, state):
        self.folder = Path(state) / "tv-fits"

    def _path(self, desc):
        return self.folder / (digest(desc["key"]) + "-" + digest(desc["mode"]) + ".json")

    def keep(self, preview, current, message, *, confirmed=False):
        """Only the editor's still-live Keep handler supplies confirmed=True."""
        if confirmed is not True or not current or not current.same_target(preview):
            return False
        d = current.descriptor
        try:
            require(type(message) is dict)
            box = message["rect"]
            require(message == dict(d, rect=box) and current.active == box)
            require(type(message["version"]) is int)
            for section in ("logical", "physical", "mode"):
                for k, value in message[section].items():
                    require(type(value) in ((float, int) if k == "rate" else (int,)))
            check_fit(box, d)
            record = dict(identity(d), logical=d["logical"], rect=box)
        except INVALID:
            return False
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        private(self.folder, stat.S_ISDIR)
        with tempfile.NamedTemporaryFile(mode="w", dir=self.folder, delete=False) as out:
            try:
                json.dump(record, out, allow_nan=False)
                out.flush()
                os.fsync(out.fileno())
                os.replace(out.name, self._path(d))
            finally:
                Path(out.name).unlink(missing_ok=True)
        return True

    @staticmethod
    def _record(path):
        require(private(path, stat.S_ISREG).st_size <= 4096)
        saved = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
        require(saved.keys() == {"version", "key", "mode", "logical", "rect"})
        return saved

    def _validated(self, path, d):
        target = d["mode"]
        saved = self._record(path)
        mode = saved["mode"]
        require(type(saved["version"]) is int and saved["version"] == 1)
        require(saved["key"] == d["key"] and self._path(saved) == path)
        require(mode.keys() == target.keys())
        w, h, t, rate = (mode[k] for k in ("width", "height", "transform", "rate"))
        require(all(type(n) is int and 0 < n <= 65535 for n in (w, h)))
        require(type(t) is int and 0 <= t <= 7)
        require(type(rate) is float and 0 < rate <= 2000 and round(rate, 2) == rate)
        physical = extent(h, w) if t % 2 else extent(w, h)
        source = extent(**saved["logical"])
        # Both measured dimensions must admit one Layout scale within rounding.
        lo = max(.25, *(physical[k] / (source[k]+1) for k in source))
        hi = min(8, *(physical[k] / max(1, source[k]-1) for k in source))
        require(lo <= hi)
        check_fit(saved["rect"], dict(logical=source, physical=physical))
        return saved

    def _paths(self, d):
        prefix = digest(d["key"]) + "-"
        private(self.folder, stat.S_ISDIR)
        paths = []
        with os.scandir(self.folder) as entries:
            for index, entry in enumerate(entries):
                require(index < 128)
                if entry.name.startswith(prefix):
                    require(len(paths) < 16)
                    paths.append(Path(entry.path))
        return paths

    def saved_fits(self, current):
        """List validated modes and suggest edges only when all usable fits agree."""
        if not current:
            return [], None
        d = current.descriptor
        if not d["key"].startswith("v1:unit:"):
            return [], None
        try:
            paths = self._paths(d)
        except INVALID + (OSError,):
            return [], None

        target = d["mode"]
        # A damaged record blocks estimation, but does not hide other valid fits.
        suggest = current.active is None and self._path(d) not in paths
        modes = []
        edges = None
        for path in paths:
            try:
                saved = self._validated(path, d)
                mode = saved["mode"]
                if mode["transform"] != target["transform"]:
                    continue
                w, h = mode["width"], mode["height"]
                modes.append((w, h, mode["rate"]))
                if not suggest or w * target["height"] != h * target["width"]:
                    continue
                box = project(saved["rect"], saved["logical"], d["logical"])
                check_fit(box, d)
                require(edges is None or edges == box)
                edges = box
            except INVALID + (OSError,):
                suggest = False
        return sorted(modes), edges if suggest else None

    def starting_edges(self, current):
        """Manual grid only. A suggestion never authorizes automatic recall."""
        if not current or current.active is not None:
            return None
        return self.saved_fits(current)[1]

    def offer(self, current):
        if not current:
            return None
        d = current.descriptor
        path = self._path(d)
        try:
            private(self.folder, stat.S_ISDIR)
            saved = self._record(path)
            require(digest(identity(saved)) == digest(identity(d)))
            source = extent(**saved["logical"])
            check_fit(saved["rect"], dict(d, logical=source))
            box = project(saved["rect"], source, d["logical"])
            check_fit(box, d)
            return Offer(current, d["key"].startswith("v1:port:"), box)
        except INVALID + (OSError,):
            return None

    def restore(self, offer, current, *, confirmed=False):
        """Recheck at dispatch, including any intervening forget or replacement."""
        if not offer or not current or offer.observation != current:
            return None
        fresh = self.offer(current)
        if offer != fresh or (fresh.requires_confirmation and confirmed is not True):
            return None
        return dict(current.descriptor, generation=current.generation, rect=fresh.rect)

    def forget(self, selected, current, *, all_modes=False):
        if not current or selected != current:
            return False
        d = current.descriptor
        try:
            private(self.folder, stat.S_ISDIR)
        except FileNotFoundError:
            return True
        paths = self.folder.glob(digest(d["key"]) + "-*.json") if all_modes else [self._path(d)]
        for path in paths:
            path.unlink(missing_ok=True)
        return True

    def reset(self, selected, current):
        """Forget this mode and return the clear request for the live TV."""
        if self.forget(selected, current):
            d = current.descriptor
            return dict(d, generation=current.generation, rect=None)
