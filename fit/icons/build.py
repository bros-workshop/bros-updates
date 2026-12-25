#!/usr/bin/env python3
"""Build the HyprBro icon theme.

  build.py --out ~/.local/share/icons/HyprBro          (originals + a tile for every installed app)
  build.py --showcase shots/icons-springboard.png      (render the showcase only)

The WinterBoard idea, automated: every app icon found through the .desktop files on this machine is
re-rendered onto a squircle tile (deck-tinted glass, gloss, rim light, shadow). ~60 hand-made originals
replace the generic names (terminal, files, settings, power, folders, mimetypes...). Everything else
(symbolic icons for GTK, status icons) is inherited from Adwaita, then breeze-dark, then hicolor.
"""
import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "lib")]
import fitdeck  # noqa: E402
import launchers  # noqa: E402
import originals as O  # noqa: E402
import sources  # noqa: E402
import theme_cache  # noqa: E402
import tiles  # noqa: E402
import tron  # noqa: E402

SIZES = [16, 22, 24, 32, 48, 64, 96, 128, 256]
LAYER_SIZES = [48, 64, 96, 128, 256, 512]   # folder layers for the live-preview plugin (Dolphin asks up to 512)
SMALL_MAX = 24
CONTEXT_NAMES = {"apps": "Applications", "actions": "Actions", "places": "Places", "devices": "Devices",
                 "mimetypes": "MimeTypes", "status": "Status"}
INHERITS = "Adwaita,breeze-dark,breeze,hicolor"
GENERATOR_VERSION = "2"   # round 6: launchers, key-out/halo/monogram tiles, class aliases


def _renderers(jobs, now=False):
    """The drawing processes, kept out of the way of whatever is on screen unless it waits for them. Imported here: a
    finished theme put back from the cache never needs them."""
    from concurrent.futures import ProcessPoolExecutor
    if now:
        import multiprocessing
        return ProcessPoolExecutor(max_workers=jobs, mp_context=multiprocessing.get_context("fork"))
    return ProcessPoolExecutor(max_workers=max(1, jobs), initializer=_step_back)


def _step_back():
    os.setpriority(os.PRIO_PROCESS, 0, max(10, os.getpriority(os.PRIO_PROCESS, 0)))


def _write_pngs(svg_big, svg_small, out_dir, context, name, sizes):
    import render
    for s in sizes:
        d = os.path.join(out_dir, "%dx%d" % (s, s), context)
        os.makedirs(d, exist_ok=True)
        render.svg_to_png(svg_small if s <= SMALL_MAX else svg_big, s, os.path.join(d, name + ".png"))


def _job_original(args):
    import render
    i, deck, out_dir, sizes = args
    look = tiles.Look(deck)
    entry = O.CATALOG[i]
    context, kind, glyph, color, names = entry
    big = O.render_entry(look, entry, False)
    small = O.render_entry(look, entry, True)
    if kind == "folder":
        # folders v3 adapt per size (sheets from 64 px, scanlines from 96 px with a 3 px pitch)
        for s in sizes:
            d = os.path.join(out_dir, "%dx%d" % (s, s), context)
            os.makedirs(d, exist_ok=True)
            svg = small if s <= SMALL_MAX else O.render_entry(look, entry, False, size=s)
            render.svg_to_png(svg, s, os.path.join(d, names[0] + ".png"))
    else:
        _write_pngs(big, small, out_dir, context, names[0], sizes)
    d = os.path.join(out_dir, "scalable", context)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, names[0] + ".svg"), "w") as f:
        f.write(big)
    return context, names


def _layer_jobs(deck, out_dir):
    """The layers the Dolphin live-preview plugin composes: back | (live cards) | front glass. Folders of one color
    share most of them. -> [(svg, size, [paths])], each picture once."""
    look = tiles.Look(deck)
    jobs = {}
    for context, kind, glyph, color, names in O.CATALOG:
        if kind != "folder":
            continue
        tint = O.color_of(look, color)
        for s in LAYER_SIZES:
            for layer in ("back", "front", "mask"):
                svg = tron.folder_v5_svg(look, glyph, tint, layer, s, open_=names[0] == "folder-open", glass=look.folder_glass)
                jobs.setdefault((svg, s), []).append(
                    os.path.join(out_dir, "%dx%d" % (s, s), context, "hyprbro-folderlayer-%s-%s.png" % (layer, names[0])))
    return [(svg, s, paths) for (svg, s), paths in jobs.items()]


def _job_layer(args):
    import render
    svg, s, paths = args
    for p in paths:
        os.makedirs(os.path.dirname(p), exist_ok=True)
    render.svg_to_png(svg, s, paths[0])
    for p in paths[1:]:
        os.link(paths[0], p)


def app_svgs(look, path, recipe=None):
    """-> (big, small, info) for one app tile (see apptile.py), or None when the source can't be read."""
    import apptile
    if isinstance(recipe, (list, tuple)) and recipe and recipe[0] == "monogram":
        big, tint = apptile.monogram_svg(look, recipe[1])
        small, _t = apptile.monogram_svg(look, recipe[1], small=True)
        return big, small, {"treatment": "monogram", "tint": fitdeck.to_hex(tint), "fullbleed": False}
    src = sources.load_source(path)
    if not src:
        return None
    data, mime, prev = src
    if recipe == "neon-letters":
        an = sources.analyze(prev)
        r = apptile.neon_letters_tile(look, data, mime, prev, an, tint=fitdeck.mix(look.accent, look.accent2, 0.5))
        if r:
            return r
    return apptile.app_tile(look, data, mime, prev)


