"""The greeter kit: what the SDDM theme borrows from the lock screen (interface: bouncer/KIT.md).

Bouncer exports it as the user (`bouncer greeter-kit`): per output size a plate (scene + bands + the empty
password field), the neon clock's glyphs pre-colored per clock slot, and the layout in pixels. gen_greeter.py
runs as root at `bro dropin apply`, so everything read here is treated as untrusted: the manifest is validated
field by field, file names must be exactly the ones the manifest implies, nothing may be a symlink or leave the
kit directory, and every image is decoded and re-encoded (never copied byte for byte).

Without a usable kit (Bouncer not installed, no size for this panel, anything invalid) `self_kit()` draws an
equivalent kit here, in the same format, from the deck alone: the deck's bundled art with the bands and field
drawn over it and the clock rendered from the shipped font. The theme has one code path either way.
"""
import json
import math
import os
import re
import stat

SCHEMA = 1
MAX_MANIFEST = 512 * 1024
MAX_IMAGE = 64 * 1024 * 1024
GLYPHS = "0123456789:"
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))


class KitError(Exception):
    pass


def _num(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise KitError("%s out of range: %r" % (what, v))
    return float(v)


def _rect(v, w, h, what):
    if not isinstance(v, list) or len(v) != 4:
        raise KitError("%s is not a rectangle" % what)
    x, y, rw, rh = (_num(v[i], -4 * max(w, h), 4 * max(w, h), what) for i in range(4))
    if rw < 0 or rh < 0:
        raise KitError("%s has a negative size" % what)
    return [x, y, rw, rh]


def _band(v, w, h, what):
    if not isinstance(v, dict):
        raise KitError("%s is not a band" % what)
    return {k: _num(v.get(k), 0, max(w, h), "%s.%s" % (what, k)) for k in ("side", "tab", "x0", "x1")}


def _scale_tag(s):
    return format(s, "g")


def _file(kit_dir, name, uid=None):
    p = os.path.join(kit_dir, name)
    try:
        st = os.lstat(p)
    except OSError:
        raise KitError("missing %s" % name)
    if not stat.S_ISREG(st.st_mode):
        raise KitError("%s is not a regular file" % name)
    if uid is not None and st.st_uid != uid:
        raise KitError("%s is not owned by the user who exported the kit" % name)
    if st.st_size > MAX_IMAGE:
        raise KitError("%s is too large" % name)
    if os.path.dirname(os.path.realpath(p)) != os.path.realpath(kit_dir):
        raise KitError("%s leaves the kit" % name)
    return p


def load_kit(kit_dir, uid=None):
    """The validated kit at kit_dir, or raise KitError. Returns {'source', 'meta', 'sizes': [...]} with file paths.
    uid: when root reads a user's kit, the directory and every file in it must belong to that user."""
    if not kit_dir or not os.path.isdir(kit_dir) or os.path.islink(kit_dir):
        raise KitError("no kit at %s" % kit_dir)
    if uid is not None and os.lstat(kit_dir).st_uid != uid:
        raise KitError("the kit is not owned by the user")
    mp = _file(kit_dir, "manifest.json", uid)
    if os.path.getsize(mp) > MAX_MANIFEST:
        raise KitError("manifest too large")
    try:
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError) as e:
        raise KitError("manifest unreadable: %s" % e)
    if not isinstance(m, dict) or m.get("schema") != SCHEMA:
        raise KitError("unknown kit schema %r" % (m.get("schema") if isinstance(m, dict) else None))
    meta = {}
    for k, pat in (("scene", r"^[a-z0-9-]{1,24}$"), ("font_clock", r"^[\w .-]{1,64}$"), ("font_ui", r"^[\w .-]{1,64}$"),
                   ("label_case", r"^(upper|as-written)$")):
        v = m.get(k, "")
        if not isinstance(v, str) or not re.match(pat, v):
            raise KitError("bad %s" % k)
        meta[k] = v
    pal = m.get("palette")
    if not isinstance(pal, dict):
        raise KitError("no palette")
    meta["palette"] = {}
    for k in ("fg", "muted", "accent", "accent2", "bad", "bg"):
        if not isinstance(pal.get(k), str) or not HEX.match(pal[k]):
            raise KitError("bad palette.%s" % k)
        meta["palette"][k] = pal[k]
    sizes = m.get("sizes")
    if not isinstance(sizes, list) or not 1 <= len(sizes) <= 16:
        raise KitError("no sizes")
    out = []
    for i, e in enumerate(sizes):
        if not isinstance(e, dict):
            raise KitError("size %d is not an object" % i)
        sz = e.get("size")
        if not isinstance(sz, list) or len(sz) != 2:
            raise KitError("size %d has no size" % i)
        w, h = int(_num(sz[0], 320, 8192, "width")), int(_num(sz[1], 240, 8192, "height"))
        sc = _num(e.get("scale"), 0.5, 4, "scale")
        tag = "%dx%d@%s" % (w, h, _scale_tag(sc))
        if e.get("plate") != "plate-%s.png" % tag:
            raise KitError("unexpected plate name for %s" % tag)
        slots = e.get("clock_slots")
        if slots != ["clock-%s-%d.png" % (tag, k) for k in range(5)]:
            raise KitError("unexpected clock slot names for %s" % tag)
        g = e.get("glyphs")
        if not isinstance(g, dict) or not isinstance(g.get("chars"), dict) or set(g["chars"]) != set(GLYPHS):
            raise KitError("glyphs for %s incomplete" % tag)
        aw = int(_num(g.get("atlas_w"), 16, 32768, "atlas_w"))
        chars = {}
        for ch, v in g["chars"].items():
            if not isinstance(v, list) or len(v) != 4:
                raise KitError("glyph %r malformed" % ch)
            u0, u1 = _num(v[0], 0, 1, "u0"), _num(v[1], 0, 1, "u1")
            if u1 <= u0:
                raise KitError("glyph %r empty" % ch)
            chars[ch] = [u0, u1, _num(v[2], 0, w, "advance"), _num(v[3], 0, w, "cell width")]
        entry = {
            "w": w, "h": h, "scale": sc, "tag": tag, "unit": _num(e.get("unit"), 0.1, 50, "unit"),
            "plate": _file(kit_dir, e["plate"], uid), "slots": [_file(kit_dir, s, uid) for s in slots],
            "clock": _rect(e.get("clock"), w, h, "clock"), "date": _rect(e.get("date"), w, h, "date"),
            "field": _rect(e.get("field"), w, h, "field"), "message": _rect(e.get("message"), w, h, "message"),
            "hint": _rect(e.get("hint"), w, h, "hint"),
            "top_band": _band(e.get("top_band"), w, h, "top_band"), "bottom_band": _band(e.get("bottom_band"), w, h, "bottom_band"),
            "gems": {k: _num((e.get("gems") or {}).get(k), 0, w, "gems." + k) for k in ("x0", "step", "radius")},
            "focus": [_num((e.get("focus") or [None])[0], 0, w, "focus x"), _num((e.get("focus") or [0, None])[1], 0, h, "focus y")],
            "glyphs": {"size": _num(g.get("size"), 1, h, "glyph size"), "cell_h": _num(g.get("cell_h"), 1, h, "cell_h"),
                       "pad": _num(g.get("pad"), 0, h, "pad"), "atlas_w": aw, "chars": chars},
        }
        out.append(entry)
    return {"source": m.get("generator") == "bouncer greeter-kit" and "bouncer" or "self", "meta": meta, "sizes": out}


