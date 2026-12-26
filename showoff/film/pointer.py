"""The show's pointer: where the scripted cursor is at each film second, per deck.

The owner's rule: the pointer never roams for the sake of roaming. It rests unless it has a reason to move, and
each deck's effect is shown one deliberate way: through a window where the effect works on what is under it (Zalgo's
stale smear), or curling in on itself in one place (a circle in one area for Plasma), or
simply at rest where the effect lives in stillness (Dry Ice pooling, ADHD's sun setting, Hackerman's drizzle).

A script is a list of steps on the deck shot's own clock (seconds from the shot's start), in logical px on the
1280x720 stage. Steps: ("rest", until) holds; ("to", until, x, y) glides with an eased move, arriving at `until`;
("circle", until, cx, cy, r, turns) circles one place. Pure functions of time: every run draws the same path.
"""
import math

W, H = 1280, 720
PLASMA_START = (640, 625)  # bottom of the opening circle
HOME = (760.0, 618.0)            # the open strip under the windows: where the pointer waits


def _smooth(u: float) -> float:
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


def run(script: list[tuple], u: float, start: tuple[float, float] = HOME) -> tuple[float, float]:
    x, y = start
    t0 = 0.0
    for step in script:
        kind, t1 = step[0], step[1]
        if kind == "to":
            nx, ny = step[2], step[3]
            if u < t1:
                k = _smooth((u - t0) / max(t1 - t0, 1e-6)) if u > t0 else 0.0
                return x + (nx - x) * k, y + (ny - y) * k
            x, y = nx, ny
        elif kind == "circle":
            cx, cy, r, turns = step[2:6]
            a0 = math.atan2(y - cy, x - cx)
            if u < t1:
                k = _smooth((u - t0) / max(t1 - t0, 1e-6)) if u > t0 else 0.0
                a = a0 + 2 * math.pi * turns * k
                return cx + r * math.cos(a), cy + r * math.sin(a)
            a = a0 + 2 * math.pi * turns
            x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        elif u < t1:                                 # rest
            return x, y
        t0 = t1
    return x, y


# One script per deck, per desk shot of that deck in show order (the roulette and anything unlisted: REST).
# Window geometry (show.py): player x 64..504, terminal x 524..1216, both y 76..516; the bar is the top 36 px.
SCRIPTS = {
    "golden-era": [
        [("rest", 0.8), ("circle", 3.4, 760, 560, 58, 1.5), ("rest", 99)],        # Plasma curls in on itself, once
        [("rest", 3.3), ("to", 4.1, 640, 500), ("circle", 6.6, 640, 380, 120, 1.5), ("rest", 99)],   # the cube turns; on its bare face, one wide curl
        [("rest", 1.2), ("to", 2.6, 1258, 18), ("rest", 99)],                    # the outro: up to the power button
    ],
    "hellfire": [
        # Stay below the last prompt, then climb the empty right margin
        # to light the corner. Return the same way before the portal opens.
        [("to", 1.4, 880, 584), ("rest", 5.0),
         ("to", 6.6, 1060, 536), ("rest", 9.6),
         ("to", 10.4, 1196, 528), ("to", 11.5, 1196, 94), ("rest", 12.6),
         ("to", 13.4, 1196, 528), ("to", 14.8, 760, 618), ("rest", 99)],
    ],
    "hackerman": [
        # its rain is subtle against this deck's wallpaper (the owner: "it's a subtle effect"), so the eye goes to the
        # terminal instead: the pointer comes to rest beside the line that is about to be typed
        [("rest", 1.0), ("to", 2.4, 1150, 470), ("rest", 99)],
    ],
    "hyperborea": [
        [("rest", 0.6), ("to", 2.0, 520, 610), ("rest", 5.0), ("to", 6.6, 900, 610), ("rest", 99)],   # fog pools where it rests
    ],
    "vaporwave": [
        # (the shot before, the unlock, ends with the first dart: the pointer is at 1040, 600.) A second dart, the sun
        # sets; then (a virtual hand, show.py: the dragwin cue 5.0 s in) it takes the terminal by its top edge and throws
        # it about, and the pointer is left where the window was let go
        [("rest", 1.6), ("to", 2.2, 420, 610), ("rest", 6.4), ("to", 6.45, 870, 96), ("rest", 7.6), ("to", 8.6, 760, 618),
         ("rest", 99)],
        [("rest", 99)],
    ],
    "zalgo": [
        [("to", 0.5, 700, 300), ("rest", 2.2), ("to", 2.5, 1130, 430), ("rest", 5.2),                 # land (it breaks), a fast swipe (it smears)
         ("to", 5.5, 620, 240), ("rest", 99)],
    ],
}
ROULETTE = [("circle", 600.0, 1050, 541, 52, 150.0)]     # one slow curl in one place, carried through every deck


def pointer(deck: str, shot: int, u: float, roulette_t: float | None = None,
            start: tuple[float, float] | None = None) -> tuple[float, float]:
    """The pointer on `deck` during its `shot`-th desk shot, `u` seconds in. roulette_t: seconds into the roulette.
    start: where the shot finds the pointer, when that is not its waiting place."""
    if roulette_t is not None:
        x, y = run(ROULETTE, roulette_t, (1102.0, 541.0))
        if roulette_t > 6:
            x -= min(1, roulette_t - 6)*350
    else:
        scripts = SCRIPTS.get(deck, [])
        x, y = run(scripts[shot] if shot < len(scripts) else [("rest", 99)], max(u, 0.0), start or HOME)
    return min(max(x, 6.0), W - 6.0), min(max(y, 6.0), H - 6.0)