def _job_app(args):
    icon, path, recipe, deck, out_dir, sizes = args
    look = tiles.Look(deck)
    r = app_svgs(look, path, recipe)
    if not r:
        return icon, None
    big, small, info = r
    _write_pngs(big, small, out_dir, "apps", icon, sizes)
    return icon, {"source": path, **info}


def plan_apps(skip_names, force=False):
    """-> (todo [(theme name, source_path or None, recipe or None)], report dict).

    Round 6: every launcher entry is covered. Icon=/absolute/path -> a tile named hyprbro-app-<desktop id>
    (lib/launchers.py points the launcher at it); an icon name no installed theme has -> a monogram tile under
    that very name; StartupWMClass and the desktop id become aliases of the tile, so bars and switchers that
    look a window's icon up by its class/app-id find it too."""
    entries = launchers.plan()
    names = {e["icon"] for e in entries if e["icon"] and not os.path.isabs(e["icon"])}
    paths, inherited = sources.lookup(names, force)
    todo, seen = [], set()
    report = {"tiled": [], "original": [], "abs_path": [], "missing": [], "remap": [], "aliases": {}}
    aliases = {}

    def alias(canon, *names):
        aliases.setdefault(canon, set()).update(n for n in names if n and n != canon)

    for e in entries:
        icon, did = e["icon"], e["id"]
        if e["hidden"] or not icon:
            continue
        stem, wm = did[:-8], e["wmclass"]
        if did in launchers.REMAP:
            report["remap"].append({"desktop": did, "icon": icon, "theme_name": launchers.REMAP[did]})
            continue
        if os.path.isabs(icon):
            name = launchers.theme_name(did)
            report["abs_path"].append({"desktop": did, "icon": icon, "theme_name": name,
                                       "found": os.path.isfile(icon)})
            if os.path.isfile(icon) and name not in seen:
                seen.add(name)
                todo.append((name, icon, launchers.RECIPES.get(did)))
                alias(name, stem, stem.lower(), wm, wm.lower())
            continue
        if icon.endswith("-symbolic"):
            continue
        alias(icon, wm, wm.lower())
        if icon in seen:
            continue
        seen.add(icon)
        if icon in skip_names:
            report["original"].append(icon)
            continue
        p = paths.get(icon)
        if not p:
            if icon in inherited:
                continue        # some other installed theme has it (resolved through inheritance): leave it
            report["missing"].append({"desktop": did, "icon": icon, "name": e["name"]})
            todo.append((icon, None, ("monogram", e["name"])))
            continue
        todo.append((icon, p, None))
    report["aliases"] = {k: sorted(v) for k, v in sorted(aliases.items()) if v}
    return todo, report


def write_index(out_dir, title_comment):
    dirs = []
    for root, ds, _fs in os.walk(out_dir):
        rel = os.path.relpath(root, out_dir)
        parts = rel.split(os.sep)
        if len(parts) == 2 and parts[1] in CONTEXT_NAMES:
            dirs.append(rel)
    dirs.sort(key=lambda d: (d.split("/")[0] == "scalable", int(d.split("x")[0]) if "x" in d.split("/")[0] else 0, d))
    lines = ["[Icon Theme]", "Name=HyprBro", "Comment=%s" % title_comment, "Inherits=%s" % INHERITS,
             "Example=folder", "DisplayDepth=32", "Directories=%s" % ",".join(dirs), ""]
    for d in dirs:
        sz, ctx = d.split("/")
        lines.append("[%s]" % d)
        if sz == "scalable":
            lines += ["Size=256", "MinSize=8", "MaxSize=512", "Type=Scalable"]
        else:
            n = int(sz.split("x")[0])
            lines += ["Size=%d" % n, "Type=Fixed"]
        lines += ["Context=%s" % CONTEXT_NAMES[ctx], ""]
    with open(os.path.join(out_dir, "index.theme"), "w") as f:
        f.write("\n".join(lines))


def link_aliases(out_dir, context, names):
    canon = names[0]
    _link_layer_aliases(out_dir, context, names)
    for root in [os.path.join(out_dir, d, context) for d in os.listdir(out_dir)]:
        if not os.path.isdir(root):
            continue
        ext = ".svg" if root.split(os.sep)[-2] == "scalable" else ".png"
        if not os.path.exists(os.path.join(root, canon + ext)):
            continue
        for al in names[1:]:
            p = os.path.join(root, al + ext)
            if os.path.lexists(p):
                continue
            os.symlink(canon + ext, p)


def _link_layer_aliases(out_dir, context, names):
    for root in [os.path.join(out_dir, d, context) for d in os.listdir(out_dir)]:
        for layer in ("back", "front", "mask"):
            src = "hyprbro-folderlayer-%s-%s.png" % (layer, names[0])
            if not os.path.exists(os.path.join(root, src)):
                continue
            for al in names[1:]:
                p = os.path.join(root, "hyprbro-folderlayer-%s-%s.png" % (layer, al))
                if not os.path.lexists(p):
                    os.symlink(src, p)


def stamp_for(deck, todo, aliases=None):
    h = hashlib.sha1()
    for p in sorted(os.listdir(HERE)) + ["../lib/fitdeck.py"]:
        fp = os.path.join(HERE, p)
        if fp.endswith(".py") and os.path.isfile(fp):
            with open(fp, "rb") as f:
                h.update(f.read())
    h.update(json.dumps([deck["palette"], fitdeck.get(deck, "fit.icon_style"), fitdeck.get(deck, "fit.folder_glass"),
                         fitdeck.get(deck, "window.rounding_power"), GENERATOR_VERSION], sort_keys=True).encode())
    for icon, p, recipe in todo:
        h.update(("%s|%s|%s" % (icon, p, json.dumps(recipe))).encode())
        try:
            # content, not mtime: some apps (T3 Code) rewrite their icon file with the same bytes on every start
            with open(p, "rb") as f:
                h.update(hashlib.sha1(f.read()).digest())
        except (OSError, TypeError):
            pass
    h.update(json.dumps(aliases or {}, sort_keys=True).encode())
    return h.hexdigest()[:16]


