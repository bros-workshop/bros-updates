"""Run one show on a HEADLESS stage (no window on any desktop) and keep evidence: frames, a clip, the logs.

    python3 -I showoff/test/stage_run.py OUTDIR [--size 1600x900] [--motion full|less] [--short] [--only A,B]
                                         [--every 0.25] [--record] [--interrupt-at S]

Call it from test/stage.sh, which gives it a throwaway HOME and holds the vm.lock files.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from showoff import director  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("out", type=Path)
ap.add_argument("--size", default="1600x900")
ap.add_argument("--motion", choices=["full", "less"])
ap.add_argument("--short", action="store_true")
ap.add_argument("--only")
ap.add_argument("--every", type=float, default=0.25)
ap.add_argument("--record", action="store_true")
ap.add_argument("--no-frames", action="store_true")
ap.add_argument("--interrupt-at", type=float, help="send the stage a key press this many seconds in")
a = ap.parse_args()
w, h = (int(x) for x in a.size.split("x"))
a.out.mkdir(parents=True, exist_ok=True)
show = director.Show(motion=a.motion, length="short" if a.short else "full",
                     only=a.only.split(",") if a.only else None, headless=(w, h),
                     frames=None if a.no_frames else a.out / "frames", frame_every=a.every,
                     record=(a.out / "show.mp4") if a.record else None, log_dir=a.out / "log")

if a.interrupt_at:
    def poke():
        time.sleep(a.interrupt_at)
        st = show.stage
        if st and st.alive():
            # a real key press on the stage's keyboard: what a person does to end the show
            st.dispatch('hl.dsp.send_shortcut({ mods = "", key = "space" })')
            show.log("test: pressed space")
    threading.Thread(target=poke, daemon=True).start()

def clients_log():
    with open(a.out / "clients.log", "w") as f:
        t0 = time.monotonic()
        while not show.ended.is_set() or not show.stage:
            st = show.stage
            if st and st.alive() and st.sig:
                cl = [(c["class"], c["title"][:28], c["fullscreen"], c["workspace"]["id"], c["size"]) for c in st.clients()]
                f.write(f"{time.monotonic() - t0:6.1f} {cl}\n")
                f.flush()
            time.sleep(1.0)
threading.Thread(target=clients_log, daemon=True).start()

t = time.monotonic()
rc = show.run()
res = dict(show.result, rc=rc, wall=round(time.monotonic() - t, 2))
(a.out / "result.json").write_text(json.dumps(res, indent=1))
print(json.dumps(res))
sys.exit(rc)