def _open_image(path, size=None, mode="RGB"):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 8192 * 8192
    im = Image.open(path)
    if im.format != "PNG":
        raise KitError("%s is not a PNG" % os.path.basename(path))
    im.load()
    if size and im.size != tuple(size):
        raise KitError("%s is %dx%d, expected %dx%d" % (os.path.basename(path), im.size[0], im.size[1], size[0], size[1]))
    return im.convert(mode)


def install_kit(kit, theme_dir):
    """Re-encode the kit's images into theme_dir/assets/kit and write theme_dir/Kit.qml (numbers + our own file
    names only). Returns the list of sizes written."""
    d = os.path.join(theme_dir, "assets", "kit")
    os.makedirs(d, exist_ok=True)
    sizes = []
    for i, e in enumerate(kit["sizes"]):
        plate = _open_image(e["plate"], (e["w"], e["h"]), "RGB")
        pn = "assets/kit/plate-%d.png" % i
        plate.save(os.path.join(theme_dir, pn), optimize=True)
        g = e["glyphs"]
        used = int(math.ceil(max(v[1] for v in g["chars"].values()) * g["atlas_w"]))
        slots = []
        for k, sp in enumerate(e["slots"]):
            im = _open_image(sp, (g["atlas_w"], int(round(g["cell_h"]))), "RGBA")
            im = im.crop((0, 0, min(used, im.width), im.height))
            sn = "assets/kit/clock-%d-%d.png" % (i, k)
            im.save(os.path.join(theme_dir, sn), optimize=True)
            slots.append(sn)
        q = {k: e[k] for k in ("w", "h", "scale", "unit", "clock", "date", "field", "message", "hint",
                               "top_band", "bottom_band", "gems", "focus")}
        q["plate"] = pn
        q["slots"] = slots
        q["glyphs"] = {"cellH": g["cell_h"], "pad": g["pad"],
                       "chars": {c: {"x": v[0] * g["atlas_w"], "w": (v[1] - v[0]) * g["atlas_w"], "adv": v[2]}
                                 for c, v in g["chars"].items()}}
        sizes.append(q)
    meta = kit["meta"]
    with open(os.path.join(theme_dir, "Kit.qml"), "w") as f:
        f.write("// generated by gen_greeter.py from the greeter kit (bouncer/KIT.md); do not edit\n")
        f.write("import QtQuick\nQtObject {\n")
        f.write("    readonly property string source: %s\n" % json.dumps(kit["source"]))
        f.write("    readonly property string labelCase: %s\n" % json.dumps(meta["label_case"]))
        f.write("    readonly property string fontUi: %s\n" % json.dumps(meta["font_ui"]))
        f.write("    readonly property var sizes: %s\n}\n" % json.dumps(sizes, separators=(",", ":")))
    return sizes


