"""One take of the film's desktop shot: a deck, the real effects, a scripted pointer, recorded off a private stage.

    python3 -I showoff/film/take.py OUT.mkv --deck hellfire --spectrum spectrum.json --seconds 17

The stage is Show Off's own nested Hyprland on a HEADLESS output (lib/showoff/stage.py): nothing maps on a
desktop, its HOME is the caller's throwaway HOME and its runtime dir is private to this process, so the mouse
effect daemon and the cursor feed here can never meet the ones in a real session. Run it through film/run.sh,
which gives it that HOME and holds the shared test-bed lock.

Every take runs the same clock: film time 0 is FILM_T0, the pointer path and the UI are functions of film time,
and the UI flashes a sync mark at film time -1 s that the cut lines the takes up on.
"""
import argparse
import json
import math
import os
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
from showoff import env, reel, stage as stagemod  # noqa: E402
sys.path.insert(0, str(HERE))
import rig as rigmod  # noqa: E402

PRE = 3.0          # the run-up before film time 0 (the recorder and the effect get going)
W, H, SCALE = 1920, 1080, 1.5
LW, LH = int(W / SCALE), int(H / SCALE)


def pointer(t: float) -> tuple[float, float]:
    """The proof's pointer path, logical px: broad arcs through the desktop margins and across both windows."""
    x = LW / 2 + 0.40 * LW * math.sin(2 * math.pi * t / 5.3 + 0.4)
    y = LH * 0.54 + 0.36 * LH * math.sin(2 * math.pi * t / 3.1 + 1.0)
    return min(max(x, 12), LW - 12), min(max(y, 12), LH - 12)


def mouse_conf(deck_name: str) -> str:
    """cursor-fluid's config for this deck: its defaults plus the deck's paired effect, as `bro mouse` writes it."""
    sys.path.insert(0, str(env.ROOT / "fluid" / "lib"))
    import mouse  # noqa: E402  (Fluid owns the pairing and the colors; read-only use)
    cat = mouse.catalog()
    text = (env.ROOT / "fluid" / "config.default").read_text()
    eff = mouse.render(cat, {}, mouse.named_deck(deck_name))
    return text + "\nidle_seconds = 9\n" + (eff or "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--deck", required=True)
    ap.add_argument("--spectrum", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=17.0)
    ap.add_argument("--cursor", default="")
    ap.add_argument("--icons", type=Path, help="a directory of cursor themes to copy the take's theme from")
    ap.add_argument("--codec", default="libx264")
    a = ap.parse_args()
    out = a.out.resolve()
    run = out.with_suffix(".run")
    shutil.rmtree(run, ignore_errors=True)
    run.mkdir(parents=True)
    log = open(run / "take.log", "w")

    def say(msg: str) -> None:
        log.write(f"{time.monotonic():.2f} {msg}\n")
        log.flush()

    rig = rigmod.Rig(run)
    card = reel.deck_card(a.deck)
    plan = {"decks": {a.deck: card}, "motion": "full"}
    reel.write_assets(plan, run)
    (run / f"deck-{a.deck}.card.json").write_text(json.dumps(card))
    theme = a.cursor or "HyprBro-Rainbow"
    st = rig.stage("take", size=(W, H), scale=SCALE, log=say, background="rgba(05060aff)",
                   extra={"HYPRBRO_OUTLINE_FRONT": "on", "XCURSOR_THEME": theme, "XCURSOR_SIZE": "48"})
    rigmod.install_cursor(st, a.icons, theme)
    conf = st.home / "config" / "cursor-fluid"
    conf.mkdir(parents=True, exist_ok=True)
    for f in conf.glob("config*"):
        f.unlink()
    (conf / "config").write_text(mouse_conf(a.deck))
    rc = 1
    stop = threading.Event()
    try:
        st.start()
        outline = env.ROOT / "outline" / "build" / "hypr-outline.so"
        say("outline: " + st.ctl("plugin", "load", str(outline))[:120])
        st.eval(f'dofile({stagemod.lua_str(card["fragment"])})')
        st.eval('hl.config({ cursor = { inactive_timeout = 0, hide_on_key_press = false, no_warps = true }, '
                'general = { gaps_out = { top = 64, right = 96, bottom = 132, left = 96 } } })')
        say("setcursor: " + st.ctl("setcursor", theme, "48")[:120])
        x0, y0 = pointer(-PRE - 3)
        st.dispatch(f"hl.dsp.cursor.move({{ x = {x0:.1f}, y = {y0:.1f} }})")
        t0 = time.time() + 7.0                      # film time 0, wall clock
        st.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / "film.qml")], log_name="ui.log", extra_env={
            "FILM_T0": str(int(t0 * 1000)), "FILM_DECK": str(run / f"deck-{a.deck}.card.json"),
            "FILM_SPECTRUM": str(a.spectrum.resolve()), "HYPRBRO_ROOT": str(env.ROOT), "SHOWOFF_MOTION": "full"})
        st.spawn([str(env.ROOT / "fluid" / "cursor-fluid")], log_name="fluid.log", extra_env={"CF_DEBUG": "1"})

        def drive() -> None:
            while not stop.is_set():
                t = time.time() - t0
                x, y = pointer(t)
                try:
                    st.dispatch(f"hl.dsp.cursor.move({{ x = {x:.1f}, y = {y:.1f} }})")
                except OSError:
                    pass
                time.sleep(1 / 120)
        threading.Thread(target=drive, daemon=True).start()

        time.sleep(max(0.0, t0 - PRE - time.time()))
        say("clients: " + json.dumps([(c["class"], c["title"], c["at"], c["size"]) for c in st.clients()]))
        codec = ["-c", "libx264", "-p", "preset=ultrafast", "-p", "crf=12", "-x", "yuv420p"] if a.codec == "libx264" \
            else ["-c", "h264_vaapi", "-d", "/dev/dri/renderD128", "-p", "qp=16"]
        rec = st.spawn(["wf-recorder", "-y", "-o", stagemod.OUTPUT, "-r", "60", *codec, "-f", str(out)],
                       log_name="record.log")
        time.sleep(max(0.0, t0 + a.seconds - time.time()))
        st.capture(run / "last.png")
        os.killpg(rec.pid, signal.SIGINT)
        rec.wait(timeout=20)
        say("layers: " + st.ctl("layers")[:600])
        rc = 0
    finally:
        stop.set()
        time.sleep(0.05)
        rig.close()
    print(json.dumps({"out": str(out), "deck": a.deck, "rc": rc}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
