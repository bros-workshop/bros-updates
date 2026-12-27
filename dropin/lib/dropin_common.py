"""Shared helpers for the dropin generators: deck/config/rig reading with defaults, color math.

Everything here is pure Python + numpy, reads only what it is given, and never touches the system.
"""
import json
import os
import re

DEFAULT_PALETTE = {
    "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"],
    "accent": "#38d9de", "accent2": "#b669ff",
    "bg": "#0b0d12", "surface": "#161a22", "fg": "#e8ecf4", "muted": "#8b93a7",
    "good": "#45da72", "warn": "#ffdf44", "bad": "#ff4545",
}

# Original procedural acts shipped in the hyprbro Plymouth theme (see plymouth/README.md).
ALL_ACTS = ["orbit", "ripple", "spectrum", "torus", "warp", "verbose", "verbose-ledger", "verbose-phosphor"]
DEFAULT_ROTATION = ALL_ACTS[:-2]

DEFAULT_DROPIN = {
    "plymouth": "torus",          # shuffle | <act name> | off (leave the system's splash alone)
    "rotation": list(DEFAULT_ROTATION),   # acts the shuffle picks from
    "entrance": "iris",           # iris | crt-warmup | none
    "entrance_wordmark": True,    # "BrOS" inside the ring for the entrance's keyframe (the greeter ends on it)
    "greeter": True,              # install/use the HyprBro SDDM theme
    "handover": "plain",          # plain | finish. Plymouth always quits before the display manager.
    "limine": {"style": "neon", "wallpaper": True, "wordmark": True, "branding": "BrOS", "timeout": None,
               "resolution": None},   # style: neon (composed scene + house font) | minimal (round 5 look)
}


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def local_settings():
    """Only the local Drop In layer. An explicit value may equal the inherited one."""
    cfg_dir = os.environ.get("HYPRBRO_CONFIG") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "hyprbro")
    saved = read_json(os.environ.get("DROPIN_SETTINGS_FILE") or os.path.join(cfg_dir, "dropin.json"))
    return saved if isinstance(saved, dict) else {}


def load_deck(path=None, *, include_local=True):
    """Resolved deck with defaults for every key dropin reads."""
    path = path or os.environ.get("HYPRBRO_DECK")
    deck = read_json(path) if path else None
    deck = deck if isinstance(deck, dict) else {}
    pal = _merge(DEFAULT_PALETTE, deck.get("palette") if isinstance(deck.get("palette"), dict) else {})
    rb = pal.get("rainbow")
    if not isinstance(rb, list) or len(rb) < 2 or not all(_is_hex(c) for c in rb):
        pal["rainbow"] = list(DEFAULT_PALETTE["rainbow"])
    for k, v in DEFAULT_PALETTE.items():
        if k != "rainbow" and not _is_hex(pal.get(k)):
            pal[k] = v
    dropin = _merge(DEFAULT_DROPIN, deck.get("dropin") if isinstance(deck.get("dropin"), dict) else {})
    # user override file wins over the deck (e.g. a hand-curated rotation)
    if include_local:
        dropin = _merge(dropin, local_settings())
    # Older decks and local settings can request 'retain'. Starting X before
    # Plymouth quit stranded real machines on the last frame of the splash.
    if dropin.get("handover") != "finish":
        dropin["handover"] = "plain"
    rot = [a for a in dropin.get("rotation") or [] if a in ALL_ACTS]
    dropin["rotation"] = rot or list(DEFAULT_ROTATION)
    if dropin.get("plymouth") not in (["shuffle", "off"] + ALL_ACTS):
        dropin["plymouth"] = DEFAULT_DROPIN["plymouth"]
    if dropin.get("entrance") not in ("iris", "crt-warmup", "none"):
        dropin["entrance"] = "iris"
    fit = deck.get("fit") if isinstance(deck.get("fit"), dict) else {}
    font = fit.get("font_ui") or "Noto Sans 11"
    mono = fit.get("font_mono") or "JetBrains Mono 11"
    return {
        "name": deck.get("name", "default"),
        "title": deck.get("title"),
        "palette": pal,
        "motif": deck.get("motif", "ring") if deck.get("motif") in ("ring", "star", "flame", "grid", "blossom", "eclipse", "moth") else "ring",
        "dropin": dropin,
        "mono_family": re.sub(r"\s+\d+(\.\d+)?$", "", str(mono)).strip() or "monospace",
        "font_family": re.sub(r"\s+\d+(\.\d+)?$", "", str(font)).strip() or "Noto Sans",
    }


