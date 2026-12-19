"""Bake Studio loops from the deterministic offscreen saver renderer.

Name savers to bake only those (the shuffle sheet is rebuilt only by a full run)."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys

from PIL import Image, ImageOps

zone = Path(__file__).resolve().parents[1]
output = zone / "customize/previews"
with TemporaryDirectory() as scratch:
    root = Path(scratch)
    sheet = Image.new("RGB", (960, 540))
    only = sys.argv[1:]
    for index, (saver, start) in enumerate([
        ("starfield", 5), ("plasma", 5), ("burnout", 25), ("glitch", 35), ("nightmarket", 8)
    ]):
        if only and saver not in only:
            continue
        frames = root / saver
        frames.mkdir()
        times = ",".join(f"{start + n / 10:.1f}" for n in range(48))
        subprocess.run([
            zone / "build/hyprbro-zone", "render", saver, "--out", frames,
            "--size", "960x540", "--fps", "30", "--times", times,
        ], env={"HOME": scratch, "PATH": "/usr/bin", "LIBGL_ALWAYS_SOFTWARE": "1",
                "EGL_PLATFORM": "surfaceless", "LP_NUM_THREADS": "3"}, check=True)
        images = [Image.open(p).convert("RGB") for p in sorted(frames.glob("*.png"))]
        assert len(images) == 48
        if index < 3:
            sheet.paste(ImageOps.fit(images[20], (320, 540)), (320 * index, 0))
        if saver in ("glitch", "nightmarket"):
            images[20].resize((480, 270), Image.Resampling.LANCZOS).save(
                output / f"saver-{saver}.jpg", quality=87, optimize=True, progressive=True)
        # Overlap the last eight frames with the first eight for a forward loop.
        loop = images[8:40] + [
            Image.blend(images[40+i], images[i], (i+1)/8) for i in range(8)
        ]
        if saver == "nightmarket":
            path = output / "saver-nightmarket.mp4"
            subprocess.run([
                "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo",
                "-pix_fmt", "rgb24", "-s", "960x540", "-r", "10", "-i", "pipe:0",
                "-an", "-c:v", "libx264", "-threads", "2", "-crf", "19", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(path),
            ], input=b"".join(frame.tobytes() for frame in loop), check=True)
            if path.stat().st_size > 1_500_000:
                raise ValueError(f"{path} exceeds the Studio size budget")
            continue
        path = output / f"saver-{saver}.webp"
        for quality in (64, 48, 32, 20, 12):
            loop[0].save(path, save_all=True, append_images=loop[1:], loop=0,
                         duration=100, quality=quality, method=4)
            if path.stat().st_size < 1_500_000:
                break
        else:
            raise ValueError(f"{path} exceeds the Studio size budget")
    if not only:
        sheet.save(output / "saver-random.jpg", quality=87)
