#!/usr/bin/env python3
"""The Prism and Typeset close-up: real notifications forming on the real bar, shot at twice the size.

    showoff/film/run.sh WORK python3 -I showoff/film/clips/prism.py OUT.mp4 [--deck golden-era] [--speed 0.5]

A stage at scale 4 (a 480x270 desktop on a 1920x1080 output) puts the notification cards at nearly three times their
size on the show's 1.5x desktop, so the glass forming along its diagonal and the words setting
themselves fill the frame. Nothing is simulated: the shell is the installed one, the notifications arrive over a
private bus, one per bar of music (120 BPM), and the stage is recorded as it happens. 8 seconds, 60 fps.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "bar"))
sys.path.insert(0, str(HERE.parent.parent / "lib"))
import bar as barmod  # noqa: E402
import rig as rigmod  # noqa: E402
from showoff import env, reel, stage as stagemod  # noqa: E402

TOASTS = [(0.0, "skate crew", "session at 9, bring the long board"),      # two fit the frame at this size
          (2.0, "Oz", "bro. your desktop. how")]
SECONDS = 8.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--deck", default="golden-era")
    ap.add_argument("--speed", type=float, default=0.5)
    ap.add_argument("--scale", type=float, default=4.0, help="the stage's scale: 4 makes a card most of the frame's width")
    a = ap.parse_args()
    out = a.out.resolve()
    run = out.with_suffix(".run")
    card = reel.deck_card(a.deck)
    with rigmod.Rig(run) as rig:
        st = rig.stage("prism", size=(1920, 1080), scale=a.scale, background="rgba(05060aff)")
        reel.write_assets({"decks": {a.deck: card}, "motion": "full"}, st.run_dir)
        st.start()
        st.eval(f'dofile({stagemod.lua_str(card["fragment"])})')
        st.eval('hl.config({ cursor = { inactive_timeout = 1 } })')
        b = barmod.start_bar(st, a.deck, st.run_dir / "bar", wallpaper=True, viz=False, speed=a.speed, clock="SAT 4:20 PM")
        time.sleep(1.0)
        raw = run / "raw.mkv"
        r0 = time.time()
        rec = st.spawn(["wf-recorder", "-y", "-D", "-o", stagemod.OUTPUT, "-r", "60", "-c", "h264_vaapi", "-d", "/dev/dri/renderD128",
                        "-p", "qp=16", "-f", str(raw)], log_name="record.log")
        time.sleep(1.5)
        t0 = time.time()
        for at, title, body in TOASTS:
            time.sleep(max(0.0, t0 + at - time.time()))
            b.notify("Messages", title, body, timeout_ms=60000)
        time.sleep(max(0.0, t0 + SECONDS + 0.4 - time.time()))
        lead = t0 - r0
        os.killpg(rec.pid, signal.SIGINT)
        rec.wait(timeout=20)
        b.stop()
    # start a quarter second before the first notification (the recorder takes about that long to begin). The cut is
    # made while re-encoding, so it lands on the frame and not on the recording's nearest keyframe.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-bsf:v", "h264_metadata=video_full_range_flag=0", "-c", "copy",
                    str(run / "fixed.mkv")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(run / "fixed.mkv"), "-ss", f"{max(lead - 0.5, 0):.3f}", "-t", f"{SECONDS}",
                    "-vf", "fps=60,format=yuv420p", "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-an", str(out)], check=True)
    print(json.dumps({"out": str(out), "deck": a.deck, "seconds": SECONDS}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
