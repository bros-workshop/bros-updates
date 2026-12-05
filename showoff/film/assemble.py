"""Lay the clips and the score onto a recording of the live show: the rough cut.

    python3 -I showoff/film/assemble.py RUNDIR OUT.mp4 --score DIR --clips DIR [--label "text"]

RUNDIR is what film/show.py wrote with --record (live.mkv, run.json). The recording holds the live desktop shots and
the wipes between decks, as the mixer drew them. Clip slots in the beat sheet (film/shots.json) are filled here from
DIR/NAME.mp4, and a wipe out of a clip into a deck is drawn here with the same Prism front (film/prism_wipe.py),
because the live show does not play clips yet. The score's WAV is laid under it from the same film time.

The recording is lined up on the first deck wipe in it: the seed of light that opens a wipe sits at a known film
time and a known place, so it is found in the picture rather than trusted from a clock.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "lib"))
from prism_wipe import PrismWipe  # noqa: E402

FPS, W, H = 60, 1920, 1080
BAR = 2.0
STRETCH = 1.25
FADE_MS = 620


class Reader:
    """Frames of a video file, in order, as uint8 HxWx3; holds its last frame when asked past the end."""

    def __init__(self, path: Path, start_frame: int = 0, scale: bool = True):
        fit = f",scale={W}:{H}:flags=lanczos" if scale else ""
        self.proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={FPS}{fit},format=rgb24",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
        self.n = -1
        self.last = np.zeros((H, W, 3), np.uint8)
        self.done = False
        self.skip = start_frame

    def frame(self, i: int) -> np.ndarray:
        want = i + self.skip
        while self.n < want and not self.done:
            buf = self.proc.stdout.read(W * H * 3)
            if len(buf) < W * H * 3:
                self.done = True
                break
            self.n += 1
            self.last = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
        return self.last

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait()


def find_zero(fixed: Path, run: dict) -> int:
    """The recording frame that is film time run['first']."""
    guess = (run["first"] - run["recorded_from"]) * FPS
    if not run["wipes"]:
        return int(round(guess))
    wipe = run["wipes"][0]
    expect = int(round((wipe + 0.12 * STRETCH - run["recorded_from"]) * FPS))
    lo = max(0, expect - 120)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(fixed), "-vf", f"fps={FPS},crop=16:16:52:52,trim=start_frame={lo}:end_frame={expect + 120}",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, np.uint8).reshape(-1, 256).mean(1)
    peak = lo + int(np.argmax(a))
    if a.max() < 200:
        print(f"assemble: no wipe seed found near frame {expect}; using the clock", file=sys.stderr)
        return int(round(guess))
    return peak - int(round((wipe + 0.12 * STRETCH - run["first"]) * FPS))


def reveal_slip(fixed: Path, zero: int, bar_frame: int):
    """A locked shot ends with the lock screen's reveal: black, then the desktop comes back, and that should be ON
    the bar line. The reveal's length varies by a few frames from take to take, so find where it happened in the
    recording and return src(n): the recording frame to show at output frame n. The slip is taken up in the black
    before the reveal (held longer, or cut short) and given back over the second after it, a frame in every four."""
    lo = zero + bar_frame - 60
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(fixed), "-vf", f"fps={FPS},scale=64:36,trim=start_frame={lo}:end_frame={lo + 120}",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    v = np.frombuffer(raw, np.uint8).reshape(-1, 64 * 36).mean(1)
    pop = next((i for i in range(8, len(v)) if v[i] > 40 and v[i] > 2.0 * np.median(v[i - 8:i - 1])), None)
    if pop is None:
        print("assemble: no reveal found near the locked shot's bar line; left as recorded", file=sys.stderr)
        return (lambda n: n), 0
    shift = 60 - pop                             # frames the reveal came early (negative: late)
    fb = bar_frame - abs(shift) - 6              # an output frame in (or, when late, just before) the black before the reveal
    fa = bar_frame + 8

    def src(n: int) -> int:
        if n < fb or shift == 0:
            return n
        if shift > 0:                            # early: hold the black, then run behind, then catch up
            if n < fb + shift:
                return fb
            return n - shift + (min(shift, (n - fa) // 4) if n >= fa else 0)
        late = -shift                            # late: skip black, run ahead, then fall back
        return n + late - (min(late, (n - fa) // 4) if n >= fa else 0)
    return src, shift


def cover_banner(frame: np.ndarray) -> np.ndarray:
    """The lock screen is shot with its test build (a fixed password, never the real one), which wears a red banner
    in the top left corner saying so. Where the banner is in the frame, the same dark strip from beside it goes over it."""
    box = frame[6:42, 16:493]
    if ((box[..., 0] > 120) & (box[..., 1] < 100)).mean() < 0.25:
        return frame
    frame = frame.copy()
    src = frame[0:50, 512:760]
    frame[0:50, 16:512] = np.concatenate([src, src[:, ::-1]], axis=1)      # mirrored about x = 512, twice: no seam
    return frame


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--score", type=Path, required=True)
    ap.add_argument("--clips", type=Path, required=True)
    ap.add_argument("--crf", default="17")
    ap.add_argument("--label", default="", help="review cuts: a line burned into the bottom right corner (which picture, which score)")
    ap.add_argument("--live-clips", action="store_true", help="the recording has the as_clip desk shots live (show.py --shoot-clips)")
    a = ap.parse_args()
    run = json.loads((a.run / "run.json").read_text())
    shots = json.loads((HERE / "shots.json").read_text())["shots"]
    if not a.live_clips:                         # desk shots that are played from a clip of themselves
        shots = [dict(s, kind="clip", clip=s["as_clip"]) if s.get("as_clip") else s for s in shots]
    fixed = a.run / "fixed.mkv"                  # wf-recorder labels its limited-range video full range
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a.run / "live.mkv"), "-c", "copy",
                    "-bsf:v", "h264_metadata=video_full_range_flag=0", str(fixed)], check=True)
    zero = find_zero(fixed, run)
    first, last = run["first"], run["last"]
    n_frames = int(round((last - first) * FPS))
    live = Reader(fixed, start_frame=max(zero, 0), scale=False)
    from showoff import reel
    wipe = PrismWipe(W, H, stretch=STRETCH)
    center_at = wipe.center_at

    plan = []                                    # (first frame, last frame, shot, previous shot)
    prev = None
    for s in shots:
        t0, t1 = (s["bar"] - 1) * BAR, (s["bar"] - 1 + s["bars"]) * BAR
        if t1 > first and t0 < last:
            plan.append((int(round((t0 - first) * FPS)), int(round((t1 - first) * FPS)), s, prev))
        prev = s
    missing = sorted({s["clip"] for _, _, s, _ in plan if s["kind"] == "clip" and not (a.clips / f"{s['clip']}.mp4").is_file()})
    if missing:
        print("assemble: no file for " + ", ".join(missing) + " (their slots stay black)", file=sys.stderr)
    readers: dict[int, Reader] = {}
    rainbows: dict[str, np.ndarray] = {}

    def clip_frame(idx: int, s: dict, k: int) -> np.ndarray:
        if idx not in readers:
            p = a.clips / f"{s['clip']}.mp4"
            if not p.is_file():
                return np.zeros((H, W, 3), np.uint8)
            readers[idx] = Reader(p)
        return readers[idx].frame(max(k, 0))

    label = []
    if a.label:
        text = a.label.replace("\\", "").replace("'", "").replace(":", "\\:").replace(",", "\\,")
        label = ["-vf", f"drawtext=text='{text}':x=w-tw-28:y=h-th-22:fontsize=22:fontcolor=white@0.75:box=1:boxcolor=black@0.45:boxborderw=8"]
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-ss", f"{first:.3f}", "-i", str(a.score / "score.wav"), *label, "-c:v", "libx264", "-preset", "medium", "-crf", a.crf,
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-shortest", str(a.out)],
        stdin=subprocess.PIPE)
    slips = []                                   # (from output frame, src(n)) for each locked shot's reveal
    for f0, f1, s, _ in plan:
        if s["kind"] == "desk" and s.get("locked"):
            fn, shift = reveal_slip(fixed, zero, f1)
            slips.append((f1 - 90, f1 + 150, fn))
            print(f"assemble: the reveal at bar {s['bar'] + s['bars']:g} was {shift:+d} frames from the bar line; slipped onto it", file=sys.stderr)
    for n in range(n_frames):
        t = first + n / FPS
        lf = live.frame(next((fn(n) for a0, a1, fn in slips if a0 <= n < a1), n))
        idx = next((i for i, (f0, f1, _, _) in enumerate(plan) if f0 <= n < f1), None)
        if idx is None:
            frame = lf
        else:
            f0, f1, s, prev = plan[idx]
            ts = (s["bar"] - 1) * BAR
            if s["kind"] == "clip":
                # a deck that arrives next by wipe takes over a moment before the bar line (the front crosses the
                # middle of the frame ON the bar line), so the clip's slot ends there
                frame = clip_frame(idx, s, n - f0)
            else:
                frame = lf
                if s.get("locked") or (prev and prev.get("locked") and n - f0 < FPS):
                    frame = cover_banner(frame)
        # a wipe out of a clip into the next deck starts before that deck's bar line
        for j, (f0, f1, s, prev) in enumerate(plan):
            if s["kind"] == "desk" and s["in"] == "prism" and prev and prev["kind"] == "clip":
                start = (s["bar"] - 1) * BAR - center_at
                if start <= t < start + wipe.seconds:
                    pj = next((i for i, p in enumerate(plan) if p[2] is prev), None)
                    old = clip_frame(pj, prev, n - plan[pj][0]) if pj is not None else np.zeros((H, W, 3), np.uint8)
                    if s["deck"] not in rainbows:
                        rb = [c for c in reel.deck_card(s["deck"])["palette"].get("rainbow") or [] if isinstance(c, str)] or ["#38d9de", "#b669ff"]
                        rainbows[s["deck"]] = np.array([[int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)] for c in rb], np.float32)
                    mixed = wipe.frame(old.astype(np.float32) / 255, lf.astype(np.float32) / 255, t - start, rainbows[s["deck"]], fade_ms=0)
                    frame = (np.clip(mixed, 0, 1) * 255 + 0.5).astype(np.uint8)
        fade = min(1.0, (t - first) / 0.4, (last - t) / 0.6)
        if fade < 1:
            frame = (frame.astype(np.float32) * max(fade, 0.0) ** 1.5).astype(np.uint8)
        enc.stdin.write(frame.tobytes())
    enc.stdin.close()
    rc = enc.wait()
    live.close()
    for r in readers.values():
        r.close()
    print(json.dumps({"out": str(a.out), "frames": n_frames, "zero_frame": zero, "rc": rc, "missing_clips": missing}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
