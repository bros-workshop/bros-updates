"""Encode the real cube animation captured by nested-test.sh flickmodes."""
from pathlib import Path
import sys

from PIL import Image

capture = Path(sys.argv[1])
output = Path(__file__).resolve().parents[1] / "customize/previews"


def resized(path):
    with Image.open(path) as original:
        return original.convert("RGB").resize((480, 270), Image.Resampling.LANCZOS)


for mode in ("one", "momentum"):
    motion = sorted((capture / "frames" / mode).glob("frame-*.ppm"))
    if len(motion) < 5:
        raise SystemExit(f"Incomplete cube capture for {mode}")
    # The nested output runs at 60 Hz. Sample at 30 Hz, with a pause to show each landing.
    start = resized(capture / f"{mode}-start.png")
    frames = [resized(path) for path in motion[::2]]
    end = resized(capture / f"{mode}-end.png")
    # Show One Face on its first turn and Momentum farther into its carried turn.
    still_fraction = 0.10 if mode == "one" else 0.30
    preview = frames[int(len(frames) * still_fraction)]
    preview.save(output / f"flick-{mode}.jpg", quality=88)
    start.save(output / f"flick-{mode}.webp", save_all=True,
               append_images=[*frames, end], duration=[300, *([33] * len(frames)), 900],
               loop=0, quality=65, method=4)