def _is_hex(c):
    return isinstance(c, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", c.strip()) is not None


def hex_rgb(c):
    c = c.strip().lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def rgb_hex(rgb):
    return "".join("%02x" % max(0, min(255, round(v * 255))) for v in rgb)


def panel_size(rig_path=None):
    """(width, height) of the panel the boot chain is designed for: rig.json if it has it, else the first
    connected internal panel in /sys/class/drm, else the first connected output, else 1920x1080."""
    rig = read_json(rig_path or os.environ.get("HYPRBRO_RIG") or "")
    if isinstance(rig, dict):
        for key in ("boot_panel", "panel"):
            p = rig.get(key)
            if isinstance(p, dict) and p.get("width") and p.get("height"):
                return int(p["width"]), int(p["height"])
        mons = rig.get("monitors") or rig.get("displays") or []
        if isinstance(mons, list):
            # Spotter stores the connector separately from the EDID display name.
            # Match the early boot DRM choice even before a compositor is running.
            def external(m):
                connector = m.get("connector") or m.get("name") or ""
                return not (m.get("internal") or str(connector).startswith(("eDP", "LVDS", "DSI")))

            for m in sorted((m for m in mons if isinstance(m, dict)), key=external):
                mode = re.match(r"^(\d+)x(\d+)", str(m.get("preferred_mode")))
                if mode:
                    return int(mode[1]), int(mode[2])
                if m.get("width") and m.get("height"):
                    return int(m["width"]), int(m["height"])
    best = None
    try:
        for c in sorted(os.listdir("/sys/class/drm")):
            d = os.path.join("/sys/class/drm", c)
            try:
                if open(os.path.join(d, "status")).read().strip() != "connected":
                    continue
                mode = open(os.path.join(d, "modes")).readline().strip()
            except OSError:
                continue
            m = re.match(r"(\d+)x(\d+)", mode)
            if not m:
                continue
            size = (int(m.group(1)), int(m.group(2)))
            internal = re.search(r"-(eDP|LVDS|DSI)-", c) is not None
            if internal:
                return size
            best = best or size
    except OSError:
        pass
    return best or (1920, 1080)


# --------------------------------------------------------------------------- color math (OKLab)
def _srgb_to_lin(c):
    import numpy as np
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lin_to_srgb(c):
    import numpy as np
    c = np.clip(np.asarray(c, dtype=np.float64), 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def _lin_to_oklab(rgb):
    import numpy as np
    m1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                   [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]])
    m2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                   [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]])
    lms = rgb @ m1.T
    return np.cbrt(lms) @ m2.T


def _oklab_to_lin(lab):
    import numpy as np
    m2i = np.array([[1.0, 0.3963377774, 0.2158037573],
                    [1.0, -0.1055613458, -0.0638541728],
                    [1.0, -0.0894841775, -1.2914855480]])
    m1i = np.array([[4.0767416621, -3.3077115913, 0.2309699292],
                    [-1.2684380046, 2.6097574011, -0.3413193965],
                    [-0.0041960863, -0.7034186147, 1.7076147010]])
    lms = (lab @ m2i.T) ** 3
    return lms @ m1i.T


def cyclic_gradient(stops_hex, t):
    """Color(s) at t in [0,1) around a closed loop through the stops (OKLab interpolation). t: ndarray."""
    import numpy as np
    stops = np.array([hex_rgb(c) for c in stops_hex])
    lab = _lin_to_oklab(_srgb_to_lin(stops))
    n = len(stops)
    t = np.mod(np.asarray(t, dtype=np.float64), 1.0) * n
    i0 = np.floor(t).astype(int) % n
    i1 = (i0 + 1) % n
    f = (t - np.floor(t))[..., None]
    # smooth the joins a little so the ring has no visible kinks at the stops
    f = f * f * (3 - 2 * f) * 0.35 + f * 0.65
    out = lab[i0] * (1 - f) + lab[i1] * f
    return _lin_to_srgb(_oklab_to_lin(out))