# ------------------------------------------------------------------------------------------ the fallback kit
# The same layout as bouncer's ui_layout for the neon HUD: everything in units of short side / 720, centered.
def _layout(w, h):
    u = min(w, h) / 720.0
    cx = w / 2.0
    fw, fh = 540 * u, 60 * u
    fx, fy = cx - fw / 2, h - 86 * u
    return {
        "unit": u,
        "clock": [0, 34 * u, w, 100 * u], "date": [0, 130 * u, w, 28 * u],
        "field": [fx, fy, fw, fh], "message": [fx, h - 132 * u, fw, 32 * u], "hint": [fx, h - 20 * u, fw, 22 * u],
        "top_band": {"side": 100 * u, "tab": 166 * u, "x0": cx - 310 * u, "x1": cx + 310 * u},
        "bottom_band": {"side": 82 * u, "tab": 124 * u, "x0": cx - 340 * u, "x1": cx + 340 * u},
        "gems": {"x0": fx + 26 * u, "step": 27 * u, "radius": 9.6 * u},
        "focus": [cx, h * 0.47],
    }


def _hexrgb(hx):
    hx = hx.lstrip("#")
    return [int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]


def _scan(y, s=1.0):
    import numpy as np
    return 0.5 + 0.5 * np.cos(y * 6.28318 / (3.0 * s))


