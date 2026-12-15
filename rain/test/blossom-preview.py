#!/usr/bin/env python3
"""Composite the native renderer's offscreen petal frames onto a garden picture."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import subprocess
from pathlib import Path

from PIL import Image, ImageOps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path)
    parser.add_argument("wallpaper", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--movie", type=Path)
    args = parser.parse_args()
    source = Image.open(args.wallpaper).convert("RGBA")
    frames = []
    for path in sorted(args.frames.glob("*.png")):
        with Image.open(path) as petals:
            if not frames:
                picture = ImageOps.fit(source, petals.size, Image.Resampling.LANCZOS)
            frames.append(path if args.movie else petals.convert("RGBA"))
    if len(frames) < 12:
        raise SystemExit("Need at least 12 native frames for the loop")
    fade = min(8,len(frames)//4)
    if args.movie:
        width, height = picture.size
        with subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                               "-pix_fmt", "rgb24", "-video_size", f"{width}x{height}", "-framerate", "16",
                               "-i", "-", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "18",
                               "-movflags", "+faststart", "-an", str(args.movie)],
                              stdin=subprocess.PIPE) as encoder:
            for path in frames:
                with Image.open(path) as layer:
                    encoder.stdin.write(Image.alpha_composite(picture, layer.convert("RGBA")).convert("RGB").tobytes())
        if encoder.returncode:
            raise SystemExit(encoder.returncode)
        return
    folded = [Image.blend(a,b,(i+1)/fade) for i,(a,b) in enumerate(zip(frames[-fade:],frames[:fade]))]
    frames = [Image.alpha_composite(picture, layer).convert("RGB") for layer in frames[fade:-fade] + folded]
    frames[len(frames)//3].save(args.output / "blossoms-still.webp", quality=88)
    frames[0].save(args.output / "blossoms-live.webp", save_all=True, append_images=frames[1:],
                   duration=62, loop=0, quality=84)


if __name__ == "__main__":
    main()
