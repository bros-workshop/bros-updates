"""Launcher entries whose icon the HyprBro theme can't reach on its own, and how Fit points them at their tile.

An `Icon=/absolute/path.png` bypasses every icon theme, so a theme can never restyle it (T3 Code, AppImages,
Electron apps that write their own .desktop). For those Fit renders the house tile from that very image under a
stable theme name (`hyprbro-app-<desktop id>`), then makes the launcher use the name:

  override   the entry lives in a system/flatpak dir: Fit writes a copy with the same desktop-file id into
             ~/.local/share/applications (it shadows the original per the XDG spec). The copy is the original
             verbatim except the main section's Icon= line. Refreshed when the original changes (sha256);
             removed when the original goes away.
  inplace    the entry already lives in ~/.local/share/applications (nothing can shadow it): Fit backs up the
             file and patches its Icon= line in place. If the app rewrites the file (T3 Code does on every
             start), the next run takes the new file as the original and patches it again. Uninstall puts the
             backup back byte-exact when the file is still exactly as Fit left it, reverts only the Icon= line
             when something else changed, and leaves an app-rewritten file alone.
  remap      a few entries use a generic icon name that collides with another app's (qt6ct/qt5ct use
             preferences-desktop-theme, the HyprBro Customize icon): same override/inplace mechanics, the new
             Icon= is a HyprBro original (REMAP).

Every tile name also gets a copy of the app's own image in ~/.local/share/icons/hicolor (the fallback theme),
so a launcher Fit touched still shows the app's real icon under any other theme (bail, or fit.icons changed).
State: $HYPRBRO_STATE/fit/launchers.json (+ backups); the toolkit ledger only records that it exists.
"""
import hashlib
import json
import os
import re
import shutil

REMAP = {"qt6ct.desktop": "hyprbro-app-qt6ct", "qt5ct.desktop": "hyprbro-app-qt5ct"}
# hand-tuned app tiles (icons/apptile.py), by desktop id
RECIPES = {"t3code.desktop": "neon-letters", "com.t3tools.T3Code.desktop": "neon-letters"}
PREFIX = "hyprbro-app-"
FALLBACK_SIZE = 256


# ---------------------------------------------------------------------------------------- paths
def _home():
    return os.path.expanduser("~")


def data_home(*p):
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local", "share"), *p)


def data_dirs():
    out = [data_home()]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d and d not in out:
            out.append(d)
    return out


def app_dirs():
    out = [os.path.join(d, "applications") for d in data_dirs()]
    out += ["/var/lib/flatpak/exports/share/applications",
            data_home("flatpak", "exports", "share", "applications")]
    seen, res = set(), []
    for d in out:
        if d not in seen and os.path.isdir(d):
            seen.add(d)
            res.append(d)
    return res