def _bands(img, L, pal):
    """bouncer FS_BAND, scanlines mode, both bands (numpy port)"""
    import numpy as np
    h, w = img.shape[:2]
    acc = np.array(_hexrgb(pal["accent"]))
    glow = np.array([0.62, 0.80, 1.0]) * 0.7 + acc * 0.3
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    sl = _scan(yy + 0.5)
    for top in (True, False):
        b = L["top_band" if top else "bottom_band"]
        y = yy if top else (h - yy)
        ch = max(b["tab"] - b["side"], 1.0)
        tab = np.clip(np.minimum(xx - (b["x0"] - ch), (b["x1"] + ch) - xx) / ch, 0, 1)
        depth = b["side"] + (b["tab"] - b["side"]) * tab
        d = y - depth
        slope = np.where((tab > 0) & (tab < 1), 0.7071, 1.0)
        dist = np.abs(d) * slope
        inside = np.clip((0.8 - d) / 1.6, 0, 1)
        inside = inside * inside * (3 - 2 * inside)
        near = np.exp(np.minimum(d, 0) / 46.0)
        col = np.zeros_like(img)
        col += np.array([0.012, 0.014, 0.022]) * inside[..., None]
        col += glow * ((sl ** 3) * (0.05 + 0.34 * near) * inside)[..., None]
        a = 0.86 * inside
        core = np.clip((1.4 - dist) / 1.05, 0, 1)
        core = core * core * (3 - 2 * core)
        halo = np.exp(-dist / 9.0) * 0.55 + np.exp(-dist / 20.0) * 0.12
        col += core[..., None] * 0.85 + glow * (halo * (1 + (0.70 + 0.30 * sl - 1) * 0.6))[..., None]
        a = np.maximum(a, core)
        img = img * (1 - a[..., None]) + col
    return img