def render_originals(ex, deck, out_dir, sizes):
    layers = ex.map(_job_layer, _layer_jobs(deck, out_dir), chunksize=4)
    orig = list(ex.map(_job_original, [(i, deck, out_dir, sizes) for i in range(len(O.CATALOG))]))
    list(layers)
    return orig


# ---------------------------------------------------------------------------------------- pictures drawn before
# A set lists what its pictures were made from, so a new app costs one tile per Deck and not a new set. Pictures are
# never changed in place: sets share them as hard links.
PICTURES = ".hyprbro-fit-pictures"


def _pictures(folder):
    """-> {"look": ..., "apps": {tile: [what it was made from, info]}} of a set, {} for one without."""
    try:
        with open(os.path.join(folder, PICTURES)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _made_from(path, recipe):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except (OSError, TypeError):
        data = b""
    return hashlib.sha1(json.dumps(recipe).encode() + b"\0" + data).hexdigest()[:16]


def _link(src, dst):
    if os.path.lexists(dst):
        return
    try:
        os.link(src, dst)
    except OSError:   # another disk
        shutil.copy2(src, dst)


def _link_set(src, dst, pick=lambda context, name: True, aliases=False):
    """Put the pictures (with `aliases`, their other names too) of set `src` that pick() wants and `dst` lacks into `dst`."""
    for size in os.scandir(src):
        if not size.is_dir(follow_symlinks=False):
            continue
        for context in os.scandir(size.path):
            folder = os.path.join(dst, size.name, context.name)
            os.makedirs(folder, exist_ok=True)
            for e in os.scandir(context.path):
                if e.is_symlink() and not aliases or not pick(context.name, e.name.rpartition(".")[0]):
                    continue
                if not e.is_symlink():
                    _link(e.path, os.path.join(folder, e.name))
                elif not os.path.lexists(os.path.join(folder, e.name)):
                    os.symlink(os.readlink(e.path), os.path.join(folder, e.name))


def _reuse(stage, sets, look, todo):
    """Link what earlier sets of the same look have. -> ({tile: info} that need no drawing, True for the originals)"""
    drawn, have_originals = {}, False
    want = {icon: _made_from(p, recipe) for icon, p, recipe in todo}
    for folder in sets:
        made = _pictures(folder)
        if made.get("look") != look or not theme_cache.whole(folder):
            continue
        same = {i: info for i, (key, info) in made["apps"].items() if want.get(i) == key and i not in drawn}
        _link_set(folder, stage, lambda context, name: name in same if context == "apps" and name in made["apps"]
                  else not have_originals)
        drawn.update(same)
        have_originals = True
        if len(drawn) == len(want):
            break
    return drawn, have_originals


def _show_first(out_dir, deck, todo, report, classes):
    """A ride to a Deck whose set is not drawn yet: the tiles of apps with a window (the bar and the switcher show
    them) change now. Everything else keeps the picture it has until lib/ready.py puts the whole set in place."""
    names = {c.lower() for c in classes}
    shown = {canon for canon, others in report["aliases"].items() if names & {o.lower() for o in (canon, *others)}}
    apps = [t for t in todo if t[0] in shown or t[0].lower() in names]
    originals = [i for i, entry in enumerate(O.CATALOG) if entry[1] == "app" and any(n in shown or n in names for n in entry[4])]
    stage = out_dir + ".hyprbro-new"
    os.makedirs(stage)
    done = []
    drawing = {t[0] for t in apps} | {O.CATALOG[i][4][0] for i in originals}
    if drawing:
        with _renderers(min(4, len(drawing)), now=True) as ex:
            jobs = [ex.submit(_job_original, (i, deck, stage, SIZES)) for i in originals]
            jobs += [ex.submit(_job_app, (*t, deck, stage, SIZES)) for t in apps]
            _link_set(out_dir, stage, lambda context, name: context != "apps" or name not in drawing, aliases=True)
        done = [j.result()[1] for j in jobs]
    if not drawing or None in done:   # a tile that could not be drawn keeps its old picture
        _link_set(out_dir, stage, aliases=True)
    for name in ("index.theme", "hyprbro-icons.json", "LICENSE"):
        shutil.copyfile(os.path.join(out_dir, name), os.path.join(stage, name))
    with open(os.path.join(stage, ".hyprbro-fit-stamp"), "w") as f:
        f.write("on screen only\n")
    theme_cache.publish(out_dir, stage, "icons")   # without GTK's index: the whole set follows in seconds


def build_theme(out_dir, deck_path, sizes=SIZES, jobs=3, force=False, windows=None, donors=()):
    """-> (whether the set changed, report). With `windows`, a function that lists the classes of the open windows, a
    set that has to be drawn is left to lib/ready.py: (None, report)."""
    out_dir = os.path.abspath(out_dir)
    parent = os.path.dirname(out_dir)
    os.makedirs(parent, exist_ok=True)
    # Lock the parent inode across theme renames, including direct CLI builds.
    directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        return _build_locked(out_dir, fitdeck.load(deck_path), sizes, jobs, force, windows, donors)
    finally:
        os.close(directory)


def _build_locked(out_dir, deck, sizes, jobs, force, windows, donors):
    old = out_dir + ".hyprbro-old"
    if not os.path.exists(out_dir) and os.path.isdir(old):
        os.rename(old, out_dir)
    todo, report = plan_apps(set(O.all_names()), force)
    stamp = stamp_for(deck, todo, report["aliases"])
    sf = os.path.join(out_dir, ".hyprbro-fit-stamp")
    if not force and os.path.isfile(sf) and open(sf).read().strip() == stamp:
        return False, report
    stage = out_dir.rstrip("/") + ".hyprbro-new"
    if os.path.exists(stage):
        shutil.rmtree(stage)
    if sizes == SIZES and not force and theme_cache.restore(out_dir, stamp, "icons"):
        if shutil.which("gtk-update-icon-cache"):   # no -f: the index came back with the theme
            subprocess.run(["gtk-update-icon-cache", "-q", "-t", out_dir], check=False)
        with open(os.path.join(out_dir, "hyprbro-icons.json")) as f:
            return True, json.load(f)
    if windows and os.path.isfile(sf):
        _show_first(out_dir, deck, todo, report, windows())
        return None, report
    os.makedirs(stage)
    look = stamp_for(deck, [])
    drawn, have_originals = {}, False
    if not force and sizes == SIZES:
        drawn, have_originals = _reuse(stage, [out_dir, *donors, *theme_cache.parked("icons")], look, todo)
    with _renderers(jobs) as ex:
        # The factory supplies only our artwork. Installed applications and
        # aliases vary by machine, so their tiles are always made locally.
        cache = os.environ.get("BROS_DESKTOP_CACHE")
        originals = os.path.join(cache, "originals", look) if cache else None
        given = not have_originals and not force and sizes == SIZES and originals and os.path.isdir(originals)
        if given:
            shutil.copytree(originals, stage, dirs_exist_ok=True)
        if given or have_originals:
            orig = [(entry[0], entry[-1]) for entry in O.CATALOG]
        else:
            orig = render_originals(ex, deck, stage, sizes)
        apps = list(ex.map(_job_app, [(icon, p, r, deck, stage, sizes) for icon, p, r in todo if icon not in drawn]))
    drawn.update(apps)
    apps = [(icon, drawn[icon]) for icon, _p, _r in todo]
    for context, names in orig:
        link_aliases(stage, context, [n for n in names if isinstance(n, str)])
    # window class / app-id aliases (after the tiles and originals exist; never over an existing name)
    for canon, names in report["aliases"].items():
        link_aliases(stage, "apps", [canon] + names)
    report["tiled"] = [{"icon": i, **info} for i, info in apps if info]
    report["failed"] = [i for i, info in apps if not info]
    report["originals"] = [n[0] for _c, n in orig]
    style = fitdeck.get(deck, "fit.icon_style", "glass")
    write_index(stage, "HyprBro %s icons, %s folders: every app on a squircle tile, deck colored (generated)" % (
        style, fitdeck.get(deck, "fit.folder_glass", "aero")))
    with open(os.path.join(stage, "hyprbro-icons.json"), "w") as f:
        json.dump(report, f, indent=1)
    with open(os.path.join(stage, PICTURES), "w") as f:
        json.dump({"look": look, "apps": {i: [_made_from(p, r), drawn[i]] for i, p, r in todo if drawn[i]}}, f)
    with open(os.path.join(stage, "LICENSE"), "w") as f:
        f.write("HyprBro icon theme, generated by HyprBro Fit (fit/icons). Original artwork and generator: MIT.\n"
                "App tiles embed each application's own icon (from the app's package, under that app's license);\n"
                "they are generated on the machine that uses them and are not redistributed by HyprBro.\n"
                "Inherited themes (Adwaita, breeze, hicolor) are used in place, not copied.\n")
    with open(os.path.join(stage, ".hyprbro-fit-stamp"), "w") as f:
        f.write(stamp + "\n")
    theme_cache.publish(out_dir, stage, "icons")
    if shutil.which("gtk-update-icon-cache"):
        subprocess.run(["gtk-update-icon-cache", "-f", "-q", "-t", out_dir], check=False)
    return True, report


# ---------------------------------------------------------------------------------------- showcase
def showcase(path, deck_path, styles=("glass", "candy")):
    """A 'springboard' poster: app tiles on the deck background, folders and files, both styles."""
    import render
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    import numpy as np
    deck = fitdeck.load(deck_path)
    todo, _rep = plan_apps(set(O.all_names()))
    font = None
    for fp in ("/usr/share/fonts/inter/InterVariable.ttf", "/usr/share/fonts/Adwaita/AdwaitaSans-Regular.ttf",
               "/usr/share/fonts/TTF/DejaVuSans.ttf"):
        if os.path.exists(fp):
            font = ImageFont.truetype(fp, 13)
            fontb = ImageFont.truetype(fp, 22)
            break
    font = font or ImageFont.load_default()
    pick_apps = ["firefox", "kitty", "steam", "discord", "org.mozilla.Thunderbird", "libreoffice-writer", "mpv",
                 "btop", "io.missioncenter.MissionCenter", "gvim", "qemu",
                 "org.pulseaudio.pavucontrol", "libreoffice-calc", "org.gnome.Meld", "nvtop", "nwg-look"]
    srcs = {i: p for i, p, _r in todo if p}
    W, H = 1240, 1500
    poster = Image.new("RGB", (W, H))
    bg = np.zeros((H, W, 3), np.float32)
    base = np.array(fitdeck.rgb(deck["palette"]["bg"]), np.float32)
    bg[:] = base
    yy, xx = np.mgrid[0:H, 0:W]
    for k, c in enumerate(deck["palette"]["rainbow"]):
        cx, cy = (0.15 + 0.7 * ((k * 0.37) % 1)) * W, (0.1 + 0.8 * ((k * 0.61) % 1)) * H
        d = np.exp(-(((xx - cx) / (W * 0.30)) ** 2 + ((yy - cy) / (H * 0.22)) ** 2))
        bg += np.array(fitdeck.rgb(c), np.float32) * d[..., None] * 0.20
    poster = Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8))
    dr = ImageDraw.Draw(poster)
    y = 30
    for style in styles:
        deck["fit"]["icon_style"] = style
        look = tiles.Look(deck)
        dr.text((40, y), "HyprBro icons — %s" % style, fill=(235, 238, 246), font=fontb)
        y += 44
        entries = []
        for n, label in (("utilities-terminal", "Terminal"), ("system-file-manager", "Files"),
                         ("web-browser", "Browser"), ("preferences-system", "Settings"), ("view-app-grid", "Apps"),
                         ("hyprbro", "HyprBro"), ("accessories-text-editor", "Editor"),
                         ("accessories-calculator", "Calculator"), ("utilities-system-monitor", "Monitor"),
                         ("multimedia-audio-player", "Music"), ("image-viewer", "Photos"),
                         ("preferences-desktop-theme", "Themes")):
            entries.append((label, O.render_entry(look, O.all_names()[n], False)))
        for a in pick_apps:
            if a in srcs and len(entries) < 30:
                src = sources.load_source(srcs[a])
                if not src:
                    continue
                data, mime, prev = src
                an = sources.analyze(prev)
                box = tiles.full_bleed_box() if an["fullbleed"] else tiles.glyph_box()
                svg = tiles.tile_svg(look, an["tint"] or look.accent,
                                     tiles.image_inner(data, mime, box, shadow=not an["fullbleed"], card=an["card"]),
                                     mask_mode=an["fullbleed"])
                label = {"org.mozilla.Thunderbird": "Thunderbird", "libreoffice-writer": "Writer",
                         "libreoffice-calc": "Calc", "io.missioncenter.MissionCenter": "Mission Center",
                         "org.pulseaudio.pavucontrol": "Volume",
                         "org.gnome.Meld": "Meld"}.get(a, a.split(".")[-1].capitalize())
                entries.append((label, svg))
        cols = 10
        for k, (label, svg) in enumerate(entries[:30]):
            im = render.svg_to_pil(svg, 96)
            x = 40 + (k % cols) * 118
            yy0 = y + (k // cols) * 132
            poster.paste(im, (x, yy0), im)
            lab = label[:15]
            tw = dr.textlength(lab, font=font)
            dr.text((x + 48 - tw / 2, yy0 + 100), lab, fill=(230, 233, 241), font=font)
        y += ((min(len(entries), 30) + cols - 1) // cols) * 132 + 8
        # folders + files row
        row = ["folder", "user-home", "folder-documents", "folder-download", "folder-music", "folder-pictures",
               "folder-videos", "user-trash-full", "application-pdf", "text-x-script", "image-x-generic",
               "package-x-generic", "audio-x-generic", "x-office-spreadsheet", "system-shutdown", "system-lock-screen"]
        for k, n in enumerate(row):
            im = render.svg_to_pil(O.render_entry(look, O.all_names()[n], False), 64)
            poster.paste(im, (40 + k * 72, y), im)
        y += 80
        # small sizes strip
        for k, n in enumerate(row + ["utilities-terminal", "web-browser", "preferences-system"]):
            im = render.svg_to_pil(O.render_entry(look, O.all_names()[n], True), 24)
            poster.paste(im, (40 + k * 34, y), im)
        y += 60
    poster = poster.crop((0, 0, W, min(H, y + 10)))
    poster.save(path, quality=90) if path.endswith(".webp") else poster.save(path)
    return path


FOLDER_ROW = ["folder", "folder-open", "user-home", "user-desktop", "folder-documents", "folder-download",
              "folder-music", "folder-pictures", "folder-videos", "folder-templates", "folder-publicshare",
              "folder-remote", "folder-code"]
TRON_TILES = ["user-trash", "user-trash-full", "network-workgroup", "drive-harddisk", "drive-removable-media",
              "media-optical", "computer"]


LIGHT_DECK = {"fit": {"color_scheme": "light"},
              "palette": {"bg": "#e9edf5", "surface": "#f6f8fc", "fg": "#141824", "muted": "#5c6478", "accent": "#0f9fb0",
                          "accent2": "#8b3fe0"}}


def _sheet_fonts(sizes=(13, 22)):
    from PIL import ImageFont
    fp = next((f for f in ("/usr/share/fonts/inter/InterVariable.ttf", "/usr/share/fonts/Adwaita/AdwaitaSans-Regular.ttf",
                           "/usr/share/fonts/TTF/DejaVuSans.ttf") if os.path.exists(f)), None)
    return [ImageFont.truetype(fp, s) if fp else ImageFont.load_default() for s in sizes]


def _light_look(deck):
    return tiles.Look(fitdeck._merge(json.loads(json.dumps(deck)), json.loads(json.dumps(LIGHT_DECK))))


def _ink(bg):
    return (235, 238, 246) if sum(bg) < 384 else (30, 34, 46)


def folders_sheet(path, deck_path):
    """The folder family (v5): heroes with live previews, every type at 128 on dark and light, the glass and etch
    variants side by side, and the size ladder down to 16."""
    import render
    from PIL import Image, ImageDraw
    import folderpreview as FP
    deck = fitdeck.load(deck_path)
    look = tiles.Look(deck)
    A = O.all_names()
    font, big = _sheet_fonts()
    cw = 140
    allrow = FOLDER_ROW + TRON_TILES
    W = 20 + cw * 10
    rows = (len(allrow) + 9) // 10
    dark = tuple(int(v * 255) for v in look.bg)
    im = Image.new("RGB", (W, 4000), dark)
    dr = ImageDraw.Draw(im)
    dr.text((20, 14), "HyprBro folders v5 — Aero glass, HyprBro edition: the type cut into a frosted plaque "
                      "(fit.folder_glass = %s)" % look.folder_glass, fill=_ink(dark), font=big)
    heroes = [("folder-pictures", "pictures", "live preview: rainbow cards"), ("user-home", "photos", "live preview: photos"),
              ("folder-documents", "documents", "live preview: documents"), ("folder-music", None, "no preview")]
    x = 20
    for n, kind, lab in heroes:
        ic = FP.compose(look, n, 256, kind, glass=look.folder_glass)
        im.paste(ic, (x, 52), ic)
        dr.text((x + 128 - dr.textlength(lab, font=font) / 2, 312), lab, fill=(170, 176, 190), font=font)
        x += 272
    y = 340
    llook = _light_look(deck)
    lbg = tuple(int(v * 255) for v in llook.bg)
    for r in range(rows):
        part = allrow[r * 10:(r + 1) * 10]
        for k, n in enumerate(part):
            ic = render.svg_to_pil(O.render_entry(look, A[n], False, size=128), 128)
            im.paste(ic, (20 + k * cw, y), ic)
            lab = n.replace("folder-", "").replace("user-", "")[:16]
            dr.text((20 + k * cw + 64 - dr.textlength(lab, font=font) / 2, y + 128), lab, fill=(200, 204, 214), font=font)
        light = Image.new("RGB", (W, 146), lbg)
        for k, n in enumerate(part):
            ic = render.svg_to_pil(O.render_entry(llook, A[n], False, size=128), 128)
            light.paste(ic, (20 + k * cw, 9), ic)
        im.paste(light, (0, y + 150))
        y += 300
    # variants: glass body x etch style, all with live previews
    y += 14
    dr.text((20, y), "fit.folder_glass:  aero (default)  |  smoked (the v4 body)        etch:  cameo (default: milky plaque, "
                     "glyph cut clear)  |  intaglio (smoked plaque, frosted glyph)", fill=(170, 176, 190), font=font)
    y += 26
    x = 20
    for glass, etch in (("aero", "cameo"), ("smoked", "cameo"), ("aero", "intaglio"), ("smoked", "intaglio")):
        for n, kind in (("folder-pictures", "pictures"), ("folder-documents", "documents")):
            ic = FP.compose(look, n, 160, kind, glass=glass, etch=etch)
            im.paste(ic, (x, y), ic)
            x += 166
        dr.text((x - 332 + 166 - dr.textlength("%s · %s" % (glass, etch), font=font) / 2, y + 162), "%s · %s" % (glass, etch),
                fill=(200, 204, 214), font=font)
        x += 14
    y += 196
    dr.text((20, y), "64 / 48 / 32 / 24 / 16", fill=(160, 166, 180), font=font)
    x = 20
    for n in ["folder", "user-home", "folder-documents", "folder-download", "folder-music", "folder-pictures"]:
        for sz in (64, 48, 32, 24, 16):
            ic = render.svg_to_pil(O.render_entry(look, A[n], sz <= SMALL_MAX, size=sz), sz)
            im.paste(ic, (x, y + 22 + (64 - sz)), ic)
            x += sz + 6
        x += 10
    im = im.crop((0, 0, W, y + 96))
    im.save(path, quality=90) if path.endswith(".webp") else im.save(path)
    return path


def folders_compare_sheet(path, deck_path):
    """v4 next to v5 (the deck's fit.folder_glass): 256 px heroes with and without live previews on the dark and the
    light deck, then 96/64/48/24 ladders (plain, and with previews from 48 up, where Dolphin asks the plugin)."""
    from PIL import Image, ImageDraw
    import folderpreview as FP
    deck = fitdeck.load(deck_path)
    font, big = _sheet_fonts((14, 22))
    looks = [("dark deck", tiles.Look(deck)), ("light deck", _light_look(deck))]
    glass = looks[0][1].folder_glass
    W = 20 + 4 * 266 + 40 + 20
    heroes = [("folder-pictures", "pictures"), ("folder-documents", "documents"), ("user-home", "photos")]
    ladder = [("folder-documents", "documents"), ("folder-pictures", "pictures"), ("folder-music", "music"),
              ("user-home", "photos"), ("folder-download", "mixed"), ("folder-videos", None)]
    bands = []
    title = Image.new("RGB", (W, 46), tuple(int(v * 255) for v in looks[0][1].bg))
    ImageDraw.Draw(title).text((20, 12), "HyprBro folders: v4 (left half) vs v5 %s (right half) — plain | live previews" % glass,
                               fill=_ink(title.getpixel((0, 0))), font=big)
    bands.append(title)
    for lname, look in looks:
        bg = tuple(int(v * 255) for v in look.bg)
        ink = _ink(bg)
        for n, kind in heroes[: 3 if lname == "dark deck" else 2]:
            band = Image.new("RGB", (W, 290), bg)
            bd = ImageDraw.Draw(band)
            x = 20
            for ver in (4, 5):
                for k in (None, kind):
                    ic = FP.compose(look, n, 256, k, ver=ver, glass=glass)
                    band.paste(ic, (x, 6), ic)
                    lab = "v%d %s" % (ver, "plain" if k is None else "preview")
                    bd.text((x + 128 - bd.textlength(lab, font=font) / 2, 266), lab, fill=ink, font=font)
                    x += 266
                x += 40
            bands.append(band)
        band = Image.new("RGB", (W, len(ladder) * 104 + 46), bg)
        bd = ImageDraw.Draw(band)
        half = (W - 20) // 2
        for k, ver in enumerate((4, 5)):
            bd.text((20 + k * half, 10), "v%d (%s)   plain 96 / 64 / 48 / 24     preview 96 / 64 / 48" % (ver, lname),
                    fill=ink, font=font)
        for r, (n, kind) in enumerate(ladder):
            for k, ver in enumerate((4, 5)):
                x = 20 + k * half
                for sz in (96, 64, 48, 24):
                    ic = FP.compose(look, n, sz, None, ver=ver, glass=glass)
                    band.paste(ic, (x, 38 + r * 104 + (96 - sz)), ic)
                    x += sz + 10
                x += 18
                for sz in (96, 64, 48):
                    ic = FP.compose(look, n, sz, kind, ver=ver, glass=glass)
                    band.paste(ic, (x, 38 + r * 104 + (96 - sz)), ic)
                    x += sz + 10
        bands.append(band)
    im = Image.new("RGB", (W, sum(b.height for b in bands)))
    y = 0
    for b in bands:
        im.paste(b, (0, y))
        y += b.height
    im.save(path, quality=90) if path.endswith(".webp") else im.save(path)
    return path


ROUND6_ORIGINALS = {"nwg-look", "hyprbro-app-qt6ct", "hyprbro-app-qt5ct", "hwloc", "qv4l2", "qvidcap"}


def _tile_for(look, name, todo_by_name):
    """Render the HyprBro icon a launcher ends up with: an original, or an app tile from the plan."""
    A = O.all_names()
    if name in A:
        return O.render_entry(look, A[name], False), "original"
    t = todo_by_name.get(name)
    if not t:
        return None, None
    r = app_svgs(look, t[1], t[2])
    return (r[0], r[2]["treatment"]) if r else (None, None)


def t3_sheet(path, deck_path):
    """T3 Code: its raw logo (what the bar and launcher showed), the automatic key-out, the hand-tuned original;
    then the original at every size on dark and light, and next to its neighbors."""
    import apptile
    import render
    from PIL import Image, ImageDraw
    deck = fitdeck.load(deck_path)
    look = tiles.Look(deck)
    font, big = _sheet_fonts((14, 22))
    ents = {e["id"]: e for e in launchers.plan()}
    e = ents.get("t3code.desktop") or ents.get("com.t3tools.T3Code.desktop")
    if not e or not os.path.isfile(e["icon"] or ""):
        raise SystemExit("t3_sheet: T3 Code is not installed here")
    src = sources.load_source(e["icon"])
    from PIL import Image as _I
    import io as _io
    raw = _I.open(_io.BytesIO(src[0])).convert("RGBA")
    auto = apptile.app_tile(look, *src)
    tuned = app_svgs(look, e["icon"], "neon-letters")
    dark = tuple(int(v * 255) for v in look.bg)
    llook = _light_look(deck)
    light = tuple(int(v * 255) for v in llook.bg)
    W = 20 + 3 * 300
    im = Image.new("RGB", (W, 1000), dark)
    dr = ImageDraw.Draw(im)
    dr.text((20, 14), "T3 Code on BrOS: its own logo, set in the house style", fill=_ink(dark), font=big)
    for i, (lab, svg_or_img) in enumerate((("before: Icon=/absolute/path (no theme can touch it)", raw),
                                           ("automatic: the square keyed out onto the glass", auto[0]),
                                           ("hand-tuned original: white-hot, deck-rainbow neon rim", tuned[0]))):
        x = 20 + i * 300
        ic = svg_or_img.resize((256, 256), Image.LANCZOS) if isinstance(svg_or_img, Image.Image) \
            else render.svg_to_pil(svg_or_img, 256)
        im.paste(ic, (x + 12, 56), ic)
        for k, line in enumerate((lab[:lab.index(":") + 1], lab[lab.index(":") + 2:])):
            dr.text((x + 140 - dr.textlength(line, font=font) / 2, 320 + k * 18), line, fill=(200, 204, 214), font=font)
    y = 372
    for bg, lk, nm in ((dark, look, "dark deck"), (light, llook, "light deck")):
        band = Image.new("RGB", (W, 172), bg)
        bd = ImageDraw.Draw(band)
        bd.text((20, 8), nm + "   128 / 96 / 64 / 48 / 32 / 24", fill=_ink(bg), font=font)
        tv = app_svgs(lk, e["icon"], "neon-letters")
        x = 20
        for sz in (128, 96, 64, 48, 32, 24):
            ic = render.svg_to_pil(tv[1] if sz <= SMALL_MAX else tv[0], sz)
            band.paste(ic, (x, 164 - sz - 4), ic)
            x += sz + 18
        im.paste(band, (0, y))
        y += 172
    # in the family: a dock row at 64 px
    todo, _rep = plan_apps(set(O.all_names()))
    by = {t[0]: t for t in todo}
    row = ["utilities-terminal", "firefox", "org.kde.dolphin", "hyprbro-app-t3code", "kitty", "discord", "steam",
           "org.gnome.TextEditor"]
    band = Image.new("RGB", (W, 120), dark)
    bd = ImageDraw.Draw(band)
    bd.text((20, 8), "in the family (64 px)", fill=_ink(dark), font=font)
    x = 20
    for n in row:
        svg, _how = _tile_for(look, n, by)
        if svg:
            ic = render.svg_to_pil(svg, 64)
            band.paste(ic, (x, 36), ic)
            x += 78
    im.paste(band, (0, y))
    y += 120
    im = im.crop((0, 0, W, y + 10))
    im.save(path, quality=90) if path.endswith(".webp") else im.save(path)
    return path


def audit_sheet(path, deck_path, before_dir=None):
    """Every launcher entry whose tile was missing, wrong or weak: before (the theme as built before round 6,
    `before_dir`, read only) next to after, grouped by what changed."""
    import render
    from PIL import Image, ImageDraw
    deck = fitdeck.load(deck_path)
    look = tiles.Look(deck)
    font, big = _sheet_fonts((12, 22))
    todo, rep = plan_apps(set(O.all_names()))
    by = {t[0]: t for t in todo}
    groups = {"absolute icon path (no theme could restyle it)": [], "no icon at all": [],
              "wrong: shared another app's icon": [], "weak: a flat square, now keyed onto the glass": [],
              "weak: logo drowned in its own glow, now backlit": []}
    for e in entries:
        if e["hidden"] or (e["nodisplay"] and not os.path.isabs(e["icon"] or "")) or not e["icon"]:
            continue
        want = launchers.wants(e) or e["icon"]
        svg, how = _tile_for(look, want, by)
        icon = e["icon"]
        if os.path.isabs(icon):
            g = "absolute icon path (no theme could restyle it)"
        elif any(m["icon"] == icon for m in rep["missing"]) or want in ("hwloc",):
            g = "no icon at all"
        elif e["id"] in launchers.REMAP or want in ROUND6_ORIGINALS:
            g = "wrong: shared another app's icon"
        elif how == "keyout":
            g = "weak: a flat square, now keyed onto the glass"
        elif how == "halo":
            g = "weak: logo drowned in its own glow, now backlit"
        else:
            continue
        before = None
        if os.path.isabs(icon) and os.path.isfile(icon):
            before = Image.open(icon).convert("RGBA").resize((96, 96), Image.LANCZOS)
        elif before_dir:
            for ctx in ("apps", "places", "devices", "actions"):
                p = os.path.join(before_dir, "96x96", ctx, icon + ".png")
                if os.path.exists(p):
                    before = Image.open(p).convert("RGBA")
                    break
        groups[g].append((e["name"], before, svg))
    cw, chh = 236, 136
    cols = 4
    W = 20 + cols * cw
    dark = tuple(int(v * 255) for v in look.bg)
    im = Image.new("RGB", (W, 4000), dark)
    dr = ImageDraw.Draw(im)
    dr.text((20, 14), "BrOS launchers: missing, wrong and weak icons, before → after", fill=_ink(dark), font=big)
    y = 54
    for g, items in groups.items():
        if not items:
            continue
        dr.text((20, y), "%s  (%d)" % (g, len(items)), fill=(170, 176, 190), font=font)
        y += 22
        for k, (name, before, svg) in enumerate(items):
            x, yy = 20 + (k % cols) * cw, y + (k // cols) * chh
            if before is not None:
                im.paste(before, (x, yy), before)
            else:
                dr.rectangle((x + 4, yy + 4, x + 92, yy + 92), outline=(255, 70, 100), width=2)
                dr.text((x + 48 - dr.textlength("none", font=font) / 2, yy + 40), "none", fill=(255, 120, 140), font=font)
            dr.text((x + 100, yy + 40), "→", fill=(200, 204, 214), font=big)
            if svg:
                ic = render.svg_to_pil(svg, 96)
                im.paste(ic, (x + 126, yy), ic)
            lab = name[:30]
            dr.text((x + 110 - dr.textlength(lab, font=font) / 2, yy + 104), lab, fill=(220, 224, 234), font=font)
        y += ((len(items) + cols - 1) // cols) * chh + 12
    im = im.crop((0, 0, W, y + 6))
    im.save(path, quality=90) if path.endswith(".webp") else im.save(path)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out")
    ap.add_argument("--originals-only", metavar="DIR", help="prepare original artwork for the installer")
    ap.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--showcase")
    ap.add_argument("--folders-sheet")
    ap.add_argument("--folders-compare")
    ap.add_argument("--plan", action="store_true", help="print which icons would be tiled and exit")
    ap.add_argument("--t3-sheet")
    ap.add_argument("--audit-sheet")
    ap.add_argument("--before-theme", help="audit sheet: the theme to show as 'before' (read only)")
    a = ap.parse_args()
    if a.originals_only:
        deck = fitdeck.load(a.deck)
        destination = os.path.join(a.originals_only, stamp_for(deck, []))
        os.makedirs(destination)
        with _renderers(a.jobs) as ex:
            render_originals(ex, deck, destination, SIZES)
        return
    if a.plan:
        todo, rep = plan_apps(set(O.all_names()))
        print(json.dumps({"tile": [t[0] for t in todo], **rep}, indent=1, default=str))
        return
    if a.showcase:
        print(showcase(a.showcase, a.deck))
    if a.folders_sheet:
        print(folders_sheet(a.folders_sheet, a.deck))
    if a.folders_compare:
        print(folders_compare_sheet(a.folders_compare, a.deck))
    if a.t3_sheet:
        print(t3_sheet(a.t3_sheet, a.deck))
    if a.audit_sheet:
        print(audit_sheet(a.audit_sheet, a.deck, a.before_theme))
    if a.out:
        built, rep = build_theme(a.out, a.deck, jobs=a.jobs, force=a.force)
        print("%s %s: %d originals, %d app tiles, %d apps use absolute icon paths, %d icons not found" % (
            "built" if built else "up to date", a.out, len(O.CATALOG), len(rep.get("tiled", [])),
            len(rep["abs_path"]), len(rep["missing"])))


if __name__ == "__main__":
    main()
