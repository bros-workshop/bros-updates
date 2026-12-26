"""The real helper on a pretend desktop: when the camera goes on, and everything that must turn it off.

HIGHFIVE_TOOLS holds highfive and play-clip, HIGHFIVE_MODELS the two networks. The cases do not share anything and run
side by side.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pretend_desktop import Desktop, wait  # noqa: E402

TOOLS, MODELS = os.environ["HIGHFIVE_TOOLS"], os.environ["HIGHFIVE_MODELS"]


def need(good, what):
    if not good:
        raise AssertionError(what)


def running(d, what="stop", clip="empty", *more):
    """The helper with the camera on."""
    camera = d.camera(clip)
    need(camera.said("drawn", 40), "the clip was drawn")
    hands = d.hands(what, *more)
    on = hands.said("on")
    need(on, f"it turned the camera on: {hands.lines}")
    need(camera.said("on"), "the camera saw it")
    return camera, hands


def off(d, camera, hands, why, within, act):
    began = time.monotonic()
    act()
    last = hands.ended()[1]
    need(last == "off " + why, f"wanted {why!r}, got {last!r}")
    dark = camera.said("off")
    need(dark and dark[0] - began < within, f"dark after {dark and dark[0] - began:.2f} s")
    need(wait(lambda: not (d.runtime / "bro-hands-request").exists(), 1), "the sign went too")
    return f"{(dark[0] - began) * 1000:.0f} ms"


def palm_stops_him(d):
    camera, hands = running(d, clip="palm")
    need(d.drawn and d.drawn[0] < camera.said("on")[0], "the sign was drawn before the camera went on")
    stop = hands.said("stop")
    need(stop, "an open palm says stop")
    need(hands.ended()[1] == "off Done." and camera.said("off"), "and the camera goes off")
    shown = camera.said("on")[0] + 21 / 30  # the palm is in the picture from here
    return f"{(stop[0] - shown) * 1000:.0f} ms from palm to stop"


def he_finished(d):
    camera, hands = running(d)
    return off(d, camera, hands, "Done.", .3, hands.child.stdin.close)


def ordered_to_end(d):
    camera, hands = running(d)
    return off(d, camera, hands, "Stopped.", .3, hands.child.terminate)


def one_press(d):
    camera, hands = running(d)
    return off(d, camera, hands, "You turned it off.", .3, lambda: (d.runtime / "bro-hands-off").write_text("1"))


def locked(d):
    camera, hands = running(d)
    return off(d, camera, hands, "The screen is locked.", .3, d.lock)


def asleep(d):
    camera, hands = running(d)
    return off(d, camera, hands, "The PC is going to sleep.", .3, d.sleep)


def other_person(d):
    camera, hands = running(d)
    return off(d, camera, hands, "Somebody else is using this PC.", .3, d.switch_user)


def other_app(d):
    camera, hands = running(d)
    return off(d, camera, hands, "Another app wants the camera.", .3, lambda: os.close(os.open(d.pipe(), os.O_RDONLY | os.O_NONBLOCK)))


def bail(d):
    camera, hands = running(d)
    return off(d, camera, hands, "BrOS is bailed.", 1.4, (d.state / "bailed").touch)


def game(d):
    camera, hands = running(d)
    return off(d, camera, hands, "A game is running.", 1.4, lambda: d.send(game=True, level="full-send"))


def covered(d):
    camera, hands = running(d)
    return off(d, camera, hands, "Top Shelf is out of sight, so the camera went off.", 1.4, lambda: setattr(d, "fullscreen", True))


def bar_gone(d):
    camera, hands = running(d)
    return off(d, camera, hands, "Top Shelf is out of sight, so the camera went off.", 2.4, lambda: setattr(d, "draws", False))


def never(d, why, what="stop"):
    camera = d.camera("empty")
    hands = d.hands(what)
    last = hands.ended()[1]
    need(last == "off " + why, f"wanted {why!r}, got {last!r}")
    time.sleep(.1)
    need(not any(w.startswith("on") for _, w in camera.lines + hands.lines), "the camera never went on")


def no_sign_no_camera(d):
    d.draws = False
    never(d, "Top Shelf is out of sight, so the camera stays off.")


def old_sign_is_no_sign(d):
    d.draws = False
    (d.runtime / "bro-hands-frame").write_text(f"0123456789abcdef0123456789abcdef {time.time() * 1000:.0f} HERE")
    never(d, "Top Shelf is out of sight, so the camera stays off.")


def not_while_locked(d):
    d.props["LockedHint"] = True
    never(d, "The screen is locked.")


def not_while_bailed(d):
    (d.state / "bailed").touch()
    never(d, "BrOS is bailed.", "turn")


def not_while_locked_in(d):
    d.send(game=False, level="locked-in")
    never(d, "Locked In is on.", "turn")


def turns_the_cube(d):
    camera, hands = running(d, "turn", "right")
    wait(lambda: any(s[1] == "drop" for s in d.said), 6)
    kinds = [s[1] for s in d.said]
    need(kinds.count("pick") == kinds.count("drop") == 1 and kinds[0] == "pick" and set(kinds[1:-1]) <= {"move"}, f"pick, moves, drop: {kinds}, {hands.lines}")
    far = float(d.said[-1][3])
    need(far >= .5, f"it went {far:.2f} faces to the right")
    late = sorted(t - float(taken) for t, _, taken, *_ in d.said)
    off(d, camera, hands, "Stopped.", .3, hands.child.terminate)
    return f"{len(kinds) - 2} moves, {far:.2f} faces, told {late[len(late) // 2] * 1000:.0f} ms after the picture"


def comes_back(d):
    camera, hands = running(d, "turn", "and back")
    time.sleep(3)
    kinds = [s[1] for s in d.said]
    need("drop" not in kinds and (not kinds or kinds[-1] == "cancel"), f"a swipe taken back turns nothing: {kinds}")
    off(d, camera, hands, "Stopped.", .3, hands.child.terminate)


def busy_cube(d):
    d.answer = "no: one desktop"
    camera, hands = running(d, "turn", "right")
    need(wait(lambda: d.said, 15), "it asked")
    time.sleep(1)
    need([s[1] for s in d.said] == ["pick"], "told no, it says nothing more")


def nobody(d):
    camera, hands = running(d, "turn", "empty", "--patience", "2")
    return off(d, camera, hands, "Nobody raised a hand.", 2.3, lambda: None)


def let_go_when_stopped(d):
    camera, hands = running(d, "turn", "slow", "--reach", "40")
    need(wait(lambda: len(d.said) > 5, 15), "the cube is held")
    off(d, camera, hands, "You turned it off.", .3, lambda: (d.runtime / "bro-hands-off").write_text("1"))
    need(d.said[-1][1] == "cancel", "the cube goes back")


def lends_a_palm(d):
    camera, first = running(d)
    turn = d.hands("turn")
    need(first.ended()[1] == "off Kickflip wants the camera.", "Big Bro lets go of the camera")
    need(turn.said("on"), f"hand mode has it: {turn.lines}, camera {camera.lines}")
    second = d.hands("stop")
    time.sleep(.6)
    need(second.child.poll() is None and not second.lines, "he listens along without a camera of his own")
    (d.runtime / "bro-hands-show").write_text("1")  # what hand mode writes for an open palm
    need(second.said("stop", 1), "a palm for the cube stops him too")
    third = d.hands("stop")
    time.sleep(.3)
    (d.runtime / "bro-hands-off").write_text("1")
    need(turn.ended()[1] == third.ended()[1] == "off You turned it off.", "one press ends both")
    need(wait(lambda: camera.lines[-1][1].startswith("off"), 1), "it is dark")
    dark = len(camera.lines)
    time.sleep(.5)
    need(len(camera.lines) == dark, "and nobody turns it on again")


CASES = [turns_the_cube, comes_back, palm_stops_him, he_finished, ordered_to_end, one_press, locked, asleep, other_person, other_app, bail, game, covered, bar_gone,
         no_sign_no_camera, old_sign_is_no_sign, not_while_locked, not_while_bailed, not_while_locked_in,
         busy_cube, nobody, let_go_when_stopped, lends_a_palm]


def once(case):
    d = Desktop(TOOLS, MODELS)
    try:
        return "ok   ", case(d) or "as it should"
    except Exception as error:  # noqa: BLE001  Every case reports, whatever went wrong.
        return "WRONG", repr(error)
    finally:
        d.close()


def play(case):
    """Cases are timed. With more work than the PC has room for a miss is tried again, twice at most, and says so."""
    missed = []
    while True:
        word, said = once(case)
        if word == "ok   " or len(missed) == 2 or os.getloadavg()[0] < os.cpu_count() * .75:
            break
        missed.append(said)
    return f"{word} {case.__name__.replace('_', ' ')}: {said}" + "".join(f"\n      busy PC, tried again after {m}" for m in missed)


def main():
    wanted = [c for c in CASES if len(sys.argv) < 2] or [c for name in sys.argv[1:] for c in CASES if c.__name__ == name]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(play, wanted))
    print("\n".join(results))
    return any(r.startswith("WRONG") for r in results)


if __name__ == "__main__":
    sys.exit(main())