def _field(img, L, pal):
    """the empty password field: chamfered smoked glass with a rainbow neon edge"""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    h, w = img.shape[:2]
    x, y, fw, fh = L["field"]
    c = fh * 0.36
    pts = [(x + c, y), (x + fw - c, y), (x + fw, y + c), (x + fw, y + fh - c), (x + fw - c, y + fh), (x + c, y + fh), (x, y + fh - c), (x, y + c)]
    ss = 3
    fill = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(fill).polygon([(px * ss, py * ss) for px, py in pts], fill=255)
    fill = np.asarray(fill.resize((w, h), Image.LANCZOS)).astype(np.float32) / 255
    line = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(line).line([(px * ss, py * ss) for px, py in pts + pts[:1]], fill=255, width=int(1.6 * ss * max(1.0, L["unit"] / 1.5)))
    line = np.asarray(line.resize((w, h), Image.LANCZOS)).astype(np.float32) / 255
    glowm = np.asarray(Image.fromarray((line * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(6 * L["unit"]))).astype(np.float32) / 255
    stops = [np.array(_hexrgb(s)) for s in pal["rainbow"]]
    t = np.clip((np.arange(w) - x) / max(fw, 1), 0, 0.9999) * (len(stops) - 1)
    k = np.floor(t).astype(int)
    f = (t - k)[:, None]
    rb = np.array([stops[i] for i in k]) * (1 - f) + np.array([stops[min(i + 1, len(stops) - 1)] for i in k]) * f
    img = img * (1 - 0.72 * fill[..., None]) + np.array(_hexrgb(pal["bg"])) * 0.5 * fill[..., None]
    img = img + rb[None] * (glowm * 1.4)[..., None]
    img = img * (1 - line[..., None]) + (rb[None] * 0.55 + 0.45) * line[..., None]
    return img


def _clock_font(size):
    from PIL import ImageFont
    for p in (os.path.join(REPO, "bouncer", "fonts", "chakra-petch", "ChakraPetch-Regular.ttf"),
              "/usr/share/fonts/TTF/DejaVuSans.ttf"):
        if os.path.isfile(p):
            return ImageFont.truetype(p, int(round(size)))
    return ImageFont.load_default()


def self_kit(deck, size, out_dir, art=None):
    """Draw a kit for one size from the deck alone (no Bouncer): same manifest and files as bouncer greeter-kit."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    w, h = size
    pal = deck["palette"]
    L = _layout(w, h)
    os.makedirs(out_dir, exist_ok=True)
    if art:
        im = Image.open(art).convert("RGB")
        k = max(w / im.width, h / im.height)
        im = im.resize((max(w, round(im.width * k)), max(h, round(im.height * k))), Image.LANCZOS)
        im = im.crop(((im.width - w) // 2, (im.height - h) // 2, (im.width - w) // 2 + w, (im.height - h) // 2 + h))
        im = im.filter(ImageFilter.GaussianBlur(min(w, h) * 0.012))
        base = np.asarray(im).astype(np.float32) / 255 * 0.42
        base = np.maximum(base, np.array(_hexrgb(pal["bg"])) * 0.9)
    else:
        yy = np.linspace(0, 1, h)[:, None, None]
        base = np.broadcast_to(np.array(_hexrgb(pal["surface"])) * (1 - yy) + np.array(_hexrgb(pal["bg"])) * yy, (h, w, 3)).copy()
    img = _bands(base, L, pal)
    img = _field(img, L, pal)
    tag = "%dx%d@1" % (w, h)
    Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)).save(os.path.join(out_dir, "plate-%s.png" % tag))
    # the clock: an atlas like bouncer's (R sharp, G tight glow, B wide glow), colored per slot like FS_CLOCK
    gsize = 93.3 * L["unit"]
    font = _clock_font(gsize)
    pad = round(gsize * 0.30)
    asc, desc = font.getmetrics()
    lh = asc + desc
    wd = {c: font.getlength(c) for c in GLYPHS}
    wmax = max(wd[c] for c in "0123456789")
    chars, x = {}, 0.0
    for c in GLYPHS:
        adv = wd[c] * 0.9 if c == ":" else wmax
        cw = math.ceil(adv + 2 * pad)
        chars[c] = [x, x + cw, adv, cw]
        x += cw
    AW, AH = int(x), int(lh + 2 * pad)
    sharp = Image.new("L", (AW, AH), 0)
    dr = ImageDraw.Draw(sharp)
    for c in GLYPHS:
        u0, _, adv, _ = chars[c]
        dr.text((u0 + pad + (adv - wd[c]) / 2, pad), c, font=font, fill=255)
    tight = sharp.filter(ImageFilter.BoxBlur(max(1, round(gsize * 0.035))))
    wide = sharp.filter(ImageFilter.BoxBlur(max(1, round(gsize * 0.11))))
    S_, T_, W_ = (np.asarray(m).astype(np.float32) / 255 for m in (sharp, tight, wide))
    ytop = L["clock"][1] + L["clock"][3] / 2 - AH / 2
    tint = 1 + (0.70 + 0.30 * _scan(ytop + np.arange(AH)[:, None] + 0.5) - 1) * 0.55
    stops = [np.array(_hexrgb(s)) for s in pal["rainbow"]]
    for slot in range(5):
        hue = slot / 4 * (len(stops) - 1)
        k = int(math.floor(hue))
        fr = hue - k
        col = stops[min(k, len(stops) - 1)] * (1 - fr) + stops[min(k + 1, len(stops) - 1)] * fr
        glow = (T_ * 0.55 + W_ * 0.42) * tint
        rgb = S_[..., None] + col * glow[..., None]
        mx = rgb.max(-1, keepdims=True)
        a = np.clip(mx[..., 0], 0, 1)                       # premultiplied light -> straight color + alpha
        rgb = np.where(mx > 1e-6, rgb / np.maximum(mx, 1e-6), 0)
        rgba = np.dstack([rgb, a])
        Image.fromarray((rgba * 255 + 0.5).astype(np.uint8), "RGBA").save(os.path.join(out_dir, "clock-%s-%d.png" % (tag, slot)))
    entry = {"size": [w, h], "scale": 1, "unit": L["unit"], "plate": "plate-%s.png" % tag,
             "clock_slots": ["clock-%s-%d.png" % (tag, s) for s in range(5)]}
    for k in ("clock", "date", "field", "message", "hint", "top_band", "bottom_band", "gems", "focus"):
        entry[k] = L[k]
    entry["glyphs"] = {"size": gsize, "cell_h": AH, "pad": pad, "atlas_w": AW,
                       "chars": {c: [v[0] / AW, v[1] / AW, v[2], v[3]] for c, v in chars.items()}}
    m = {"schema": SCHEMA, "generator": "dropin self-kit", "scene": "none", "font_clock": "Chakra Petch", "font_ui": "Inter",
         "label_case": "upper",
         "palette": {k: pal[k] for k in ("fg", "muted", "accent", "accent2", "bad", "bg")}, "sizes": [entry]}
    with open(os.path.join(out_dir, "manifest.json"), "w") as f:
        json.dump(m, f, indent=1)
    return out_dir
