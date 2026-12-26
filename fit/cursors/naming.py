"""Cursor theme naming and deck options (no heavy imports: used by the fast hook paths)."""
from collections import namedtuple
import hashlib
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shapes as S  # noqa: E402  (pure python, no cairo)

# Each animation frame of the cursor under the pointer is one compositor frame on that monitor. To avoid a
# second frame stream next to hypr-pacer's rotating border, cursor frames are timed ON the border's ticks
# (docs/perf/fit.md): full = one frame per border tick (67 ms at the deck's 15 fps, 24 frames = 1.6 s loop),
# chill = every 2nd of those frames (133 ms, 12 frames, same spin speed; within the pacer's lock window for its
# chill rate of ceil(fps/2)), still = 1 frame. See timing().
VARIANTS = {
    "full": {"suffix": ""},
    "chill": {"suffix": "-Chill"},
    "still": {"suffix": "-Still"},
}
LOOP_S = 1.6
MAX_FRAMES = 24


def timing(variant, border_fps=15):
    """-> (frames, delay_ms) for a variant, locked to the pacer border rate (deck window.border_fps)."""
    try:
        fps = max(2, min(60, int(border_fps or 15)))
    except (TypeError, ValueError):
        fps = 15
    delay = int(round(1000.0 / fps))
    frames = max(8, min(MAX_FRAMES, int(round(LOOP_S * 1000.0 / delay))))
    if variant == "full":
        return frames, delay
    if variant == "chill":
        return max(4, frames // 2), int(round(2000.0 / fps))
    return 1, 0


def deck_border_fps(deck):
    w = deck.get("window") if isinstance(deck.get("window"), dict) else {}
    try:
        return int(w.get("border_fps", 15))
    except (TypeError, ValueError):
        return 15


STANCES = {"regular": "", "goofy": "-Goofy"}
STYLES = {"sharp": "", "soft": "-Soft"}     # sharp = house style since round 2; soft = the round-1 set
GENERATOR_VERSION = "6"
X11_THEME = "HyprBro-X11"   # the pointer in use for apps that read XCursor files themselves (x11.py)


def theme_name(base, stance="regular", variant="full", style="sharp"):
    """HyprBro-Rainbow, HyprBro-Rainbow-Chill, HyprBro-Rainbow-Soft-Goofy-Still, ..."""
    return base + STYLES.get(style, "") + STANCES.get(stance, "") + VARIANTS[variant]["suffix"]


def hand_pointer(deck):
    cur = deck.get("cursor")
    return isinstance(cur, dict) and cur.get("pointer") == "hand"


def deck_cursor_opts(deck):
    """-> (stance, lean, style). cursor.style = sharp | soft; a cursor.theme of HyprBro-Rainbow-Soft also
    selects soft."""
    cur = deck.get("cursor", {}) if isinstance(deck.get("cursor"), dict) else {}
    stance = cur.get("stance", "regular")
    stance = stance if stance in STANCES else "regular"
    try:
        lean = float(cur.get("lean", S.DEFAULT_LEAN))
    except (TypeError, ValueError):
        lean = S.DEFAULT_LEAN
    style = cur.get("style") or ("soft" if str(cur.get("theme", "")).startswith("HyprBro-Rainbow-Soft") else "sharp")
    style = style if style in STYLES else "sharp"
    return stance, max(0.0, min(50.0, lean)), style


# ---------------------------------------------------------------------------------------- sizes
EVDI_PLANE = 64   # evdi (DisplayLink) reports the DRM default cursor plane, 64x64 (docs/perf/fit.md); i915 is 256
SCREEN_DAYS = 30  # a screen not seen for this long no longer counts


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def rig():
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    found = _read_json(os.environ.get("HYPRBRO_RIG") or os.path.join(config, "hyprbro", "rig.json"))
    return found if isinstance(found, dict) else {}


def cursor_size_policy(deck):
    """-> (size, note). One cursor size serves every monitor (scaled per monitor). On a rig with DisplayLink
    (1x outputs, 64x64 hardware cursor plane) a size above 64 would push the cursor to software rendering
    there, so it is capped at 64 unless the deck says cursor.displaylink_cap = false."""
    cur = deck.get("cursor") if isinstance(deck.get("cursor"), dict) else {}
    try:
        size = max(16, min(128, int(cur.get("size", 48))))
    except (TypeError, ValueError):
        size = 48
    if size > EVDI_PLANE and cur.get("displaylink_cap", True) is not False \
            and (rig().get("caps") or {}).get("displaylink"):
        return EVDI_PLANE, "cursor %d capped to %d for the DisplayLink hardware cursor plane" % (size, EVDI_PLANE)
    return size, ""


def state_dir():
    return os.environ.get("HYPRBRO_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"), "hyprbro")


