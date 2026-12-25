#!/usr/bin/env python3
"""Draw Studio's previews of the wallpaper crossfade from three screenshots of a private session.

    crossfade-previews.py OLD SWITCHED NEW

OLD: a split screen on one Deck. SWITCHED: the same windows on the next Deck with the old picture still behind them.
NEW: the next Deck, settled. The shell fades with the same easing, so every frame here is one the screen shows.
Each loop runs in real time. Each still is the same moment, 0.3 s after the switch."""
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from longboard.library import CROSSFADES  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "customize/previews/wallpapers"
SIZE, FPS, SWITCH, LENGTH, BACK = (960, 540), 30, 0.6, 3.4, 0.2


def ease(t):
    """EaseInOutCubic (qoopa/src/shell/wallpaper/wallpaper.cpp)."""
    t = min(max(t, 0), 1)
    return 4 * t ** 3 if t < .5 else 1 - (2 - 2 * t) ** 3 / 2


def main():
    old, switched, new = (np.asarray(Image.open(p).convert("RGB").resize(SIZE, Image.LANCZOS), np.float32)
                          for p in sys.argv[1:4])

    def mix(a, b, t):
        return (a + (b - a) * t + .5).astype(np.uint8)

    for name, ms in CROSSFADES.items():
        Image.fromarray(mix(switched, new, ease(300 / ms))).save(OUT / f"crossfade-{name}.png", optimize=True)
        movie = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % SIZE, "-r", str(FPS),
             "-i", "-", "-c:v", "libx264", "-preset", "veryslow", "-crf", "23", "-pix_fmt", "yuv420p", "-threads", "2",
             "-movflags", "+faststart", str(OUT / f"crossfade-{name}.mp4")], stdin=subprocess.PIPE)
        for frame in range(round(LENGTH * FPS)):
            t = frame / FPS
            picture = mix(old, old, 0) if t < SWITCH else mix(switched, new, ease((t - SWITCH) * 1000 / ms))
            if t > LENGTH - BACK:
                picture = mix(new, old, (t - LENGTH + BACK) / BACK)
            movie.stdin.write(picture.tobytes())
        movie.stdin.close()
        if movie.wait():
            sys.exit("ffmpeg failed")


if __name__ == "__main__":
    main()
