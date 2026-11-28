#!/usr/bin/env python3
"""img_diff.py A.png B.png [OUT_PREFIX] - how different two captures are.

Prints: max / mean absolute channel difference (0-255), pixels differing by > 2, > 8 and > 24 levels, PSNR,
and the bounding box of pixels differing by > 2. With OUT_PREFIX, writes OUT_PREFIX-diff.png (|A-B| x 8 on
black) and OUT_PREFIX-strip.png (A | B | diff side by side, half size) for a look.
"""
import sys

import numpy as np
from PIL import Image


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    a = np.asarray(Image.open(sys.argv[1]).convert("RGB"), dtype=np.int16)
    b = np.asarray(Image.open(sys.argv[2]).convert("RGB"), dtype=np.int16)
    if a.shape != b.shape:
        print(f"size differs: {a.shape} vs {b.shape}")
        sys.exit(1)
    d = np.abs(a - b)
    per_px = d.max(axis=2)
    mse = float((d.astype(np.float64) ** 2).mean())
    psnr = float("inf") if mse == 0 else 10 * np.log10(255.0 ** 2 / mse)
    ys, xs = np.nonzero(per_px > 2)
    bbox = f"x {xs.min()}..{xs.max()} y {ys.min()}..{ys.max()}" if len(xs) else "none"
    print(f"max {int(d.max())} mean {d.mean():.4f} | px >2: {int((per_px > 2).sum())} >8: {int((per_px > 8).sum())} >24: {int((per_px > 24).sum())}"
          f" of {per_px.size} | PSNR {psnr:.2f} dB | differs in {bbox}")
    if len(sys.argv) > 3:
        out = sys.argv[3]
        diff = np.clip(d * 8, 0, 255).astype(np.uint8)
        Image.fromarray(diff).save(out + "-diff.png")
        h, w = per_px.shape
        strip = Image.new("RGB", (w * 3 // 2, h // 2))
        for i, img in enumerate((a.astype(np.uint8), b.astype(np.uint8), diff)):
            strip.paste(Image.fromarray(img).resize((w // 2, h // 2), Image.LANCZOS), (i * w // 2, 0))
        strip.save(out + "-strip.png")


if __name__ == "__main__":
    main()