def _normalized_source(path):
    """Source text with comments, docstrings and blank lines removed, so an edit that only touches words
    (a spelling sweep, a rewritten comment) does not make the installed boot screens look stale."""
    import io
    import re
    import tokenize
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        text = f.read()
    if path.endswith(".py"):
        out, at_stmt_start = [], True
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type in (tokenize.COMMENT, tokenize.NL):
                    continue
                if tok.type == tokenize.STRING and at_stmt_start:      # a docstring
                    continue
                if tok.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
                    at_stmt_start = True
                    out.append("\n")
                    continue
                at_stmt_start = False
                out.append(tok.string + " ")
            return "".join(out)
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return text
    lines = []
    for ln in text.splitlines():
        st = ln.strip()
        if not st or st.startswith("#") or st.startswith("//"):
            continue
        lines.append(re.sub(r"\s//\s.*$", "", ln).rstrip())
    return "\n".join(lines)


def boot_hash(deck_path=None, rig_path=None):
    """Short hash of everything the ROOT side of dropin is generated from: the deck keys it reads, the
    panel size, and the generators' code (comments and docstrings ignored). hooks/deck compares it with
    /var/lib/hyprbro/dropin/installed.json to know whether `bro dropin apply` is needed."""
    import hashlib
    d = load_deck(deck_path)
    here = os.path.dirname(os.path.abspath(__file__))
    h = hashlib.sha256()
    h.update(json.dumps({"palette": d["palette"], "motif": d["motif"], "dropin": d["dropin"],
                         "name": d["name"], "title": d["title"], "font": d["font_family"], "mono": d["mono_family"], "panel": panel_size(rig_path)}, sort_keys=True).encode())
    for rel in ("ringart.py", "dropin_common.py", "brandart.py", "bros-sign-in.service",
                "signin_check.py", "recovery.py", "boot_target.py", "sign-in-displays.conf", "../plymouth/gen_plymouth.py",
                "../plymouth/hyprbro.script.in", "../plymouth/console.py", "../plymouth/units.tsv", "../plymouth/boot-metrics",
                "../plymouth/hyprbro-boot-metrics.service", "../limine/gen_limine.py", "../limine/limlayout.py",
                "../limine/limfont.py", "../limine/limscene.py", "../limine/limlook.py", "../greeter/gen_greeter.py",
                "../greeter/theme/Main.qml", "../greeter/theme/Glass.qml",
                "../greeter/theme/HexButton.qml", "../greeter/theme/metadata.desktop"):
        p = os.path.join(here, rel)
        if os.path.isfile(p):
            h.update(rel.encode() + b"\0" + _normalized_source(p).encode("utf-8", "surrogateescape"))
    return h.hexdigest()[:16]


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "boot-hash":
        print(boot_hash(sys.argv[2] if len(sys.argv) > 2 else None, sys.argv[3] if len(sys.argv) > 3 else None))
    elif len(sys.argv) > 1 and sys.argv[1] == "entrance-conf":
        d = load_deck(sys.argv[2] if len(sys.argv) > 2 else None)
        p = d["palette"]
        print("mode=%s" % d["dropin"]["entrance"])
        print("bg=%s" % p["bg"])
        print("rainbow=%s" % ",".join(p["rainbow"]))
        print("duration=%s" % d["dropin"].get("entrance_duration", 1.6))
        print("ready_timeout=%s" % d["dropin"].get("ready_timeout", 4.0))
        print("min_layers=%s" % d["dropin"].get("min_layers", 2))
        print("fg=%s" % p["fg"])
        if len(sys.argv) > 3 and d["dropin"].get("entrance_wordmark", True):   # wordmark PGM next to the config
            try:
                import brandart
                import numpy as np
                from PIL import Image
                S = min(panel_size())
                wm = brandart.keyframe_text(S, p)
                Image.fromarray(wm[..., 3].astype(np.uint8), "L").save(sys.argv[3])
                print("wordmark=%s" % sys.argv[3])
                print("wordmark_ref=%d" % S)
            except Exception as e:  # no Pango: the entrance just has no wordmark
                print("# no wordmark: %s" % e)
