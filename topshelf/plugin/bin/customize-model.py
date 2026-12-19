#!/usr/bin/env python3
"""HyprBro Customize page model, off the panel's Luau callbacks.

Noctalia gives every plugin callback 25 ms of CPU; reading and decoding every page (and the resolved deck) inside
`onOpen` overran it on a loaded laptop, and the catalog keeps growing. The panel runs this helper asynchronously and
decodes only small, ready summaries:

  index    --assets DIR --installed DIR             the page list (ids, titles, icons, section titles, file + mtime)
  section  --file F --section N --state DIR         one section with every option's value resolved (machine / deck /
                                                    default) + the page's store, try argv and machine-set keys
  choices  --file F --section N --key K             an option's `choices_from`: runs its argv, maps the items
  picks                                             Welcome’s recommendations
  apps     [--fake]                                 running apps' classes (per-app rule editors)

Page contract: topshelf/REQUESTS.md ("HyprBro Customize page contract"). Output is compact JSON on stdout; errors are
reported as {"error": "..."} with exit 0 so the panel can show them.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import subprocess
import sys


def out(obj):
    sys.stdout.write(json.dumps(obj, separators=(",", ":")))
    sys.stdout.write("\n")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def valid(p):
    return isinstance(p, dict) and p.get("contract") in (1, 2) and isinstance(p.get("sections"), list) \
        and isinstance(p.get("store"), dict) and isinstance(p.get("id"), str)


def expand(p):
    return os.path.expanduser(p) if isinstance(p, str) else p


def get_path(t, key):
    """dotted keys: "wallpapers.mode" -> t["wallpapers"]["mode"] (a literal dotted key wins)"""
    if not isinstance(t, dict):
        return None, False
    if key in t:
        return t[key], True
    cur = t
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None, False
        cur = cur[part]
    return cur, True


def arg(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def tile_like(o):
    """an option the panel draws as a tile grid (the panel keeps its tabs scrolling on such pages at 1280 x 720)"""
    if o.get("layout") == "tiles":
        return True
    cs = o.get("choices")
    return isinstance(cs, list) and len(cs) > 0 and all(
        isinstance(c, dict) and isinstance(c.get("preview"), dict) and c["preview"].get("image") for c in cs)


def cmd_index():
    assets, installed = arg("--assets"), expand(arg("--installed"))
    pages = {}
    for d, is_installed in ((assets, False), (installed, True)):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".json"):
                continue
            path = os.path.join(d, n)
            try:
                p = load(path)
                mtime = os.stat(path).st_mtime_ns
            except (OSError, ValueError):
                continue
            if not valid(p):
                continue
            if is_installed and p["id"] == "topshelf":
                continue          # Top Shelf's own page always comes with the plugin
            pages[p["id"]] = {
                "id": p["id"], "title": str(p.get("title") or p["id"]), "icon": p.get("icon") or "settings",
                "subtitle": p.get("subtitle"), "order": p.get("order", 50) if isinstance(p.get("order", 50), (int, float)) else 50,
                "fallback": (not is_installed) and p["id"] != "topshelf", "file": path, "mtime": str(mtime),
                "sections": [str(s.get("title") or "") for s in p["sections"] if isinstance(s, dict)],
                "tiles": any(tile_like(o) for s in p["sections"] if isinstance(s, dict)
                             for o in s.get("options") or [] if isinstance(o, dict)),
            }
    lst = sorted(pages.values(), key=lambda p: (p["order"], p["id"]))
    sig = hashlib.sha1("\n".join(f'{p["file"]}:{p["mtime"]}' for p in lst).encode()).hexdigest()[:16]
    out({"sig": sig, "pages": lst})


PICK_CHAPTERS = {
    "boombox": "sound", "bouncer": "lock", "drip": "effects", "kickflip": "cube",
    "longboard": "deck", "wallpapers": "wallpaper", "topshelf": "bar", "fluid": "plasma",
    "fit": "icons", "send": "power", "zone": "saver",
}
PICK_KEYS = {
    "longboard": {"name": "deck.deck", "wallpapers.mode": "wallpaper.mode"},
    "drip": {"open_pool": "effects.open", "close_pool": "effects.close"},
    "wallpapers": {"wallpapers.mode": "wallpaper.mode"},
    "boombox": {key: f"sound.cue_{key.replace('-', '_')}" for key in ("lock", "unlock", "deck", "window-close")},
}


def pick_key(page, key):
    if key in PICK_KEYS.get(page, {}):
        return PICK_KEYS[page][key]
    chapter = PICK_CHAPTERS.get(page, page)
    return key if key.startswith(chapter + ".") else f"{chapter}.{key}"


def command_json(argv, timeout=5):
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        return None
    try:
        r = subprocess.run(bro_argv(argv), capture_output=True, text=True, check=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def cmd_picks():
    data = command_json(["bro", "welcome", "picks", "--json"])
    out({"picks": data.get("picks") if isinstance(data, dict) else {}})


def cmd_section():
    path, n, state = arg("--file"), int(arg("--section", "1")), expand(arg("--state"))
    try:
        p = load(path)
        mtime = os.stat(path).st_mtime_ns
    except (OSError, ValueError) as e:
        return out({"error": f"couldn't read {os.path.basename(str(path))}: {e}"})
    if not valid(p):
        return out({"error": f"{os.path.basename(path)} has an unsupported Customize format"})
    secs = [s for s in p["sections"] if isinstance(s, dict)]
    if not secs:
        return out({"error": f"{p['id']} has no sections"})
    n = max(1, min(n, len(secs)))
    store = p["store"]
    local = {}
    lp = expand(store.get("local"))
    if lp:
        try:
            local = load(lp)
        except (OSError, ValueError):
            local = {}
    deck = {}
    calm = False
    try:
        root = load(os.path.join(state, "deck.json"))
        deck = root
        calm = (root.get("_resolved") or {}).get("less_motion") is True
        if store.get("deck_key"):
            deck, _ = get_path(root, store["deck_key"])
            deck = deck if isinstance(deck, dict) else {}
    except (OSError, ValueError):
        pass

    try:
        motion = load(os.path.join(state, "welcome/state.json")).get("motion")
        if motion in ("less", "full"):
            calm = motion == "less"
    except (OSError, ValueError, AttributeError):
        pass

    def resolve(o):
        o = dict(o)
        if o.get("map_target") == "output":
            # The panel loads one section. Bring along the owner's Scene and
            # Ambient choices even when their original controls live elsewhere.
            fields = {f["name"]: dict(f, _catalog={}) for f in o.get("fields", [])
                      if isinstance(f, dict) and isinstance(f.get("name"), str)
                      and isinstance(f.get("choices"), list)}
            for section in secs:
                for row in section.get("options", []):
                    field = fields.get(row.get("key")) if isinstance(row, dict) else None
                    if field is None:
                        continue
                    for choice in row.get("choices", []):
                        if not isinstance(choice, dict) or choice.get("value") not in field["choices"]:
                            continue
                        value = choice["value"]
                        item = {"label": choice.get("label") or value, "value": value}
                        preview = choice.get("preview")
                        if isinstance(preview, dict) and (image := preview.get("idle") or preview.get("image")):
                            item["preview"] = {"image": image}
                        field["_catalog"][value] = item
            o["fields"] = list(fields.values())
        if isinstance(o.get("key"), str):
            o["_pick_key"] = o.get("welcome_pick", pick_key(p["id"], o["key"]))
            flag = o.get("state_flag")
            if isinstance(flag, dict) and isinstance(flag.get("file"), str):
                marked = os.path.isfile(os.path.join(state, flag["file"]))
                o["_lv"], o["_hl"] = flag.get("value") if marked else o.get("default"), True
            else:
                v, has = get_path(local, o.get("read_key", o["key"]))
                if has:
                    o["_lv"], o["_hl"] = v, True
                v, has = get_path(deck, o.get("read_key", o["key"]))
                if has:
                    o["_dv"], o["_hd"] = v, True
        return o

    sec = secs[n - 1]
    opts = [resolve(o) for o in sec.get("options") or [] if isinstance(o, dict) and isinstance(o.get("key"), str)]
    # the keys this machine overrides on the whole page ("machine defaults" unsets them)
    machine = []
    for s in secs:
        for o in s.get("options") or []:
            if (isinstance(o, dict) and isinstance(o.get("key"), str) and o.get("type") not in ("readonly", "action")
                    and get_path(local, o.get("read_key", o["key"]))[1]):
                machine.append({"key": o["key"], "set": o.get("set")})
    after_try = p.get("after_try")
    preview_active = command_json(after_try["status"]) if isinstance(after_try, dict) and "status" in after_try else None
    out({"id": p["id"], "title": p.get("title") or p["id"], "file": path, "mtime": str(mtime), "n": n,
         "count": len(secs), "store": store, "try": p.get("try"), "try_peek_ms": p.get("try_peek_ms"),
         "after_try": after_try, "preview_active": preview_active, "drop": p.get("drop"),
         "live_preview": p.get("live_preview"), "less_motion": calm,
         "section": {"title": sec.get("title") or "", "options": opts, "collapsed": sec.get("collapsed") is True}, "machine": machine, "reset": p.get("reset")})


def bro_argv(argv):
    if argv and argv[0] == "bro":
        if argv[1:2] == ["bruddy"]:  # the pet's page predates the guide's name (core/lib/product_names.py page_argv)
            argv = ["bro", "desktop-pet", *argv[2:]]
        return ["sh", "-c", 'b=$(command -v bro || echo "$HOME/.local/bin/bro"); exec "$b" "$@"', "bro"] + list(argv[1:])
    return list(argv)


def cmd_facts():
    page = load(arg("--file"))
    argv = page["store"]["get"]
    if not isinstance(argv, list) or not argv or any(not isinstance(word, str) or not word for word in argv):
        return out({"error": "Invalid value provider"})
    run = subprocess.run(bro_argv(argv), capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    if run.returncode:
        lines = (run.stderr or run.stdout).strip().splitlines()
        return out({"error": lines[0][:220] if lines else "Value provider failed"})
    data = json.loads(run.stdout)
    if not isinstance(data, dict):
        return out({"error": "Value provider must return a JSON object"})
    facts = {}
    for section in page["sections"]:
        for option in section.get("options", []):
            if not isinstance(option, dict) or not isinstance(key := option.get("key"), str) or option.get("type") == "action":
                continue
            value, present = get_path(data, option.get("read_key", key))
            if option.get("map_target") == "output" and not isinstance(value, dict):
                return out({"error": "Output settings unavailable"})
            if present:
                facts[key] = {"value": value}
    out({"values": facts})


def cmd_validate():
    page = load(arg("--file"))
    section = page["sections"][int(arg("--section")) - 1]
    option = next(o for o in section["options"] if o["key"] == arg("--key"))
    value = arg("--value", "")
    pattern = option.get("pattern")
    if pattern and re.fullmatch(pattern, value) is None:
        return out({"error": option.get("validation_error") or "This value does not match the required format"})
    out({"ok": True})


def cmd_candidate():
    page = load(arg("--file"))
    section = [section for section in page["sections"] if isinstance(section, dict)][int(arg("--section")) - 1]
    option = next(option for option in section["options"] if option["key"] == arg("--key"))
    root = Path(subprocess.run(bro_argv(["bro", "--root-path"]), check=True, timeout=2,
                               text=True, stdout=subprocess.PIPE).stdout.strip())
    sys.path.insert(0, str(root / "studio"))
    from model import render_candidate

    out({"ok": True, **render_candidate(page, Path(arg("--file")), option, json.loads(arg("--json")))})


def cmd_loop():
    from PIL import Image, ImageSequence

    source = Path(expand(arg("--path")))
    if not source.is_absolute():
        source = Path(arg("--assets")) / source
    source = source.resolve(strict=True)
    stat = source.stat()
    if not source.is_file() or stat.st_size > 12_000_000:
        return out({"error": "Loop is too large"})
    root = Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache") / "hyprbro/customize/loops"
    root.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"2:{source}:{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()[:24]
    target = root / key
    manifest = target / "frames.json"
    if not manifest.is_file():
        with tempfile.TemporaryDirectory(prefix="decode-", dir=root) as temporary:
            dest = Path(temporary) / "frames"
            dest.mkdir()
            if source.suffix.lower() in (".webm", ".mp4"):
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-i", str(source),
                                "-vf", "fps=10,scale=240:135:force_original_aspect_ratio=decrease", "-t", "6",
                                "-frames:v", "60", "-threads", "1", str(dest / "%03d.png")],
                               check=True, timeout=8, stdin=subprocess.DEVNULL, capture_output=True)
                frames = [f.name for f in sorted(dest.glob("*.png"))]
            else:
                frames = []
                with Image.open(source) as image:
                    if image.width * image.height > 4_194_304:
                        return out({"error": "Loop resolution is too large"})
                    elapsed = 0
                    next_tick = 0
                    for frame in ImageSequence.Iterator(image):
                        frame.load()  # Animated WebP supplies its duration when the frame is decoded.
                        elapsed += max(10, frame.info.get("duration", 100))
                        if next_tick < elapsed:
                            thumb = frame.convert("RGBA")
                            thumb.thumbnail((240, 135), Image.Resampling.LANCZOS)
                            name = f"{len(frames):03}.png"
                            thumb.save(dest / name, compress_level=1)
                            while next_tick < elapsed and len(frames) < 60:
                                frames.append(name)
                                next_tick += 100
                        if len(frames) >= 60 or elapsed >= 6000:
                            break
            if not frames:
                return out({"error": "The loop has no frames"})
            (dest / manifest.name).write_text(json.dumps(frames), encoding="utf-8")
            try:
                dest.rename(target)
            except FileExistsError:
                pass
        recent = sorted((p for p in root.iterdir() if re.fullmatch(r"[0-9a-f]{24}", p.name)),
                        key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for stale in recent[24:]:
            if stale != target:
                shutil.rmtree(stale, ignore_errors=True)
    out({"frames": [str(target / f) for f in load(manifest)]})


def cmd_choices():
    path, n, key = arg("--file"), int(arg("--section", "1")), arg("--key")
    try:
        p = load(path)
        sec = [s for s in p["sections"] if isinstance(s, dict)][n - 1]
        opt = next(o for o in sec.get("options") or [] if isinstance(o, dict) and o.get("key") == key)
        cf = opt["choices_from"]
        argv = [str(a) for a in cf["argv"]]
    except (OSError, ValueError, LookupError, StopIteration, TypeError) as e:
        return out({"error": f"no choices_from for {key}: {e}"})
    try:
        r = subprocess.run(bro_argv(argv), capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        if r.returncode:
            return out({"error": "Couldn’t load the choices. Try again."})
        items = json.loads(r.stdout)
        if not isinstance(items, list):
            raise ValueError("expected a list")
    except subprocess.TimeoutExpired:
        return out({"error": f"{' '.join(argv[:3])} took too long"})
    except (OSError, ValueError) as e:
        return out({"error": "Couldn’t read the choices. Try again."})
    vk, lk = cf.get("value") or "value", cf.get("label") or "label"
    choices, current = [], None
    for it in items:
        if not isinstance(it, dict) or it.get(vk) is None or it.get("error"):
            continue
        d = os.path.dirname(str(it.get("path") or ""))
        img = cf["image"].replace("{dir}", d) if isinstance(cf.get("image"), str) else None
        f = it.get(cf.get("image_field")) if cf.get("image_field") else None
        if isinstance(f, str) and f:
            img = f if (f.startswith("/") or f.startswith("~") or not d) else os.path.join(d, f)
        if img and not os.path.exists(expand(img)):
            img = None
        c = {"value": it[vk], "label": str(it.get(lk) if it.get(lk) is not None else it[vk])}
        if cf.get("help") and it.get(cf["help"]) is not None:
            c["help"] = str(it[cf["help"]])
        if img:
            c["preview"] = {"image": img}
        if cf.get("badge") and it.get(cf["badge"]) is True:
            c["pick"] = True
        # `choices_from.opt_in = "<field>"`: a truthy field (LongBoard's opt-in classes) marks the choice opt-in
        if cf.get("opt_in") and it.get(cf["opt_in"]):
            c["opt_in"] = True
        choices.append(c)
        if cf.get("current") and it.get(cf["current"]) is True:
            current = it[vk]
    if not choices and p.get("id") == "longboard" and key == "name":
        return out({"error": "Couldn’t find your Decks. Try again."})
    out({"choices": choices, "current": current})


def cmd_apps():
    if "--fake" in sys.argv:
        return out({"apps": ["firefox", "kitty", "steam"]})
    try:
        r = subprocess.run(["hyprctl", "-j", "clients"], capture_output=True, text=True, timeout=5)
        clients = json.loads(r.stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        clients = []
    apps = sorted({c.get("class") or c.get("initialClass") for c in clients if isinstance(c, dict)} - {None, ""})
    out({"apps": apps})


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"index": cmd_index, "section": cmd_section, "choices": cmd_choices, "apps": cmd_apps, "picks": cmd_picks,
          "facts": cmd_facts, "validate": cmd_validate, "loop": cmd_loop, "candidate": cmd_candidate}.get(cmd)
    if fn is None:
        out({"error": f"unknown command {cmd!r}"})
        return 2
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - the panel shows it; a traceback would be lost in its log
        out({"error": f"{cmd}: {type(e).__name__}: {e}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
