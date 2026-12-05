#!/usr/bin/env python3
"""Build the cursor themes the deck asks for (any look, either stance), quickly enough to switch at once.

  make.py ensure [--level LEVEL] [--mode sync|quick|target|ready|have] [--force] [--deck FILE] [--icons DIR]

sync   build every variant of the deck's look + stance (the one for LEVEL first). Prints `built NAME` /
       `fresh NAME` per theme, then `target NAME`.
quick  if the theme for LEVEL is up to date: `target NAME`.
       Otherwise build only the still variant (1-2 s, every shape, one frame) and print `standin NAME` +
       `later`: switch to the stand-in now and build only the selected variant in the background.
target build the selected variant.
ready  print the selected theme only if its installed stamp matches the current deck.
have   draw nothing; say what can be on screen right now: `target NAME` (up to date), else `standin NAME`
       (up-to-date still variant) or `stale NAME` (a complete theme from earlier inputs) if there is one,
       followed by `later`.

Each theme is built under its own lock ($HYPRBRO_STATE/fit/locks/NAME.lock), so a background build never
races a foreground one on the same directory, and different themes never wait for each other.
Rainbow themes go through build.py, and the other looks through
render_looks.py.
"""
import argparse
import fcntl
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import fitdeck  # noqa: E402
import looks as L  # noqa: E402
import naming  # noqa: E402

SEND_TO_ANIM = {"full-send": "full", "chill": "chill", "locked-in": "still"}
RANK = {"full": 2, "chill": 1, "still": 0}


def anim_for(deck, level):
    cur = deck.get("cursor") if isinstance(deck.get("cursor"), dict) else {}
    cap = cur.get("animation", "full")
    cap = cap if cap in RANK else "full"
    want = SEND_TO_ANIM.get(level or os.environ.get("HYPRBRO_SEND") or "full-send", "full")
    return want if RANK[want] <= RANK[cap] else cap


def state_dir():
    return os.environ.get("HYPRBRO_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"), "hyprbro")


class Lock:
    def __init__(self, name):
        d = os.path.join(state_dir(), "fit", "locks")
        os.makedirs(d, exist_ok=True)
        self.f = open(os.path.join(d, name + ".lock"), "w")

    def __enter__(self):
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _stamp(deck, look, variant, lean, goofy, style):
    if look == "rainbow":
        import build as B
        return B.stamp_for(deck, variant, B.SIZES, lean, goofy, style, naming.deck_border_fps(deck))
    import render_looks as R
    return R.stamp_for(deck, look, variant, list(L.SIZES), lean, goofy, naming.deck_border_fps(deck))


def fresh(icons, name, deck, look, variant, lean, goofy, style):
    try:
        with open(os.path.join(icons, name, ".hyprbro-fit-stamp")) as f:
            have = f.read().strip()
    except OSError:
        return False
    return have == _stamp(deck, look, variant, lean, goofy, style) and \
        os.path.isfile(os.path.join(icons, name, "cursors", "default"))


def complete(icons, name):
    """Themes are drawn aside and renamed into place, so one with its stamp is whole."""
    return all(os.path.isfile(os.path.join(icons, name, f))
               for f in (".hyprbro-fit-stamp", "manifest.hl", os.path.join("cursors", "default")))


def have(icons, deck, t, want):
    """-> the lines of `ensure --mode have`."""
    look, stance, style, lean = t["look"], t["stance"], t["style"], t["lean"]
    goofy = stance == "goofy"
    still = L.theme_name(look, stance, "still", style)
    if fresh(icons, t["theme"], deck, look, want, lean, goofy, style):
        return ["target %s" % t["theme"]]
    if want != "still" and fresh(icons, still, deck, look, "still", lean, goofy, style):
        return ["standin %s" % still, "later"]
    for name in (t["theme"], still):
        if complete(icons, name):
            return ["stale %s" % name, "later"]
    return ["later"]


def build_one(icons, name, deck_path, look, variant, lean, goofy, style, force=False):
    with Lock(name):
        if look == "rainbow":
            import build as B
            return B.build_theme(os.path.join(icons, name), name, variant, B.SIZES, deck_path, 3, force,
                                 lean=lean, goofy=goofy, style=style)
        import render_looks as R
        return R.build_look_theme(os.path.join(icons, name), name, look, variant, list(L.SIZES), deck_path, 3,
                                  force, lean=lean, goofy=goofy)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["ensure"])
    ap.add_argument("--level", default=None)
    ap.add_argument("--mode", choices=["sync", "quick", "target", "ready", "have"], default="sync")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    ap.add_argument("--icons", default=os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "icons"))
    a = ap.parse_args()
    deck = fitdeck.load(a.deck)
    anim = anim_for(deck, a.level)
    t = L.target(deck, anim)
    if t["foreign"]:
        print("target %s" % t["theme"])
        return 0
    look, stance, style, lean = t["look"], t["stance"], t["style"], t["lean"]
    goofy = stance == "goofy"
    want = anim
    if a.mode == "have":
        print("\n".join(have(a.icons, deck, t, want)))
        return 0
    if a.mode in ("quick", "ready") and not a.force:
        if fresh(a.icons, t["theme"], deck, look, want, lean, goofy, style):
            print("target %s" % t["theme"])
            return 0
        if a.mode == "ready":
            return 1

    os.makedirs(a.icons, exist_ok=True)
    # The riding deck can be replaced while workers are drawing. Every shape and the
    # stamp must use the same snapshot, including on a first build in the background.
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as snapshot:
        json.dump(deck, snapshot)
        snapshot.flush()
        if a.mode == "quick" and not a.force:
            still = L.theme_name(look, stance, "still", style)
            build_one(a.icons, still, snapshot.name, look, "still", lean, goofy, style)
            print("standin %s" % still)
            if want != "still":
                print("later")
            return 0
        order = [want]
        if a.mode == "sync":
            order += [v for v in L.ANIMS if v != want]
        for v in order:
            name = L.theme_name(look, stance, v, style)
            built = build_one(a.icons, name, snapshot.name, look, v, lean, goofy, style, a.force)
            print(("built " if built else "fresh ") + name)
    print("target %s" % t["theme"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