def state_dir(*p):
    base = os.environ.get("HYPRBRO_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(_home(), ".local", "state"), "hyprbro")
    return os.path.join(base, "fit", *p)


def home_apps():
    return data_home("applications")


def theme_name(did):
    stem = did[:-8] if did.endswith(".desktop") else did
    return PREFIX + re.sub(r"[^A-Za-z0-9._-]", "-", stem)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    with open(path, "rb") as f:
        return f.read()


# ---------------------------------------------------------------------------------------- .desktop parsing
def parse(data):
    """Main-section keys (unlocalized) of a .desktop file's bytes."""
    keys, main = {}, False
    for line in data.decode("utf-8", "replace").splitlines():
        s = line.strip()
        if s.startswith("["):
            main = s == "[Desktop Entry]"
            continue
        if main and "=" in s and not s.startswith("#"):
            k, v = s.split("=", 1)
            k = k.strip()
            if k not in keys:
                keys[k] = v.strip()
    return keys


def set_icon(data, icon):
    """Return data with the main section's Icon= set to `icon` (the line replaced in place, or appended to the
    main section when it had none); every other byte stays as it was."""
    lines = data.split(b"\n")
    main, done, last_main = False, False, None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(b"["):
            if main and last_main is None:
                last_main = i
            main = s == b"[Desktop Entry]"
            continue
        if main:
            last_main = None
            if not done and s.split(b"=", 1)[0].strip() == b"Icon" and b"=" in s:
                indent = line[:len(line) - len(line.lstrip())]
                cr = b"\r" if line.endswith(b"\r") else b""
                lines[i] = indent + b"Icon=" + icon.encode() + cr
                done = True
    if not done:
        # no Icon= in the main section: add one at its end
        idx = next((i for i, ln in enumerate(lines) if ln.strip() == b"[Desktop Entry]"), None)
        if idx is None:
            return data
        j = idx + 1
        while j < len(lines) and not lines[j].strip().startswith(b"["):
            j += 1
        while j > idx + 1 and not lines[j - 1].strip():
            j -= 1
        lines.insert(j, b"Icon=" + icon.encode())
    return b"\n".join(lines)


# ---------------------------------------------------------------------------------------- state
def load_state():
    try:
        with open(state_dir("launchers.json")) as f:
            st = json.load(f)
        return st if isinstance(st, dict) and "entries" in st else {"entries": {}, "files": []}
    except (OSError, ValueError):
        return {"entries": {}, "files": []}


def save_state(st):
    p = state_dir("launchers.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".new", "w") as f:
        json.dump(st, f, indent=1)
    os.replace(p + ".new", p)


def scan():
    """{desktop id: [paths, highest precedence first]}"""
    out = {}
    for d in app_dirs():
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if fn.endswith(".desktop"):
                    p = os.path.join(root, fn)
                    did = os.path.relpath(p, d).replace(os.sep, "-")
                    out.setdefault(did, []).append(p)
    return out


def plan(st=None):
    """Every launcher entry with its ORIGINAL icon (what the app shipped, even where Fit patched it).
    -> [{id, path, source, icon, name, nodisplay, hidden, wmclass, home, owned}]"""
    st = st or load_state()
    ents = st.get("entries", {})
    out = []
    for did, paths in sorted(scan().items()):
        p0 = paths[0]
        rec = ents.get(did)
        try:
            data = read(p0)
        except OSError:
            continue
        keys = parse(data)
        src, icon, owned = p0, keys.get("Icon"), False
        if rec and rec.get("path") == p0:
            if rec["mode"] == "override" and len(paths) > 1:
                src, owned = paths[1], True
                try:
                    keys = parse(read(src))
                except OSError:
                    continue
                icon = keys.get("Icon")
            elif rec["mode"] == "inplace" and sha(data) == rec.get("patched_sha"):
                icon, owned = rec.get("orig_icon"), True
        out.append({"id": did, "path": p0, "source": src, "icon": icon, "name": keys.get("Name") or did[:-8],
                    "nodisplay": keys.get("NoDisplay", "").lower() == "true",
                    "hidden": keys.get("Hidden", "").lower() == "true",
                    "wmclass": keys.get("StartupWMClass") or "", "home": os.path.dirname(p0) == home_apps(),
                    "owned": owned})
    icons = {e["id"]: e["icon"] or "" for e in out}
    for e in out:
        e["icon"] = _surviving(e, icons)
    return out


def _surviving(e, icons):
    """The entry's icon. When an app's update took its own image away, the copy Fit kept of it, or the image
    of the app's other entry (the one named after the window)."""
    ic = e["icon"] or ""
    if os.path.isabs(ic) and not os.path.isfile(ic):
        kept = data_home("icons", "hicolor", "%dx%d" % (FALLBACK_SIZE, FALLBACK_SIZE), "apps", theme_name(e["id"]) + ".png")
        for other in (kept, icons.get(e["wmclass"] + ".desktop", "")):
            if os.path.isabs(other) and os.path.isfile(other):
                return other
    return e["icon"]


def wants(e):
    """The theme name this entry's launcher should use, or None (leave it alone)."""
    if e["hidden"]:
        return None
    if e["id"] in REMAP:
        return REMAP[e["id"]]
    ic = e["icon"] or ""
    if os.path.isabs(ic) and os.path.isfile(ic):
        return theme_name(e["id"])
    return None


# ---------------------------------------------------------------------------------------- apply / restore
def theme_has(theme_dir, name):
    if not os.path.isdir(theme_dir):
        return False
    for d in os.listdir(theme_dir):
        for ctx in ("apps",):
            for ext in (".png", ".svg"):
                if os.path.lexists(os.path.join(theme_dir, d, ctx, name + ext)):
                    return True
    return False


def _write_atomic(path, data, like=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".hyprbro-new"
    with open(tmp, "wb") as f:
        f.write(data)
    mode = 0o644
    if like and os.path.exists(like):
        mode = os.stat(like).st_mode & 0o7777
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _missing_dirs(path):
    out, d = [], os.path.dirname(path)
    while d and not os.path.isdir(d):
        out.append(d)
        d = os.path.dirname(d)
    return out


def _icons_module(name):
    import importlib
    import sys
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "icons")
    if d not in sys.path:
        sys.path.insert(0, d)
    return importlib.import_module(name)


_INDEX = {}


def stock_file(icon_name):
    """Best file for an icon NAME in the stock themes (for the hicolor fallback of a remapped launcher)."""
    if icon_name not in _INDEX:
        paths, _ = _icons_module("sources").lookup(set(_INDEX) | {icon_name})
        _INDEX.update(paths)
    return _INDEX[icon_name]


def _fallback_icon(st, name, image):
    """The app's own image under the tile name in hicolor, so the name resolves under any theme."""
    dst = data_home("icons", "hicolor", "%dx%d" % (FALLBACK_SIZE, FALLBACK_SIZE), "apps", name + ".png")
    rec = next((x for x in st["files"] if x["path"] == dst), None)
    try:
        made = [sha(read(image)), sha(read(dst))]
    except OSError:
        made = None
    if made and rec and rec.get("made") == made:
        return dst
    from PIL import Image
    try:
        if image.lower().endswith((".svg", ".svgz")):
            render = _icons_module("render")
            data = read(image)
            if image.lower().endswith(".svgz"):
                import gzip
                data = gzip.decompress(data)
            im = render.svg_to_pil(data.decode("utf-8", "replace"), FALLBACK_SIZE)
        else:
            im = Image.open(image).convert("RGBA")
    except Exception:
        return None
    k = FALLBACK_SIZE / max(im.size)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    can = Image.new("RGBA", (FALLBACK_SIZE, FALLBACK_SIZE), (0, 0, 0, 0))
    can.paste(im, ((FALLBACK_SIZE - im.width) // 2, (FALLBACK_SIZE - im.height) // 2))
    import io
    buf = io.BytesIO()
    can.save(buf, "PNG")
    data = buf.getvalue()
    if os.path.exists(dst) and read(dst) == data:
        if rec and made:
            rec["made"] = made
        return dst
    if rec is None:
        if os.path.lexists(dst):
            return None     # not ours: never overwrite
        rec = {"path": dst, "dirs_created": _missing_dirs(dst)}
        st["files"].append(rec)
    _write_atomic(dst, data)
    rec["made"] = [sha(read(image)), sha(data)]     # same source and result next time: nothing to draw
    return dst


def apply(theme_dir, dry=False):
    """Point every launcher that needs it at its tile. -> report list."""
    st = load_state()
    ents = st.setdefault("entries", {})
    st.setdefault("files", [])
    report = []
    seen = set()
    for e in plan(st):
        did = e["id"]
        want = wants(e)
        rec = ents.get(did)
        if not want or not theme_has(theme_dir, want):
            if rec:     # no longer needed (app now ships a theme icon, or the tile is gone): undo ours
                if not dry:
                    report.append(_undo(did, rec))
                    ents.pop(did, None)
            continue
        seen.add(did)
        if dry:
            report.append({"id": did, "mode": "inplace" if e["home"] and not (rec and rec["mode"] == "override")
                           else "override", "icon": want})
            continue
        if os.path.isabs(e["icon"] or "") and os.path.isfile(e["icon"]):
            _fallback_icon(st, want, e["icon"])
        elif e["icon"]:
            f = stock_file(e["icon"])
            if f:
                _fallback_icon(st, want, f)
        if e["home"] and not (rec and rec["mode"] == "override" and rec["path"] == e["path"]):
            report.append(_inplace(ents, did, e, want))
        else:
            report.append(_override(ents, did, e, want))
    # entries whose desktop file vanished (app uninstalled): drop our override / record
    for did in list(ents):
        if did in seen:
            continue
        rec = ents[did]
        if rec["mode"] == "override" and not os.path.exists(rec.get("source", "")):
            report.append(_undo(did, rec))
            ents.pop(did, None)
        elif rec["mode"] == "inplace" and not os.path.exists(rec["path"]):
            ents.pop(did, None)
    if not dry:
        save_state(st)
    return [r for r in report if r]


def _inplace(ents, did, e, want):
    p = e["path"]
    cur = read(p)
    rec = ents.get(did)
    if rec and rec.get("mode") == "inplace" and sha(cur) == rec.get("patched_sha"):
        return {"id": did, "mode": "inplace", "icon": want, "changed": False}
    if parse(cur).get("Icon") == want:
        return {"id": did, "mode": "inplace", "icon": want, "changed": False, "note": "already uses the tile"}
    # first patch, or the app rewrote the file since: this content is the original now
    bdir = state_dir("backup", "launchers")
    os.makedirs(bdir, exist_ok=True)
    bp = os.path.join(bdir, did)
    with open(bp, "wb") as f:
        f.write(cur)
    new = set_icon(cur, want)
    _write_atomic(p, new, like=p)
    ents[did] = {"mode": "inplace", "path": p, "backup": bp, "orig_sha": sha(cur), "patched_sha": sha(new),
                 "orig_icon": parse(cur).get("Icon"), "icon": want,
                 "rewrites": (rec or {}).get("rewrites", -1) + 1}
    return {"id": did, "mode": "inplace", "icon": want, "changed": True,
            "note": "app rewrote it; patched again" if rec else "patched"}


def _override(ents, did, e, want):
    src = e["source"]
    data = read(src)
    new = set_icon(data, want)
    dst = os.path.join(home_apps(), did)
    rec = ents.get(did)
    if rec and rec.get("source_sha") == sha(data) and os.path.exists(dst) and sha(read(dst)) == rec.get("written_sha"):
        return {"id": did, "mode": "override", "icon": want, "changed": False}
    if os.path.lexists(dst) and not rec:
        return {"id": did, "mode": "skip", "icon": want, "note": "a user copy already shadows it; left alone"}
    dirs = (rec or {}).get("dirs_created") or _missing_dirs(dst)
    _write_atomic(dst, new, like=src)
    ents[did] = {"mode": "override", "path": dst, "source": src, "source_sha": sha(data), "written_sha": sha(new),
                 "icon": want, "dirs_created": dirs}
    return {"id": did, "mode": "override", "icon": want, "changed": True,
            "note": "original changed; refreshed" if rec else "override written"}


def _undo(did, rec):
    p = rec.get("path")
    try:
        if rec["mode"] == "override":
            if os.path.exists(p) and sha(read(p)) == rec.get("written_sha"):
                os.remove(p)
                for d in rec.get("dirs_created", []):
                    try:
                        os.rmdir(d)
                    except OSError:
                        pass
                return {"id": did, "undo": "removed override"}
            return {"id": did, "undo": "override edited since; left in place"}
        if rec["mode"] == "inplace":
            if not os.path.exists(p):
                return {"id": did, "undo": "file gone"}
            cur = read(p)
            if sha(cur) == rec.get("patched_sha") and os.path.exists(rec.get("backup", "")):
                _write_atomic(p, read(rec["backup"]), like=p)
                return {"id": did, "undo": "restored byte-exact"}
            if parse(cur).get("Icon") == rec.get("icon") and rec.get("orig_icon"):
                _write_atomic(p, set_icon(cur, rec["orig_icon"]), like=p)
                return {"id": did, "undo": "Icon= line reverted (file changed since)"}
            return {"id": did, "undo": "app rewrote it since; left alone"}
    except OSError as ex:
        return {"id": did, "undo": "FAILED %s" % ex}
    return None


def restore():
    st = load_state()
    out = []
    for did, rec in list(st.get("entries", {}).items()):
        r = _undo(did, rec)
        if r:
            out.append(r)
    for f in st.get("files", []):
        try:
            if os.path.lexists(f["path"]):
                os.remove(f["path"])
                out.append({"file": f["path"], "undo": "removed"})
        except OSError:
            pass
    dirs = sorted({d for f in st.get("files", []) for d in f.get("dirs_created", [])} |
                  {d for r in st.get("entries", {}).values() for d in r.get("dirs_created", [])},
                  key=lambda d: -d.count(os.sep))
    for d in dirs:
        try:
            os.rmdir(d)
        except OSError:
            pass
    shutil.rmtree(state_dir("backup", "launchers"), ignore_errors=True)
    try:
        os.remove(state_dir("launchers.json"))
    except OSError:
        pass
    return out
