"""Find the icons installed on this machine: .desktop files -> Icon= -> best source file.

A small, dependency-free take on the freedesktop icon lookup, tuned for "give me the biggest, best file
for this app icon" (we re-render it onto a tile) instead of "the right size for a widget".
"""
import hashlib
import io
import json
import math
import os
import re
import tempfile

# Apps that bring their icon in their own folder. Steam's comes from Valve, never from BrOS.
OWN_FILES = {"steam": ".local/share/Steam/public/steam_tray.ico"}
SOURCE_THEMES = ["hicolor", "breeze", "AdwaitaLegacy", "Adwaita", "Papirus", "Papirus-Dark", "breeze-dark"]


def _skipped(theme):
    """Our own themes, whose folders come and go with every ride, and the pointer's "default"."""
    return theme.startswith("HyprBro") or theme == "default"


def data_dirs():
    home = os.path.expanduser("~")
    xdh = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    dirs = [xdh] + [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    out = []
    for d in dirs:
        if d not in out:
            out.append(d)
    return out


def icon_roots():
    home = os.path.expanduser("~")
    roots = [os.path.join(d, "icons") for d in data_dirs()] + [os.path.join(home, ".icons")]
    return [r for r in roots if os.path.isdir(r)]


def desktop_dirs():
    out = []
    for d in data_dirs():
        out.append(os.path.join(d, "applications"))
    home = os.path.expanduser("~")
    out += ["/var/lib/flatpak/exports/share/applications",
            os.path.join(home, ".local/share/flatpak/exports/share/applications")]
    seen, res = set(), []
    for d in out:
        if os.path.isdir(d) and d not in seen:
            seen.add(d)
            res.append(d)
    return res


def desktop_entries():
    """[(desktop_id, name, icon, nodisplay)] for every .desktop file (first one wins per id)."""
    seen = {}
    for d in desktop_dirs():
        for root, _dirs, files in os.walk(d):
            for f in files:
                if not f.endswith(".desktop"):
                    continue
                did = os.path.relpath(os.path.join(root, f), d).replace("/", "-")
                if did in seen:
                    continue
                name = icon = None
                nodisplay = hidden = False
                in_main = False
                try:
                    with open(os.path.join(root, f), errors="replace") as fh:
                        for line in fh:
                            line = line.strip()
                            if line.startswith("["):
                                in_main = line == "[Desktop Entry]"
                                continue
                            if not in_main or "=" not in line:
                                continue
                            k, v = line.split("=", 1)
                            k = k.strip()
                            if k == "Icon" and icon is None:
                                icon = v.strip()
                            elif k == "Name" and name is None:
                                name = v.strip()
                            elif k == "NoDisplay":
                                nodisplay = v.strip().lower() == "true"
                            elif k == "Hidden":
                                hidden = v.strip().lower() == "true"
                except OSError:
                    continue
                if hidden:
                    continue
                seen[did] = (did, name or did, icon, nodisplay)
    return list(seen.values())


class IconIndex:
    """name -> [(score, path)] over the source themes (+ /usr/share/pixmaps)."""

    _sz = re.compile(r"^(\d+)x(\d+)(@(\d+)x?)?$")
    _sz2 = re.compile(r"^(\d+)(@(\d+)x?)?$")      # breeze/Papirus layout: apps/48, actions/16@2x

    def __init__(self, themes=SOURCE_THEMES, watch=None):
        self.watch = watch if watch is not None else set()
        self.idx = {}
        roots = icon_roots()
        for th in themes:
            for root in roots:
                tdir = os.path.join(root, th)
                if os.path.isdir(tdir):
                    self._scan_theme(tdir, rank=themes.index(th))
        for pm in ("/usr/share/pixmaps",):
            self.watch.add(pm)
            if os.path.isdir(pm):
                for f in os.listdir(pm):
                    n, ext = os.path.splitext(f)
                    if ext.lower() in (".png", ".svg", ".xpm"):
                        self._add(n, os.path.join(pm, f), 48 if ext != ".svg" else 512, rank=50)

    def _add(self, name, path, px, rank):
        # higher is better: big/scalable first, then theme order
        score = min(px, 512) - rank * 0.5
        self.idx.setdefault(name, []).append((score, path))

    def _scan_theme(self, tdir, rank):
        for root, _dirs, files in os.walk(tdir):
            self.watch.add(root)
            rel = os.path.relpath(root, tdir).split(os.sep)
            if any(p.endswith("symbolic") for p in rel):
                continue
            px = None
            for part in rel:
                m = self._sz.match(part)
                m2 = self._sz2.match(part)
                if m:
                    px = int(m.group(1)) * (int(m.group(4)) if m.group(4) else 1)
                elif m2:
                    px = int(m2.group(1)) * (int(m2.group(3)) if m2.group(3) else 1)
                elif part == "scalable":
                    px = 512
            if px is None:
                continue
            for f in files:
                n, ext = os.path.splitext(f)
                if ext.lower() not in (".png", ".svg", ".svgz") or n.endswith("-symbolic"):
                    continue
                self._add(n, os.path.join(root, f), px, rank)

    def best(self, name):
        if not name:
            return None
        if os.path.isabs(name):
            return name if os.path.isfile(name) else None
        cands = sorted(self.idx.get(name, ()), key=lambda c: -c[0])
        if name in OWN_FILES:
            cands.append((0, os.path.expanduser("~/" + OWN_FILES[name])))
        for _score, p in cands:
            self.watch.add(p)  # includes higher-ranked broken links
            if os.path.isfile(p):
                return p
        return None


def _all_names(watch):
    """Names offered by any installed theme (other than HyprBro) or pixmaps."""
    found = set()
    for root in icon_roots() + ["/usr/share/pixmaps"]:
        for th in (os.listdir(root) if os.path.isdir(root) else []):
            if _skipped(th):
                continue
            tdir = os.path.join(root, th)
            if os.path.isfile(tdir):
                found.add(os.path.splitext(th)[0])
                continue
            for _r, _d, files in os.walk(tdir):
                watch.add(_r)
                for f in files:
                    found.add(os.path.splitext(f)[0])
    return found


def _signature(watch):
    # Check directories for additions/removals, and candidate files for
    # replaced links. The builder still hashes the selected images by content.
    import theme_cache
    roots = [(d, sorted(t for t in os.listdir(d) if not _skipped(t))) for d in icon_roots()]
    h = hashlib.sha256(json.dumps([theme_cache._source("icons"), roots]).encode())
    for path in watch:
        try:
            st = os.stat(path)
            meta = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns)
        except OSError:
            meta = None
        h.update(json.dumps([path, meta]).encode())
    return h.hexdigest()


