#!/usr/bin/env python3
"""Get every Deck ready to ride: draw the icons and pointers of the Decks nobody has ridden yet.

  ready.py            do what is missing, then exit
  ready.py --check    leave the note `unready` in Fit's state when something is missing or has changed

What it draws depends on this PC (its apps, its screens) and on your choices, so it cannot come with a release. The
note is left by an install or update, a ride, a new app, another screen or a changed setting, and it starts
hyprbro-fit-ready.service (lib/fit.sh, fit_ready). That runs at idle priority and closes. The note goes away when
everything is there: a run that was cut off is picked up at the next sign-in or ride, and finished themes stay.

The Deck you are riding comes first. Then the still pointer of every Deck, their icons, and the moving pointers.
"""
import fcntl
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIT = HERE.parent
sys.path[:0] = [str(FIT / "toolkit"), str(FIT / "cursors"), str(HERE), str(FIT.parent / "longboard/lib")]
import fitapply  # noqa: E402
import fitdeck  # noqa: E402
import launchers  # noqa: E402
import looks  # noqa: E402
import make  # noqa: E402
import naming  # noqa: E402
import theme_cache  # noqa: E402
import x11  # noqa: E402

STATE = Path(naming.state_dir())
NOTE, DONE = STATE / "fit/unready", STATE / "fit/ready.json"
ICONS = Path(fitapply.data("icons"))
MOST = 12   # Decks; more than that are drawn when they are ridden


def deck_files():
    from longboard import deck
    found = deck.all_decks()
    return sorted(found, key=lambda d: d["origin"] == "user")[:MOST]


def stamp_of(folder):
    try:
        return (folder / ".hyprbro-fit-stamp").read_text().strip()
    except OSError:
        return ""


def situation():
    """Everything that decides what has to be drawn, and what is there. Cheap: it runs after every ride."""
    from longboard import env, optin
    made = theme_cache._source("cursors"), theme_cache._source("icons")
    seen = []
    for path in [env.overrides_file(), *(d["path"] for d in deck_files()), *launchers.app_dirs()]:
        try:
            seen.append([str(path), os.stat(path).st_mtime_ns])
        except OSError:
            seen.append([str(path), 0])
    sets = {stamp_of(ICONS / "HyprBro"), *(d.name for d in theme_cache.parked("icons"))}
    # HyprBro-X11 follows the pointer in use, so it is another one after every ride.
    themes = {*(stamp_of(d) for d in ICONS.glob("HyprBro-*") if d.name != "HyprBro-X11"),
              *(d.name for d in theme_cache.parked("cursors"))}
    return {"made": made, "seen": seen, "scales": naming.screen_scales(), "less_motion": optin.less_motion(),
            "icons": sorted(sets), "pointers": sorted(themes - {"", "away"})}


def check():
    try:
        done = json.loads(DONE.read_text())
    except (OSError, ValueError):
        done = {}
    now = situation()
    if done.get("full"):   # there was no room for all pointers; tidy.py moves them in and out
        now.pop("pointers")
        done.pop("pointers", None)
    done.pop("full", None)
    if json.loads(json.dumps(now)) != done:
        NOTE.parent.mkdir(parents=True, exist_ok=True)
        NOTE.touch()


def pending_pointer():
    """A pre-update worker may have published only its still frame before current moved.

    The cache can be complete (no unready note) while the desktop still
    needs to switch. An old worker may have been stopped before recording failure.
    """
    folder = NOTE.parent
    if not (STATE / "installed/fit").exists() or (STATE / "bailed").exists() or (STATE / "hold/fit").exists():
        return
    try:
        # Never step past a more recent job to replay an older one.
        job = max(folder.glob("cursor-job.*"), key=lambda p: p.stat().st_mtime_ns, default=None)
        if not job or job.is_symlink() or not job.is_file():
            return
        import tidy
        status = job.read_text().strip()
        stamp = job.stat()
        boot = tidy.boot_time()
        if status != "failed" and (status not in ("", "shown") or stamp.st_mtime >= boot):
            return  # An unfinished worker from this boot may still be drawing.
        progress = folder / "cursor-progress"
        if progress.exists() and progress.read_text().partition("\n")[0] == job.name:
            return  # Studio is tracking this failure, not an update hook.
        applied = folder / "last-apply.json"
        when = applied.stat().st_mtime_ns
        deck_file = STATE / "deck.json"
        if not status:
            # The job starts empty. Publishing Still precedes writing "shown".
            # Only bridge that gap for the original selection, before this boot.
            if not deck_file.stat().st_mtime_ns <= stamp.st_mtime_ns <= when < boot * 1e9:
                return
        elif stamp.st_mtime_ns < when:
            return
        session = folder / "session-deck.json"
        if session.exists() and session.stat().st_mtime_ns > when:
            if session.stat().st_mtime > boot:
                return  # A later session-only choice leaves the saved Deck alone.
        deck = json.loads(deck_file.read_text())
        if not isinstance(deck.get("cursor"), dict):
            return
        deck = fitdeck._merge(fitdeck.DEFAULTS, deck)
        level = (STATE / "send").read_text().strip()
        if level not in ("full-send", "chill"):
            return
        target = looks.target(deck, make.anim_for(deck, level))
        if target["foreign"] or target["anim"] == "still":
            return
        still = looks.target(deck, "still")["theme"]
        previous = json.loads(applied.read_text())
        # Send can already have refreshed X11 and the login environment
        # without touching GTK, the fragment or the failed job.
        if (previous.get("cursor") != still or previous.get("cursor_size") != fitapply.cursor_size(deck)
                or x11.in_use() not in (still, target["theme"])):
            return
        return level, target, job, still
    except (OSError, ValueError, AttributeError):
        return  # Fit was removed, or there is no intact record to recover.


