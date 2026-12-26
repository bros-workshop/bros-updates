"""cube.py OUT: what a hand may and may not do to the cube, asked of a running Halfpipe with Kickflip in it.

For a private desktop only (three desktops on one display, two on another). The hand is made of numbers here, sent the
way the helper sends it. test/turns.py does the same with drawn pictures and the real helper.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import socket
import subprocess
import sys
import time


def hc(*words):
    return subprocess.run(["hyprctl", *words], capture_output=True, text=True, timeout=5).stdout.strip()


def hand(*words):  # over the socket, like the helper: hyprctl takes a minus for an option
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(f"{os.environ['XDG_RUNTIME_DIR']}/hypr/{os.environ['HYPRLAND_INSTANCE_SIGNATURE']}/.socket.sock")
        s.sendall(" ".join(["/kickflip hand", *map(str, words)]).encode())
        return s.recv(256).decode().strip()


def here():
    return json.loads(hc("-j", "activeworkspace"))["id"]


def go(desktop):
    hc("dispatch", f"hl.dsp.focus({{ workspace = {desktop} }})")
    time.sleep(.05)  # the first frame of the turn
    still()


def still(seconds=3):
    end = time.monotonic() + seconds
    while json.loads(hc("-j", "kickflip"))["spinning"] and time.monotonic() < end:
        time.sleep(.03)


def path(*stops):
    """Moves the held hand through the stops, half a face in a fifth of a second, 30 times a second."""
    at = 0.0
    for stop in stops:
        steps = max(1, round(abs(stop - at) * 12))
        for i in range(1, steps + 1):
            said = hand("move", time.monotonic(), f"{at + (stop - at) * i / steps:.4f}")
            if said != "ok":
                return said
            time.sleep(1 / 30)
        at = stop
    return "ok"


def rest():  # a hand that stops before it lets go
    for _ in range(5):
        time.sleep(1 / 30)


def ride(start, *stops, end="drop"):
    go(start)
    said = hand("pick", time.monotonic())
    if said != "ok":
        return said
    path(*stops)
    last = stops[-1]
    for _ in range(4):
        hand("move", time.monotonic(), last)
        time.sleep(1 / 30)
    if end:
        hand(end, time.monotonic(), last)
    else:
        time.sleep(.9)
    still()
    return here()


def quick(start, faces):
    go(start)
    now = time.monotonic()
    hand("pick", now - .04)
    hand("drop", now, faces)
    still()
    return here()


def main():
    wrong = 0

    def check(what, got, wanted):
        nonlocal wrong
        good = got == wanted if not callable(wanted) else wanted(got)
        wrong += not good
        print("ok   " if good else "WRONG", what, "" if good else f": {got!r}", flush=True)

    check("to the right brings the desktop on the left", ride(2, 1.0), 1)
    check("to the left brings the desktop on the right", ride(2, -1.0), 3)
    check("most of the way counts", ride(2, 0.7), 1)
    check("less than half goes back", ride(2, 0.35), 2)
    check("out and back again is never mind", ride(2, 0.9, 0.05), 2)
    check("one side at a time, however far the hand goes", ride(3, 2.6), 2)
    check("a swipe that is over within two pictures", quick(2, -1.1), 3)
    check("a lost hand puts it back", ride(2, 0.9, end="cancel"), 2)
    check("a helper that falls silent puts it back", ride(2, 0.9, end=None), 2)
    check("nothing on the left of the first desktop", ride(1, 1.2), 1)
    check("after the last desktop comes what the touchpad gives", ride(3, -0.3), 3)

    for end, faces, there in (("drop", -0.3, 3), ("cancel", 0.9, 3), ("drop", 1.0, 2)):  # right after a key, while the cube still turns
        go(1)
        hc("dispatch", "hl.dsp.focus({ workspace = 3 })")
        hand("pick", time.monotonic())
        path(faces)
        rest()
        hand(end, time.monotonic(), faces)
        still()
        check(f"caught on the way to 3, {faces} and {end}", here(), there)

    go(2)
    hand("pick", time.monotonic())
    path(0.4)
    hc("dispatch", "hl.dsp.focus({ workspace = 3 })")
    time.sleep(.1)
    check("a key takes the cube over", hand("move", time.monotonic(), 0.5), lambda said: said.startswith("no"))
    still()
    check("and wins", here(), 3)
    check("letting go of nothing", hand("drop", time.monotonic(), 1), lambda said: said.startswith("no"))
    check("a second hand", (go(2), hand("pick", time.monotonic()), hand("pick", time.monotonic()), hand("cancel"))[2], lambda said: said.startswith("no"))
    still()
    check("nonsense", (hand("pick", time.monotonic()), hand("move", time.monotonic(), "nan"), hand("wave"), hand("cancel"))[1:3], lambda said: all(s.startswith("no") for s in said))
    still()

    hc("dispatch", 'hl.dsp.focus({ monitor = "BED-2" })')
    other = {m["name"]: m["activeWorkspace"]["id"] for m in json.loads(hc("-j", "monitors"))}
    check("the display in use turns", ride(5, -1.0), 6)
    now = {m["name"]: m["activeWorkspace"]["id"] for m in json.loads(hc("-j", "monitors"))}
    check("and the other one stays", now["BED-1"], other["BED-1"])
    hc("dispatch", 'hl.dsp.focus({ monitor = "BED-1" })')

    hc("eval", "hl.config({ plugin = { kickflip = { enabled = false } } })")
    check("no cube, no turn", (go(2), hand("pick", time.monotonic()))[1], lambda said: said.startswith("no"))
    hc("eval", "hl.config({ plugin = { kickflip = { enabled = true } } })")
    for line in hc("kickflip").splitlines():
        if line.startswith(("transitions", "swipe ")):
            print("     ", line)
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
