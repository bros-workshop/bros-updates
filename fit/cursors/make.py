#!/usr/bin/env python3
"""Build the cursor themes the deck asks for (any look, either stance), quickly enough to switch at once.

  make.py ensure [--level LEVEL] [--mode sync|quick|target|ready|have|park] [--force] [--deck FILE] [--icons DIR]

sync   build every variant of the deck's look + stance (the one for LEVEL first). Prints `built NAME` /
       `fresh NAME` per theme, then `target NAME`.
quick  if the theme for LEVEL is up to date: `target NAME`.
       Otherwise build only the still variant (1-2 s, every shape, one frame) and print `standin NAME` +
       `later`: switch to the stand-in now and build only the selected variant in the background.
       When only moving frames for another screen are missing, the pointer on screen stays: just `later`.
target build the selected variant.
ready  print the selected theme only if its installed stamp matches the current deck.
have   restore a cached theme without waiting for a renderer. Print `target NAME` if ready, else `standin NAME`
       (up-to-date still variant) or `stale NAME` (a complete theme from earlier inputs that has every size the
       screens need now) if there is one, followed by `later`.
park   draw the selected variant into the cache, for a Deck nobody is riding (lib/ready.py). A theme of the same name
       may be in use in other colors, so nothing installed is touched.

Each theme is built under its own lock ($HYPRBRO_STATE/fit/locks/NAME.lock), so a background build never
races a foreground one on the same directory, and different themes never wait for each other.
Rainbow themes go through build.py, and the other looks through
render_looks.py.
"""
import fcntl
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import fitdeck  # noqa: E402
import looks as L  # noqa: E402
import naming  # noqa: E402
import theme_cache  # noqa: E402

SEND_TO_ANIM = {"full-send": "full", "chill": "chill", "locked-in": "still"}
RANK = {"full": 2, "chill": 1, "still": 0}


def anim_for(deck, level):
    cur = deck.get("cursor") if isinstance(deck.get("cursor"), dict) else {}
    cap = cur.get("animation", "full")
    cap = cap if cap in RANK else "full"
    want = SEND_TO_ANIM.get(level or os.environ.get("HYPRBRO_SEND") or "full-send", "full")
    return want if RANK[want] <= RANK[cap] else cap


def lock_file(name):
    d = os.path.join(naming.state_dir(), "fit", "locks")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, name + ".lock")


class Lock:
    def __init__(self, name, wait=True):
        self.wait = wait
        self.f = open(lock_file(name), "w")

    def __enter__(self):
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except OSError:
            self.f.close()
            raise
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _record(deck, look, variant, lean, goofy, style):
    return naming.record_for(deck, look, variant, naming.sizes(deck), lean, goofy, style, naming.deck_border_fps(deck))


def record_of(deck, t, variant):
    """The record of the theme looks.target() names."""
    return _record(deck, t["look"], variant, t["lean"], t["stance"] == "goofy", t["style"])


def fresh(icons, name, deck, look, variant, lean, goofy, style):
    folder = os.path.join(icons, name)
    try:
        with open(os.path.join(folder, ".hyprbro-fit-stamp")) as f:
            have = f.read().strip()
    except OSError:
        return False
    return have == naming.stamp(_record(deck, look, variant, lean, goofy, style)) and naming.usable(folder)


def complete(icons, name):
    """Themes are drawn aside and renamed into place, so one with its stamp is whole."""
    folder = os.path.join(icons, name)
    return os.path.isfile(os.path.join(folder, ".hyprbro-fit-stamp")) and naming.usable(folder)


def reuse(icons, deck, t, variant, wait=False):
    name = L.target(deck, variant)["theme"]
    args = deck, t["look"], variant, t["lean"], t["stance"] == "goofy", t["style"]
    try:
        with Lock(name, wait=wait):
            if fresh(icons, name, *args):
                return True
            return theme_cache.restore(os.path.join(icons, name), naming.stamp(_record(*args)), "cursors")
    except BlockingIOError:
        # A worker is still drawing. Keep the foreground command responsive.
        return False