def stalled_pointer(deck, selected, current):
    """Only report a prior boot's stand-in when the full animation is ready and all settings agree."""
    import tidy
    import time
    pending = pending_pointer()
    if not pending:
        return False
    level, target, job, still = pending
    if level != "full-send" or target["anim"] != "full" or selected != target["theme"] or current != still:
        return False
    try:
        # Give the sign-in service a minute to start. Never borrow its lock:
        # it would skip recovery if the doctor happened to hold it.
        boot = tidy.boot_time()
        login = (STATE / "session.log").stat().st_mtime
        if not job.stat().st_mtime < boot < login < time.time() - 60:
            return False
        folder = job.parent
        locks = [folder / "publish.lock", folder / "apply.lock", folder / "locks/ready.lock",
                 folder / "locks" / (selected + ".lock")]
        # Overlay mounts can report a different device for the same inode.
        # An ambiguous match simply suppresses the warning.
        held = Path("/proc/locks").read_text()
        if any(f":{path.stat().st_ino} " in held for path in locks if path.is_file()):
            return False
        size = str(fitapply.cursor_size(deck))
        if not naming.usable(ICONS / still) or x11.in_use() != still:
            return False
        if fitapply.gs_get("org.gnome.desktop.interface", "cursor-size") != size:
            return False
        for ver in ("gtk-3.0", "gtk-4.0"):
            ini = fitapply.cfg(ver, "settings.ini")
            if (fitapply._ini_get(ini, "Settings", "gtk-cursor-theme-name") != still or
                    fitapply._ini_get(ini, "Settings", "gtk-cursor-theme-size") != size):
                return False
        return make.fresh(ICONS, selected, deck, target["look"], "full", target["lean"],
                          target["stance"] == "goofy", target["style"])
    except (OSError, ValueError, TypeError, KeyError):
        return False


def recover_pointer():
    pending = pending_pointer()
    if not pending:
        return
    level, target, job, still = pending
    try:
        # Reuse the job as the worker's permission to publish. It rechecks the
        # current choice and the actual rendered stamp under the publish lock.
        with (job.parent / "cursor-build.log").open("a") as log:
            subprocess.run([HERE / "cursor-finish", level, target["theme"], job, "standin " + still],
                           env=dict(os.environ, HYPRBRO_DECK=str(STATE / "deck.json")), stdout=log, stderr=subprocess.STDOUT)
    except OSError:
        return


