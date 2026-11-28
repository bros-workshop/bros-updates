"""Bake Studio loops from the deterministic offscreen saver renderer."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

from PIL import Image, ImageOps

zone = Path(__file__).resolve().parents[1]
output = zone / "customize/previews"
with TemporaryDirectory() as scratch:
    root = Path(scratch)
    sheet = Image.new("RGB", (960, 540))
    for index, (saver, start) in enumerate([
        ("starfield", 5), ("plasma", 5), ("burnout", 25), ("glitch", 35)
    ]):
        frames = root / saver
        frames.mkdir()
        times = ",".join(f"{start + n / 10:.1f}" for n in range(48))
        subprocess.run([
            zone / "build/hyprbro-zone", "render", saver, "--out", frames,
            "--size", "960x540", "--fps", "30", "--times", times,
        ], env={"HOME": scratch, "PATH": "/usr/bin", "LIBGL_ALWAYS_SOFTWARE": "1",
                "EGL_PLATFORM": "surfaceless"}, check=True)
        images = [Image.open(p).convert("RGB") for p in sorted(frames.glob("*.png"))]
        assert len(images) == 48
        if index < 3:
            sheet.paste(ImageOps.fit(images[20], (320, 540)), (320 * index, 0))
        if saver == "glitch":
            images[20].resize((480, 270), Image.Resampling.LANCZOS).save(
                output / "saver-glitch.jpg", quality=87, optimize=True, progressive=True)
        # Overlap the last eight frames with the first eight for a forward loop.
        loop = images[8:40] + [
            Image.blend(images[40+i], images[i], (i+1)/8) for i in range(8)
        ]
        path = output / f"saver-{saver}.webp"
        for quality in (64, 48, 32, 20, 12):
            loop[0].save(path, save_all=True, append_images=loop[1:], loop=0,
                         duration=100, quality=quality, method=4)
            if path.stat().st_size < 1_500_000:
                break
        else:
            raise ValueError(f"{path} exceeds the Studio size budget")
    sheet.save(output / "saver-random.jpg", quality=87)