def cover(icons, deck, t, variant):
    """True when the installed theme is the wanted one but for the moving frames of another screen. A parked one
    is brought back for that."""
    folder, want = os.path.join(icons, t["theme"]), record_of(deck, t, variant)
    if naming.usable(folder) and naming.covers(folder, want):
        return True
    try:
        with Lock(t["theme"], wait=False):
            return any(naming.covers(d, want) and theme_cache.restore(folder, d.name, "cursors")
                       for d in theme_cache.parked("cursors"))
    except BlockingIOError:
        return False


def have(icons, deck, t, want, *, allow_stale=True):
    """-> the lines of `ensure --mode have`."""
    still = L.target(deck, "still")["theme"]
    if reuse(icons, deck, t, want):
        return ["target %s" % t["theme"]]
    if cover(icons, deck, t, want):
        return ["stale %s" % t["theme"], "later"]
    if want != "still" and reuse(icons, deck, t, "still"):
        return ["standin %s" % still, "later"]
    if not allow_stale:  # A Deck ride must not switch to an unrelated palette under the same name.
        return ["later"]
    for name in (t["theme"], still):
        if complete(icons, name) and naming.fits(os.path.join(icons, name), naming.sizes(deck)):
            return ["stale %s" % name, "later"]
    return ["later"]


def draw(out, name, deck_path, look, variant, lean, goofy, style, force=False):
    # A damaged installation may still carry the right stamp. The builder trusts it unless forced.
    if os.path.isfile(os.path.join(out, ".hyprbro-fit-stamp")) and not naming.usable(out):
        force = True
    sizes = naming.sizes(fitdeck.load(deck_path))
    if look == "rainbow":
        import build as B
        return B.build_theme(out, name, variant, sizes, deck_path, 3, force, lean=lean, goofy=goofy, style=style)
    import render_looks as R
    return R.build_look_theme(out, name, look, variant, sizes, deck_path, 3, force, lean=lean, goofy=goofy)


def build_one(icons, name, deck_path, look, variant, lean, goofy, style, force=False):
    with Lock(name):
        return draw(os.path.join(icons, name), name, deck_path, look, variant, lean, goofy, style, force)


def main():
    import argparse
    import tempfile
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["ensure"])
    ap.add_argument("--level", default=None)
    ap.add_argument("--mode", choices=["sync", "quick", "target", "ready", "have", "park"], default="sync")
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
        # A returning animation can go straight on screen without first
        # rendering a still stand-in.
        if reuse(a.icons, deck, t, want, wait=True):
            print("target %s" % t["theme"])
            return 0

    os.makedirs(a.icons, exist_ok=True)
    # The riding deck can be replaced while workers are drawing. Every shape and the
    # stamp must use the same snapshot, including on a first build in the background.
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as snapshot:
        json.dump(deck, snapshot)
        snapshot.flush()
        if a.mode == "park":
            with theme_cache.aside("cursors", t["theme"]) as out:
                draw(out, t["theme"], snapshot.name, look, want, lean, goofy, style)
            return 0
        if a.mode == "quick" and not a.force:
            if cover(a.icons, deck, t, want):
                print("later")
                return 0
            still = L.target(deck, "still")["theme"]
            build_one(a.icons, still, snapshot.name, look, "still", lean, goofy, style)
            print("standin %s" % still)
            if want != "still":
                print("later")
            return 0
        order = [want]
        if a.mode == "sync":
            order += [v for v in L.ANIMS if v != want]
        drawing = False
        for v in order:
            name = L.target(deck, v)["theme"]
            if not a.force and reuse(a.icons, deck, t, v, wait=True):
                print("fresh " + name)
                continue
            if a.mode == "sync" and not drawing:
                os.nice(10)
                drawing = True
            built = build_one(a.icons, name, snapshot.name, look, v, lean, goofy, style, a.force)
            print(("built " if built else "fresh ") + name)
    print("target %s" % t["theme"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