class Work:
    def __init__(self):
        import tidy   # noqa: F401 (it puts cursors/ first on the path)
        # icons/ and cursors/ both have a build.py; this process and its render workers mean the icons one
        sys.path.insert(0, str(FIT / "icons"))
        import build
        self.build, self.full = build, False
        entries = launchers.plan()
        launchers.plan = lambda st=None: entries
        self.todo, report = build.plan_apps(set(build.O.all_names()))
        self.aliases = report["aliases"]
        from longboard import deck
        self.decks = []
        for d in deck_files():
            try:
                self.decks.append(fitdeck._merge(fitdeck.DEFAULTS, deck.resolve(d["name"])))
            except Exception as error:  # noqa: BLE001 (a Deck someone is writing must not stop the others)
                print("ready: %s: %s" % (d["name"], error))

    def stamp(self, deck):
        return self.build.stamp_for(deck, self.todo, self.aliases)

    def snapshot(self, deck):
        path = theme_cache._cache("icons").parent / "ready-deck.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(deck))
        return str(path)

    def icons(self, deck):
        """Draw the icon set of a Deck into the cache."""
        stamp = self.stamp(deck)
        if stamp_of(ICONS / "HyprBro") == stamp or theme_cache.ready("icons", stamp):
            return
        with theme_cache.aside("icons", "HyprBro") as out:
            self.build.build_theme(out, self.snapshot(deck), donors=[str(ICONS / "HyprBro")])
        print("ready: icons of %s" % deck["name"])

    def riding(self):
        """The Deck on screen first: a ride that did not wait for its icons gets them here."""
        for _ in range(5):
            deck = fitdeck.load(str(STATE / "deck.json"))
            stamp = self.stamp(deck)
            if not (ICONS / "HyprBro").is_dir() or stamp_of(ICONS / "HyprBro") == stamp:
                return
            self.icons(deck)
            if self.stamp(fitdeck.load(str(STATE / "deck.json"))) != stamp:
                continue   # rode on meanwhile
            self.build.build_theme(str(ICONS / "HyprBro"), self.snapshot(deck))
            fitapply.guard_home()
            with open(fitapply.state("apply.lock"), "a") as lock:   # launchers of apps that just got their tile
                fcntl.flock(lock, fcntl.LOCK_EX)
                led = fitapply.Ledger()
                fitapply.apply_launchers(led, "HyprBro")
                led.save()
            for name in ("qt5ct", "qt6ct"):   # open Qt apps look for new icons when a file here is replaced
                folder = Path(fitapply.cfg(name))
                if (folder / (name + ".conf")).is_file():
                    tick = folder / ".hyprbro-icons"
                    tick.touch()
                    tick.unlink()
            print("ready: icons of %s, on screen" % deck["name"])

    def pointer(self, deck, variant):
        """Draw a pointer theme into the cache, unless all pointers together would take too much room."""
        t = looks.target(deck, variant)
        if self.full or t["foreign"]:
            return
        stamp = naming.stamp(make.record_of(deck, t, variant))
        if stamp_of(ICONS / t["theme"]) == stamp or theme_cache.ready("cursors", stamp):
            return
        import tidy
        folders = [d for d in ICONS.glob("HyprBro-*") if stamp_of(d)] + theme_cache.parked("cursors")
        largest = max(map(theme_cache.on_disk, folders), default=0) if t["look"] == "rainbow" else 4 << 20
        if sum(map(theme_cache.on_disk, folders)) + max(largest, 12 << 20 if t["look"] == "rainbow" else 0) > tidy.BUDGET:
            self.full = True
            return
        deck = json.loads(json.dumps(deck))
        deck["cursor"]["animation"] = variant
        subprocess.run([sys.executable, "-B", str(FIT.parent / "core/lib/run.py"), str(FIT / "cursors/make.py"), "ensure",
                        "--mode", "park", "--level", "full-send", "--deck", self.snapshot(deck), "--icons", str(ICONS)], check=True)
        print("ready: %s pointer of %s" % (variant, deck["name"]))

    def all(self):
        """-> False when Send went to Locked In: whatever has the screen now needs the PC."""
        steps = [(self.pointer, d, "still") for d in self.decks] + [(self.icons, d) for d in self.decks] + \
                [(self.pointer, d, make.anim_for(d, "full-send")) for d in self.decks]
        for do, *args in steps:
            try:
                if (STATE / "send").read_text().strip() == "locked-in":
                    return False
            except OSError:
                pass
            try:
                self.riding()
                do(*args)
            except Exception:  # noqa: BLE001 (its first ride draws it; the other Decks still get theirs)
                traceback.print_exc()
        self.riding()
        wanted = {self.stamp(d) for d in self.decks}
        theme_cache.settle("icons", lambda folder: folder.name in wanted)
        return True


def main():
    os.makedirs(NOTE.parent, exist_ok=True)
    os.environ.update(RAYON_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    with open(make.lock_file("ready"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        recover_pointer()
        while NOTE.exists():
            asked = NOTE.stat().st_mtime_ns
            work = Work()
            if not work.all():
                return 0
            DONE.with_suffix(".new").write_text(json.dumps(dict(situation(), full=work.full)))
            DONE.with_suffix(".new").replace(DONE)
            if NOTE.stat().st_mtime_ns == asked:
                NOTE.unlink()
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check()
    else:
        sys.exit(main())