def lookup(names, force=False):
    """Share just the requested lookups between the tile builder and launcher repair."""
    cache = os.environ.get("HYPRBRO_FIT_THEME_CACHE")
    path = os.path.join(cache, "apps.json") if cache else None
    if path and not force:
        try:
            with open(path) as f:
                saved = json.load(f)
            if (isinstance(saved["paths"], dict) and names <= saved["paths"].keys()
                    and saved["inputs"] == _signature(saved["watch"])):
                return saved["paths"], set(saved["inherited"])
        except (OSError, ValueError, TypeError, KeyError):
            pass
    watch = set()
    idx = IconIndex(watch=watch)
    paths = {name: idx.best(name) for name in names}
    missing = {name for name, source in paths.items() if not source}
    inherited = missing & _all_names(watch) if missing else set()
    if path:
        try:
            watched = sorted(watch)
            data = dict(watch=watched, inputs=_signature(watched), paths=paths, inherited=sorted(inherited))
            with tempfile.NamedTemporaryFile(mode="w", dir=cache, delete=False) as f:
                json.dump(data, f)
            os.replace(f.name, path)
        except OSError:
            pass
    return paths, inherited


# ---------------------------------------------------------------------------------------- loading
def load_source(path):
    """-> (bytes, mime, rgba_preview_64 as float array HxWx4) or None."""
    import numpy as np
    import cairo
    import gi
    gi.require_version("Rsvg", "2.0")
    from gi.repository import Rsvg
    from PIL import Image
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".svg", ".svgz"):
            if ext == ".svgz":
                import gzip
                with gzip.open(path, "rb") as f:
                    data = f.read()
            else:
                with open(path, "rb") as f:
                    data = f.read()
            h = Rsvg.Handle.new_from_data(data)
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 64, 64)
            cr = cairo.Context(surf)
            vp = Rsvg.Rectangle()
            vp.x, vp.y, vp.width, vp.height = 0, 0, 64, 64
            h.render_document(cr, vp)
            surf.flush()
            arr = np.frombuffer(surf.get_data(), np.uint8).reshape(64, surf.get_stride() // 4, 4)[:, :64]
            bgra = arr.astype(np.float32) / 255.0
            a = bgra[..., 3:4]
            rgb = np.where(a > 0, bgra[..., [2, 1, 0]] / np.maximum(a, 1e-4), 0)
            return data, "image/svg+xml", np.dstack([rgb, a])
        with Image.open(path) as im:
            im = im.convert("RGBA")
        buf = io.BytesIO()
        if max(im.size) > 256:
            im.thumbnail((256, 256), Image.LANCZOS)
        im.save(buf, "PNG")
        prev = np.asarray(im.resize((64, 64), Image.LANCZOS), dtype=np.float32) / 255.0
        return buf.getvalue(), "image/png", prev
    except Exception:
        return None


def analyze(prev):
    """-> dict(coverage, fullbleed, tint(rgb) or None) from a 64x64 straight-alpha preview."""
    import numpy as np
    import fitdeck
    a = prev[..., 3]
    coverage = float(a.mean())
    # opaque square-ish icons get the full-bleed (mask) treatment
    inner = a[4:60, 4:60]
    fullbleed = coverage > 0.80 and float((inner > 0.9).mean()) > 0.93
    card = False
    if fullbleed:
        # a plain white/light square (e.g. a logo on paper) looks like a hole in a dark set: show it as a
        # rounded card on the plate instead of bleeding it to the tile edge
        ring = np.concatenate([prev[:4].reshape(-1, 4), prev[-4:].reshape(-1, 4), prev[:, :4].reshape(-1, 4),
                               prev[:, -4:].reshape(-1, 4)])
        lum = 0.2126 * ring[:, 0] + 0.7152 * ring[:, 1] + 0.0722 * ring[:, 2]
        if float(lum.mean()) > 0.80:
            fullbleed, card = False, True
    rgb = prev[..., :3].reshape(-1, 3)
    w = a.reshape(-1)
    sel = w > 0.5
    tint = None
    if sel.sum() > 20:
        lab = fitdeck.rgb_to_oklab(np.clip(rgb[sel], 0, 1))
        C = np.hypot(lab[:, 1], lab[:, 2])
        wt = (C ** 1.5) * (lab[:, 0] > 0.25)
        if wt.sum() > 1e-3 and float(np.percentile(C, 75)) > 0.045:
            A = float((lab[:, 1] * wt).sum() / wt.sum())
            B = float((lab[:, 2] * wt).sum() / wt.sum())
            h = math.atan2(B, A)
            c = 0.15
            tint = tuple(fitdeck.oklab_to_rgb(np.array([0.68, c * math.cos(h), c * math.sin(h)])).tolist())
    return {"coverage": coverage, "fullbleed": fullbleed, "card": card, "tint": tint}