def snap_scale(value):
    """Hyprland's scales are whole 120ths; hyprctl rounds them to two decimals."""
    return round(float(value) * 120) / 120


def screens_file():
    return os.path.join(state_dir(), "fit", "screens.json")


def screen_scales():
    """The scales to draw for: every screen of the last month (note_screens), else what the rig says, else 1."""
    seen = _read_json(screens_file())
    now = time.time()
    try:
        scales = {snap_scale(k) for k, at in seen.items() if now - at < SCREEN_DAYS * 86400}
        if not scales:
            scales = {snap_scale(m["scale"]) for m in rig().get("monitors") or [] if m.get("scale")}
    except (AttributeError, TypeError, ValueError):
        scales = set()
    return sorted(s for s in scales if 0.25 <= s <= 8) or [1.0]


def note_screens(scales):
    """Remember the scales connected now, so a screen that comes back later finds its pointer drawn."""
    now, path = int(time.time()), screens_file()
    seen = _read_json(path)
    seen = {k: at for k, at in seen.items() if isinstance(at, int) and now - at < SCREEN_DAYS * 86400} \
        if isinstance(seen, dict) else {}
    seen.update({"%.4f" % snap_scale(s): now for s in scales})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        json.dump(seen, f)
    os.replace(path + ".new", path)


Sizes = namedtuple("Sizes", "size moving first")


def sizes_for(size, scales):
    """What a theme holds. moving: every frame, for Hyprland (size x each screen's scale, rounded as it rounds) and
    for X11 apps, which ask for the plain size. first: only the first frame, so a screen at 1x, 1.5x or 2x that is
    plugged in shows a sharp pointer of the right size at once, while the worker draws the moving one."""
    moving = {size} | {int(math.floor(size * s + 0.5)) for s in scales}
    common = {int(size * 1.5 + 0.5), size * 2} | {size * math.ceil(s) for s in scales}
    return Sizes(size, sorted(moving), sorted(common - moving))


def sizes(deck):
    return sizes_for(cursor_size_policy(deck)[0], screen_scales())


# Inputs used by both the quick cache lookup and the full renderers. Checking
# a stamp never needs to import NumPy or generate the palette lookup tables.
def art(deck, look, lean, goofy, style, border_fps):
    """Everything that decides a frame's pixels except its size and moment. Themes with the same art share frames."""
    pal = deck["palette"]
    sources = ["shapes.py", "shapes_sharp.py", "naming.py", "build.py", "../lib/fitdeck.py"]
    if look == "rainbow":
        colors = [pal["rainbow"], pal["bg"], pal["fg"]]
    else:
        sources.extend(["looks.py", "render_looks.py"])
        colors = [] if look == "crosstalk" else [pal["bg"]]
        if look == "deck":
            colors.extend([pal["accent"], pal["accent2"]])
        elif look == "twotone":
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
            import fitdeck
            colors.extend(fitdeck.pointer_colors(deck))
    h = hashlib.sha1()
    for name in sources:
        with open(os.path.join(os.path.dirname(__file__), name), "rb") as f:
            h.update(f.read())
    h.update(json.dumps([look, colors, round(lean, 2), bool(goofy), style, border_fps]).encode())
    return h.hexdigest()[:16]


def record_for(deck, look, variant, sizes, lean, goofy, style, border_fps):
    """What .hyprbro-fit-theme says about a theme."""
    return {"art": art(deck, look, lean, goofy, style, border_fps), "variant": variant, "hand": hand_pointer(deck),
            **sizes._asdict()}


def stamp(record):
    return hashlib.sha1(json.dumps(record, sort_keys=True).encode()).hexdigest()[:16]


def read_record(theme_dir):
    """-> the record of a theme on disk, {} for one an earlier release drew."""
    found = _read_json(os.path.join(theme_dir, ".hyprbro-fit-theme"))
    return found if isinstance(found, dict) and {"art", "variant", "hand", *Sizes._fields} <= set(found) else {}


def usable(theme_dir):
    """True when a folder holds a whole pointer theme that Hyprland can show."""
    return all(os.path.isfile(os.path.join(theme_dir, f)) for f in ("manifest.hl", "hyprcursors/default.hlc"))


def covers(theme_dir, record):
    """True when a theme has the same frames as `record` asks for and at least the first one at every size."""
    have = read_record(theme_dir)
    return bool(have) and all(have[k] == record[k] for k in ("art", "variant", "hand")) and \
        fits(theme_dir, Sizes(*(record[k] for k in Sizes._fields)))


def fits(theme_dir, want):
    """True when a theme has every size in `want`, moving or not: it can be shown without being resampled."""
    have = read_record(theme_dir)
    if not have:   # an earlier release drew the same sizes on every PC
        return usable(theme_dir) and set(want.moving) <= {24, 32, 48, 64, 72, 96, 128}
    return set(want.moving + want.first) <= set(have["moving"] + have["first"])
