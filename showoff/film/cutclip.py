"""Cut a clip of the show out of a recording of it (show.py --record), on the film clock.

    python3 -I showoff/film/cutclip.py RUNDIR OUT.mp4 --bars 51-54 [--banner] [--reveal 53]

--bars A-B   from the start of bar A to the start of bar B (fractions allowed)
--banner     paint over the lock test build's banner where it is in the frame (assemble.cover_banner)
--reveal N   the lock screen's reveal belongs on bar N's line: slip it there (assemble.reveal_slip)
Used for the shots the live show plays from clips of themselves: the unlock, Business, the roulette.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assemble as asm  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--bars", required=True)
    ap.add_argument("--banner", action="store_true")
    ap.add_argument("--reveal", type=float)
    ap.add_argument("--crf", default="16")
    a = ap.parse_args()
    run = json.loads((a.run / "run.json").read_text())
    b0, b1 = (float(x) for x in a.bars.split("-"))
    fixed = a.run / "fixed.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a.run / "live.mkv"), "-c", "copy",
                    "-bsf:v", "h264_metadata=video_full_range_flag=0", str(fixed)], check=True)
    zero = asm.find_zero(fixed, run)                 # the recording frame that is film time run["first"]
    f0 = int(round(((b0 - 1) * asm.BAR - run["first"]) * asm.FPS))
    f1 = int(round(((b1 - 1) * asm.BAR - run["first"]) * asm.FPS))
    src = lambda n: n  # noqa: E731
    if a.reveal is not None:
        src, shift = asm.reveal_slip(fixed, zero, int(round(((a.reveal - 1) * asm.BAR - run["first"]) * asm.FPS)))
        print(f"cutclip: the reveal was {shift:+d} frames from bar {a.reveal:g}'s line", file=sys.stderr)
    live = asm.Reader(fixed, start_frame=max(zero, 0), scale=False)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{asm.W}x{asm.H}",
                            "-r", str(asm.FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", a.crf,
                            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(a.out)], stdin=subprocess.PIPE)
    for n in range(f0, f1):
        frame = live.frame(src(n))
        if a.banner:
            frame = asm.cover_banner(frame)
        enc.stdin.write(frame.tobytes())
    enc.stdin.close()
    rc = enc.wait()
    live.close()
    print(json.dumps({"out": str(a.out), "frames": f1 - f0, "zero_frame": zero, "rc": rc}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
