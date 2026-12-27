#!/usr/bin/env python3
"""Keep the drawn pointers small: at most BUDGET for all of them.

  tidy.py ICONS_DIR [--all] [--check]

Runs after a Deck ride has painted, after a pointer was drawn or picked, and on install. It
  1. gives X11 apps the pointer in use (x11.py),
  2. removes pointers of an earlier release, and parks (lib/theme_cache.py) those no Deck uses with your choices,
  3. until everything fits, drops the pointers no Deck uses, then those of other Decks, the longest unused first.
     A dropped pointer is drawn again when it is needed.
It looks only at the names Fit can generate, one exact folder each, and only at folders with Fit's stamp. The
pointer in use, its still variant and the one the files name for full motion always stay.
--all checks everything even if nothing was drawn or parked since the last time.
"""
import fcntl
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "lib"), os.path.join(ROOT, "longboard", "lib")]
import fitdeck  # noqa: E402
import looks as L  # noqa: E402
import make  # noqa: E402
import naming  # noqa: E402
import theme_cache  # noqa: E402
import x11  # noqa: E402

BUDGET = 94 * 1024**2   # just under 100 MB as people count them, with room for what du rounds up
STAMP = ".hyprbro-fit-stamp"


def generated():
    """Every theme name Fit can produce."""
    return [L.theme_name(look, stance, anim, style) + hand
            for look in L.ORDER for style in (naming.STYLES if look == "rainbow" else ("sharp",))
            for stance in naming.STANCES for anim in L.ANIMS for hand in ("", "-Hand")]


def riding():
    """The Decks whose pointer may be on screen: the saved ride and a change for this session only."""
    state = Path(naming.state_dir())
    found = []
    for path in (state / "deck.json", state / "fit" / "session-deck.json"):
        try:
            if path.stem == "deck" or path.stat().st_mtime > boot_time():
                found.append(fitdeck.load(str(path)))
        except OSError:
            pass
    return found


def boot_time():
    return time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)


def in_use():
    names = set()
    try:
        level = (Path(naming.state_dir()) / "send").read_text().strip()
    except OSError:
        level = "full-send"
    for deck in riding():
        names |= {L.target(deck, anim)["theme"]
                  for anim in (make.anim_for(deck, level), make.anim_for(deck, "full-send"), "still")}
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    for path in (config / "uwsm/env.d/50-hyprbro-fit", config / "hypr/hyprbro/30-fit.lua",
                 Path.home() / ".icons/default/index.theme"):
        try:
            names.update(re.findall(r"HyprBro-[A-Za-z-]+", path.read_text()))
        except OSError:
            pass
    return names


def wanted():
    """-> {theme name: {stamp: record}} for every Deck with the saved choices on top."""
    decks = riding()
    try:
        from longboard import deck as longboard
        decks += [longboard.resolve(d["name"]) for d in longboard.all_decks()]
    except Exception:  # noqa: BLE001 (a Deck someone is writing must not cost anyone a pointer)
        return None
    out = {}
    for deck in decks:
        for anim in L.ANIMS:
            t = L.target(deck, anim)
            if not t["foreign"]:
                record = make.record_of(deck, t, anim)
                out.setdefault(t["theme"], {})[naming.stamp(record)] = record
    return out


def take_away(folder):
    """Park one theme, or remove it when it was drawn by an earlier release. X11 apps that are already open still ask
    for it by name, so a one-line theme that leads to the pointer in use stays behind until the next start."""
    with make.Lock(folder.name):
        if folder.name in in_use():
            return
        old = Path(str(folder) + ".hyprbro-old")
        if old.exists():
            shutil.rmtree(old)
        folder.rename(old)
        folder.mkdir()
        (folder / "index.theme").write_text("[Icon Theme]\nName=%s\nHidden=true\nInherits=%s\n" % (folder.name, naming.X11_THEME))
        (folder / STAMP).write_text("away\n")
        if cache := theme_cache._cache("cursors"):
            theme_cache._park(cache, old, "cursors")
        if old.exists():
            shutil.rmtree(old)


def main(argv):
    icons, everything = Path(argv[0]), "--all" in argv
    with make.Lock(naming.X11_THEME):
        x11.sync(icons)
    theme_cache.settle("icons")
    note = Path(naming.state_dir()) / "fit" / "pointers.json"

    def present():
        """-> {folder: stamp} of the installed themes that are Fit's."""
        found = {}
        for name in generated():
            folder = icons / name
            try:
                if not folder.is_symlink():
                    found[folder] = (folder / STAMP).read_text().strip()
            except OSError:
                pass
        return found

    def inventory():
        return {"installed": {f.name: s for f, s in sorted(present().items())},
                "parked": sorted(d.name for d in theme_cache.parked("cursors")), "source": theme_cache._source("cursors")}

    with open(make.lock_file("tidy"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        if not everything and naming._read_json(note) == inventory():
            return 0
        theme_cache.settle("cursors", lambda folder: True)   # those parked by an earlier release go
        stamps = wanted()

        def of_use(folder, stamp, wants):
            """A pointer a Deck uses, or the one it will show until frames for another screen have been added."""
            drawn = {*present().values(), *(d.name for d in theme_cache.parked("cursors"))}
            return stamp in wants or any(s not in drawn and naming.covers(folder, r) for s, r in wants.items())
        for folder, stamp in present().items():
            if stamp == "away":
                if folder.stat().st_mtime < boot_time():
                    shutil.rmtree(folder)
            elif stamps is not None and not of_use(folder, stamp, stamps.get(folder.name, {})):
                take_away(folder)
        every = {stamp: record for some in (stamps or {}).values() for stamp, record in some.items()}
        while True:
            here = {f: s for f, s in present().items() if s != "away"}
            parked = theme_cache.parked("cursors")
            if sum(map(theme_cache.on_disk, [*here, *parked, icons / naming.X11_THEME])) <= BUDGET:
                break
            unused = [d for d in parked if not of_use(d, d.name, every)]
            spare = [f for f in here if f.name not in in_use()]
            if not parked and not spare:
                break
            drop = min(unused or [*parked, *spare], key=lambda d: d.stat().st_mtime)
            if drop in here:
                take_away(drop)
            gone = here.get(drop, drop.name)
            theme_cache.settle("cursors", lambda d: d.name != gone)
        with open(str(note) + ".new", "w") as f:
            json.dump(inventory(), f)
        os.replace(str(note) + ".new", note)
    return 0


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except OSError as error:   # a full disk; whole themes stay usable as they are
        print("fit: tidying the pointers:", error)
    if "--check" in sys.argv:
        # Check other Decks in the same idle process, sharing imports and source hashes.
        import ready
        try:
            ready.check()
        except OSError as error:
            print("fit: checking the other Decks:", error, file=sys.stderr)
