#!/usr/bin/env python3
"""One Deck ride's worth of Fit in one process: icons, pointers, toolkit files, fragment (hooks/deck).

  ride.py --level LEVEL --cursors have|target|sync|none [--no-gsettings]

The separate commands (icons/build.py, cursors/make.py, toolkit/fitapply.py) do the same work, but each starts
Python, loads the same modules and reads the same launchers again. Prints NUL-ended fields for the hook:
  what make.py says about the pointer, the cursor-target line, the fragment, "kitty" when kitty's files changed.
In a session the first three come before the icons and toolkit files: a ride changes the screen when it has them.
"""
import fcntl
import json
import os
import select
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FIT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(FIT, "toolkit"), os.path.join(FIT, "cursors"), HERE]
import fitapply  # noqa: E402
import fitdeck  # noqa: E402
import launchers  # noqa: E402
import looks  # noqa: E402
import make  # noqa: E402
# icons/ and cursors/ both have a build.py; this process and its render workers mean the icons one (main imports
# it, after what a ride waits for)
sys.path.insert(0, os.path.join(FIT, "icons"))

DECK = os.environ["HYPRBRO_DECK"]


def pointers(mode, level, icons, deck):
    """Start on the pointer theme. -> a function that waits and returns make.py's lines, or None on failure."""
    if mode == "none":
        return lambda: ""
    if mode != "have":
        env = {k: v for k, v in os.environ.items() if k != "RAYON_NUM_THREADS"}   # that limit is for the icons
        p = subprocess.Popen([sys.executable, os.path.join(FIT, "cursors", "make.py"), "ensure", "--mode", mode,
                              "--level", level, "--deck", DECK, "--icons", icons], env=env, stdout=subprocess.DEVNULL)
        return lambda: "" if p.wait() == 0 else None
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            os.close(r)
            want = make.anim_for(deck, level)
            t = looks.target(deck, want)
            lines = ["target %s" % t["theme"]] if t["foreign"] else make.have(icons, deck, t, want)
            os.write(w, "\n".join(lines).encode())
            code = 0
        except Exception:  # noqa: BLE001 (the hook reports a failed pointer after the icons are in place)
            sys.excepthook(*sys.exc_info())
        finally:
            os._exit(code)
    os.close(w)

    def wait():
        with os.fdopen(r) as f:
            said = f.read()
        return said if os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0 else None
    return wait


def after_the_moment():
    """A ride hangs up on HYPRBRO_RIDE_CUE when it has changed the screen (core/lib/hooks.sh). Until then the
    processor is for that."""
    cue = os.environ.pop("HYPRBRO_RIDE_CUE", "")
    if cue.isdigit():
        line = select.poll()
        line.register(int(cue), 0)    # only "nobody reads this any more"
        line.poll(2000)
        os.close(int(cue))


def windows():
    """The classes of the open windows, in the session or in a test's compositor."""
    test = os.environ.get("HYPRBRO_HYPR_SIG")
    try:
        said = subprocess.run(["hyprctl", *(["--instance", test] if test else []), "-j", "clients"],
                              capture_output=True, text=True, timeout=2).stdout
        return {w[k] for w in json.loads(said) for k in ("class", "initialClass") if w.get(k)}
    except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired):
        return set()


def record(result):
    """last-apply.json keeps the last effective change when nothing changed this time."""
    path = fitapply.state("last-apply.json")

    def settled(d):
        return {k: v for k, v in d.items() if k not in ("changed", "gsettings")}
    try:
        with open(path) as f:
            if not result["changed"] and not result["gsettings"] and settled(json.load(f)) == settled(result):
                return
    except (OSError, ValueError, AttributeError):
        pass
    with open(path + ".new", "w") as f:
        f.write(json.dumps(result, indent=1) + "\n")
    os.replace(path + ".new", path)


def options(words):
    """-> level, cursors, gsettings. Without argparse, which a ride would wait 10 ms for."""
    level, cursors, gsettings, words = "", "", True, iter(words)
    for word in words:
        if word == "--level":
            level = next(words, "")
        elif word == "--cursors":
            cursors = next(words, "")
        elif word == "--no-gsettings":
            gsettings = False
        else:
            sys.exit(__doc__)
    if not level or cursors not in ("have", "target", "sync", "none"):
        sys.exit(__doc__)
    return level, cursors, gsettings


def main():
    level, cursors, gsettings = options(sys.argv[1:])
    deck = fitdeck.load(DECK)
    icons = fitapply.data("icons")

    def tell(said):
        sys.stdout.write("\0".join([said, fitapply.cursor_target(deck, level), fitapply.fragment(deck)]) + "\0")
        sys.stdout.flush()

    wait = pointers(cursors, level, icons, deck)
    said = None
    if cursors in ("have", "none"):
        said, wait = wait(), None
        if said is not None:
            tell(said)
        after_the_moment()
    import build
    # The icons and the launcher files ask the same question about every app. One answer serves both, unless
    # drawing icons took long enough for an app to change meanwhile.
    asked, plan = time.monotonic(), launchers.plan
    entries = plan()
    launchers.plan = lambda st=None: entries
    try:
        # In a session the ride does not wait for a set nobody drew yet; lib/ready.py follows with it.
        build.build_theme(os.path.join(icons, "HyprBro"), DECK, windows=windows if cursors == "have" else None)
    finally:
        if wait:
            said = wait()
    if said is None:
        return 1
    if time.monotonic() - asked > 2:
        launchers.plan = plan

    fitapply.guard_home()
    with open(fitapply.state("apply.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = fitapply.apply(deck, gsettings, level)
        record(result)
    if wait:
        tell(said)
    sys.stdout.write(("kitty" if any(c.startswith("kitty") for c in result["changed"]) else "") + "\0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
