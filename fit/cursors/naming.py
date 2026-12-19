"""Cursor theme naming and deck options (no heavy imports: used by the fast hook paths)."""
import os
import sys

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
GENERATOR_VERSION = "4"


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
